/* Pile of Potential: Burn-down chart live 'Today' line and week hover/tap readout.
   Source: src/js/04-analytics.js (bundled into docs/assets/hobby.js by summarize.py).
   Safari 15.6 safe; zero external dependencies. */
(function (root) {
  "use strict";

  var DAY_MS = 86400000;
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  function parseIsoDate(iso) {
    var parts = String(iso || "").split("-");
    if (parts.length < 3) return null;
    var y = parseInt(parts[0], 10);
    var m = parseInt(parts[1], 10);
    var d = parseInt(parts[2], 10);
    if (!isFinite(y) || !isFinite(m) || !isFinite(d)) return null;
    return new Date(y, m - 1, d);
  }

  function toLocalDay(value) {
    if (typeof value === "string") return parseIsoDate(value);
    var d = value instanceof Date ? value : new Date();
    if (isNaN(d.getTime())) return null;
    return new Date(d.getFullYear(), d.getMonth(), d.getDate());
  }

  function niceDate(iso) {
    var d = parseIsoDate(iso);
    if (!d) return "";
    return MONTHS[d.getMonth()] + " " + d.getDate();
  }

  /**
   * Compute pixel X coordinate for 'now' on the burn-down chart plot area.
   * Returns null if 'now' falls outside [startIso, endIso] or inputs are invalid.
   */
  function burndownTodayX(startIso, endIso, leftX, width, now) {
    var start = parseIsoDate(startIso);
    var end = parseIsoDate(endIso);
    var today = toLocalDay(now);
    if (!start || !end || !today) return null;
    if (typeof leftX !== "number" || typeof width !== "number" || !isFinite(leftX) || !isFinite(width)) {
      return null;
    }
    var spanDays = Math.round((end - start) / DAY_MS);
    var elapsedDays = Math.round((today - start) / DAY_MS);
    if (spanDays <= 0 || elapsedDays < 0 || elapsedDays > spanDays) {
      return null;
    }
    var x = leftX + (width * elapsedDays) / spanDays;
    return Math.round(x * 100) / 100;
  }

  /**
   * Format a concise readout line for one planned burn-down week point.
   */
  function formatBurndownReadout(point) {
    if (!point || typeof point !== "object") return "";
    var label = point.label || (point.weekStart ? niceDate(point.weekStart) : (point.date ? niceDate(point.date) : ""));
    var painted = typeof point.plannedPainted === "number" ? point.plannedPainted : 0;
    var remaining = typeof point.plannedRemaining === "number" ? point.plannedRemaining : 0;
    var total = typeof point.total === "number" ? point.total : (painted + remaining);
    var parts = [];
    if (label) parts.push("Week of " + label);
    parts.push("Target: " + painted + "/" + total + " painted (" + remaining + " left)");
    var detail = point.text || point.doneBy || "";
    if (detail) parts.push(detail);
    return parts.join(" \u00b7 ");
  }

  function readJsonScript(id) {
    if (typeof document === "undefined") return null;
    var el = document.getElementById(id);
    if (!el) return null;
    try {
      return JSON.parse(el.textContent || "");
    } catch (e) {
      return null;
    }
  }

  function initBurndown() {
    if (typeof document === "undefined") return;
    var panel = document.getElementById("bd-panel");
    var data = readJsonScript("bd-data");
    if (!panel || !data) return;

    var todayLine = document.getElementById("bd-today-line");
    var todayLabel = document.getElementById("bd-today-label");
    var x = burndownTodayX(data.start, data.end, data.leftX, data.plotWidth, new Date());
    if (x !== null && todayLine && todayLabel) {
      var xStr = String(x);
      todayLine.setAttribute("x1", xStr);
      todayLine.setAttribute("x2", xStr);
      todayLine.hidden = false;
      todayLine.removeAttribute("hidden");

      todayLabel.setAttribute("x", xStr);
      if (x < data.leftX + 28) {
        todayLabel.setAttribute("text-anchor", "start");
      } else if (x > data.leftX + data.plotWidth - 28) {
        todayLabel.setAttribute("text-anchor", "end");
      } else {
        todayLabel.setAttribute("text-anchor", "middle");
      }
      todayLabel.hidden = false;
      todayLabel.removeAttribute("hidden");
    }

    var readout = document.getElementById("bd-readout");
    var hits = [].slice.call(panel.querySelectorAll(".bd-hit"));
    var dots = [].slice.call(panel.querySelectorAll(".bd-planned-dot"));
    var weeks = data.weeks || [];

    function activate(index) {
      var pt = weeks[index];
      if (!pt) return;
      hits.forEach(function (el) {
        el.classList.toggle("is-active", parseInt(el.getAttribute("data-bd-i"), 10) === index);
      });
      dots.forEach(function (el) {
        el.classList.toggle("is-active", parseInt(el.getAttribute("data-bd-dot"), 10) === index);
      });
      if (readout) {
        var enriched = {
          label: pt.label,
          weekStart: pt.weekStart,
          date: pt.date,
          plannedPainted: pt.plannedPainted,
          plannedRemaining: pt.plannedRemaining,
          total: typeof pt.total === "number" ? pt.total : data.total,
          doneBy: pt.doneBy,
          text: pt.text
        };
        readout.textContent = formatBurndownReadout(enriched);
      }
    }

    hits.forEach(function (el) {
      var idx = parseInt(el.getAttribute("data-bd-i"), 10);
      if (!isFinite(idx)) return;
      ["mouseenter", "focus", "click"].forEach(function (evName) {
        el.addEventListener(evName, function () {
          activate(idx);
        });
      });
      el.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          activate(idx);
        }
      });
    });
  }

  var api = {
    burndownTodayX: burndownTodayX,
    formatBurndownReadout: formatBurndownReadout
  };

  if (typeof root.PileOfPotential !== "object" || !root.PileOfPotential) {
    root.PileOfPotential = {};
  }
  Object.keys(api).forEach(function (k) {
    root.PileOfPotential[k] = api[k];
  });
  if (typeof module === "object" && module.exports) {
    Object.keys(api).forEach(function (k) {
      module.exports[k] = api[k];
    });
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", initBurndown);
    } else {
      initBurndown();
    }
  }
})(typeof window !== "undefined" ? window : this);
