/* Pile of Potential: Interactive Paint Rack Checklist & Shopping List.
   Source: src/js/03-paint-rack.js (bundled into docs/assets/hobby.js by summarize.py). */
(function (root) {
  "use strict";

  var STORAGE_KEY = "pop-paint-rack";
  var STAGE_ORDER = ["Base", "Contrast", "Shade", "Layer", "Dry", "Highlight", "Technical"];

  // ------------------------------------------------------------ pure helpers

  function isOwnedPaint(ownedMap, key) {
    return !!(ownedMap && key && ownedMap[key]);
  }

  function rackStats(paints, ownedMap) {
    var list = Array.isArray(paints) ? paints : [];
    var total = list.length;
    var owned = 0;
    for (var i = 0; i < list.length; i++) {
      var item = list[i];
      var key = typeof item === "string" ? item : (item && item.key);
      if (isOwnedPaint(ownedMap, key)) owned += 1;
    }
    return {
      total: total,
      owned: owned,
      missing: total - owned
    };
  }

  function primaryStageOf(paint) {
    if (!paint) return "Other";
    if (Array.isArray(paint.stages) && paint.stages.length) {
      var best = paint.stages[0];
      var bestRank = STAGE_ORDER.indexOf(best);
      if (bestRank === -1) bestRank = 99;
      for (var i = 1; i < paint.stages.length; i++) {
        var r = STAGE_ORDER.indexOf(paint.stages[i]);
        if (r === -1) r = 99;
        if (r < bestRank) {
          bestRank = r;
          best = paint.stages[i];
        }
      }
      return best;
    }
    if (paint.stage) return String(paint.stage);
    return "Other";
  }

  function stageRank(stageName) {
    var idx = STAGE_ORDER.indexOf(stageName);
    return idx === -1 ? 99 : idx;
  }

  function formatShoppingList(paints, ownedMap, missingOnly, title) {
    var list = Array.isArray(paints) ? paints : [];
    var onlyMissing = !!missingOnly;
    var stats = rackStats(list, ownedMap);
    var headerTitle = title ? String(title) : "Paint List";

    var selected = [];
    for (var i = 0; i < list.length; i++) {
      var p = list[i];
      if (!p) continue;
      var owned = isOwnedPaint(ownedMap, p.key);
      if (onlyMissing && owned) continue;
      selected.push(p);
    }

    if (onlyMissing && selected.length === 0) {
      return headerTitle + " \u2014 Shopping List\nAll paints in your rack \u2014 nothing left to buy!";
    }
    if (!onlyMissing && selected.length === 0) {
      return headerTitle + "\nNo paints listed.";
    }

    var heading = onlyMissing
      ? headerTitle + " \u2014 Shopping List (" + selected.length + " to buy)"
      : headerTitle + " \u2014 Full Paint List (" + stats.owned + "/" + stats.total + " owned)";

    var grouped = {};
    var groupOrder = [];
    for (var j = 0; j < selected.length; j++) {
      var item = selected[j];
      var stage = primaryStageOf(item);
      if (!grouped[stage]) {
        grouped[stage] = [];
        groupOrder.push(stage);
      }
      grouped[stage].push(item);
    }

    groupOrder.sort(function (a, b) {
      var ra = stageRank(a);
      var rb = stageRank(b);
      if (ra !== rb) return ra - rb;
      return a.toLowerCase().localeCompare(b.toLowerCase());
    });

    var lines = [heading];
    for (var g = 0; g < groupOrder.length; g++) {
      var st = groupOrder[g];
      var bucket = grouped[st].slice().sort(function (a, b) {
        return String(a.paint || "").toLowerCase().localeCompare(String(b.paint || "").toLowerCase());
      });
      lines.push("");
      lines.push(st);
      for (var k = 0; k < bucket.length; k++) {
        var paint = bucket[k];
        var box = isOwnedPaint(ownedMap, paint.key) ? "[x]" : "[ ]";
        var metaParts = [];
        if (paint.brand) metaParts.push(paint.brand);
        if (paint.hex) metaParts.push(paint.hex);
        var meta = metaParts.length ? " (" + metaParts.join(" \u00b7 ") + ")" : "";
        lines.push(box + " " + (paint.paint || paint.key) + meta);
      }
    }
    return lines.join("\n");
  }

  // ------------------------------------------------------------ storage & clipboard helpers

  function getHelpers() {
    return (root && root.PileOfPotential && root.PileOfPotential._helpers) || null;
  }

  function loadRack() {
    var h = getHelpers();
    var data = null;
    if (h && typeof h.load === "function") {
      data = h.load(STORAGE_KEY);
    } else {
      try {
        data = JSON.parse(root.localStorage.getItem(STORAGE_KEY) || "null");
      } catch (e) {
        data = null;
      }
    }
    return data && typeof data === "object" && !Array.isArray(data) ? data : {};
  }

  function saveRack(ownedMap) {
    var h = getHelpers();
    if (h && typeof h.save === "function") {
      h.save(STORAGE_KEY, ownedMap);
      return;
    }
    try {
      root.localStorage.setItem(STORAGE_KEY, JSON.stringify(ownedMap));
    } catch (e) {
      /* private browsing or storage unavailable */
    }
  }

  function fallbackCopy(text, onDone) {
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      if (typeof ta.setSelectionRange === "function") ta.setSelectionRange(0, text.length);
      var ok = document.execCommand("copy");
      document.body.removeChild(ta);
      onDone(!!ok);
    } catch (e) {
      onDone(false);
    }
  }

  function copyRackText(text, onDone) {
    var h = getHelpers();
    if (h && typeof h.copyText === "function") {
      h.copyText(text, onDone);
      return;
    }
    if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        onDone(true);
      }, function () {
        fallbackCopy(text, onDone);
      });
      return;
    }
    fallbackCopy(text, onDone);
  }

  // ------------------------------------------------------------ DOM wiring

  function readPanelPaints(panel) {
    var items = [].slice.call(panel.querySelectorAll(".rack-item[data-rack-item]"));
    return items.map(function (el) {
      var rawStages = el.getAttribute("data-paint-stages") || "";
      var rawRecipes = el.getAttribute("data-paint-recipes") || "";
      return {
        key: el.getAttribute("data-rack-item") || "",
        paint: el.getAttribute("data-paint-name") || "",
        brand: el.getAttribute("data-paint-brand") || "",
        hex: el.getAttribute("data-paint-hex") || "",
        stages: rawStages ? rawStages.split(",").filter(Boolean) : [],
        recipes: rawRecipes ? rawRecipes.split(" | ").filter(Boolean) : [],
        el: el,
        checkbox: el.querySelector("input[data-rack-paint]")
      };
    });
  }

  function flashButton(btn, msg) {
    if (!btn) return;
    if (!btn.getAttribute("data-orig-label")) {
      btn.setAttribute("data-orig-label", btn.textContent);
    }
    if (btn._rackTimer) clearTimeout(btn._rackTimer);
    btn.textContent = msg;
    btn._rackTimer = setTimeout(function () {
      btn.textContent = btn.getAttribute("data-orig-label") || btn.textContent;
      btn._rackTimer = null;
    }, 1800);
  }

  function initPaintRack() {
    if (typeof document === "undefined") return;
    var panels = [].slice.call(document.querySelectorAll(".rack-panel[data-rack-scope]"));
    if (!panels.length) return;

    var owned = loadRack();
    var states = [];

    function syncPanel(st) {
      var stats = rackStats(st.paints, owned);
      var visible = 0;

      st.paints.forEach(function (p) {
        var isOwned = isOwnedPaint(owned, p.key);
        if (p.checkbox) p.checkbox.checked = isOwned;
        p.el.classList.toggle("is-owned", isOwned);
        var show = st.filter === "all" || (st.filter === "owned" ? isOwned : !isOwned);
        p.el.hidden = !show;
        if (show) visible += 1;
      });

      if (st.ownedEl) st.ownedEl.textContent = String(stats.owned);
      if (st.totalEl) st.totalEl.textContent = String(stats.total);
      if (st.missingEl) st.missingEl.textContent = String(stats.missing);
      if (st.fillEl) {
        var pct = stats.total ? Math.round((stats.owned / stats.total) * 100) : 0;
        st.fillEl.style.width = pct + "%";
      }

      st.filterBtns.forEach(function (btn) {
        var kind = btn.getAttribute("data-rack-filter");
        btn.setAttribute("aria-pressed", kind === st.filter ? "true" : "false");
        if (kind === "all") btn.textContent = "All (" + stats.total + ")";
        else if (kind === "missing") btn.textContent = "Need to Buy (" + stats.missing + ")";
        else if (kind === "owned") btn.textContent = "Owned (" + stats.owned + ")";
      });

      if (st.emptyEl) {
        if (visible === 0) {
          st.emptyEl.hidden = false;
          if (st.filter === "missing" && stats.total > 0) {
            st.emptyEl.textContent = "All paints in your rack!";
          } else if (st.filter === "owned") {
            st.emptyEl.textContent = "No paints marked owned yet \u2014 tick off pots on your desk.";
          } else {
            st.emptyEl.textContent = "No paints in this list.";
          }
        } else {
          st.emptyEl.hidden = true;
        }
      }
    }

    function syncAll() {
      states.forEach(syncPanel);
    }

    panels.forEach(function (panel) {
      var st = {
        panel: panel,
        title: panel.getAttribute("data-rack-title") || "Paint Rack",
        paints: readPanelPaints(panel),
        filter: "all",
        filterBtns: [].slice.call(panel.querySelectorAll("[data-rack-filter]")),
        ownedEl: panel.querySelector("[data-rack-owned]"),
        totalEl: panel.querySelector("[data-rack-total]"),
        missingEl: panel.querySelector("[data-rack-missing]"),
        fillEl: panel.querySelector("[data-rack-fill]"),
        emptyEl: panel.querySelector("[data-rack-empty]"),
        copyMissingBtn: panel.querySelector("[data-rack-copy-missing]"),
        copyAllBtn: panel.querySelector("[data-rack-copy-all]")
      };
      states.push(st);

      st.paints.forEach(function (p) {
        if (!p.checkbox) return;
        p.checkbox.addEventListener("change", function () {
          if (p.checkbox.checked) owned[p.key] = 1;
          else delete owned[p.key];
          saveRack(owned);
          syncAll();
        });
      });

      st.filterBtns.forEach(function (btn) {
        btn.addEventListener("click", function () {
          st.filter = btn.getAttribute("data-rack-filter") || "all";
          syncPanel(st);
        });
      });

      if (st.copyMissingBtn) {
        st.copyMissingBtn.addEventListener("click", function () {
          var payload = formatShoppingList(st.paints, owned, true, st.title);
          copyRackText(payload, function (ok) {
            flashButton(st.copyMissingBtn, ok ? "\u2713 Copied Shopping List" : "Copy failed");
          });
        });
      }

      if (st.copyAllBtn) {
        st.copyAllBtn.addEventListener("click", function () {
          var payload = formatShoppingList(st.paints, owned, false, st.title);
          copyRackText(payload, function (ok) {
            flashButton(st.copyAllBtn, ok ? "\u2713 Copied Full List" : "Copy failed");
          });
        });
      }
    });

    if (root && typeof root.addEventListener === "function") {
      root.addEventListener("storage", function (e) {
        if (e && e.key === STORAGE_KEY) {
          owned = loadRack();
          syncAll();
        }
      });
    }

    syncAll();
  }

  // ------------------------------------------------------------ exports

  if (typeof module === "object" && module.exports) {
    module.exports.rackStats = rackStats;
    module.exports.formatShoppingList = formatShoppingList;
  }
  if (typeof window !== "undefined") {
    window.PileOfPotential = window.PileOfPotential || {};
    window.PileOfPotential.rackStats = rackStats;
    window.PileOfPotential.formatShoppingList = formatShoppingList;
  } else if (root && typeof module !== "object") {
    root.PileOfPotential = root.PileOfPotential || {};
    root.PileOfPotential.rackStats = rackStats;
    root.PileOfPotential.formatShoppingList = formatShoppingList;
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", initPaintRack);
    } else {
      initPaintRack();
    }
  }
})(typeof window !== "undefined" ? window : this);
