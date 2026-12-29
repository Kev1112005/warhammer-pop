/* Pile of Potential: Offline PWA registration, Cross-Device Portable State Sync,
   and Print Bench Sheet helper.
   Source: src/js/05-sync-pwa.js (bundled into docs/assets/hobby.js by summarize.py). */
(function (root) {
  "use strict";

  var SYNC_VERSION = 1;
  var SYNC_HASH_PREFIX = "#pop-sync=";
  var MAX_PAYLOAD_CHARS = 65536;
  var MAX_LOG_ENTRIES = 100;

  var EXACT_POP_KEYS = {
    "pop-picker": true,
    "pop-bench-recipes": true,
    "pop-bench-pipeline": true,
    "pop-bench-log": true,
    "pop-paint-rack": true,
    "pop-staged-updates": true
  };

  // ------------------------------------------------------------ pure helpers

  function isPopStorageKey(k) {
    if (typeof k !== "string") return false;
    if (EXACT_POP_KEYS[k] === true) return true;
    return k.indexOf("pop-plan:") === 0 && k.length > 9;
  }

  function isPlainObject(val) {
    return val !== null && typeof val === "object" && !Array.isArray(val);
  }

  function isEmptyValue(val) {
    if (val === null || val === undefined || val === "") return true;
    if (Array.isArray(val)) return val.length === 0;
    if (isPlainObject(val)) return Object.keys(val).length === 0;
    return false;
  }

  function cloneValue(val) {
    if (val === null || val === undefined || typeof val !== "object") return val;
    return JSON.parse(JSON.stringify(val));
  }

  function canonicalString(val) {
    if (val === null || typeof val !== "object") return JSON.stringify(val);
    if (Array.isArray(val)) {
      return "[" + val.map(canonicalString).join(",") + "]";
    }
    var keys = Object.keys(val).sort();
    return "{" + keys.map(function (k) {
      return JSON.stringify(k) + ":" + canonicalString(val[k]);
    }).join(",") + "}";
  }

  function deepMergeObjects(baseObj, incObj) {
    var out = cloneValue(baseObj);
    Object.keys(incObj).forEach(function (prop) {
      if (prop === "__proto__" || prop === "constructor" || prop === "prototype") return;
      var incVal = incObj[prop];
      if (isPlainObject(out[prop]) && isPlainObject(incVal)) {
        out[prop] = deepMergeObjects(out[prop], incVal);
      } else {
        out[prop] = cloneValue(incVal);
      }
    });
    return out;
  }

  function mergeBenchLog(curList, incList) {
    var seen = {};
    var combined = [];
    function addList(list) {
      if (!Array.isArray(list)) return;
      list.forEach(function (entry) {
        if (!entry || typeof entry !== "object") return;
        var sig = String(entry.date || "") + "|" + String(entry.unitId || "") + "|" + String(entry.minutes || 0);
        if (seen[sig]) return;
        seen[sig] = true;
        combined.push({ item: cloneValue(entry), idx: combined.length });
      });
    }
    addList(curList);
    addList(incList);
    combined.sort(function (a, b) {
      var da = String((a.item && a.item.date) || "");
      var db = String((b.item && b.item.date) || "");
      if (da < db) return -1;
      if (da > db) return 1;
      return a.idx - b.idx;
    });
    var result = combined.map(function (x) { return x.item; });
    if (result.length > MAX_LOG_ENTRIES) {
      result = result.slice(result.length - MAX_LOG_ENTRIES);
    }
    return result;
  }

  function stagedUpdateKey(entry) {
    if (isPlainObject(entry)) {
      var id = entry.unitId || entry.id || entry.key;
      if (id) {
        var field = entry.field ? "|" + String(entry.field) : "";
        return "id:" + String(id) + field;
      }
    }
    return "raw:" + canonicalString(entry);
  }

  function mergeStagedUpdates(curList, incList) {
    var result = [];
    var indexByKey = {};
    function ingest(list, overwrite) {
      if (!Array.isArray(list)) return;
      list.forEach(function (entry) {
        if (entry === null || entry === undefined) return;
        var key = stagedUpdateKey(entry);
        if (Object.prototype.hasOwnProperty.call(indexByKey, key)) {
          if (overwrite) result[indexByKey[key]] = cloneValue(entry);
        } else {
          indexByKey[key] = result.length;
          result.push(cloneValue(entry));
        }
      });
    }
    ingest(curList, false);
    ingest(incList, true);
    return result;
  }

  function listStorageKeys(storage) {
    if (!storage) return [];
    var keys = [];
    if (typeof storage.key === "function" && typeof storage.length === "number") {
      for (var i = 0; i < storage.length; i++) {
        var k = storage.key(i);
        if (typeof k === "string") keys.push(k);
      }
    } else if (typeof storage === "object") {
      keys = Object.keys(storage);
    }
    keys.sort();
    return keys;
  }

  function readStorageRaw(storage, key) {
    if (!storage) return null;
    if (typeof storage.getItem === "function") return storage.getItem(key);
    return Object.prototype.hasOwnProperty.call(storage, key) ? storage[key] : null;
  }

  function exportSyncBundle(storage) {
    var keys = {};
    var allKeys = listStorageKeys(storage);
    for (var i = 0; i < allKeys.length; i++) {
      var k = allKeys[i];
      if (!isPopStorageKey(k)) continue;
      var raw;
      try {
        raw = readStorageRaw(storage, k);
      } catch (e) {
        continue;
      }
      if (raw === null || raw === undefined || raw === "") continue;
      var parsed;
      if (typeof raw === "string") {
        try {
          parsed = JSON.parse(raw);
        } catch (e) {
          continue;
        }
      } else {
        parsed = cloneValue(raw);
      }
      if (isEmptyValue(parsed)) continue;
      keys[k] = parsed;
    }
    return { v: SYNC_VERSION, keys: keys };
  }

  function sanitizeKeysMap(rawMap) {
    var clean = {};
    if (!isPlainObject(rawMap)) return clean;
    Object.keys(rawMap).sort().forEach(function (k) {
      if (!Object.prototype.hasOwnProperty.call(rawMap, k)) return;
      if (!isPopStorageKey(k)) return;
      var val = rawMap[k];
      if (val === null || val === undefined) return;
      clean[k] = cloneValue(val);
    });
    return clean;
  }

  function mergeSyncBundle(currentKeys, incomingKeys, mode) {
    var cur = sanitizeKeysMap(currentKeys);
    var inc = sanitizeKeysMap(incomingKeys);
    if (mode === "replace") {
      return inc;
    }
    var out = cloneValue(cur);
    Object.keys(inc).forEach(function (k) {
      var incVal = inc[k];
      if (!Object.prototype.hasOwnProperty.call(out, k)) {
        out[k] = cloneValue(incVal);
        return;
      }
      var curVal = out[k];
      if (k === "pop-picker") {
        out[k] = cloneValue(incVal);
      } else if (k === "pop-bench-log") {
        out[k] = mergeBenchLog(curVal, incVal);
      } else if (k === "pop-staged-updates") {
        if (Array.isArray(curVal) || Array.isArray(incVal)) {
          out[k] = mergeStagedUpdates(
            Array.isArray(curVal) ? curVal : [],
            Array.isArray(incVal) ? incVal : []
          );
        } else if (isPlainObject(curVal) && isPlainObject(incVal)) {
          out[k] = deepMergeObjects(curVal, incVal);
        } else {
          out[k] = cloneValue(incVal);
        }
      } else if (isPlainObject(curVal) && isPlainObject(incVal)) {
        out[k] = deepMergeObjects(curVal, incVal);
      } else {
        out[k] = cloneValue(incVal);
      }
    });
    return out;
  }

  function validateBundleObject(obj) {
    if (!isPlainObject(obj)) return null;
    if (obj.v !== SYNC_VERSION) return null;
    if (!isPlainObject(obj.keys)) return null;
    return { v: SYNC_VERSION, keys: sanitizeKeysMap(obj.keys) };
  }

  function utf8ToBase64(str) {
    if (typeof Buffer !== "undefined" && typeof Buffer.from === "function") {
      return Buffer.from(str, "utf8").toString("base64");
    }
    var utf8 = encodeURIComponent(str).replace(/%([0-9A-F]{2})/g, function (_, hex) {
      return String.fromCharCode(parseInt(hex, 16));
    });
    return btoa(utf8);
  }

  function base64ToUtf8(b64) {
    if (typeof Buffer !== "undefined" && typeof Buffer.from === "function") {
      return Buffer.from(b64, "base64").toString("utf8");
    }
    var bin = atob(b64);
    var encoded = "";
    for (var i = 0; i < bin.length; i++) {
      var hex = bin.charCodeAt(i).toString(16);
      encoded += "%" + (hex.length < 2 ? "0" : "") + hex;
    }
    return decodeURIComponent(encoded);
  }

  function encodeSyncPayload(bundle) {
    var clean = validateBundleObject(bundle);
    if (!clean) {
      throw new Error("Invalid sync bundle: expected { v: 1, keys: {...} }");
    }
    var json = JSON.stringify(clean);
    var b64 = utf8ToBase64(json)
      .replace(/\+/g, "-")
      .replace(/\//g, "_")
      .replace(/=+$/, "");
    if (b64.length > MAX_PAYLOAD_CHARS) {
      throw new Error("Sync payload exceeds maximum length (" + MAX_PAYLOAD_CHARS + " chars)");
    }
    return b64;
  }

  function decodeSyncPayload(str) {
    if (typeof str !== "string") return null;
    var token = str.trim();
    if (!token || token.length > MAX_PAYLOAD_CHARS) return null;
    if (!/^[A-Za-z0-9_-]+$/.test(token)) return null;
    if (token.length % 4 === 1) return null;
    var b64 = token.replace(/-/g, "+").replace(/_/g, "/");
    while (b64.length % 4 !== 0) {
      b64 += "=";
    }
    var json;
    try {
      json = base64ToUtf8(b64);
    } catch (e) {
      return null;
    }
    var parsed;
    try {
      parsed = JSON.parse(json);
    } catch (e) {
      return null;
    }
    return validateBundleObject(parsed);
  }

  // ------------------------------------------------------------ browser utilities

  function getLocalStorage() {
    try {
      return root.localStorage || null;
    } catch (e) {
      return null;
    }
  }

  function applyKeysToStorage(storage, keysMap, mode) {
    if (!storage) return false;
    try {
      if (mode === "replace") {
        var existing = listStorageKeys(storage);
        for (var i = 0; i < existing.length; i++) {
          var k = existing[i];
          if (isPopStorageKey(k) && !Object.prototype.hasOwnProperty.call(keysMap, k)) {
            storage.removeItem(k);
          }
        }
      }
      Object.keys(keysMap).forEach(function (k) {
        if (!isPopStorageKey(k)) return;
        storage.setItem(k, JSON.stringify(keysMap[k]));
      });
      return true;
    } catch (e) {
      return false;
    }
  }

  function countKeysSummary(keysMap) {
    var planTicks = 0;
    var planCount = 0;
    var forgeSessions = 0;
    var forgeStreak = 0;
    var pipeUnits = 0;
    var recipeSteps = 0;
    var rackCount = 0;
    var stagedCount = 0;
    var totalKeys = 0;

    var clean = sanitizeKeysMap(keysMap);
    Object.keys(clean).forEach(function (k) {
      var val = clean[k];
      if (isEmptyValue(val)) return;
      totalKeys += 1;
      if (k.indexOf("pop-plan:") === 0 && isPlainObject(val)) {
        var t = Object.keys(val).filter(function (p) { return !!val[p]; }).length;
        if (t > 0) {
          planTicks += t;
          planCount += 1;
        }
      } else if (k === "pop-bench-log" && Array.isArray(val)) {
        forgeSessions = val.length;
        if (root.PileOfPotential && typeof root.PileOfPotential.computeStreak === "function") {
          forgeStreak = root.PileOfPotential.computeStreak(val, new Date());
        }
      } else if (k === "pop-bench-pipeline" && isPlainObject(val)) {
        Object.keys(val).forEach(function (uid) {
          if (isPlainObject(val[uid]) && Object.keys(val[uid]).length > 0) pipeUnits += 1;
        });
      } else if (k === "pop-bench-recipes" && isPlainObject(val)) {
        recipeSteps = Object.keys(val).filter(function (s) { return !!val[s]; }).length;
      } else if (k === "pop-paint-rack") {
        if (Array.isArray(val)) {
          rackCount = val.length;
        } else if (isPlainObject(val)) {
          rackCount = Object.keys(val).filter(function (p) { return !!val[p]; }).length;
        }
      } else if (k === "pop-staged-updates") {
        if (Array.isArray(val)) stagedCount = val.length;
        else if (isPlainObject(val)) stagedCount = Object.keys(val).length;
      }
    });

    return {
      planTicks: planTicks,
      planCount: planCount,
      forgeSessions: forgeSessions,
      forgeStreak: forgeStreak,
      pipeUnits: pipeUnits,
      recipeSteps: recipeSteps,
      rackCount: rackCount,
      stagedCount: stagedCount,
      totalKeys: totalKeys
    };
  }

  function describeSummaryLine(s) {
    var parts = [];
    if (s.planTicks) parts.push(s.planTicks + (s.planTicks === 1 ? " plan tick" : " plan ticks"));
    if (s.forgeSessions) parts.push(s.forgeSessions + (s.forgeSessions === 1 ? " Forge session" : " Forge sessions"));
    if (s.pipeUnits) parts.push(s.pipeUnits + (s.pipeUnits === 1 ? " pipeline unit" : " pipeline units"));
    if (s.recipeSteps) parts.push(s.recipeSteps + (s.recipeSteps === 1 ? " recipe step" : " recipe steps"));
    if (s.rackCount) parts.push(s.rackCount + (s.rackCount === 1 ? " paint" : " paints"));
    if (s.stagedCount) parts.push(s.stagedCount + (s.stagedCount === 1 ? " staged update" : " staged updates"));
    if (!parts.length && s.totalKeys) parts.push(s.totalKeys + " saved preference" + (s.totalKeys === 1 ? "" : "s"));
    return parts.length ? parts.join(" \u00b7 ") : "No saved hobby progress";
  }

  function copyText(text, onDone) {
    if (root.PileOfPotential && root.PileOfPotential._helpers &&
        typeof root.PileOfPotential._helpers.copyText === "function") {
      root.PileOfPotential._helpers.copyText(text, onDone);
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

  function stripSyncHashFromUrl() {
    try {
      if (typeof location !== "undefined" && location.hash && location.hash.indexOf(SYNC_HASH_PREFIX) === 0) {
        var cleanUrl = location.pathname + location.search;
        if (typeof history !== "undefined" && typeof history.replaceState === "function") {
          history.replaceState(null, "", cleanUrl);
        } else {
          location.hash = "";
        }
      }
    } catch (e) {}
  }

  function emitSyncEvent(mode, keys) {
    if (typeof document === "undefined" || typeof CustomEvent !== "function") return;
    try {
      document.dispatchEvent(new CustomEvent("pop:sync-applied", {
        detail: { mode: mode, keys: keys || [] }
      }));
    } catch (e) {}
  }

  // ------------------------------------------------------------ Service Worker

  function initServiceWorker() {
    var pwaStatus = document.getElementById("sync-pwa-status");
    if (typeof location === "undefined") return;
    var proto = location.protocol;
    var host = location.hostname;
    var secureEnough = proto === "https:" || host === "localhost" || host === "127.0.0.1";
    if (!secureEnough) {
      if (pwaStatus) {
        pwaStatus.textContent = "Local preview mode \u00b7 Sync links and JSON backup work offline here.";
      }
      return;
    }
    if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
    try {
      navigator.serviceWorker.register("./sw.js").then(function () {
        if (pwaStatus) {
          pwaStatus.textContent = "Offline cache ready \u00b7 Add to Home Screen for desk & convention mode.";
        }
      }, function () {});
    } catch (e) {}
  }

  // ------------------------------------------------------------ Sync Banner & Modal

  function parseUserImportInput(rawInput) {
    var text = String(rawInput || "").trim();
    if (!text) return { ok: false, error: "Paste backup JSON, a #pop-sync= link, or choose a .json file first." };

    var hashIdx = text.indexOf(SYNC_HASH_PREFIX);
    if (hashIdx !== -1) {
      var token = text.slice(hashIdx + SYNC_HASH_PREFIX.length).split(/\s/)[0];
      var fromHash = decodeSyncPayload(token);
      if (!fromHash) {
        return { ok: false, error: "That sync link appears corrupted or incomplete." };
      }
      return { ok: true, bundle: fromHash };
    }

    if (text.charAt(0) === "{") {
      var parsed;
      try {
        parsed = JSON.parse(text);
      } catch (e) {
        return { ok: false, error: "Invalid JSON syntax. Check that the entire backup was copied." };
      }
      if (!isPlainObject(parsed) || parsed.v !== SYNC_VERSION) {
        return { ok: false, error: "Unsupported backup format (expected {\"v\": 1, \"keys\": {...}})." };
      }
      if (!isPlainObject(parsed.keys)) {
        return { ok: false, error: "Backup JSON is missing a valid \"keys\" object." };
      }
      return { ok: true, bundle: { v: SYNC_VERSION, keys: sanitizeKeysMap(parsed.keys) } };
    }

    var fromToken = decodeSyncPayload(text);
    if (fromToken) {
      return { ok: true, bundle: fromToken };
    }
    return { ok: false, error: "Unrecognized backup format. Paste exported JSON or a #pop-sync= link." };
  }

  function initSyncUI() {
    var modal = document.getElementById("sync-modal");
    var banner = document.getElementById("sync-import-banner");
    var bannerSummary = document.getElementById("sync-banner-summary");
    var bannerMergeBtn = document.getElementById("sync-banner-merge");
    var bannerDismissBtn = document.getElementById("sync-banner-dismiss");

    var statPlans = document.getElementById("sync-stat-plans");
    var statForge = document.getElementById("sync-stat-forge");
    var statRecipes = document.getElementById("sync-stat-recipes");
    var statRack = document.getElementById("sync-stat-rack");
    var statStaged = document.getElementById("sync-stat-staged");
    var statTotal = document.getElementById("sync-stat-total");

    var copyLinkBtn = document.getElementById("sync-copy-link-btn");
    var copyJsonBtn = document.getElementById("sync-copy-json-btn");
    var downloadJsonBtn = document.getElementById("sync-download-json-btn");
    var exportStatus = document.getElementById("sync-export-status");

    var importText = document.getElementById("sync-import-text");
    var importFile = document.getElementById("sync-import-file");
    var fileNameEl = document.getElementById("sync-file-name");
    var modeReplace = document.getElementById("sync-mode-replace");
    var importBtn = document.getElementById("sync-import-btn");
    var importStatus = document.getElementById("sync-import-status");
    var closeBtn = document.getElementById("sync-close-btn");

    var lastTrigger = null;
    var pendingHashBundle = null;

    function setStatus(el, message, isError, showReload) {
      if (!el) return;
      el.classList.toggle("is-err", !!isError);
      el.classList.toggle("is-ok", !isError && !!message);
      el.textContent = message || "";
      if (showReload && !isError) {
        el.appendChild(document.createTextNode(" "));
        var reloadBtn = document.createElement("button");
        reloadBtn.type = "button";
        reloadBtn.className = "link-btn sync-reload-btn";
        reloadBtn.textContent = "Reload Page";
        reloadBtn.addEventListener("click", function () {
          if (typeof location !== "undefined" && typeof location.reload === "function") {
            location.reload();
          }
        });
        el.appendChild(reloadBtn);
      }
    }

    function refreshStats() {
      var storage = getLocalStorage();
      var bundle = exportSyncBundle(storage);
      var s = countKeysSummary(bundle.keys);
      if (statPlans) {
        statPlans.textContent = s.planTicks + (s.planCount ? " (" + s.planCount + (s.planCount === 1 ? " plan)" : " plans)") : "");
      }
      if (statForge) {
        statForge.textContent = s.forgeSessions + (s.forgeStreak ? " \u00b7 " + s.forgeStreak + "d streak" : "");
      }
      if (statRecipes) statRecipes.textContent = String(s.recipeSteps);
      if (statRack) statRack.textContent = String(s.rackCount);
      if (statStaged) statStaged.textContent = String(s.stagedCount);
      if (statTotal) statTotal.textContent = String(s.totalKeys);
    }

    function openModal(trigger) {
      if (!modal) return;
      lastTrigger = trigger || document.activeElement;
      refreshStats();
      setStatus(exportStatus, "", false, false);
      setStatus(importStatus, "", false, false);
      modal.hidden = false;
      document.body.classList.add("sync-modal-open");
      if (closeBtn && typeof closeBtn.focus === "function") closeBtn.focus();
    }

    function closeModal() {
      if (!modal || modal.hidden) return;
      modal.hidden = true;
      document.body.classList.remove("sync-modal-open");
      if (lastTrigger && typeof lastTrigger.focus === "function") {
        lastTrigger.focus();
      }
    }

    function checkIncomingHash() {
      if (!banner) return;
      var rawHash = (typeof root.__popInitialSyncHash === "string" && root.__popInitialSyncHash) ||
        (typeof location !== "undefined" ? String(location.hash || "") : "");
      if (rawHash.indexOf(SYNC_HASH_PREFIX) !== 0) return;
      root.__popInitialSyncHash = "";
      var token = rawHash.slice(SYNC_HASH_PREFIX.length);
      var decoded = decodeSyncPayload(token);
      if (!decoded || Object.keys(decoded.keys).length === 0) {
        stripSyncHashFromUrl();
        return;
      }
      pendingHashBundle = decoded;
      var summary = countKeysSummary(decoded.keys);
      if (bannerSummary) {
        bannerSummary.textContent = "Incoming sync link ready: " + describeSummaryLine(summary) +
          ". Nothing is overwritten until you confirm.";
      }
      if (bannerMergeBtn) bannerMergeBtn.hidden = false;
      if (bannerDismissBtn) bannerDismissBtn.textContent = "Dismiss";
      banner.hidden = false;
    }

    if (bannerMergeBtn) {
      bannerMergeBtn.addEventListener("click", function () {
        if (!pendingHashBundle) return;
        var storage = getLocalStorage();
        var current = exportSyncBundle(storage);
        var merged = mergeSyncBundle(current.keys, pendingHashBundle.keys, "merge");
        var ok = applyKeysToStorage(storage, merged, "merge");
        stripSyncHashFromUrl();
        pendingHashBundle = null;
        if (!ok) {
          if (bannerSummary) bannerSummary.textContent = "Could not save imported state to browser storage.";
          return;
        }
        refreshStats();
        emitSyncEvent("merge", Object.keys(merged));
        if (bannerSummary) {
          bannerSummary.textContent = "\u2713 Merged sync link into this device (" + describeSummaryLine(countKeysSummary(merged)) + "). ";
          var reloadBtn = document.createElement("button");
          reloadBtn.type = "button";
          reloadBtn.className = "link-btn sync-reload-btn";
          reloadBtn.textContent = "Reload Page";
          reloadBtn.addEventListener("click", function () {
            if (typeof location !== "undefined" && typeof location.reload === "function") {
              location.reload();
            }
          });
          bannerSummary.appendChild(reloadBtn);
        }
        bannerMergeBtn.hidden = true;
        if (bannerDismissBtn) bannerDismissBtn.textContent = "Close";
      });
    }

    if (bannerDismissBtn) {
      bannerDismissBtn.addEventListener("click", function () {
        pendingHashBundle = null;
        stripSyncHashFromUrl();
        if (banner) banner.hidden = true;
      });
    }

    document.addEventListener("click", function (e) {
      var openBtn = e.target.closest("[data-sync-open]");
      if (openBtn) {
        e.preventDefault();
        openModal(openBtn);
        return;
      }
      var closeTarget = e.target.closest("[data-sync-close]");
      if (closeTarget && modal && !modal.hidden) {
        e.preventDefault();
        closeModal();
      }
    });

    document.addEventListener("keydown", function (e) {
      if ((e.key === "Escape" || e.keyCode === 27) && modal && !modal.hidden) {
        closeModal();
      }
    });

    if (copyLinkBtn) {
      copyLinkBtn.addEventListener("click", function () {
        var bundle = exportSyncBundle(getLocalStorage());
        if (Object.keys(bundle.keys).length === 0) {
          setStatus(exportStatus, "No local state saved yet — tick a plan week, log a Forge session, or check a recipe first.", true, false);
          return;
        }
        var encoded;
        try {
          encoded = encodeSyncPayload(bundle);
        } catch (err) {
          setStatus(exportStatus, "State is too large for a URL link — use Download JSON instead.", true, false);
          return;
        }
        var base = (typeof location !== "undefined" && location.href) ? String(location.href).split("#")[0] : "";
        var syncUrl = base + SYNC_HASH_PREFIX + encoded;
        copyText(syncUrl, function (ok) {
          if (!ok) {
            setStatus(exportStatus, "Clipboard copy failed — try Download JSON instead.", true, false);
            return;
          }
          var note = syncUrl.length > 8000
            ? "\u2713 Sync link copied (large payload — JSON export is recommended for long logs)."
            : "\u2713 Sync link copied! Open it on your iPad or phone to merge progress.";
          setStatus(exportStatus, note, false, false);
        });
      });
    }

    if (copyJsonBtn) {
      copyJsonBtn.addEventListener("click", function () {
        var bundle = exportSyncBundle(getLocalStorage());
        var text = JSON.stringify(bundle, null, 2) + "\n";
        copyText(text, function (ok) {
          setStatus(
            exportStatus,
            ok ? "\u2713 Backup JSON copied to clipboard." : "Clipboard copy failed — try Download JSON instead.",
            !ok,
            false
          );
        });
      });
    }

    if (downloadJsonBtn) {
      downloadJsonBtn.addEventListener("click", function () {
        var bundle = exportSyncBundle(getLocalStorage());
        var text = JSON.stringify(bundle, null, 2) + "\n";
        try {
          var blob = new Blob([text], { type: "application/json;charset=utf-8" });
          var url = URL.createObjectURL(blob);
          var a = document.createElement("a");
          a.href = url;
          a.download = "warhammer-pop-backup.json";
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          setTimeout(function () {
            try { URL.revokeObjectURL(url); } catch (e) {}
          }, 1000);
          setStatus(exportStatus, "\u2713 Downloaded warhammer-pop-backup.json.", false, false);
        } catch (e) {
          setStatus(exportStatus, "Download failed in this browser — try Copy JSON instead.", true, false);
        }
      });
    }

    if (importFile) {
      importFile.addEventListener("change", function () {
        var file = importFile.files && importFile.files[0];
        if (!file) return;
        if (fileNameEl) fileNameEl.textContent = file.name;
        if (typeof FileReader === "undefined") {
          setStatus(importStatus, "File reading is not supported in this browser; paste the JSON instead.", true, false);
          return;
        }
        var reader = new FileReader();
        reader.onload = function () {
          if (importText) importText.value = String(reader.result || "");
          setStatus(importStatus, "Loaded " + file.name + " — choose Merge or Replace and click Import State.", false, false);
        };
        reader.onerror = function () {
          setStatus(importStatus, "Could not read selected file.", true, false);
        };
        reader.readAsText(file);
      });
    }

    if (importBtn) {
      importBtn.addEventListener("click", function () {
        var res = parseUserImportInput(importText ? importText.value : "");
        if (!res.ok) {
          setStatus(importStatus, res.error, true, false);
          return;
        }
        var mode = (modeReplace && modeReplace.checked) ? "replace" : "merge";
        if (mode === "merge" && Object.keys(res.bundle.keys).length === 0) {
          setStatus(importStatus, "Backup contains no recognized Warhammer PoP keys to merge.", true, false);
          return;
        }
        var storage = getLocalStorage();
        var current = exportSyncBundle(storage);
        var nextKeys = mergeSyncBundle(current.keys, res.bundle.keys, mode);
        if (!applyKeysToStorage(storage, nextKeys, mode)) {
          setStatus(importStatus, "Could not write imported state to browser storage.", true, false);
          return;
        }
        refreshStats();
        emitSyncEvent(mode, Object.keys(nextKeys));
        if (importText) importText.value = "";
        if (importFile) importFile.value = "";
        if (fileNameEl) fileNameEl.textContent = "No file chosen";
        var actionLabel = mode === "replace" ? "Replaced local state" : "Merged backup";
        setStatus(
          importStatus,
          "\u2713 " + actionLabel + " (" + describeSummaryLine(countKeysSummary(nextKeys)) + ").",
          false,
          true
        );
      });
    }

    if (typeof root.addEventListener === "function") {
      root.addEventListener("hashchange", checkIncomingHash);
    }
    checkIncomingHash();
  }

  // ------------------------------------------------------------ Print Bench Sheet

  function initPrintSheet() {
    var openedForPrint = null;

    function expandRecipesForPrint() {
      if (openedForPrint !== null) return;
      openedForPrint = [];
      var cards = document.querySelectorAll("details.recipe-card");
      for (var i = 0; i < cards.length; i++) {
        var card = cards[i];
        if (!card.hidden && !card.open) {
          card.open = true;
          openedForPrint.push(card);
        }
      }
    }

    function restoreRecipesAfterPrint() {
      if (openedForPrint === null) return;
      for (var i = 0; i < openedForPrint.length; i++) {
        openedForPrint[i].open = false;
      }
      openedForPrint = null;
    }

    if (typeof root.addEventListener === "function") {
      root.addEventListener("beforeprint", expandRecipesForPrint);
      root.addEventListener("afterprint", restoreRecipesAfterPrint);
    }

    if (typeof root.matchMedia === "function") {
      try {
        var mql = root.matchMedia("print");
        var onPrintMediaChange = function (e) {
          if (e.matches) expandRecipesForPrint();
          else restoreRecipesAfterPrint();
        };
        if (typeof mql.addEventListener === "function") {
          mql.addEventListener("change", onPrintMediaChange);
        } else if (typeof mql.addListener === "function") {
          mql.addListener(onPrintMediaChange);
        }
      } catch (e) {}
    }

    document.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-print-sheet]");
      if (!btn) return;
      e.preventDefault();
      expandRecipesForPrint();
      if (typeof root.print === "function") {
        root.print();
      }
    });
  }

  // ------------------------------------------------------------ exports & boot

  var syncApi = {
    isPopStorageKey: isPopStorageKey,
    exportSyncBundle: exportSyncBundle,
    mergeSyncBundle: mergeSyncBundle,
    encodeSyncPayload: encodeSyncPayload,
    decodeSyncPayload: decodeSyncPayload
  };

  var ns = (root.PileOfPotential = root.PileOfPotential || {});
  Object.keys(syncApi).forEach(function (k) {
    ns[k] = syncApi[k];
  });

  if (typeof module === "object" && module.exports) {
    Object.keys(syncApi).forEach(function (k) {
      module.exports[k] = syncApi[k];
    });
  }

  if (typeof document !== "undefined") {
    initServiceWorker();
    initSyncUI();
    initPrintSheet();
  }
})(typeof window !== "undefined" ? window : this);
