/* Pile of Potential: In-Site Pile Editor & Direct Save to GitHub (SHA-256 safe).
   Source: src/js/06-pile-editor.js (bundled into docs/assets/hobby.js by summarize.py).
   Safari 15.6 safe, zero external dependencies. */
(function (root) {
  "use strict";

  var GH_STORAGE_KEY = "pop-github-config";
  var EDIT_MODE_KEY = "pop-edit-pile-mode";
  var GH_API_BASE = "https://api.github.com";
  var STATES = ["Unbuilt", "Built", "Primed", "Painted"];
  var STATE_CANON = {
    unbuilt: "Unbuilt",
    built: "Built",
    primed: "Primed",
    painted: "Painted"
  };

  // ------------------------------------------------------------ pure helpers

  function slugText(text) {
    return String(text || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "unknown";
  }

  function normalizeStateLabel(raw) {
    var s = String(raw === null || raw === undefined ? "" : raw).trim();
    var low = s.toLowerCase();
    if (low === "" || low === "not set" || low === "unknown" || low === "?") return "Not set";
    return STATE_CANON[low] || (s.charAt(0).toUpperCase() + s.slice(1).toLowerCase());
  }

  function stateToCsv(raw) {
    var norm = normalizeStateLabel(raw);
    return norm === "Not set" ? "" : norm;
  }

  function encodeUtf8Base64(str) {
    var text = String(str === null || str === undefined ? "" : str);
    if (typeof Buffer !== "undefined" && typeof Buffer.from === "function") {
      return Buffer.from(text, "utf8").toString("base64");
    }
    var utf8 = encodeURIComponent(text).replace(/%([0-9A-F]{2})/g, function (_, hex) {
      return String.fromCharCode(parseInt(hex, 16));
    });
    return btoa(utf8);
  }

  function decodeUtf8Base64(b64) {
    var clean = String(b64 || "").replace(/\s+/g, "");
    if (typeof Buffer !== "undefined" && typeof Buffer.from === "function") {
      return Buffer.from(clean, "base64").toString("utf8");
    }
    var bin = atob(clean);
    var encoded = "";
    for (var i = 0; i < bin.length; i++) {
      var hex = bin.charCodeAt(i).toString(16);
      encoded += "%" + (hex.length < 2 ? "0" : "") + hex;
    }
    return decodeURIComponent(encoded);
  }

  function parseRepoSlug(raw) {
    var s = String(raw || "").trim().replace(/^https?:\/\/github\.com\//i, "").replace(/\.git$/i, "").replace(/^\/+|\/+$/g, "");
    var parts = s.split("/");
    if (parts.length !== 2) return null;
    var owner = parts[0].trim();
    var repo = parts[1].trim();
    if (!/^[A-Za-z0-9_.-]+$/.test(owner) || !/^[A-Za-z0-9_.-]+$/.test(repo)) return null;
    return { owner: owner, repo: repo };
  }

  function isValidGitSha(sha) {
    return /^[0-9a-f]{40}([0-9a-f]{24})?$/i.test(String(sha || "").trim());
  }

  function rowArrayToObj(fields, arr) {
    var obj = {
      game_system: "",
      army: "",
      box: "",
      spearhead: "",
      unit_name: "",
      model_count: 0,
      state: "",
      notes: "",
      also_in: ""
    };
    for (var i = 0; i < fields.length; i++) {
      var k = fields[i];
      var v = i < arr.length ? arr[i] : "";
      if (k === "model_count") obj[k] = parseInt(v, 10) || 0;
      else obj[k] = v === null || v === undefined ? "" : String(v);
    }
    return obj;
  }

  function rowSignatureObj(r) {
    return [
      String(r.game_system || "").trim().toLowerCase(),
      String(r.army || "").trim().toLowerCase(),
      String(r.box || "").trim(),
      String(r.spearhead || "").trim(),
      String(r.unit_name || "").trim().toLowerCase(),
      String(parseInt(r.model_count, 10) || 0),
      normalizeStateLabel(r.state),
      String(r.notes || "").trim(),
      String(r.also_in || "").trim()
    ].join("\x1f");
  }

  function findRawRowsForRenderedRow(payload, query) {
    if (!payload || !Array.isArray(payload.rows)) return [];
    var fields = Array.isArray(payload.fields) && payload.fields.length
      ? payload.fields
      : ["game_system", "army", "box", "spearhead", "unit_name", "model_count", "state", "notes", "also_in"];
    var wantSys = String(query.system || "").trim().toLowerCase();
    var wantArmy = String(query.army || "").trim().toLowerCase();
    var wantUnit = String(query.unit || "").trim().toLowerCase();
    var wantState = normalizeStateLabel(query.state);
    var wantSh = String(query.spearhead || "").trim().toLowerCase();

    var sigCount = {};
    var matches = [];
    for (var i = 0; i < payload.rows.length; i++) {
      var obj = rowArrayToObj(fields, payload.rows[i]);
      var sig = rowSignatureObj(obj);
      var occ = sigCount[sig] || 0;
      sigCount[sig] = occ + 1;

      if (String(obj.game_system).trim().toLowerCase() !== wantSys) continue;
      if (String(obj.army).trim().toLowerCase() !== wantArmy) continue;
      if (String(obj.unit_name).trim().toLowerCase() !== wantUnit) continue;
      if (normalizeStateLabel(obj.state) !== wantState) continue;
      if (String(obj.spearhead).trim().toLowerCase() !== wantSh) continue;
      matches.push({
        index: i,
        occurrence: occ,
        row: obj
      });
    }
    return matches;
  }

  function getCoreApi() {
    var api = (root && root.PileOfPotential) || {};
    if (typeof api.applyStagedUpdates === "function") return api;
    if (typeof module === "object" && module.exports && typeof require === "function") {
      try {
        return require("./02-staging.js");
      } catch (e) {}
    }
    return api;
  }

  function commitInventoryToGitHub(fetchFn, config, updates, commitMessage) {
    if (typeof fetchFn !== "function") {
      return Promise.resolve({ ok: false, stage: "env", error: "Fetch API is unavailable in this browser." });
    }
    var cfg = config || {};
    var token = String(cfg.token || "").trim();
    if (!token) {
      return Promise.resolve({ ok: false, stage: "auth", error: "Connect a GitHub token first in GitHub Token Setup." });
    }
    var owner = String(cfg.owner || "").trim();
    var repo = String(cfg.repo || "").trim();
    var branch = String(cfg.branch || "main").trim() || "main";
    var filePath = String(cfg.path || "inventory.csv").trim() || "inventory.csv";
    if (!owner || !repo) {
      return Promise.resolve({ ok: false, stage: "config", error: "Repository must look like owner/repo." });
    }
    var list = Array.isArray(updates) ? updates : [];
    if (!list.length) {
      return Promise.resolve({ ok: false, stage: "empty", error: "No pending inventory changes to commit." });
    }

    var core = getCoreApi();
    if (typeof core.parseCsv !== "function" || typeof core.applyStagedUpdates !== "function" ||
        typeof core.validateInventoryRows !== "function") {
      return Promise.resolve({ ok: false, stage: "env", error: "Staging engine is unavailable." });
    }

    var headers = {
      Accept: "application/vnd.github+json",
      Authorization: "Bearer " + token,
      "X-GitHub-Api-Version": "2022-11-28"
    };
    var baseUrl = GH_API_BASE + "/repos/" + encodeURIComponent(owner) + "/" + encodeURIComponent(repo) +
      "/contents/" + filePath.split("/").map(encodeURIComponent).join("/");
    var getUrl = baseUrl + "?ref=" + encodeURIComponent(branch) + "&_t=" + Date.now();

    return Promise.resolve().then(function () {
      return fetchFn(getUrl, { method: "GET", headers: headers, cache: "no-store" });
    }).then(function (resp) {
      if (!resp || !resp.ok) {
        var st = resp ? resp.status : 0;
        if (st === 401) {
          return { ok: false, stage: "auth", status: st, error: "GitHub token was rejected (401). Check that your token is valid and not expired." };
        }
        if (st === 403) {
          return { ok: false, stage: "auth", status: st, error: "Access denied (403). Ensure your fine-grained token has Contents: Read and write permission." };
        }
        if (st === 404) {
          return { ok: false, stage: "fetch", status: st, error: "Could not find " + filePath + " on " + owner + "/" + repo + " (" + branch + ")." };
        }
        return { ok: false, stage: "fetch", status: st, error: "GitHub returned HTTP " + st + " while reading " + filePath + "." };
      }
      return resp.json().then(function (fileData) {
        var liveSha = fileData && fileData.sha ? String(fileData.sha).trim() : "";
        if (!isValidGitSha(liveSha)) {
          return { ok: false, stage: "fetch", error: "Unexpected GitHub response: missing valid file SHA." };
        }
        var liveText = "";
        try {
          liveText = decodeUtf8Base64(fileData.content || "");
        } catch (e) {
          return { ok: false, stage: "decode", error: "Could not decode live " + filePath + " from GitHub." };
        }
        var liveParsed = core.parseCsv(liveText);
        var applied = core.applyStagedUpdates({ fields: liveParsed.fields, rows: liveParsed.rows }, list);
        if (applied.errors && applied.errors.length) {
          var reasons = applied.errors.map(function (er) { return er.reason; }).join(" ");
          return {
            ok: false,
            stage: "rebase",
            error: "Could not apply all staged changes to live " + filePath + ": " + reasons,
            errors: applied.errors
          };
        }
        var problems = core.validateInventoryRows(applied.fields, applied.rows);
        if (problems.length) {
          return {
            ok: false,
            stage: "validate",
            error: "Validation failed before commit: " + problems[0],
            problems: problems
          };
        }
        if (!applied.unifiedDiff) {
          return {
            ok: true,
            noop: true,
            message: "No net changes vs. live " + filePath + " on GitHub \u2014 already up to date.",
            fields: applied.fields,
            rows: applied.rows,
            csvText: applied.csvText
          };
        }

        var msg = String(commitMessage || "").trim() ||
          (typeof core.buildCommitMessage === "function" ? core.buildCommitMessage(list) : "Update inventory.csv");
        var putHeaders = Object.assign({}, headers, { "Content-Type": "application/json" });
        var body = JSON.stringify({
          message: msg,
          content: encodeUtf8Base64(applied.csvText),
          sha: liveSha,
          branch: branch
        });

        return fetchFn(baseUrl, { method: "PUT", headers: putHeaders, body: body }).then(function (putResp) {
          if (!putResp || !putResp.ok) {
            var pst = putResp ? putResp.status : 0;
            if (pst === 409) {
              return {
                ok: false,
                stage: "conflict",
                status: pst,
                error: filePath + " changed on GitHub while saving (409 Conflict). Click Commit & Push again to rebase."
              };
            }
            if (pst === 401 || pst === 403 || pst === 422) {
              return putResp.json().catch(function () { return {}; }).then(function (errBody) {
                var detail = errBody && errBody.message ? " (" + errBody.message + ")" : "";
                return {
                  ok: false,
                  stage: pst === 422 ? "validate" : "auth",
                  status: pst,
                  error: "GitHub rejected commit (" + pst + ")" + detail + "."
                };
              });
            }
            return { ok: false, stage: "push", status: pst, error: "GitHub returned HTTP " + pst + " while committing." };
          }
          return putResp.json().then(function (putData) {
            var commitObj = (putData && putData.commit) || {};
            var commitSha = commitObj.sha ? String(commitObj.sha) : "";
            var commitUrl = commitObj.html_url ||
              (commitSha ? "https://github.com/" + owner + "/" + repo + "/commit/" + commitSha : "");
            var actionsUrl = "https://github.com/" + owner + "/" + repo + "/actions/workflows/build-summary.yml";
            return {
              ok: true,
              noop: false,
              commitSha: commitSha,
              commitUrl: commitUrl,
              actionsUrl: actionsUrl,
              fields: applied.fields,
              rows: applied.rows,
              csvText: applied.csvText
            };
          });
        });
      });
    }).catch(function (err) {
      var detail = err && err.message ? " (" + err.message + ")" : "";
      return {
        ok: false,
        stage: "network",
        error: "Network error talking to GitHub" + detail + ". Your changes stay staged locally until you're online."
      };
    });
  }

  // ------------------------------------------------------------ exports

  var api = {
    encodeUtf8Base64: encodeUtf8Base64,
    decodeUtf8Base64: decodeUtf8Base64,
    parseRepoSlug: parseRepoSlug,
    isValidGitSha: isValidGitSha,
    findRawRowsForRenderedRow: findRawRowsForRenderedRow,
    commitInventoryToGitHub: commitInventoryToGitHub
  };

  if (typeof module === "object" && module.exports) {
    Object.assign(module.exports, api);
  }
  if (root) {
    root.PileOfPotential = Object.assign(root.PileOfPotential || {}, api);
  }

  // ------------------------------------------------------------ browser wiring

  if (typeof document === "undefined") return;

  function loadJson(storage, key) {
    try {
      return JSON.parse(storage.getItem(key) || "null");
    } catch (e) {
      return null;
    }
  }

  function saveJson(storage, key, value) {
    try {
      storage.setItem(key, JSON.stringify(value));
    } catch (e) {}
  }

  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function initPileEditor() {
    var staging = root.PileOfPotential && root.PileOfPotential._staging;
    var core = root.PileOfPotential || {};
    var modal = document.getElementById("pile-editor-modal");
    if (!staging) return;

    var editToggleBtn = document.getElementById("edit-pile-toggle");
    var editBanner = document.getElementById("edit-pile-banner");

    // ---- Edit Pile Mode Toggle ----
    function setEditMode(on) {
      var active = !!on;
      document.body.classList.toggle("edit-pile-mode", active);
      if (editToggleBtn) {
        editToggleBtn.setAttribute("aria-pressed", active ? "true" : "false");
        editToggleBtn.textContent = active ? "\u2713 Editing Pile" : "\u270e Edit Pile";
      }
      if (editBanner) editBanner.hidden = !active;
      try {
        if (root.sessionStorage) {
          if (active) root.sessionStorage.setItem(EDIT_MODE_KEY, "1");
          else root.sessionStorage.removeItem(EDIT_MODE_KEY);
        }
      } catch (e) {}
    }

    if (editToggleBtn) {
      editToggleBtn.addEventListener("click", function () {
        setEditMode(!document.body.classList.contains("edit-pile-mode"));
      });
      try {
        if (root.sessionStorage && root.sessionStorage.getItem(EDIT_MODE_KEY) === "1") {
          setEditMode(true);
        }
      } catch (e) {}
    }

    // ---- Pile Editor Modal ----
    var peTitle = document.getElementById("pe-title");
    var peKicker = document.getElementById("pe-kicker");
    var peCloseBtn = document.getElementById("pe-close-btn");
    var peCrossNotice = document.getElementById("pe-cross-notice");
    var peModeTabs = document.getElementById("pe-mode-tabs");
    var peTabBtns = modal ? [].slice.call(modal.querySelectorAll("[data-pe-mode]")) : [];

    var advForm = document.getElementById("pe-form-advance");
    var advCurrent = document.getElementById("pe-adv-current");
    var advCount = document.getElementById("pe-adv-count");
    var advPresets = document.getElementById("pe-adv-presets");
    var advStatesWrap = document.getElementById("pe-adv-states");
    var advStateBtns = advStatesWrap ? [].slice.call(advStatesWrap.querySelectorAll("[data-pe-target-state]")) : [];
    var advNotes = document.getElementById("pe-adv-notes");
    var advError = document.getElementById("pe-adv-error");
    var advCancel = document.getElementById("pe-adv-cancel");

    var detForm = document.getElementById("pe-form-details");
    var rowPickerWrap = document.getElementById("pe-row-picker-wrap");
    var rowPicker = document.getElementById("pe-row-picker");
    var sysSelect = document.getElementById("pe-sys");
    var armySelect = document.getElementById("pe-army");
    var armyCustom = document.getElementById("pe-army-custom");
    var unitInput = document.getElementById("pe-unit");
    var countInput = document.getElementById("pe-count");
    var stateSelect = document.getElementById("pe-state");
    var boxInput = document.getElementById("pe-box");
    var boxList = document.getElementById("pe-box-list");
    var shInput = document.getElementById("pe-spearhead");
    var shList = document.getElementById("pe-spearhead-list");
    var notesInput = document.getElementById("pe-notes");
    var alsoInput = document.getElementById("pe-also");
    var detError = document.getElementById("pe-error");
    var deleteBtn = document.getElementById("pe-delete-btn");
    var cancelBtn = document.getElementById("pe-cancel-btn");
    var saveBtn = document.getElementById("pe-save-btn");

    var modalState = {
      kind: "add", // "add" | "edit"
      mode: "details", // "advance" | "details"
      rowCtx: null,
      rawMatches: [],
      selectedMatchIdx: 0,
      advTargetState: "Built",
      deleteArmed: false,
      deleteTimer: null
    };

    function getArmiesBySystem() {
      var payload = staging.getSourcePayload() || {};
      var map = {};
      var seen = {};
      function addEntry(sys, army) {
        if (!sys || !army) return;
        var k = sys.toLowerCase() + "\x1f" + army.toLowerCase();
        if (seen[k]) return;
        seen[k] = true;
        if (!map[sys]) map[sys] = [];
        map[sys].push(army);
      }
      if (Array.isArray(payload.armies)) {
        payload.armies.forEach(function (a) { addEntry(a[0], a[1]); });
      }
      if (Array.isArray(payload.rows)) {
        payload.rows.forEach(function (r) { addEntry(r[0], r[1]); });
      }
      Object.keys(map).forEach(function (sys) {
        map[sys].sort(function (a, b) { return a.toLowerCase().localeCompare(b.toLowerCase()); });
      });
      return map;
    }

    function populateAutocompleteLists() {
      var payload = staging.getSourcePayload() || {};
      var rows = Array.isArray(payload.rows) ? payload.rows : [];
      var boxes = {};
      var spears = {};
      rows.forEach(function (r) {
        if (r[2]) boxes[String(r[2]).trim()] = true;
        if (r[3]) spears[String(r[3]).trim()] = true;
      });
      if (boxList) {
        boxList.innerHTML = Object.keys(boxes).sort().map(function (b) {
          return '<option value="' + esc(b) + '"></option>';
        }).join("");
      }
      if (shList) {
        shList.innerHTML = Object.keys(spears).sort().map(function (s) {
          return '<option value="' + esc(s) + '"></option>';
        }).join("");
      }
    }

    function populateArmyDropdown(systemName, selectedArmy) {
      if (!armySelect) return;
      var bySys = getArmiesBySystem();
      var list = bySys[systemName] || [];
      var opts = list.map(function (a) {
        return '<option value="' + esc(a) + '">' + esc(a) + "</option>";
      });
      opts.push('<option value="__custom__">+ Other / new army...</option>');
      armySelect.innerHTML = opts.join("");

      if (selectedArmy) {
        var found = list.some(function (a) { return a.toLowerCase() === selectedArmy.toLowerCase(); });
        if (found) {
          var canon = list.filter(function (a) { return a.toLowerCase() === selectedArmy.toLowerCase(); })[0];
          armySelect.value = canon;
          if (armyCustom) { armyCustom.hidden = true; armyCustom.value = ""; }
        } else {
          armySelect.value = "__custom__";
          if (armyCustom) { armyCustom.hidden = false; armyCustom.value = selectedArmy; }
        }
      } else if (list.length) {
        armySelect.value = list[0];
        if (armyCustom) { armyCustom.hidden = true; armyCustom.value = ""; }
      } else {
        armySelect.value = "__custom__";
        if (armyCustom) { armyCustom.hidden = false; armyCustom.value = ""; }
      }
    }

    function resetDeleteConfirm() {
      modalState.deleteArmed = false;
      if (modalState.deleteTimer) {
        clearTimeout(modalState.deleteTimer);
        modalState.deleteTimer = null;
      }
      if (deleteBtn) {
        deleteBtn.textContent = "Delete Unit";
        deleteBtn.classList.remove("is-armed");
      }
    }

    function fillDetailsFromRow(r) {
      if (!r) return;
      if (sysSelect) sysSelect.value = r.game_system || "40k";
      populateArmyDropdown(r.game_system || "40k", r.army || "");
      if (unitInput) unitInput.value = r.unit_name || "";
      if (countInput) countInput.value = String(Math.max(1, parseInt(r.model_count, 10) || 1));
      if (stateSelect) stateSelect.value = stateToCsv(r.state);
      if (boxInput) boxInput.value = r.box || "";
      if (shInput) shInput.value = r.spearhead || "";
      if (notesInput) notesInput.value = r.notes || "";
      if (alsoInput) alsoInput.value = r.also_in || "";
      resetDeleteConfirm();
    }

    function setAdvTargetState(st) {
      modalState.advTargetState = st;
      advStateBtns.forEach(function (btn) {
        btn.setAttribute("aria-pressed", btn.getAttribute("data-pe-target-state") === st ? "true" : "false");
      });
    }

    function switchModalMode(mode) {
      modalState.mode = mode;
      peTabBtns.forEach(function (b) {
        b.setAttribute("aria-selected", b.getAttribute("data-pe-mode") === mode ? "true" : "false");
      });
      if (advForm) advForm.hidden = mode !== "advance";
      if (detForm) detForm.hidden = mode !== "details";
    }

    function closeEditorModal() {
      if (!modal || modal.hidden) return;
      modal.hidden = true;
      document.body.classList.remove("pe-modal-open");
      resetDeleteConfirm();
    }

    function computeAvailableForRow(ctx) {
      var stagedList = staging.getStaged();
      var used = 0;
      var uName = String(ctx.unit || "").trim().toLowerCase();
      var uArmy = String(ctx.army || "").trim().toLowerCase();
      var uSys = String(ctx.system || "").trim().toLowerCase();
      var uSh = String(ctx.spearhead || "").trim().toLowerCase();
      var uSt = normalizeStateLabel(ctx.state);
      stagedList.forEach(function (item) {
        if (item.op && item.op !== "advance") return;
        if (
          String(item.unit || "").trim().toLowerCase() === uName &&
          String(item.army || "").trim().toLowerCase() === uArmy &&
          String(item.system || "").trim().toLowerCase() === uSys &&
          String(item.spearhead || "").trim().toLowerCase() === uSh &&
          normalizeStateLabel(item.fromState) === uSt
        ) {
          used += parseInt(item.count, 10) || 0;
        }
      });
      return Math.max(0, (parseInt(ctx.models, 10) || 0) - used);
    }

    function openAddModal(defaultSys, defaultArmy) {
      if (!modal) return;
      populateAutocompleteLists();
      modalState.kind = "add";
      modalState.rowCtx = null;
      modalState.rawMatches = [];
      if (peKicker) peKicker.textContent = "Add to Pile";
      if (peTitle) peTitle.textContent = "Add New Unit";
      if (peCrossNotice) peCrossNotice.hidden = true;
      if (peModeTabs) peModeTabs.hidden = true;
      if (rowPickerWrap) rowPickerWrap.hidden = true;
      if (deleteBtn) deleteBtn.hidden = true;
      if (saveBtn) saveBtn.textContent = "\uff0b Stage New Unit";
      if (detError) { detError.hidden = true; detError.textContent = ""; }

      var sys = defaultSys || "40k";
      if (!defaultSys && document.body && document.body.dataset) {
        var pg = document.body.dataset.page;
        if (pg === "aos") sys = "AoS";
        else if (pg === "kill-team") sys = "Kill Team";
        else if (pg === "warcry") sys = "Warcry";
        else if (pg === "40k") sys = "40k";
      }
      fillDetailsFromRow({
        game_system: sys,
        army: defaultArmy || "",
        unit_name: "",
        model_count: 1,
        state: "Unbuilt",
        box: "",
        spearhead: "",
        notes: "",
        also_in: ""
      });
      switchModalMode("details");
      modal.hidden = false;
      document.body.classList.add("pe-modal-open");
      if (unitInput) unitInput.focus();
    }

    function openRowModal(rowCtx, initialMode) {
      if (!modal) return;
      populateAutocompleteLists();
      var payload = staging.getSourcePayload();
      var rawMatches = findRawRowsForRenderedRow(payload, rowCtx);
      modalState.kind = "edit";
      modalState.rowCtx = rowCtx;
      modalState.rawMatches = rawMatches;
      modalState.selectedMatchIdx = 0;

      var curState = normalizeStateLabel(rowCtx.state);
      var canAdvance = curState !== "Painted";
      var avail = computeAvailableForRow(rowCtx);

      if (peKicker) peKicker.textContent = rowCtx.system + " \u00b7 " + rowCtx.army;
      if (peTitle) peTitle.textContent = rowCtx.unit;
      if (peCrossNotice) {
        if (rowCtx.cross) {
          peCrossNotice.textContent = "Cross-listed copy \u2014 edits apply to its home entry under " + rowCtx.system + " / " + rowCtx.army + ".";
          peCrossNotice.hidden = false;
        } else {
          peCrossNotice.hidden = true;
        }
      }

      if (peModeTabs) peModeTabs.hidden = !canAdvance;
      if (advError) { advError.hidden = true; advError.textContent = ""; }
      if (detError) { detError.hidden = true; detError.textContent = ""; }

      // Populate Advance form
      if (canAdvance) {
        if (advCurrent) {
          advCurrent.innerHTML =
            "Currently <strong>" + esc(rowCtx.models) + " " + esc(curState) + "</strong>" +
            (avail < rowCtx.models ? " (" + esc(avail) + " remaining unstaged)" : "") +
            (rowCtx.spearhead ? " \u00b7 " + esc(rowCtx.spearhead) : "");
        }
        var maxCount = Math.max(1, avail || rowCtx.models || 1);
        if (advCount) {
          advCount.min = "1";
          advCount.max = String(maxCount);
          advCount.value = String(maxCount);
        }
        if (advPresets) {
          var presets = [];
          [1, 3, 5, 10].forEach(function (n) {
            if (n < maxCount) presets.push({ n: n, label: String(n) });
          });
          presets.push({ n: maxCount, label: "All (" + maxCount + ")" });
          advPresets.innerHTML = presets.map(function (p) {
            return '<button type="button" class="chip pe-preset-btn" data-pe-preset="' + p.n + '">' + esc(p.label) + "</button>";
          }).join("");
        }
        var nextSt = (typeof core.stageNextState === "function" && core.stageNextState(curState)) || "Painted";
        advStateBtns.forEach(function (btn) {
          var stVal = btn.getAttribute("data-pe-target-state");
          btn.disabled = stVal === curState;
        });
        setAdvTargetState(nextSt);
        if (advNotes) advNotes.value = "";
      }

      // Populate Details form (with merged-row selector if multiple raw CSV rows merged into this <tr>)
      if (rowPickerWrap && rowPicker) {
        if (rawMatches.length > 1) {
          rowPicker.innerHTML = rawMatches.map(function (m, i) {
            var boxLbl = m.row.box || "No box";
            var noteLbl = m.row.notes ? " \u00b7 " + m.row.notes : "";
            return '<option value="' + i + '">Row ' + (i + 1) + ": " + esc(boxLbl) + " (" + m.row.model_count + " models)" + esc(noteLbl) + "</option>";
          }).join("");
          rowPicker.value = "0";
          rowPickerWrap.hidden = false;
        } else {
          rowPickerWrap.hidden = true;
        }
      }

      if (rawMatches.length) {
        fillDetailsFromRow(rawMatches[0].row);
        if (deleteBtn) deleteBtn.hidden = false;
        if (saveBtn) saveBtn.textContent = "Stage Row Edit";
      } else {
        fillDetailsFromRow({
          game_system: rowCtx.system,
          army: rowCtx.army,
          unit_name: rowCtx.unit,
          model_count: rowCtx.models,
          state: curState,
          box: rowCtx.box || "",
          spearhead: rowCtx.spearhead || "",
          notes: rowCtx.notes || "",
          also_in: ""
        });
        if (deleteBtn) deleteBtn.hidden = true;
        if (saveBtn) saveBtn.textContent = "Stage Row Edit";
      }

      var startMode = (initialMode === "advance" && canAdvance) ? "advance" : "details";
      switchModalMode(startMode);
      modal.hidden = false;
      document.body.classList.add("pe-modal-open");
    }

    function extractRowContext(tr) {
      var sec = tr.closest("section.army-section");
      var isCross = tr.getAttribute("data-cross") === "1";
      var sysName = isCross
        ? (tr.getAttribute("data-source-sys") || (sec ? sec.getAttribute("data-sys-name") : ""))
        : (sec ? sec.getAttribute("data-sys-name") : "");
      var armyName = isCross
        ? (tr.getAttribute("data-source-army") || (sec ? sec.getAttribute("data-army-name") : ""))
        : (sec ? sec.getAttribute("data-army-name") : "");
      var unitName = tr.getAttribute("data-unit") || "";
      if (!unitName) {
        var cell = tr.querySelector(".unit-cell");
        unitName = cell && cell.firstChild ? String(cell.firstChild.textContent).trim() : "";
      }
      var statePill = tr.querySelector(".state-pill");
      var stateName = statePill ? String(statePill.textContent).trim() : normalizeStateLabel(tr.getAttribute("data-state"));
      var models = parseInt(tr.getAttribute("data-models") || "0", 10) || 0;
      var spearhead = isCross ? "" : (tr.getAttribute("data-spearhead-name") || "");
      var boxCell = tr.querySelector(".box-cell");
      var notesCell = tr.querySelector(".notes-cell");
      return {
        system: sysName,
        army: armyName,
        armyId: slugText(sysName) + "-" + slugText(armyName),
        unit: unitName,
        state: normalizeStateLabel(stateName),
        models: models,
        spearhead: spearhead,
        cross: isCross,
        box: boxCell ? String(boxCell.textContent).trim() : "",
        notes: notesCell ? String(notesCell.textContent).trim() : ""
      };
    }

    // Wire clicks across the collection
    document.addEventListener("click", function (e) {
      var target = e.target;
      if (!target || !target.closest) return;

      var doneBtn = target.closest("[data-pile-edit-done]");
      if (doneBtn) {
        setEditMode(false);
        return;
      }

      var addGlobal = target.closest("[data-pile-add]");
      if (addGlobal) {
        openAddModal("", "");
        return;
      }

      var addArmyBtn = target.closest("[data-pile-add-army]");
      if (addArmyBtn) {
        e.stopPropagation();
        var secId = addArmyBtn.getAttribute("data-pile-add-army");
        var sec = secId ? document.getElementById(secId) : null;
        openAddModal(
          sec ? (sec.getAttribute("data-sys-name") || "") : "",
          sec ? (sec.getAttribute("data-army-name") || "") : ""
        );
        return;
      }

      var advBtn = target.closest("[data-row-advance]");
      if (advBtn) {
        var trAdv = advBtn.closest("tr");
        if (!trAdv) return;
        var ctxAdv = extractRowContext(trAdv);
        var nextState = advBtn.getAttribute("data-next-state") ||
          (typeof core.stageNextState === "function" ? core.stageNextState(ctxAdv.state) : "");
        var avail = computeAvailableForRow(ctxAdv);
        // 1-tap instant advance for single-model units!
        if (ctxAdv.models === 1 && avail === 1 && nextState && !ctxAdv.cross) {
          staging.pushUpdate({
            op: "advance",
            unit: ctxAdv.unit,
            army: ctxAdv.army,
            armyId: ctxAdv.armyId,
            system: ctxAdv.system,
            spearhead: ctxAdv.spearhead,
            fromState: ctxAdv.state,
            toState: nextState,
            count: 1
          });
          return;
        }
        openRowModal(ctxAdv, "advance");
        return;
      }

      var editBtn = target.closest("[data-row-edit]");
      if (editBtn) {
        var trEd = editBtn.closest("tr");
        if (!trEd) return;
        openRowModal(extractRowContext(trEd), "details");
      }
    });

    // Wire modal internal controls
    if (peCloseBtn) peCloseBtn.addEventListener("click", closeEditorModal);
    if (advCancel) advCancel.addEventListener("click", closeEditorModal);
    if (cancelBtn) cancelBtn.addEventListener("click", closeEditorModal);
    if (modal) {
      modal.addEventListener("click", function (e) {
        if (e.target === modal) closeEditorModal();
      });
    }
    document.addEventListener("keydown", function (e) {
      if ((e.key === "Escape" || e.keyCode === 27) && modal && !modal.hidden) {
        closeEditorModal();
      }
    });

    peTabBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        switchModalMode(btn.getAttribute("data-pe-mode"));
      });
    });

    if (advPresets) {
      advPresets.addEventListener("click", function (e) {
        var b = e.target && e.target.closest && e.target.closest("[data-pe-preset]");
        if (b && advCount) advCount.value = b.getAttribute("data-pe-preset");
      });
    }

    advStateBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (btn.disabled) return;
        setAdvTargetState(btn.getAttribute("data-pe-target-state"));
      });
    });

    if (rowPicker) {
      rowPicker.addEventListener("change", function () {
        var idx = parseInt(rowPicker.value, 10) || 0;
        if (modalState.rawMatches[idx]) {
          modalState.selectedMatchIdx = idx;
          fillDetailsFromRow(modalState.rawMatches[idx].row);
        }
      });
    }

    if (sysSelect) {
      sysSelect.addEventListener("change", function () {
        populateArmyDropdown(sysSelect.value, "");
      });
    }

    if (armySelect) {
      armySelect.addEventListener("change", function () {
        if (!armyCustom) return;
        var isCustom = armySelect.value === "__custom__";
        armyCustom.hidden = !isCustom;
        if (isCustom) armyCustom.focus();
      });
    }

    if (advForm) {
      advForm.addEventListener("submit", function (e) {
        e.preventDefault();
        var ctx = modalState.rowCtx;
        if (!ctx) return;
        var avail = computeAvailableForRow(ctx);
        var cnt = parseInt(advCount ? advCount.value : "0", 10);
        if (!isFinite(cnt) || cnt < 1 || cnt > avail) {
          if (advError) {
            advError.textContent = avail <= 0
              ? "All models of this unit are already staged."
              : "Choose a count between 1 and " + avail + ".";
            advError.hidden = false;
          }
          return;
        }
        var toSt = modalState.advTargetState;
        if (!toSt || toSt === ctx.state) {
          if (advError) {
            advError.textContent = "Choose a different target painting state.";
            advError.hidden = false;
          }
          return;
        }
        var noteVal = advNotes ? String(advNotes.value || "").trim() : "";
        var item = {
          op: "advance",
          unit: ctx.unit,
          army: ctx.army,
          armyId: ctx.armyId,
          system: ctx.system,
          spearhead: ctx.spearhead,
          fromState: ctx.state,
          toState: toSt,
          count: cnt
        };
        if (noteVal) item.notes = noteVal;
        staging.pushUpdate(item);
        closeEditorModal();
      });
    }

    if (detForm) {
      detForm.addEventListener("submit", function (e) {
        e.preventDefault();
        var sysVal = sysSelect ? String(sysSelect.value || "").trim() : "";
        var armyVal = armySelect && armySelect.value !== "__custom__"
          ? String(armySelect.value || "").trim()
          : String(armyCustom ? armyCustom.value : "").trim();
        var unitVal = unitInput ? String(unitInput.value || "").trim() : "";
        var cntVal = countInput ? parseInt(countInput.value, 10) : 0;
        var stVal = stateSelect ? String(stateSelect.value || "").trim() : "";
        var boxVal = boxInput ? String(boxInput.value || "").trim() : "";
        var shVal = shInput ? String(shInput.value || "").trim() : "";
        var noteVal = notesInput ? String(notesInput.value || "").trim() : "";
        var alsoVal = alsoInput ? String(alsoInput.value || "").trim() : "";

        if (!sysVal || !armyVal || !unitVal) {
          if (detError) {
            detError.textContent = "Game system, army, and unit name are required.";
            detError.hidden = false;
          }
          return;
        }
        if (!isFinite(cntVal) || cntVal < 1) {
          if (detError) {
            detError.textContent = "Model count must be at least 1.";
            detError.hidden = false;
          }
          return;
        }
        if (alsoVal) {
          var badAlso = alsoVal.split(";").some(function (tok) {
            var t = tok.trim();
            if (!t) return false;
            var sl = t.indexOf("/");
            return sl <= 0 || sl === t.length - 1 || !t.slice(0, sl).trim() || !t.slice(sl + 1).trim();
          });
          if (badAlso) {
            if (detError) {
              detError.textContent = "Also In entries must look like 40k/Orks (semicolon-separated).";
              detError.hidden = false;
            }
            return;
          }
        }

        var rowObj = {
          game_system: sysVal,
          army: armyVal,
          box: boxVal,
          spearhead: shVal,
          unit_name: unitVal,
          model_count: cntVal,
          state: stVal,
          notes: noteVal,
          also_in: alsoVal
        };

        if (modalState.kind === "add") {
          staging.pushUpdate({ op: "add", row: rowObj });
          var targetSec = document.getElementById(slugText(rowObj.game_system) + "-" + slugText(rowObj.army));
          if (targetSec) targetSec.classList.remove("collapsed");
          closeEditorModal();
          return;
        }

        var selectedMatch = modalState.rawMatches[modalState.selectedMatchIdx];
        if (!selectedMatch) {
          if (detError) {
            detError.textContent = "Could not match this row in inventory.csv.";
            detError.hidden = false;
          }
          return;
        }
        staging.pushUpdate({
          op: "edit",
          match: Object.assign({}, selectedMatch.row, { occurrence: selectedMatch.occurrence }),
          row: rowObj
        });
        closeEditorModal();
      });
    }

    if (deleteBtn) {
      deleteBtn.addEventListener("click", function () {
        var selectedMatch = modalState.rawMatches[modalState.selectedMatchIdx];
        if (!selectedMatch) return;
        if (!modalState.deleteArmed) {
          modalState.deleteArmed = true;
          deleteBtn.textContent = "Confirm Delete?";
          deleteBtn.classList.add("is-armed");
          modalState.deleteTimer = setTimeout(resetDeleteConfirm, 4000);
          return;
        }
        resetDeleteConfirm();
        staging.pushUpdate({
          op: "delete",
          match: Object.assign({}, selectedMatch.row, { occurrence: selectedMatch.occurrence })
        });
        closeEditorModal();
      });
    }

    // ---- Direct Save to GitHub UI ----
    var ghBadge = document.getElementById("stage-gh-conn-badge");
    var ghWebLink = document.getElementById("stage-gh-web-link");
    var ghSetup = document.getElementById("stage-gh-setup");
    var ghTokenInput = document.getElementById("stage-gh-token");
    var ghRepoInput = document.getElementById("stage-gh-repo");
    var ghBranchInput = document.getElementById("stage-gh-branch");
    var ghSaveTokenBtn = document.getElementById("stage-gh-save-token");
    var ghClearTokenBtn = document.getElementById("stage-gh-clear-token");
    var ghSetupStatus = document.getElementById("stage-gh-setup-status");
    var ghMsgInput = document.getElementById("stage-gh-msg");
    var ghPushBtn = document.getElementById("stage-gh-push-btn");
    var ghPushStatus = document.getElementById("stage-gh-status");

    var defaultRepo = (staging.getSourcePayload() && staging.getSourcePayload().repo) || {
      owner: "Kev1112005",
      repo: "warhammer-pop",
      branch: "main",
      path: "inventory.csv"
    };

    var msgTouchedByUser = false;
    var ghPushing = false;

    function getGhConfig() {
      var saved = loadJson(root.localStorage, GH_STORAGE_KEY) || {};
      return {
        token: String(saved.token || "").trim(),
        owner: String(saved.owner || defaultRepo.owner || "Kev1112005").trim(),
        repo: String(saved.repo || defaultRepo.repo || "warhammer-pop").trim(),
        branch: String(saved.branch || defaultRepo.branch || "main").trim(),
        path: String(defaultRepo.path || "inventory.csv").trim()
      };
    }

    function setStatusEl(el, text, kind) {
      if (!el) return;
      el.classList.remove("is-ok", "is-err");
      if (kind === "ok") el.classList.add("is-ok");
      else if (kind === "err") el.classList.add("is-err");
      el.textContent = text || "";
    }

    function refreshGhUI() {
      var cfg = getGhConfig();
      var connected = !!cfg.token;
      var repoSlug = cfg.owner + "/" + cfg.repo;
      if (ghBadge) {
        ghBadge.classList.toggle("is-connected", connected);
        ghBadge.textContent = connected
          ? "\u2713 Connected \u00b7 " + repoSlug + " (" + cfg.branch + ")"
          : "Not connected \u00b7 add a token below to push from browser";
      }
      if (ghWebLink) {
        ghWebLink.href = "https://github.com/" + cfg.owner + "/" + cfg.repo + "/edit/" + cfg.branch + "/" + cfg.path;
      }
      if (ghRepoInput) ghRepoInput.value = repoSlug;
      if (ghBranchInput) ghBranchInput.value = cfg.branch;
      if (ghClearTokenBtn) ghClearTokenBtn.hidden = !connected;
      if (ghSetup) ghSetup.open = !connected;
      if (ghPushBtn) {
        var stagedCount = staging.getStaged().length;
        ghPushBtn.disabled = ghPushing || !connected || stagedCount === 0;
      }
    }

    if (ghMsgInput) {
      ghMsgInput.addEventListener("input", function () {
        msgTouchedByUser = true;
      });
    }

    document.addEventListener("pop:staged-changed", function (e) {
      var list = (e && e.detail && e.detail.staged) || staging.getStaged();
      if (ghMsgInput && (!msgTouchedByUser || !ghMsgInput.value.trim())) {
        ghMsgInput.value = typeof core.buildCommitMessage === "function"
          ? core.buildCommitMessage(list)
          : "Update inventory.csv";
      }
      if (!list.length) msgTouchedByUser = false;
      refreshGhUI();
    });

    if (ghSaveTokenBtn) {
      ghSaveTokenBtn.addEventListener("click", function () {
        var token = ghTokenInput ? String(ghTokenInput.value || "").trim() : "";
        var parsedRepo = parseRepoSlug(ghRepoInput ? ghRepoInput.value : "");
        var branch = ghBranchInput ? String(ghBranchInput.value || "").trim() : "main";
        if (!token) {
          setStatusEl(ghSetupStatus, "Paste a GitHub Fine-Grained Personal Access Token first.", "err");
          return;
        }
        if (!parsedRepo) {
          setStatusEl(ghSetupStatus, "Repository must look like owner/repo (e.g. Kev1112005/warhammer-pop).", "err");
          return;
        }
        if (!branch) branch = "main";
        if (typeof root.fetch !== "function") {
          setStatusEl(ghSetupStatus, "Fetch API is not available in this browser.", "err");
          return;
        }
        ghSaveTokenBtn.disabled = true;
        setStatusEl(ghSetupStatus, "Testing token against GitHub...", "");
        var url = GH_API_BASE + "/repos/" + encodeURIComponent(parsedRepo.owner) + "/" + encodeURIComponent(parsedRepo.repo);
        root.fetch(url, {
          method: "GET",
          headers: {
            Accept: "application/vnd.github+json",
            Authorization: "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28"
          }
        }).then(function (resp) {
          if (!resp.ok) {
            setStatusEl(
              ghSetupStatus,
              resp.status === 401
                ? "Token was rejected by GitHub (401). Check for typos or expiration."
                : "Could not access " + parsedRepo.owner + "/" + parsedRepo.repo + " (HTTP " + resp.status + ").",
              "err"
            );
            return;
          }
          return resp.json().then(function (repoData) {
            var canPush = !!(repoData && repoData.permissions && repoData.permissions.push);
            saveJson(root.localStorage, GH_STORAGE_KEY, {
              token: token,
              owner: parsedRepo.owner,
              repo: parsedRepo.repo,
              branch: branch
            });
            if (ghTokenInput) ghTokenInput.value = "";
            setStatusEl(
              ghSetupStatus,
              canPush
                ? "\u2713 Token verified with write access and saved on this device!"
                : "Token saved (note: GitHub did not report push permission — ensure Contents: Read and write is enabled).",
              canPush ? "ok" : ""
            );
            refreshGhUI();
          });
        }).catch(function () {
          setStatusEl(ghSetupStatus, "Network error reaching api.github.com. Try again when online.", "err");
        }).then(function () {
          ghSaveTokenBtn.disabled = false;
        });
      });
    }

    if (ghClearTokenBtn) {
      ghClearTokenBtn.addEventListener("click", function () {
        try { root.localStorage.removeItem(GH_STORAGE_KEY); } catch (e) {}
        if (ghTokenInput) ghTokenInput.value = "";
        setStatusEl(ghSetupStatus, "Disconnected GitHub token from this browser.", "");
        setStatusEl(ghPushStatus, "", "");
        refreshGhUI();
      });
    }

    if (ghPushBtn) {
      ghPushBtn.addEventListener("click", function () {
        if (ghPushing) return;
        var cfg = getGhConfig();
        var updates = staging.getStaged();
        if (!cfg.token) {
          if (ghSetup) ghSetup.open = true;
          setStatusEl(ghPushStatus, "Add a GitHub token above first to commit directly from the site.", "err");
          return;
        }
        if (!updates.length) {
          setStatusEl(ghPushStatus, "No staged changes to commit.", "err");
          return;
        }
        ghPushing = true;
        ghPushBtn.disabled = true;
        ghPushBtn.textContent = "Committing to GitHub...";
        setStatusEl(ghPushStatus, "Fetching latest inventory.csv and applying changes...", "");
        var msg = ghMsgInput ? String(ghMsgInput.value || "").trim() : "";

        commitInventoryToGitHub(root.fetch.bind(root), cfg, updates, msg).then(function (res) {
          if (!res.ok) {
            setStatusEl(ghPushStatus, res.error || "Commit failed.", "err");
            return;
          }
          staging.clearAfterCommit(res.fields, res.rows);
          msgTouchedByUser = false;
          if (ghPushStatus) {
            ghPushStatus.classList.remove("is-err");
            ghPushStatus.classList.add("is-ok");
            if (res.noop) {
              ghPushStatus.textContent = res.message;
            } else {
              var shortSha = res.commitSha ? res.commitSha.slice(0, 7) : "committed";
              ghPushStatus.innerHTML =
                "\u2713 Committed to <code>" + esc(cfg.branch) + "</code> (" +
                (res.commitUrl
                  ? '<a href="' + esc(res.commitUrl) + '" target="_blank" rel="noopener">' + esc(shortSha) + " \u2197</a>"
                  : esc(shortSha)) +
                ")! GitHub Actions is rebuilding the site (~1 min). " +
                '<a href="' + esc(res.actionsUrl) + '" target="_blank" rel="noopener">Watch rebuild \u2197</a> \u00b7 ' +
                '<button type="button" class="link-btn sync-reload-btn" id="stage-gh-reload-btn">Reload Site</button>';
              var reloadBtn = document.getElementById("stage-gh-reload-btn");
              if (reloadBtn) {
                reloadBtn.addEventListener("click", function () {
                  if (typeof location !== "undefined" && typeof location.reload === "function") {
                    location.reload();
                  }
                });
              }
            }
          }
        }).then(function () {
          ghPushing = false;
          ghPushBtn.textContent = "\u2b06 Commit & Push to GitHub";
          refreshGhUI();
        });
      });
    }

    // Initial sync
    if (ghMsgInput && !ghMsgInput.value.trim()) {
      var initialList = staging.getStaged();
      ghMsgInput.value = typeof core.buildCommitMessage === "function"
        ? core.buildCommitMessage(initialList)
        : "Update inventory.csv";
    }
    refreshGhUI();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initPileEditor);
  } else {
    initPileEditor();
  }
})(typeof window !== "undefined" ? window : this);
