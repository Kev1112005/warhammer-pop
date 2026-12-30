/* Pile of Potential: Bench Progress Staging, Sync-to-Repo Drawer, and Forge Cohesion.
   Source: src/js/02-staging.js (bundled into docs/assets/hobby.js by summarize.py).
   Safari 15.6 safe, zero external dependencies. */
(function (root) {
  "use strict";

  var STORAGE_KEY = "pop-staged-updates";
  var PIPELINE_KEY = "pop-bench-pipeline";
  var STATES = ["Unbuilt", "Built", "Primed", "Painted"];
  var STATE_CANON = {
    unbuilt: "Unbuilt",
    built: "Built",
    primed: "Primed",
    painted: "Painted"
  };
  var STATE_RANK = {
    "Not set": -1,
    Unbuilt: 0,
    Built: 1,
    Primed: 2,
    Painted: 3
  };
  var DEFAULT_FIELDS = [
    "game_system",
    "army",
    "box",
    "spearhead",
    "unit_name",
    "model_count",
    "state",
    "notes",
    "also_in"
  ];

  // ------------------------------------------------------------ pure helpers

  function normalizeRowState(raw) {
    var s = String(raw === null || raw === undefined ? "" : raw).trim();
    var low = s.toLowerCase();
    if (low === "" || low === "not set" || low === "unknown" || low === "?") {
      return "Not set";
    }
    return STATE_CANON[low] || (s.charAt(0).toUpperCase() + s.slice(1).toLowerCase());
  }

  function normalizeTargetState(raw) {
    var low = String(raw === null || raw === undefined ? "" : raw).trim().toLowerCase();
    return STATE_CANON[low] || "";
  }

  function stageNextState(state) {
    var norm = normalizeRowState(state);
    if (norm === "Unbuilt") return "Built";
    if (norm === "Built") return "Primed";
    if (norm === "Primed") return "Painted";
    if (norm === "Painted") return "";
    return "Unbuilt";
  }

  function baselinePipelineStages(state) {
    var norm = normalizeRowState(state);
    if (norm === "Built") return [0, 1, 2];
    if (norm === "Primed") return [0, 1, 2, 3];
    if (norm === "Painted") return [0, 1, 2, 3, 4, 5, 6, 7];
    return [];
  }

  function csvEscape(val) {
    var s = val === null || val === undefined ? "" : String(val);
    if (/[",\r\n]/.test(s)) {
      return '"' + s.replace(/"/g, '""') + '"';
    }
    return s;
  }

  function parseCsv(csvText) {
    var text = String(csvText === null || csvText === undefined ? "" : csvText);
    if (text.charCodeAt(0) === 0xfeff) text = text.slice(1);
    var table = [];
    var row = [];
    var cell = "";
    var inQuotes = false;
    for (var i = 0; i < text.length; i++) {
      var ch = text.charAt(i);
      if (inQuotes) {
        if (ch === '"') {
          if (i + 1 < text.length && text.charAt(i + 1) === '"') {
            cell += '"';
            i += 1;
          } else {
            inQuotes = false;
          }
        } else {
          cell += ch;
        }
      } else if (ch === '"') {
        inQuotes = true;
      } else if (ch === ",") {
        row.push(cell);
        cell = "";
      } else if (ch === "\r" || ch === "\n") {
        if (ch === "\r" && i + 1 < text.length && text.charAt(i + 1) === "\n") {
          i += 1;
        }
        row.push(cell);
        table.push(row);
        row = [];
        cell = "";
      } else {
        cell += ch;
      }
    }
    if (cell.length > 0 || row.length > 0) {
      row.push(cell);
      table.push(row);
    }
    if (!table.length) {
      return { fields: DEFAULT_FIELDS.slice(), rows: [] };
    }
    var fields = table[0].map(function (h) { return String(h || "").trim(); });
    if (!fields.length || !fields[0]) fields = DEFAULT_FIELDS.slice();
    var countIdx = fields.indexOf("model_count");
    var dataRows = [];
    for (var r = 1; r < table.length; r++) {
      var raw = table[r];
      var hasContent = false;
      for (var c = 0; c < raw.length; c++) {
        if (String(raw[c] || "").trim() !== "") {
          hasContent = true;
          break;
        }
      }
      if (!hasContent) continue;
      var normalized = [];
      for (var f = 0; f < fields.length; f++) {
        var v = f < raw.length ? raw[f] : "";
        if (f === countIdx) {
          var parsed = parseInt(String(v || "").trim(), 10);
          normalized.push(isFinite(parsed) ? parsed : String(v || "").trim());
        } else {
          normalized.push(v === undefined || v === null ? "" : String(v));
        }
      }
      dataRows.push(normalized);
    }
    return { fields: fields, rows: dataRows };
  }

  function validateInventoryRows(fields, rows) {
    var fList = Array.isArray(fields) && fields.length ? fields : DEFAULT_FIELDS;
    var idx = {};
    for (var f = 0; f < fList.length; f++) idx[fList[f]] = f;
    var iSys = idx.game_system !== undefined ? idx.game_system : 0;
    var iArmy = idx.army !== undefined ? idx.army : 1;
    var iUnit = idx.unit_name !== undefined ? idx.unit_name : 4;
    var iCount = idx.model_count !== undefined ? idx.model_count : 5;
    var iState = idx.state !== undefined ? idx.state : 6;
    var iAlso = idx.also_in !== undefined ? idx.also_in : 8;
    var problems = [];
    var list = Array.isArray(rows) ? rows : [];
    for (var i = 0; i < list.length; i++) {
      var r = list[i];
      var line = i + 2;
      if (!String(r[iSys] || "").trim()) problems.push("Line " + line + ": game_system is required.");
      if (!String(r[iArmy] || "").trim()) problems.push("Line " + line + ": army is required.");
      if (!String(r[iUnit] || "").trim()) problems.push("Line " + line + ": unit_name is required.");
      var rawCnt = r[iCount];
      var cntStr = rawCnt === null || rawCnt === undefined ? "" : String(rawCnt).trim();
      if (!/^\d+$/.test(cntStr)) {
        problems.push("Line " + line + ": model_count '" + cntStr + "' must be a non-negative integer.");
      }
      var rawSt = String(r[iState] || "").trim();
      var lowSt = rawSt.toLowerCase();
      if (lowSt !== "" && lowSt !== "not set" && lowSt !== "unknown" && lowSt !== "?" && !STATE_CANON[lowSt]) {
        problems.push("Line " + line + ": state '" + rawSt + "' is not one of Unbuilt, Built, Primed, Painted (or blank).");
      }
      var also = String(r[iAlso] || "").trim();
      if (also) {
        var toks = also.split(";");
        for (var t = 0; t < toks.length; t++) {
          var tok = toks[t].trim();
          if (!tok) continue;
          var slash = tok.indexOf("/");
          if (slash <= 0 || slash === tok.length - 1 || !tok.slice(0, slash).trim() || !tok.slice(slash + 1).trim()) {
            problems.push("Line " + line + ": also_in '" + tok + "' must look like 40k/Orks.");
          }
        }
      }
    }
    return problems;
  }

  function normalizeRowInput(raw, fields, idx) {
    if (!raw || typeof raw !== "object") return { ok: false, error: "Row details are required." };
    var sysVal = String(raw.game_system || "").trim();
    var armyVal = String(raw.army || "").trim();
    var unitVal = String(raw.unit_name || "").trim();
    if (!sysVal) return { ok: false, error: "Game system is required." };
    if (!armyVal) return { ok: false, error: "Army is required." };
    if (!unitVal) return { ok: false, error: "Unit name is required." };
    var rawCount = raw.model_count;
    var count = Math.floor(Number(rawCount));
    if (rawCount === "" || rawCount === null || rawCount === undefined || !isFinite(count) || count < 1 || String(rawCount).trim() !== String(count)) {
      return { ok: false, error: "Model count must be an integer of at least 1." };
    }
    var rawSt = String(raw.state === null || raw.state === undefined ? "" : raw.state).trim();
    var lowSt = rawSt.toLowerCase();
    var canonSt = "";
    if (lowSt === "" || lowSt === "not set" || lowSt === "unknown" || lowSt === "?") {
      canonSt = "";
    } else if (STATE_CANON[lowSt]) {
      canonSt = STATE_CANON[lowSt];
    } else {
      return { ok: false, error: "State must be Unbuilt, Built, Primed, Painted, or Not set." };
    }
    var alsoRaw = String(raw.also_in || "").trim();
    var alsoClean = [];
    if (alsoRaw) {
      var parts = alsoRaw.split(";");
      for (var p = 0; p < parts.length; p++) {
        var tok = parts[p].trim();
        if (!tok) continue;
        var sl = tok.indexOf("/");
        if (sl <= 0 || sl === tok.length - 1 || !tok.slice(0, sl).trim() || !tok.slice(sl + 1).trim()) {
          return { ok: false, error: "also_in '" + tok + "' must look like 40k/Orks." };
        }
        alsoClean.push(tok.slice(0, sl).trim() + "/" + tok.slice(sl + 1).trim());
      }
    }
    var arr = new Array(fields.length);
    for (var i = 0; i < fields.length; i++) arr[i] = "";
    arr[idx.game_system !== undefined ? idx.game_system : 0] = sysVal;
    arr[idx.army !== undefined ? idx.army : 1] = armyVal;
    arr[idx.box !== undefined ? idx.box : 2] = String(raw.box || "").trim();
    arr[idx.spearhead !== undefined ? idx.spearhead : 3] = String(raw.spearhead || "").trim();
    arr[idx.unit_name !== undefined ? idx.unit_name : 4] = unitVal;
    arr[idx.model_count !== undefined ? idx.model_count : 5] = count;
    arr[idx.state !== undefined ? idx.state : 6] = canonSt;
    arr[idx.notes !== undefined ? idx.notes : 7] = String(raw.notes || "").trim();
    arr[idx.also_in !== undefined ? idx.also_in : 8] = alsoClean.join("; ");
    return { ok: true, arr: arr };
  }

  function buildCommitMessage(updates) {
    var list = Array.isArray(updates) ? updates : [];
    if (!list.length) return "Update inventory.csv";
    var parts = [];
    for (var i = 0; i < list.length && parts.length < 3; i++) {
      var u = list[i] || {};
      var op = String(u.op || "advance").toLowerCase();
      if (op === "add" && u.row) {
        parts.push("add " + (u.row.model_count || 1) + " " + (u.row.unit_name || "unit"));
      } else if (op === "edit" && u.row) {
        parts.push("edit " + (u.row.unit_name || "unit"));
      } else if (op === "delete" && u.match) {
        parts.push("remove " + (u.match.unit_name || "unit"));
      } else if (u.unit) {
        parts.push((u.count ? u.count + " " : "") + u.unit + " -> " + (u.toState || ""));
      }
    }
    var tail = list.length > 3 ? " (+" + (list.length - 3) + " more)" : "";
    return "Update inventory: " + parts.join("; ") + tail;
  }

  function shellQuote(val) {
    var s = val === null || val === undefined ? "" : String(val);
    if (s === "") return "''";
    if (/^[A-Za-z0-9_@%+=:,./-]+$/.test(s)) return s;
    return "'" + s.replace(/'/g, "'\"'\"'") + "'";
  }

  function formatCliCommand(update) {
    if (!update || !update.unit || !update.toState) return "";
    var parts = [
      "python3",
      "summarize.py",
      "advance",
      shellQuote(update.unit),
      shellQuote(update.toState)
    ];
    if (update.count !== null && update.count !== undefined && update.count !== "") {
      var n = Math.floor(Number(update.count));
      if (isFinite(n) && n > 0) {
        parts.push("--count", String(n));
      }
    }
    if (update.fromState) {
      parts.push("--from", shellQuote(update.fromState));
    }
    if (update.army) {
      parts.push("--army", shellQuote(update.army));
    }
    if (update.system) {
      parts.push("--system", shellQuote(update.system));
    }
    if (update.spearhead) {
      parts.push("--spearhead", shellQuote(update.spearhead));
    } else if (update.includeEmptySpearhead && update.spearhead === "") {
      parts.push("--spearhead", "''");
    }
    if (update.notes !== null && update.notes !== undefined && String(update.notes).trim() !== "") {
      parts.push("--notes", shellQuote(String(update.notes).trim()));
    }
    return parts.join(" ");
  }

  function mergeNotes(existing, extra) {
    if (extra === null || extra === undefined) return existing || "";
    var ce = String(extra).trim();
    if (!ce) return "";
    var ex = String(existing || "").trim();
    if (!ex) return ce;
    if (ex.toLowerCase().indexOf(ce.toLowerCase()) !== -1) return ex;
    return ex + "; " + ce;
  }

  function serializeCsvLines(fields, rows) {
    var lines = [fields.map(csvEscape).join(",")];
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var cells = [];
      for (var c = 0; c < fields.length; c++) {
        cells.push(csvEscape(r[c] === undefined || r[c] === null ? "" : r[c]));
      }
      lines.push(cells.join(","));
    }
    return lines;
  }

  function formatRangeUnified(start, stop) {
    var beginning = start + 1;
    var length = stop - start;
    if (length === 1) return String(beginning);
    if (!length) beginning -= 1;
    return beginning + "," + length;
  }

  function computeUnifiedDiff(beforeLines, afterLines, fromFile, toFile, contextLines) {
    var ctx = typeof contextLines === "number" ? contextLines : 3;
    var m = beforeLines.length;
    var n = afterLines.length;

    // Trim matching prefix and suffix to keep DP tiny even for large CSVs.
    var prefix = 0;
    while (prefix < m && prefix < n && beforeLines[prefix] === afterLines[prefix]) {
      prefix += 1;
    }
    var suffix = 0;
    while (
      suffix < m - prefix &&
      suffix < n - prefix &&
      beforeLines[m - 1 - suffix] === afterLines[n - 1 - suffix]
    ) {
      suffix += 1;
    }
    if (prefix + suffix === m && prefix + suffix === n) {
      return "";
    }

    var aMid = beforeLines.slice(prefix, m - suffix);
    var bMid = afterLines.slice(prefix, n - suffix);
    var am = aMid.length;
    var bn = bMid.length;

    // Classic bottom-up LCS length table over the changed middle span.
    var dp = new Array(am + 1);
    var i, j;
    for (i = 0; i <= am; i++) {
      dp[i] = new Int32Array(bn + 1);
    }
    for (i = am - 1; i >= 0; i--) {
      for (j = bn - 1; j >= 0; j--) {
        if (aMid[i] === bMid[j]) {
          dp[i][j] = dp[i + 1][j + 1] + 1;
        } else {
          dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1];
        }
      }
    }

    // Build edit script: { op: "=" | "-" | "+", a: idxA, b: idxB, line: str }
    var ops = [];
    for (i = 0; i < prefix; i++) {
      ops.push({ op: "=", a: i, b: i, line: beforeLines[i] });
    }
    i = 0;
    j = 0;
    while (i < am && j < bn) {
      if (aMid[i] === bMid[j]) {
        ops.push({ op: "=", a: prefix + i, b: prefix + j, line: aMid[i] });
        i += 1;
        j += 1;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        ops.push({ op: "-", a: prefix + i, b: prefix + j, line: aMid[i] });
        i += 1;
      } else {
        ops.push({ op: "+", a: prefix + i, b: prefix + j, line: bMid[j] });
        j += 1;
      }
    }
    while (i < am) {
      ops.push({ op: "-", a: prefix + i, b: prefix + j, line: aMid[i] });
      i += 1;
    }
    while (j < bn) {
      ops.push({ op: "+", a: prefix + i, b: prefix + j, line: bMid[j] });
      j += 1;
    }
    for (var s = 0; s < suffix; s++) {
      var ai = m - suffix + s;
      var bi = n - suffix + s;
      ops.push({ op: "=", a: ai, b: bi, line: beforeLines[ai] });
    }

    // Group non-equal ops into unified diff hunks with `ctx` context lines.
    var changeIndices = [];
    for (i = 0; i < ops.length; i++) {
      if (ops[i].op !== "=") changeIndices.push(i);
    }
    if (!changeIndices.length) return "";

    var hunks = [];
    var hStart = Math.max(0, changeIndices[0] - ctx);
    var hEnd = Math.min(ops.length - 1, changeIndices[0] + ctx);
    for (var k = 1; k < changeIndices.length; k++) {
      var nextStart = Math.max(0, changeIndices[k] - ctx);
      var nextEnd = Math.min(ops.length - 1, changeIndices[k] + ctx);
      if (nextStart <= hEnd + 1) {
        hEnd = nextEnd;
      } else {
        hunks.push([hStart, hEnd]);
        hStart = nextStart;
        hEnd = nextEnd;
      }
    }
    hunks.push([hStart, hEnd]);

    var out = [
      "--- " + (fromFile || "a/inventory.csv"),
      "+++ " + (toFile || "b/inventory.csv")
    ];

    for (var h = 0; h < hunks.length; h++) {
      var startIdx = hunks[h][0];
      var endIdx = hunks[h][1];
      var firstOp = ops[startIdx];
      var aStart = firstOp.a;
      var bStart = firstOp.b;
      var aCount = 0;
      var bCount = 0;
      var body = [];
      for (i = startIdx; i <= endIdx; i++) {
        var entry = ops[i];
        if (entry.op === "=") {
          aCount += 1;
          bCount += 1;
          body.push(" " + entry.line);
        } else if (entry.op === "-") {
          aCount += 1;
          body.push("-" + entry.line);
        } else {
          bCount += 1;
          body.push("+" + entry.line);
        }
      }
      var header =
        "@@ -" +
        formatRangeUnified(aStart, aStart + aCount) +
        " +" +
        formatRangeUnified(bStart, bStart + bCount) +
        " @@";
      out.push(header);
      for (i = 0; i < body.length; i++) {
        out.push(body[i]);
      }
    }

    return out.join("\n") + "\n";
  }

  function applyStagedUpdates(sourcePayload, updates) {
    var payload = sourcePayload || {};
    var fields = Array.isArray(payload.fields) && payload.fields.length
      ? payload.fields.slice()
      : DEFAULT_FIELDS.slice();
    var idx = {};
    for (var f = 0; f < fields.length; f++) {
      idx[fields[f]] = f;
    }

    var iSys = idx.game_system !== undefined ? idx.game_system : 0;
    var iArmy = idx.army !== undefined ? idx.army : 1;
    var iBox = idx.box !== undefined ? idx.box : 2;
    var iSh = idx.spearhead !== undefined ? idx.spearhead : 3;
    var iUnit = idx.unit_name !== undefined ? idx.unit_name : 4;
    var iCount = idx.model_count !== undefined ? idx.model_count : 5;
    var iState = idx.state !== undefined ? idx.state : 6;
    var iNotes = idx.notes !== undefined ? idx.notes : 7;
    var iAlso = idx.also_in !== undefined ? idx.also_in : 8;

    function cloneRows(list) {
      var copy = [];
      for (var r = 0; r < list.length; r++) {
        var row = list[r].slice();
        while (row.length < fields.length) row.push("");
        row[iCount] = parseInt(row[iCount], 10) || 0;
        copy.push(row);
      }
      return copy;
    }

    var beforeRows = cloneRows(Array.isArray(payload.rows) ? payload.rows : []);
    var work = cloneRows(Array.isArray(payload.rows) ? payload.rows : []);
    var list = Array.isArray(updates) ? updates : [];

    var cliCommands = [];
    var nonCliCount = 0;
    var errors = [];
    var totalMoved = 0;
    var appliedCount = 0;

    function rowSignature(arr) {
      return [
        String(arr[iSys] || "").trim().toLowerCase(),
        String(arr[iArmy] || "").trim().toLowerCase(),
        String(arr[iBox] || "").trim(),
        String(arr[iSh] || "").trim(),
        String(arr[iUnit] || "").trim().toLowerCase(),
        String(parseInt(arr[iCount], 10) || 0),
        normalizeRowState(arr[iState]),
        String(arr[iNotes] || "").trim(),
        String(arr[iAlso] || "").trim()
      ].join("\x1f");
    }

    function matchSignature(m) {
      return [
        String(m.game_system || "").trim().toLowerCase(),
        String(m.army || "").trim().toLowerCase(),
        String(m.box || "").trim(),
        String(m.spearhead || "").trim(),
        String(m.unit_name || "").trim().toLowerCase(),
        String(parseInt(m.model_count, 10) || 0),
        normalizeRowState(m.state),
        String(m.notes || "").trim(),
        String(m.also_in || "").trim()
      ].join("\x1f");
    }

    function findMatchIndex(matchObj) {
      if (!matchObj || typeof matchObj !== "object") return -1;
      var want = matchSignature(matchObj);
      var hits = [];
      for (var r = 0; r < work.length; r++) {
        if (rowSignature(work[r]) === want) hits.push(r);
      }
      if (!hits.length) return -1;
      var occ = parseInt(matchObj.occurrence, 10);
      if (isFinite(occ) && occ >= 0 && occ < hits.length) return hits[occ];
      return hits[0];
    }

    function insertIndexForArmy(sysVal, armyVal) {
      var sLow = String(sysVal || "").trim().toLowerCase();
      var aLow = String(armyVal || "").trim().toLowerCase();
      var last = -1;
      for (var r = 0; r < work.length; r++) {
        if (
          String(work[r][iSys] || "").trim().toLowerCase() === sLow &&
          String(work[r][iArmy] || "").trim().toLowerCase() === aLow
        ) {
          last = r;
        }
      }
      return last !== -1 ? last + 1 : work.length;
    }

    function filterByCol(candidates, colIdx, val, allowEmptyExact) {
      if (val === null || val === undefined) return candidates;
      var trimmed = String(val).trim();
      if (!trimmed) {
        if (allowEmptyExact) {
          return candidates.filter(function (row) {
            return String(row[colIdx] || "").trim() === "";
          });
        }
        return candidates;
      }
      var low = trimmed.toLowerCase();
      var exact = candidates.filter(function (row) {
        return String(row[colIdx] || "").trim().toLowerCase() === low;
      });
      if (exact.length) return exact;
      return candidates.filter(function (row) {
        return String(row[colIdx] || "").trim().toLowerCase().indexOf(low) !== -1;
      });
    }

    function destKey(row, st) {
      return [
        String(row[iSys] || "").trim(),
        String(row[iArmy] || "").trim(),
        String(row[iBox] || "").trim(),
        String(row[iSh] || "").trim(),
        String(row[iUnit] || "").trim().toLowerCase(),
        st,
        String(row[iAlso] || "").trim()
      ].join("\x1f");
    }

    for (var uIdx = 0; uIdx < list.length; uIdx++) {
      var upd = list[uIdx] || {};
      var opKind = String(upd.op || "advance").trim().toLowerCase();

      if (opKind === "add") {
        var normAdd = normalizeRowInput(upd.row, fields, idx);
        if (!normAdd.ok) {
          errors.push({ index: uIdx, update: upd, reason: normAdd.error });
          continue;
        }
        var addPos = insertIndexForArmy(normAdd.arr[iSys], normAdd.arr[iArmy]);
        work.splice(addPos, 0, normAdd.arr);
        appliedCount += 1;
        nonCliCount += 1;
        continue;
      }

      if (opKind === "edit") {
        var normEdit = normalizeRowInput(upd.row, fields, idx);
        if (!normEdit.ok) {
          errors.push({ index: uIdx, update: upd, reason: normEdit.error });
          continue;
        }
        var editIdx = findMatchIndex(upd.match);
        if (editIdx === -1) {
          var editName = (upd.match && upd.match.unit_name) || (upd.row && upd.row.unit_name) || "row";
          errors.push({ index: uIdx, update: upd, reason: "Matching row for " + editName + " not found." });
          continue;
        }
        var oldRow = work[editIdx];
        var sameArmy =
          String(oldRow[iSys] || "").trim().toLowerCase() === String(normEdit.arr[iSys] || "").trim().toLowerCase() &&
          String(oldRow[iArmy] || "").trim().toLowerCase() === String(normEdit.arr[iArmy] || "").trim().toLowerCase();
        if (sameArmy) {
          work[editIdx] = normEdit.arr;
        } else {
          work.splice(editIdx, 1);
          var movePos = insertIndexForArmy(normEdit.arr[iSys], normEdit.arr[iArmy]);
          work.splice(movePos, 0, normEdit.arr);
        }
        appliedCount += 1;
        nonCliCount += 1;
        continue;
      }

      if (opKind === "delete") {
        var delIdx = findMatchIndex(upd.match);
        if (delIdx === -1) {
          var delName = (upd.match && upd.match.unit_name) || "row";
          errors.push({ index: uIdx, update: upd, reason: "Matching row for " + delName + " not found." });
          continue;
        }
        work.splice(delIdx, 1);
        appliedCount += 1;
        nonCliCount += 1;
        continue;
      }

      if (opKind !== "advance") {
        errors.push({ index: uIdx, update: upd, reason: "Unsupported operation '" + opKind + "'." });
        continue;
      }

      var q = String(upd.unit || "").trim();
      var normTo = normalizeTargetState(upd.toState);
      if (!q || !normTo) {
        errors.push({ index: uIdx, update: upd, reason: "Missing unit name or valid target state." });
        continue;
      }

      var hasExplicitFrom = upd.fromState !== null && upd.fromState !== undefined && String(upd.fromState).trim() !== "";
      var normFromExplicit = hasExplicitFrom ? normalizeRowState(upd.fromState) : null;
      if (normFromExplicit && normFromExplicit === normTo) {
        errors.push({ index: uIdx, update: upd, reason: "Source and target states are identical." });
        continue;
      }

      var scoped = filterByCol(work, iSys, upd.system, false);
      scoped = filterByCol(scoped, iArmy, upd.army, false);

      // Check whether unit spans multiple spearheads before applying spearhead filter
      var qLow = q.toLowerCase();
      var unitAllSh = scoped.filter(function (row) {
        return String(row[iUnit] || "").trim().toLowerCase() === qLow;
      });
      var shSeen = {};
      var shCount = 0;
      unitAllSh.forEach(function (row) {
        var sv = String(row[iSh] || "").trim();
        if (!shSeen[sv]) {
          shSeen[sv] = true;
          shCount += 1;
        }
      });

      var hasExplicitSh = upd.spearhead !== null && upd.spearhead !== undefined;
      scoped = filterByCol(scoped, iSh, hasExplicitSh ? upd.spearhead : null, true);

      var exactMatches = scoped.filter(function (row) {
        return String(row[iUnit] || "").trim().toLowerCase() === qLow;
      });
      var matched = exactMatches.length
        ? exactMatches
        : scoped.filter(function (row) {
            return String(row[iUnit] || "").trim().toLowerCase().indexOf(qLow) !== -1;
          });

      if (!matched.length) {
        errors.push({ index: uIdx, update: upd, reason: "No matching row found for " + q + "." });
        continue;
      }

      // Check distinct (system, army, unit)
      var unitKeys = {};
      var distinctUnits = 0;
      matched.forEach(function (row) {
        var k =
          String(row[iSys] || "").trim().toLowerCase() + "\x1f" +
          String(row[iArmy] || "").trim().toLowerCase() + "\x1f" +
          String(row[iUnit] || "").trim().toLowerCase();
        if (!unitKeys[k]) {
          unitKeys[k] = true;
          distinctUnits += 1;
        }
      });
      if (distinctUnits > 1) {
        errors.push({ index: uIdx, update: upd, reason: "Ambiguous unit match for " + q + "." });
        continue;
      }

      var actualFrom = null;
      var sourceRows = [];
      if (normFromExplicit) {
        actualFrom = normFromExplicit;
        sourceRows = matched.filter(function (row) {
          return normalizeRowState(row[iState]) === actualFrom;
        });
      } else {
        var nonTarget = matched.filter(function (row) {
          return normalizeRowState(row[iState]) !== normTo;
        });
        if (!nonTarget.length) {
          errors.push({ index: uIdx, update: upd, reason: q + " is already " + normTo + "." });
          continue;
        }
        var stateMap = {};
        var presentStates = [];
        nonTarget.forEach(function (row) {
          var st = normalizeRowState(row[iState]);
          if (!stateMap[st]) {
            stateMap[st] = true;
            presentStates.push(st);
          }
        });
        presentStates.sort(function (a, b) {
          return (STATE_RANK[a] !== undefined ? STATE_RANK[a] : 99) -
                 (STATE_RANK[b] !== undefined ? STATE_RANK[b] : 99);
        });
        if (presentStates.length === 1) {
          actualFrom = presentStates[0];
        } else {
          var targetRank = STATE_RANK[normTo];
          var earlier = presentStates.filter(function (st) {
            return (STATE_RANK[st] !== undefined ? STATE_RANK[st] : 99) < targetRank;
          });
          if (!earlier.length) {
            errors.push({ index: uIdx, update: upd, reason: "Ambiguous source state for " + q + "." });
            continue;
          }
          actualFrom = earlier[0];
        }
        sourceRows = nonTarget.filter(function (row) {
          return normalizeRowState(row[iState]) === actualFrom;
        });
      }

      if (!sourceRows.length) {
        errors.push({
          index: uIdx,
          update: upd,
          reason: "No " + actualFrom + " models left for " + q + "."
        });
        continue;
      }

      if (!hasExplicitSh) {
        var srcShMap = {};
        var srcShCount = 0;
        sourceRows.forEach(function (row) {
          var sv = String(row[iSh] || "").trim();
          if (!srcShMap[sv]) {
            srcShMap[sv] = true;
            srcShCount += 1;
          }
        });
        if (srcShCount > 1) {
          errors.push({
            index: uIdx,
            update: upd,
            reason: "Ambiguous spearhead scope for " + q + " (" + actualFrom + ")."
          });
          continue;
        }
      }

      var available = 0;
      sourceRows.forEach(function (row) {
        available += parseInt(row[iCount], 10) || 0;
      });
      if (available <= 0) {
        errors.push({ index: uIdx, update: upd, reason: "No models available for " + q + "." });
        continue;
      }

      var moveCount = available;
      if (upd.count !== null && upd.count !== undefined && upd.count !== "") {
        var req = Math.floor(Number(upd.count));
        if (!isFinite(req) || req < 1 || req > available) {
          errors.push({
            index: uIdx,
            update: upd,
            reason: "Requested " + upd.count + " of " + q + " (" + actualFrom + "), only " + available + " available."
          });
          continue;
        }
        moveCount = req;
      }

      var matchedUnitName = String(sourceRows[0][iUnit] || "").trim();
      var matchedArmy = String(sourceRows[0][iArmy] || "").trim();
      var matchedSystem = String(sourceRows[0][iSys] || "").trim();
      var matchedSh = String(sourceRows[0][iSh] || "").trim();
      var notesArg = upd.notes !== undefined ? upd.notes : null;

      var remaining = moveCount;
      for (var sIdx = 0; sIdx < sourceRows.length && remaining > 0; sIdx++) {
        var src = sourceRows[sIdx];
        var avail = parseInt(src[iCount], 10) || 0;
        if (avail <= 0) continue;
        var take = Math.min(avail, remaining);
        remaining -= take;
        var left = avail - take;
        var tKey = destKey(src, normTo);

        var dest = null;
        for (var cIdx = 0; cIdx < work.length; cIdx++) {
          var cand = work[cIdx];
          if (cand !== src && destKey(cand, normalizeRowState(cand[iState])) === tKey) {
            dest = cand;
            break;
          }
        }

        if (dest) {
          dest[iCount] = (parseInt(dest[iCount], 10) || 0) + take;
          if (notesArg !== null) {
            dest[iNotes] = mergeNotes(dest[iNotes], notesArg);
          }
          if (left === 0) {
            var rmPos = work.indexOf(src);
            if (rmPos !== -1) work.splice(rmPos, 1);
          } else {
            src[iCount] = left;
          }
        } else {
          var newRow = src.slice();
          newRow[iCount] = take;
          newRow[iState] = normTo;
          newRow[iNotes] = mergeNotes(src[iNotes], notesArg);
          var pos = work.indexOf(src);
          if (left === 0) {
            if (pos !== -1) work[pos] = newRow;
          } else {
            src[iCount] = left;
            if (pos !== -1) work.splice(pos + 1, 0, newRow);
            else work.push(newRow);
          }
        }
      }

      appliedCount += 1;
      totalMoved += moveCount;
      cliCommands.push(
        formatCliCommand({
          unit: matchedUnitName,
          toState: normTo,
          count: moveCount,
          fromState: actualFrom,
          army: matchedArmy,
          system: matchedSystem,
          spearhead: matchedSh,
          includeEmptySpearhead: shCount > 1 && matchedSh === "",
          notes: notesArg
        })
      );
    }

    var beforeLines = serializeCsvLines(fields, beforeRows);
    var afterLines = serializeCsvLines(fields, work);
    var csvText = afterLines.join("\n") + "\n";
    var unifiedDiff = computeUnifiedDiff(beforeLines, afterLines, "a/inventory.csv", "b/inventory.csv", 3);

    var summary;
    if (appliedCount === 0) {
      summary = errors.length
        ? "0 updates applied (" + errors.length + " skipped)"
        : "No staged updates";
    } else if (totalMoved > 0 && nonCliCount === 0) {
      summary =
        appliedCount + " staged " + (appliedCount === 1 ? "update" : "updates") +
        " \u00b7 " + totalMoved + " " + (totalMoved === 1 ? "model" : "models") + " moved" +
        (errors.length ? " (" + errors.length + " skipped)" : "");
    } else {
      summary =
        appliedCount + " staged " + (appliedCount === 1 ? "update" : "updates") +
        (totalMoved > 0 ? " \u00b7 " + totalMoved + " " + (totalMoved === 1 ? "model" : "models") + " moved" : "") +
        (nonCliCount > 0 ? " \u00b7 " + nonCliCount + " row " + (nonCliCount === 1 ? "edit" : "edits") : "") +
        (errors.length ? " (" + errors.length + " skipped)" : "");
    }

    return {
      fields: fields,
      rows: work,
      csvText: csvText,
      cliCommands: cliCommands,
      nonCliCount: nonCliCount,
      unifiedDiff: unifiedDiff,
      summary: summary,
      errors: errors
    };
  }

  // ------------------------------------------------------------ exports

  var exported = {
    stageNextState: stageNextState,
    applyStagedUpdates: applyStagedUpdates,
    csvEscape: csvEscape,
    parseCsv: parseCsv,
    validateInventoryRows: validateInventoryRows,
    buildCommitMessage: buildCommitMessage,
    formatCliCommand: formatCliCommand,
    baselinePipelineStages: baselinePipelineStages
  };

  if (typeof module === "object" && module.exports) {
    Object.assign(module.exports, exported);
  }
  if (root) {
    root.PileOfPotential = Object.assign(root.PileOfPotential || {}, exported);
  }

  // ------------------------------------------------------------ browser wiring

  if (typeof document === "undefined") return;

  var helpers = (root && root.PileOfPotential && root.PileOfPotential._helpers) || {};

  function esc(s) {
    if (typeof helpers.esc === "function") return helpers.esc(s);
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function loadStore(key) {
    if (typeof helpers.load === "function") return helpers.load(key);
    try {
      return JSON.parse(root.localStorage.getItem(key) || "null");
    } catch (e) {
      return null;
    }
  }

  function saveStore(key, val) {
    if (typeof helpers.save === "function") return helpers.save(key, val);
    try {
      root.localStorage.setItem(key, JSON.stringify(val));
    } catch (e) {}
  }

  function readJSON(id) {
    if (typeof helpers.readJSON === "function") return helpers.readJSON(id);
    var el = document.getElementById(id);
    if (!el) return null;
    try {
      return JSON.parse(el.textContent);
    } catch (e) {
      return null;
    }
  }

  function copyText(text, onDone) {
    if (typeof helpers.copyText === "function") {
      helpers.copyText(text, onDone);
      return;
    }
    if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { onDone(true); }, function () { onDone(false); });
      return;
    }
    onDone(false);
  }

  function slugText(text) {
    return String(text || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "unknown";
  }

  function emitEvent(name, detail) {
    if (typeof CustomEvent !== "function") return;
    try {
      document.dispatchEvent(new CustomEvent(name, { detail: detail || {} }));
    } catch (e) {}
  }

  function loadBenchUnits() {
    var benchData = readJSON("bench-data");
    if (!benchData) return [];
    if (benchData.units && benchData.units.length) return benchData.units;
    if (benchData.unitsRef) {
      var ref = readJSON(benchData.unitsRef);
      return (ref && ref.units) || [];
    }
    return [];
  }

  function initStaging() {
    var sourcePayload = readJSON("stage-source-data");
    var strip = document.getElementById("stage-forge-strip");
    var bar = document.getElementById("stage-bar");
    var drawer = document.getElementById("stage-drawer");
    var pipeList = document.getElementById("forge-pipeline-list");
    var pipeProg = document.getElementById("forge-pipeline-progress");
    var unitSelect = document.getElementById("forge-unit-select");

    if (!sourcePayload && !strip && !bar && !drawer && !pipeList) return;

    var benchUnits = loadBenchUnits();
    var unitMap = {};
    benchUnits.forEach(function (u) { unitMap[u.id] = u; });

    var staged = loadStore(STORAGE_KEY);
    if (!Array.isArray(staged)) staged = [];

    var activeUnit = null;
    if (unitSelect && unitMap[unitSelect.value]) {
      activeUnit = unitMap[unitSelect.value];
    } else if (benchUnits.length) {
      activeUnit = benchUnits[0];
    }

    var countInput = document.getElementById("stage-forge-count");
    var maxEl = document.getElementById("stage-forge-max");
    var stateSelect = document.getElementById("stage-forge-state");
    var addBtn = document.getElementById("stage-forge-add-btn");
    var hintEl = document.getElementById("stage-forge-hint");
    var statusEl = document.getElementById("stage-forge-status");

    var barCountEl = document.getElementById("stage-bar-count");
    var barSubEl = document.getElementById("stage-bar-sub");
    var openDrawerBtn = document.getElementById("stage-open-drawer-btn");
    var barClearBtn = document.getElementById("stage-bar-clear-btn");

    var closeDrawerBtn = document.getElementById("stage-drawer-close");
    var summaryEl = document.getElementById("stage-drawer-summary");
    var pendingListEl = document.getElementById("stage-pending-list");
    var clearAllBtn = document.getElementById("stage-clear-all-btn");
    var cliOutEl = document.getElementById("stage-output-cli");
    var csvOutEl = document.getElementById("stage-output-csv");
    var patchOutEl = document.getElementById("stage-output-patch");
    var copyCliBtn = document.getElementById("stage-copy-cli-btn");
    var copyCsvBtn = document.getElementById("stage-copy-csv-btn");
    var downloadCsvBtn = document.getElementById("stage-download-csv-btn");
    var copyPatchBtn = document.getElementById("stage-copy-patch-btn");
    var tabBtns = drawer ? [].slice.call(drawer.querySelectorAll("[data-stage-tab]")) : [];
    var tabPanels = drawer ? [].slice.call(drawer.querySelectorAll("[data-stage-panel]")) : [];

    var latestResult = { rows: [], csvText: "", cliCommands: [], unifiedDiff: "", summary: "", errors: [] };
    var seedingBaseline = false;

    function persistStaged() {
      saveStore(STORAGE_KEY, staged);
    }

    function remainingModelsForUnit(u) {
      if (!u) return 0;
      var used = 0;
      var uName = String(u.unit || "").trim().toLowerCase();
      var uArmy = String(u.army || "").trim().toLowerCase();
      var uSys = String(u.system || "").trim().toLowerCase();
      var uSh = String(u.spearhead || "").trim().toLowerCase();
      var uState = normalizeRowState(u.state);
      staged.forEach(function (item) {
        if (item.op && item.op !== "advance") return;
        if (
          String(item.unit || "").trim().toLowerCase() === uName &&
          String(item.army || "").trim().toLowerCase() === uArmy &&
          String(item.system || "").trim().toLowerCase() === uSys &&
          String(item.spearhead || "").trim().toLowerCase() === uSh &&
          normalizeRowState(item.fromState) === uState
        ) {
          used += parseInt(item.count, 10) || 0;
        }
      });
      return Math.max(0, (parseInt(u.models, 10) || 0) - used);
    }

    function applyPipelineBaseline(u) {
      if (!pipeList) return;
      var baseline = baselinePipelineStages(u ? u.state : "");
      var baseSet = {};
      baseline.forEach(function (idx) { baseSet[String(idx)] = true; });

      var saved = loadStore(PIPELINE_KEY) || {};
      var customized = !!(u && Object.prototype.hasOwnProperty.call(saved, u.id));
      var boxes = [].slice.call(pipeList.querySelectorAll("input[data-pipeline-step]"));
      var done = 0;

      boxes.forEach(function (box) {
        var step = box.getAttribute("data-pipeline-step");
        var isBase = !!baseSet[step];
        var li = box.closest(".pipe-item");
        if (li) li.classList.toggle("is-baseline", isBase);
        if (!customized && isBase) {
          box.checked = true;
          if (li) li.classList.add("is-done");
        }
        if (box.checked) done += 1;
      });

      if (!customized && pipeProg) {
        pipeProg.textContent = done + " / " + boxes.length + " stages";
      }
    }

    // Seed baseline checks into 01-hobby.js's pipelineStore on the user's first manual toggle.
    if (pipeList) {
      pipeList.addEventListener("change", function (e) {
        if (seedingBaseline || !activeUnit) return;
        var box = e.target.closest("input[data-pipeline-step]");
        if (!box) return;
        var saved = loadStore(PIPELINE_KEY) || {};
        if (Object.prototype.hasOwnProperty.call(saved, activeUnit.id)) return;
        var baseline = baselinePipelineStages(activeUnit.state);
        if (!baseline.length) return;
        var clickedStep = box.getAttribute("data-pipeline-step");
        seedingBaseline = true;
        try {
          baseline.forEach(function (bIdx) {
            if (String(bIdx) === clickedStep) return;
            var bBox = pipeList.querySelector('input[data-pipeline-step="' + bIdx + '"]');
            if (bBox) {
              bBox.checked = true;
              bBox.dispatchEvent(new Event("change", { bubbles: true }));
            }
          });
        } finally {
          seedingBaseline = false;
        }
      }, true);
    }

    function updateForgeStrip(u) {
      if (!strip || !u) return;
      var avail = remainingModelsForUnit(u);
      var currentState = normalizeRowState(u.state);
      var nextSt = stageNextState(currentState) || "Painted";

      if (countInput) {
        countInput.min = avail > 0 ? "1" : "0";
        countInput.max = String(avail);
        countInput.value = String(avail > 0 ? avail : 0);
        countInput.disabled = avail <= 0;
      }
      if (maxEl) {
        maxEl.textContent = avail > 0
          ? "of " + avail + " " + currentState
          : "0 left (" + u.models + " staged)";
      }
      if (stateSelect) {
        [].slice.call(stateSelect.options).forEach(function (opt) {
          opt.disabled = opt.value === currentState;
        });
        stateSelect.value = nextSt;
        stateSelect.disabled = avail <= 0;
      }
      if (addBtn) {
        addBtn.disabled = avail <= 0;
      }
      if (hintEl) {
        hintEl.innerHTML = avail > 0
          ? "Active: <strong>" + esc(u.unit) + "</strong> (" + esc(currentState) + ") \u2014 staged locally until synced"
          : "All <strong>" + esc(u.unit) + "</strong> models are already staged \u2014 open Sync Drawer to apply";
      }
    }

    function renderTableBadges() {
      document.querySelectorAll(".stage-row-badge").forEach(function (el) {
        if (el.parentNode) el.parentNode.removeChild(el);
      });
      document.querySelectorAll("tr.staged-new-row, .staged-preview-grp").forEach(function (el) {
        if (el.parentNode) el.parentNode.removeChild(el);
      });
      document.querySelectorAll("tr.has-staged-update, tr.has-staged-delete").forEach(function (tr) {
        tr.classList.remove("has-staged-update");
        tr.classList.remove("has-staged-delete");
      });

      if (!staged.length) return;

      function appendBadge(tr, text, stageTo, kind) {
        var cell = tr.querySelector(".unit-cell");
        if (!cell) return;
        var span = document.createElement("span");
        span.className = "stage-row-badge";
        if (stageTo) span.setAttribute("data-stage-to", slugText(stageTo));
        if (kind) span.setAttribute("data-stage-kind", kind);
        span.textContent = text;
        cell.appendChild(span);
        tr.classList.add(kind === "delete" ? "has-staged-delete" : "has-staged-update");
      }

      function findRowsFor(armyId, unitName, fromSlug, spearhead) {
        var hits = [];
        var wantUnit = String(unitName || "").trim().toLowerCase();
        var wantSh = String(spearhead || "").trim().toLowerCase();
        var sec = armyId ? document.getElementById(armyId) : null;
        if (sec) {
          sec.querySelectorAll("tbody tr:not(.staged-new-row)").forEach(function (tr) {
            var rowUnit = (tr.getAttribute("data-unit") || "").trim().toLowerCase();
            if (!rowUnit) {
              var cell = tr.querySelector(".unit-cell");
              rowUnit = cell && cell.firstChild ? String(cell.firstChild.textContent).trim().toLowerCase() : "";
            }
            if (rowUnit !== wantUnit) return;
            var rowState = tr.getAttribute("data-state") || "";
            if (fromSlug && rowState && rowState !== fromSlug) return;
            var rowShFlag = tr.getAttribute("data-spearhead");
            if (wantSh) {
              if (rowShFlag === "0") return;
              var shAttr = (tr.getAttribute("data-spearhead-name") || "").trim().toLowerCase();
              if (shAttr) {
                if (shAttr !== wantSh) return;
              } else {
                var grp = tr.closest(".grp");
                var h4 = grp ? grp.querySelector("h4") : null;
                if (h4 && String(h4.textContent).trim().toLowerCase() !== wantSh) return;
              }
            } else if (rowShFlag === "1") {
              return;
            }
            hits.push(tr);
          });
        }
        if (!hits.length) {
          document.querySelectorAll(".table-scroll tbody tr:not(.staged-new-row)").forEach(function (tr) {
            if (tr.closest(".army-section")) return;
            var cell = tr.querySelector(".unit-cell");
            var rowUnit = cell && cell.firstChild ? String(cell.firstChild.textContent).trim().toLowerCase() : "";
            if (rowUnit !== wantUnit) return;
            var pill = tr.querySelector(".state-pill");
            var pillSlug = pill ? slugText(pill.textContent) : "";
            if (fromSlug && pillSlug && pillSlug !== fromSlug) return;
            hits.push(tr);
          });
        }
        return hits;
      }

      // 1. Aggregate staged advance transitions
      var groups = {};
      staged.forEach(function (item) {
        if (item.op && item.op !== "advance") return;
        var key = [
          String(item.armyId || "").trim().toLowerCase(),
          String(item.army || "").trim().toLowerCase(),
          String(item.unit || "").trim().toLowerCase(),
          slugText(normalizeRowState(item.fromState)),
          String(item.spearhead || "").trim().toLowerCase(),
          item.toState
        ].join("\x1f");
        if (!groups[key]) {
          groups[key] = {
            armyId: item.armyId || (item.system && item.army ? slugText(item.system) + "-" + slugText(item.army) : ""),
            army: item.army || "",
            unit: item.unit || "",
            fromSlug: slugText(normalizeRowState(item.fromState)),
            spearhead: item.spearhead || "",
            toState: item.toState,
            count: 0
          };
        }
        groups[key].count += parseInt(item.count, 10) || 0;
      });

      Object.keys(groups).forEach(function (k) {
        var g = groups[k];
        findRowsFor(g.armyId, g.unit, g.fromSlug, g.spearhead).forEach(function (tr) {
          appendBadge(tr, "Staged: +" + g.count + " " + g.toState, g.toState, "advance");
        });
      });

      // 2. Render badges / preview rows for edit, delete, and add operations
      staged.forEach(function (item, idx) {
        var op = String(item.op || "advance").toLowerCase();
        if (op === "edit" && item.match) {
          var m = item.match;
          var aid = slugText(m.game_system) + "-" + slugText(m.army);
          findRowsFor(aid, m.unit_name, slugText(normalizeRowState(m.state)), m.spearhead).forEach(function (tr) {
            appendBadge(tr, "Staged: Edited", item.row ? normalizeRowState(item.row.state) : "", "edit");
          });
        } else if (op === "delete" && item.match) {
          var dm = item.match;
          var daid = slugText(dm.game_system) + "-" + slugText(dm.army);
          findRowsFor(daid, dm.unit_name, slugText(normalizeRowState(dm.state)), dm.spearhead).forEach(function (tr) {
            appendBadge(tr, "Staged: Removing", "", "delete");
          });
        } else if (op === "add" && item.row) {
          var r = item.row;
          var targetId = slugText(r.game_system) + "-" + slugText(r.army);
          var sec = document.getElementById(targetId);
          if (!sec) return;
          var body = sec.querySelector(".army-body");
          if (!body) return;
          var tbody = null;
          if (r.spearhead) {
            var wantShLow = String(r.spearhead).trim().toLowerCase();
            sec.querySelectorAll(".grp").forEach(function (g) {
              var h4 = g.querySelector("h4");
              if (h4 && String(h4.textContent).trim().toLowerCase() === wantShLow) {
                tbody = g.querySelector("tbody");
              }
            });
          }
          if (!tbody) {
            var existingTbody = body.querySelector(".grp.extra tbody") || body.querySelector("tbody");
            if (existingTbody) {
              tbody = existingTbody;
            } else {
              var grpDiv = document.createElement("div");
              grpDiv.className = "grp group staged-preview-grp";
              grpDiv.innerHTML =
                '<div class="grp-header"><div class="grp-title-wrap"><h4>Staged Additions</h4>' +
                '<span class="grp-tag">Pending</span></div></div>' +
                '<div class="table-scroll"><table><thead><tr><th>Unit</th><th class="n">Models</th>' +
                '<th>State</th><th>Box / Source</th><th>Notes</th><th class="edit-col">Edit</th></tr></thead>' +
                '<tbody></tbody></table></div>';
              body.appendChild(grpDiv);
              tbody = grpDiv.querySelector("tbody");
            }
          }
          if (!tbody) return;
          var stLabel = normalizeRowState(r.state);
          var stSlug = slugText(stLabel);
          var trNew = document.createElement("tr");
          trNew.className = "staged-new-row has-staged-update";
          trNew.innerHTML =
            '<td class="unit-cell">' + esc(r.unit_name) +
            '<span class="stage-row-badge" data-stage-kind="add" data-stage-to="' + esc(stSlug) + '">Staged: New</span></td>' +
            '<td class="n">' + esc(r.model_count) + "</td>" +
            '<td><span class="state-pill" style="--c:var(--state-' + esc(stSlug) + ')">' + esc(stLabel) + "</span></td>" +
            '<td class="box-cell">' + esc(r.box || "") + "</td>" +
            '<td class="notes-cell">' + esc(r.notes || "") + "</td>" +
            '<td class="edit-cell"><div class="row-edit-actions">' +
            '<button type="button" class="row-edit-btn" data-stage-remove-inline="' + idx + '">Undo</button>' +
            "</div></td>";
          tbody.appendChild(trNew);
        }
      });
    }

    function renderSyncUI() {
      latestResult = sourcePayload
        ? applyStagedUpdates(sourcePayload, staged)
        : {
            fields: DEFAULT_FIELDS.slice(),
            rows: [],
            csvText: "",
            cliCommands: staged.filter(function (u) { return !u.op || u.op === "advance"; }).map(formatCliCommand).filter(Boolean),
            nonCliCount: staged.filter(function (u) { return u.op && u.op !== "advance"; }).length,
            unifiedDiff: "",
            summary: staged.length + " staged " + (staged.length === 1 ? "update" : "updates"),
            errors: []
          };

      var totalModels = 0;
      staged.forEach(function (u) {
        var op = String(u.op || "advance").toLowerCase();
        if (op === "add" && u.row) totalModels += parseInt(u.row.model_count, 10) || 0;
        else if (op === "edit" && u.row) totalModels += parseInt(u.row.model_count, 10) || 0;
        else if (op === "delete" && u.match) totalModels += parseInt(u.match.model_count, 10) || 0;
        else totalModels += parseInt(u.count, 10) || 0;
      });

      if (bar) {
        bar.hidden = staged.length === 0;
      }
      if (barCountEl) {
        barCountEl.textContent =
          staged.length + " staged " + (staged.length === 1 ? "change" : "changes") +
          (totalModels ? " \u00b7 " + totalModels + " " + (totalModels === 1 ? "model" : "models") : "");
      }
      if (barSubEl) {
        barSubEl.innerHTML = latestResult.errors && latestResult.errors.length
          ? esc(latestResult.errors.length + " item(s) need attention before saving")
          : "Ready to save to <code>inventory.csv</code>";
      }

      var editBannerSave = document.getElementById("edit-banner-save-btn");
      if (editBannerSave) {
        editBannerSave.hidden = staged.length === 0;
        editBannerSave.textContent = "Save Changes (" + staged.length + ")";
      }

      if (summaryEl) {
        var errNote = latestResult.errors && latestResult.errors.length
          ? ' <span class="stage-summary-warn">(' + esc(latestResult.errors.length + " skipped — may already be synced") + ")</span>"
          : "";
        summaryEl.innerHTML = "<strong>" + esc(latestResult.summary) + "</strong>" + errNote;
      }

      if (pendingListEl) {
        if (!staged.length) {
          pendingListEl.innerHTML = '<li class="stage-pending-empty">No pending inventory changes.</li>';
        } else {
          pendingListEl.innerHTML = staged.map(function (item, idx) {
            var op = String(item.op || "advance").toLowerCase();
            var titleHtml = "";
            var detailHtml = "";
            if (op === "add" && item.row) {
              var r = item.row;
              var whereA = [r.game_system, r.army, r.spearhead].filter(Boolean).join(" \u00b7 ");
              var stA = normalizeRowState(r.state);
              titleHtml = "<strong>" + esc(r.unit_name) + "</strong>" +
                (whereA ? ' <span class="stage-pending-where">' + esc(whereA) + "</span>" : "");
              detailHtml =
                '<span class="stage-op-badge stage-op-add">Add</span> ' +
                '<span class="stage-pending-count">' + esc(r.model_count) + "\u00d7</span> " +
                '<span class="stage-state-chip" data-state="' + esc(slugText(stA)) + '">' + esc(stA) + "</span>" +
                (r.box ? ' <span class="stage-pending-where">(' + esc(r.box) + ")</span>" : "");
            } else if (op === "edit" && item.row) {
              var er = item.row;
              var whereE = [er.game_system, er.army, er.spearhead].filter(Boolean).join(" \u00b7 ");
              var stE = normalizeRowState(er.state);
              titleHtml = "<strong>" + esc(er.unit_name) + "</strong>" +
                (whereE ? ' <span class="stage-pending-where">' + esc(whereE) + "</span>" : "");
              detailHtml =
                '<span class="stage-op-badge stage-op-edit">Edit</span> ' +
                '<span class="stage-pending-count">' + esc(er.model_count) + "\u00d7</span> " +
                '<span class="stage-state-chip" data-state="' + esc(slugText(stE)) + '">' + esc(stE) + "</span>";
            } else if (op === "delete" && item.match) {
              var dm = item.match;
              var whereD = [dm.game_system, dm.army, dm.spearhead].filter(Boolean).join(" \u00b7 ");
              var stD = normalizeRowState(dm.state);
              titleHtml = "<strong>" + esc(dm.unit_name) + "</strong>" +
                (whereD ? ' <span class="stage-pending-where">' + esc(whereD) + "</span>" : "");
              detailHtml =
                '<span class="stage-op-badge stage-op-delete">Remove</span> ' +
                '<span class="stage-pending-count">' + esc(dm.model_count) + "\u00d7</span> " +
                '<span class="stage-state-chip" data-state="' + esc(slugText(stD)) + '">' + esc(stD) + "</span>";
            } else {
              var where = [item.army, item.spearhead].filter(Boolean).join(" \u00b7 ");
              titleHtml = "<strong>" + esc(item.unit) + "</strong>" +
                (where ? ' <span class="stage-pending-where">' + esc(where) + "</span>" : "");
              detailHtml =
                '<span class="stage-pending-count">' + esc(item.count) + "\u00d7</span> " +
                '<span class="stage-state-chip" data-state="' + esc(slugText(item.fromState)) + '">' + esc(item.fromState) + "</span>" +
                ' <span aria-hidden="true">\u2192</span> ' +
                '<span class="stage-state-chip" data-state="' + esc(slugText(item.toState)) + '">' + esc(item.toState) + "</span>";
            }
            return (
              '<li class="stage-pending-item">' +
              '<div class="stage-pending-info">' +
              titleHtml +
              '<div class="stage-pending-move">' + detailHtml + "</div>" +
              "</div>" +
              '<button type="button" class="toggle-btn stage-undo-btn" data-stage-remove="' + idx + '">Undo</button>' +
              "</li>"
            );
          }).join("");
        }
      }

      if (cliOutEl) {
        if (latestResult.cliCommands.length) {
          var cliText = latestResult.cliCommands.join("\n");
          if (latestResult.nonCliCount > 0) {
            cliText += "\n# Note: " + latestResult.nonCliCount +
              " add/edit/remove change(s) are included in Save to GitHub, Updated inventory.csv, and Unified Git Patch.";
          }
          cliOutEl.textContent = cliText;
        } else if (latestResult.nonCliCount > 0) {
          cliOutEl.textContent = "# Add/edit/remove changes use Save to GitHub, Download inventory.csv, or Unified Git Patch.";
        } else {
          cliOutEl.textContent = "# No CLI commands pending";
        }
      }
      if (csvOutEl) {
        csvOutEl.textContent = latestResult.csvText || "";
      }
      if (patchOutEl) {
        patchOutEl.textContent = latestResult.unifiedDiff || "# No diff to apply";
      }

      renderTableBadges();
      if (activeUnit) updateForgeStrip(activeUnit);
      emitEvent("pop:staged-changed", { staged: staged.slice(), result: latestResult });
    }

    function openDrawer() {
      if (!drawer) return;
      renderSyncUI();
      drawer.hidden = false;
      document.body.classList.add("stage-drawer-open");
      if (closeDrawerBtn) closeDrawerBtn.focus();
    }

    function closeDrawer() {
      if (!drawer || drawer.hidden) return;
      drawer.hidden = true;
      document.body.classList.remove("stage-drawer-open");
    }

    function selectTab(tabKey) {
      tabBtns.forEach(function (b) {
        var on = b.getAttribute("data-stage-tab") === tabKey;
        b.setAttribute("aria-selected", on ? "true" : "false");
      });
      tabPanels.forEach(function (p) {
        p.hidden = p.getAttribute("data-stage-panel") !== tabKey;
      });
    }

    function wireCopyButton(btn, getText, successLabel) {
      if (!btn) return;
      var orig = btn.textContent;
      var timer = null;
      btn.addEventListener("click", function () {
        var txt = getText();
        if (!txt) return;
        copyText(txt, function (ok) {
          if (timer) clearTimeout(timer);
          btn.textContent = ok ? successLabel : "Copy failed";
          timer = setTimeout(function () {
            btn.textContent = orig;
            timer = null;
          }, 1800);
        });
      });
    }

    function onBenchUnitChange(u) {
      if (!u) return;
      activeUnit = u;
      if (strip) strip.classList.remove("is-prompted");
      if (statusEl) statusEl.textContent = "";
      updateForgeStrip(u);
      applyPipelineBaseline(u);
      if (u.armyId) {
        emitEvent("pop:select-recipe-army", { armyId: u.armyId });
      }
    }

    document.addEventListener("pop:bench-unit-change", function (e) {
      var u = e && e.detail && e.detail.unit;
      if (u) onBenchUnitChange(u);
    });

    document.addEventListener("pop:forge-session-logged", function (e) {
      if (!strip) return;
      var mins = e && e.detail && e.detail.minutes;
      strip.classList.add("is-prompted");
      if (hintEl) {
        hintEl.textContent = mins
          ? "Session logged (" + mins + "m) \u2014 ready to stage progress?"
          : "Session logged \u2014 ready to stage progress?";
      }
    });

    if (addBtn) {
      addBtn.addEventListener("click", function () {
        if (!activeUnit) return;
        var avail = remainingModelsForUnit(activeUnit);
        if (avail <= 0) return;
        var rawCount = countInput ? parseInt(countInput.value, 10) : avail;
        var count = isFinite(rawCount) ? Math.max(1, Math.min(avail, rawCount)) : avail;
        var fromState = normalizeRowState(activeUnit.state);
        var toState = stateSelect ? normalizeTargetState(stateSelect.value) : stageNextState(fromState);
        if (!toState || toState === fromState) return;

        staged.push({
          id: "stg-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
          unitId: activeUnit.id,
          unit: activeUnit.unit,
          army: activeUnit.army,
          armyId: activeUnit.armyId || "",
          system: activeUnit.system,
          spearhead: activeUnit.spearhead || "",
          fromState: fromState,
          toState: toState,
          count: count
        });
        persistStaged();
        if (strip) strip.classList.remove("is-prompted");
        renderSyncUI();
        if (statusEl) {
          statusEl.innerHTML =
            '\u2713 Staged <strong>' + esc(count + " " + activeUnit.unit) + "</strong> \u2192 " + esc(toState) +
            ' \u00b7 <button type="button" class="link-btn" data-open-stage-drawer="1">Open Sync Drawer</button>';
        }
      });
    }

    if (statusEl) {
      statusEl.addEventListener("click", function (e) {
        if (e.target.closest("[data-open-stage-drawer]")) openDrawer();
      });
    }

    if (openDrawerBtn) openDrawerBtn.addEventListener("click", openDrawer);
    if (closeDrawerBtn) closeDrawerBtn.addEventListener("click", closeDrawer);

    if (drawer) {
      drawer.addEventListener("click", function (e) {
        if (e.target === drawer) closeDrawer();
      });
    }

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && drawer && !drawer.hidden) {
        closeDrawer();
      }
    });

    tabBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        selectTab(btn.getAttribute("data-stage-tab"));
      });
    });

    if (pendingListEl) {
      pendingListEl.addEventListener("click", function (e) {
        var btn = e.target.closest("[data-stage-remove]");
        if (!btn) return;
        var idx = parseInt(btn.getAttribute("data-stage-remove"), 10);
        if (isFinite(idx) && idx >= 0 && idx < staged.length) {
          staged.splice(idx, 1);
          persistStaged();
          renderSyncUI();
          if (!staged.length) closeDrawer();
        }
      });
    }

    function clearAllStaged() {
      staged = [];
      persistStaged();
      renderSyncUI();
      closeDrawer();
    }

    if (clearAllBtn) clearAllBtn.addEventListener("click", clearAllStaged);
    if (barClearBtn) barClearBtn.addEventListener("click", clearAllStaged);

    document.addEventListener("click", function (e) {
      var inlineUndo = e.target && e.target.closest && e.target.closest("[data-stage-remove-inline]");
      if (inlineUndo) {
        var rmIdx = parseInt(inlineUndo.getAttribute("data-stage-remove-inline"), 10);
        if (isFinite(rmIdx) && rmIdx >= 0 && rmIdx < staged.length) {
          staged.splice(rmIdx, 1);
          persistStaged();
          renderSyncUI();
        }
        return;
      }
      var openTrigger = e.target && e.target.closest && e.target.closest("[data-open-stage-drawer]");
      if (openTrigger && (!statusEl || !statusEl.contains(openTrigger))) {
        openDrawer();
      }
    });

    document.addEventListener("pop:sync-applied", function () {
      var fresh = loadStore(STORAGE_KEY);
      staged = Array.isArray(fresh) ? fresh : [];
      renderSyncUI();
    });

    wireCopyButton(copyCliBtn, function () {
      return latestResult.cliCommands.join("\n");
    }, "\u2713 Copied CLI");

    wireCopyButton(copyCsvBtn, function () {
      return latestResult.csvText;
    }, "\u2713 Copied CSV");

    wireCopyButton(copyPatchBtn, function () {
      return latestResult.unifiedDiff;
    }, "\u2713 Copied Patch");

    if (downloadCsvBtn) {
      downloadCsvBtn.addEventListener("click", function () {
        if (!latestResult.csvText) return;
        try {
          var blob = new Blob([latestResult.csvText], { type: "text/csv;charset=utf-8" });
          var url = URL.createObjectURL(blob);
          var a = document.createElement("a");
          a.href = url;
          a.download = "inventory.csv";
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        } catch (e) {}
      });
    }

    if (root && root.PileOfPotential) {
      root.PileOfPotential._staging = {
        getStaged: function () { return staged.slice(); },
        pushUpdate: function (item) {
          if (!item || typeof item !== "object") return;
          if (!item.id) item.id = "stg-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7);
          staged.push(item);
          persistStaged();
          renderSyncUI();
        },
        removeUpdate: function (index) {
          if (index >= 0 && index < staged.length) {
            staged.splice(index, 1);
            persistStaged();
            renderSyncUI();
          }
        },
        clearAll: clearAllStaged,
        clearAfterCommit: function (nextFields, nextRows) {
          if (sourcePayload && Array.isArray(nextRows)) {
            sourcePayload = Object.assign({}, sourcePayload, {
              fields: Array.isArray(nextFields) && nextFields.length ? nextFields : sourcePayload.fields,
              rows: nextRows
            });
          }
          staged = [];
          persistStaged();
          renderSyncUI();
        },
        openDrawer: openDrawer,
        closeDrawer: closeDrawer,
        selectTab: selectTab,
        getSourcePayload: function () { return sourcePayload; },
        getLatestResult: function () { return latestResult; },
        renderSyncUI: renderSyncUI
      };
    }

    // Initial sync on load (01-hobby.js runs initBench() before 02-staging.js loads)
    if (activeUnit) {
      onBenchUnitChange(activeUnit);
    }
    renderSyncUI();
  }

  initStaging();
})(typeof window !== "undefined" ? window : this);
