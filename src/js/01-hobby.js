/* Pile of Potential: Tonight's Hobby Picker, build plan countdown and tick boxes,
   priority card countdowns and the Collection Timeline.
   Source: src/js/01-hobby.js (bundled into docs/assets/hobby.js by summarize.py). */
(function (root) {
  "use strict";

  var DAY_MS = 86400000;
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var STAGE = { "Unbuilt": 0, "Not set": 0, "Built": 1, "Primed": 2, "Painted": 3 };
  var STEP_TARGET = { Build: 1, Prime: 2, Paint: 3 };
  var STEP_BONUS = { Check: 20, Paint: 18, Prime: 12, Build: 6 };
  var STEP_COLOR = {
    Build: "var(--state-built)",
    Prime: "var(--state-primed)",
    Paint: "var(--state-painted)",
    Check: "var(--state-not-set)"
  };

  // ------------------------------------------------------------ dates and pace

  function parseDate(iso) {
    var p = String(iso).split("-");
    return new Date(+p[0], +p[1] - 1, +p[2]);
  }

  function startOfDay(d) {
    return new Date(d.getFullYear(), d.getMonth(), d.getDate());
  }

  function isoDate(d) {
    var m = d.getMonth() + 1;
    var day = d.getDate();
    return d.getFullYear() + "-" + (m < 10 ? "0" : "") + m + "-" + (day < 10 ? "0" : "") + day;
  }

  function niceDate(iso) {
    var d = parseDate(iso);
    return MONTHS[d.getMonth()] + " " + d.getDate();
  }

  function round1(x) {
    return Math.floor(x * 10 + 0.5) / 10;
  }

  function daysUntil(iso, now) {
    return Math.round((parseDate(iso) - startOfDay(now || new Date())) / DAY_MS);
  }

  // Same sums as pace() in summarize.py.
  function pace(modelsLeft, minutesLeft, targetIso, now) {
    var days = daysUntil(targetIso, now);
    var out = {
      days: days,
      weeks: round1(Math.max(days, 0) / 7),
      modelsPerWeek: null,
      hoursPerWeek: null,
      hoursLeft: round1(minutesLeft / 60)
    };
    if (days > 0) {
      var weeks = days / 7;
      out.modelsPerWeek = round1(modelsLeft / weeks);
      out.hoursPerWeek = round1(minutesLeft / 60 / weeks);
    }
    return out;
  }

  function countdownParts(deadline, now) {
    var ms = Math.max(0, deadline - now);
    var s = Math.floor(ms / 1000);
    return {
      done: ms <= 0,
      days: Math.floor(s / 86400),
      hours: Math.floor((s % 86400) / 3600),
      minutes: Math.floor((s % 3600) / 60),
      seconds: s % 60
    };
  }

  function pad(n) {
    return (n < 10 ? "0" : "") + n;
  }

  function plural(n, one, many) {
    return n === 1 ? one : many || one + "s";
  }

  function duration(min) {
    return min >= 90 ? round1(min / 60) + " h" : Math.round(min) + " min";
  }

  // ------------------------------------------------------------ hobby picker logic

  function coversUnit(week, id) {
    if (week.all) return true;
    if (week.units.length) return week.units.indexOf(id) !== -1;
    return week.steps.length > 0;
  }

  // Which units are on this week's plan, and which are behind a week that's over.
  function planContext(data, now) {
    var today = isoDate(startOfDay(now || new Date()));
    var ctx = { thisWeek: {}, overdue: {} };
    (data.plans || []).forEach(function (plan) {
      var last = {};
      plan.weeks.forEach(function (w) {
        var current = w.start <= today && today <= w.end;
        plan.units.forEach(function (id) {
          if (!coversUnit(w, id)) return;
          if (current) ctx.thisWeek[id] = { plan: plan, week: w };
          w.steps.forEach(function (s) {
            (last[id] = last[id] || {})[s] = w;
          });
        });
      });
      Object.keys(last).forEach(function (id) {
        ["Build", "Prime", "Paint"].forEach(function (s) {
          var w = last[id][s];
          if (w && w.end < today) (ctx.overdue[id] = ctx.overdue[id] || []).push({ plan: plan, week: w, step: s });
        });
      });
    });
    return ctx;
  }

  function scoreUnit(u, focus, cap, ctx) {
    var s = STEP_BONUS[u.step] || 0;
    var tags = [];
    if (u.prio) {
      s += Math.max(10, 45 - 5 * (u.prio - 1));
      tags.push(["prio", "\u2605 Priority #" + u.prio]);
    }
    var tw = ctx.thisWeek[u.id] || null;
    if (tw && (!tw.week.steps.length || tw.week.steps.indexOf(u.step) !== -1)) {
      s += 45;
      tags.push(["plan", "On this week's plan"]);
    } else {
      tw = null;
    }
    var late = (ctx.overdue[u.id] || []).filter(function (o) {
      return STAGE[u.state] < STEP_TARGET[o.step];
    })[0] || null;
    if (late) {
      s += 35;
      tags.push(["late", "Catch-up \u00b7 planned " + late.step.toLowerCase() + " by " + niceDate(late.week.end)]);
    }
    if (u.main) {
      s += 12;
      tags.push(["main", "Main army"]);
    }
    if (u.started) {
      s += 8;
      tags.push(["started", "Already started"]);
    }
    var fits = u.stepMin <= cap;
    if (fits) {
      s += 10;
      tags.push(["fit", u.step === "Check" ? "Ten-minute job" : "Whole step fits tonight"]);
    }
    if (focus === "build" && u.models <= 10) s += 4;
    if (focus === "prime") s += Math.min(u.models * u.scale, 10);
    if (focus === "paint") {
      if (u.models >= 3 && u.models <= 10) {
        s += 10;
        tags.push(["batch", "Good batch size"]);
      }
      if (u.scale >= 4 && cap <= 30) s -= 10;
    }
    if (focus === "quick") s += Math.min(u.models * u.scale, 12) + 10;
    return { score: s, tags: tags, thisWeek: tw, late: late, fits: fits };
  }

  var FOCUS = {
    smart: function () { return true; },
    priority: function (u) { return !!u.prio; },
    build: function (u) { return u.step === "Build"; },
    prime: function (u) { return u.step === "Prime"; },
    paint: function (u) { return u.step === "Paint"; },
    quick: function (u, cap) { return u.stepMin <= cap; }
  };

  // Deterministic: the same inventory, focus, time and day always give the same order.
  function rank(data, focus, cap, now) {
    var ctx = planContext(data, now);
    var test = FOCUS[focus] || FOCUS.smart;
    var pool = data.units.filter(function (u) { return test(u, cap); });
    var fallback = false;
    if (!pool.length) {
      pool = data.units.slice();
      fallback = true;
      focus = "smart";
    }
    var picks = pool.map(function (u) {
      var r = scoreUnit(u, focus, cap, ctx);
      r.unit = u;
      return r;
    });
    picks.sort(function (a, b) {
      return b.score - a.score ||
        a.unit.stepMin - b.unit.stepMin ||
        (a.unit.unit < b.unit.unit ? -1 : a.unit.unit > b.unit.unit ? 1 : 0) ||
        (a.unit.id < b.unit.id ? -1 : a.unit.id > b.unit.id ? 1 : 0);
    });
    return { picks: picks, fallback: fallback, ctx: ctx };
  }

  // A concrete job that fits the session.
  function sessionPlan(u, cap, minutes) {
    var name = u.unit;
    var one = u.models === 1;
    if (u.step === "Check") {
      return { text: "Find " + name + " on the shelf and set their state in inventory.csv.", minutes: minutes.check };
    }
    if (u.step === "Build") {
      var per = minutes.Build * u.scale;
      var n = Math.min(u.models, Math.floor(cap / per));
      if (n < 1) {
        return { text: "Get " + name + " started: clip and clean the parts, then dry-fit the main sub-assemblies.", minutes: cap };
      }
      if (n >= u.models) {
        return { text: "Clip, clean and build " + (one ? name : "all " + u.models + " " + name) + ".", minutes: u.models * per };
      }
      return { text: "Clip, clean and build " + n + " of the " + u.models + " " + name + ".", minutes: n * per };
    }
    if (u.step === "Prime") {
      var perP = minutes.Prime * u.scale;
      var nP = Math.min(u.models, Math.floor((cap - minutes.primeSetup) / perP));
      if (nP >= u.models) {
        return {
          text: "Prime " + (one ? name : "all " + u.models + " " + name) + ", then let the primer cure overnight.",
          minutes: minutes.primeSetup + u.models * perP
        };
      }
      nP = Math.max(nP, 1);
      return {
        text: "Prime " + nP + " of the " + u.models + " " + name + " and save the rest for another night.",
        minutes: minutes.primeSetup + nP * perP
      };
    }
    if (one || u.scale >= 4) {
      var big = cap <= 30 ? "Block in one base colour on " : cap <= 60 ? "Base colours on one section of " : "Base colours across all of ";
      return { text: big + name + ".", minutes: cap };
    }
    var batch = Math.min(u.models, cap <= 30 ? 5 : 3);
    var verb = cap <= 30 ? "Block in one base colour across " : cap <= 60 ? "Base colours on a batch of " : "Take a batch of ";
    return { text: verb + batch + " " + name + (cap > 60 ? " from base colours through shade" : "") + ".", minutes: cap };
  }

  // ------------------------------------------------------------ page helpers

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function load(key) {
    try {
      return JSON.parse(root.localStorage.getItem(key) || "null");
    } catch (e) {
      return null;
    }
  }

  function save(key, value) {
    try {
      root.localStorage.setItem(key, JSON.stringify(value));
    } catch (e) {
      /* private mode or file:// without storage */
    }
  }

  function readJSON(id) {
    var el = document.getElementById(id);
    if (!el) return null;
    try {
      return JSON.parse(el.textContent);
    } catch (e) {
      return null;
    }
  }

  function setAll(selector, text, html) {
    document.querySelectorAll(selector).forEach(function (el) {
      if (html) el.innerHTML = text;
      else el.textContent = text;
    });
  }

  // Open an army on the home page with app.js's own controls, then light up the unit's rows.
  function jumpToArmy(armyId, unitName) {
    var sec = document.getElementById(armyId);
    if (!sec) return false;
    var reset = document.getElementById("reset-filters");
    if (reset) reset.click();
    var chip = document.querySelector('.army-group-chips button[data-v="' + armyId + '"]') ||
      document.querySelector('[data-filter="army"] button[data-v="' + armyId + '"]');
    if (chip && chip.getAttribute("aria-pressed") !== "true") chip.click();
    sec.classList.remove("collapsed");
    sec.scrollIntoView({ behavior: "smooth", block: "start" });
    sec.classList.add("section-flash");
    setTimeout(function () { sec.classList.remove("section-flash"); }, 2400);
    var want = String(unitName || "").trim().toLowerCase();
    sec.querySelectorAll("tbody tr").forEach(function (tr) {
      var cell = tr.querySelector(".unit-cell");
      var text = cell && cell.firstChild ? String(cell.firstChild.textContent).trim().toLowerCase() : "";
      if (text === want) {
        tr.classList.remove("row-flash");
        void tr.offsetWidth;
        tr.classList.add("row-flash");
      }
    });
    return true;
  }

  // ------------------------------------------------------------ Tonight's Hobby Picker

  function initPicker() {
    var data = readJSON("hobby-data");
    var out = document.getElementById("picker-result");
    if (!data || !out) return;
    var saved = load("pop-picker") || {};
    var st = {
      cap: [30, 60, 120].indexOf(+saved.cap) !== -1 ? +saved.cap : 60,
      focus: FOCUS[saved.focus] ? saved.focus : "smart",
      index: 0
    };
    var timeBtns = [].slice.call(document.querySelectorAll("[data-pick-time]"));
    var focusBtns = [].slice.call(document.querySelectorAll("[data-pick-focus]"));

    function planHref(name) {
      var p = (data.plans || []).filter(function (x) { return x.name === name; })[0];
      return p ? p.href : "";
    }

    function sync() {
      timeBtns.forEach(function (b) {
        b.setAttribute("aria-pressed", +b.getAttribute("data-pick-time") === st.cap ? "true" : "false");
      });
      focusBtns.forEach(function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-pick-focus") === st.focus ? "true" : "false");
      });
    }

    function render() {
      var res = rank(data, st.focus, st.cap, new Date());
      var picks = res.picks;
      if (!picks.length) {
        out.innerHTML = '<p class="picker-empty">Everything is painted. Time for a new box!</p>';
        return;
      }
      st.index = ((st.index % picks.length) + picks.length) % picks.length;
      var p = picks[st.index];
      var u = p.unit;
      var job = sessionPlan(u, st.cap, data.minutes);
      var where = [u.army, u.system].concat(u.spearhead ? [u.spearhead + " Spearhead"] : []).join(" \u00b7 ");
      var tags = p.tags.map(function (t) {
        return '<span class="pick-tag tag-' + t[0] + '">' + esc(t[1]) + "</span>";
      }).join("");
      var week = "";
      if (p.thisWeek) {
        week = '<p class="pick-week"><strong>This week\'s plan:</strong> ' + esc(p.thisWeek.week.text) +
          (p.thisWeek.week.doneBy ? " \u2192 " + esc(p.thisWeek.week.doneBy) : "") + "</p>";
      } else if (p.late) {
        week = '<p class="pick-week"><strong>Planned for the week of ' + niceDate(p.late.week.start) + ":</strong> " +
          esc(p.late.week.text) + "</p>";
      }
      var jumpHref = document.getElementById(u.armyId) ? "#" + u.armyId : u.sysHref;
      var plan = u.plan && planHref(u.plan)
        ? '<a class="pick-link" href="' + esc(planHref(u.plan)) + '">Build plan \u2192</a>' : "";
      var card =
        (res.fallback ? '<p class="picker-note">Nothing left for that focus, so here are Smart Picks instead.</p>' : "") +
        '<article class="pick-card">' +
        '<div class="pick-top"><div><div class="pick-army">' + esc(where) + "</div>" +
        '<h3 class="pick-unit">' + esc(u.unit) + "</h3></div>" +
        '<span class="pick-step" style="--c:' + STEP_COLOR[u.step] + '">' + esc(u.step) + "</span></div>" +
        (tags ? '<div class="pick-tags">' + tags + "</div>" : "") +
        '<p class="pick-plan">' + esc(job.text) + "</p>" +
        '<div class="pick-facts">' +
        "<span><b>" + u.models + "</b> " + plural(u.models, "model") + "</span>" +
        '<span class="state-pill" style="--c:' + data.states[u.state] + '">' + esc(u.state) + "</span>" +
        "<span>Still to do: " + esc(u.stepsLeft.join(" \u2192 ") || "check state") + "</span>" +
        "<span>\u2248 <b>" + duration(job.minutes) + "</b> tonight \u00b7 \u2248 " + duration(u.leftMin) + " to finish the unit</span>" +
        "</div>" + week +
        '<div class="pick-actions">' +
        '<a class="pick-jump" href="' + esc(jumpHref) + '" data-pick-jump="' + esc(u.armyId) + '" data-pick-unit="' +
        esc(u.unit) + '">Jump to ' + esc(u.army) + " \u2192</a>" + plan +
        '<button type="button" class="toggle-btn" data-pick-bench="' + esc(u.id) + '">🔥 Load in Forge Timer</button>' +
        '<button type="button" class="toggle-btn pick-next" data-pick-next>\u21bb Shuffle \u00b7 next idea</button>' +
        "</div></article>";
      var alts = [];
      for (var k = 1; k <= 3 && k < picks.length; k++) {
        var j = (st.index + k) % picks.length;
        var a = picks[j].unit;
        alts.push(
          '<button type="button" class="pick-alt" data-pick-alt="' + j + '"><strong>' + esc(a.unit) + "</strong>" +
          "<span>" + esc(a.step + " \u00b7 " + a.models + " " + plural(a.models, "model") + " \u00b7 " + a.army) + "</span></button>"
        );
      }
      var side = '<div class="pick-side">' +
        (alts.length ? '<span class="filter-label">Also good tonight</span>' + alts.join("") : "") +
        '<span class="pick-counter">Idea ' + (st.index + 1) + " of " + picks.length + "</span></div>";
      out.innerHTML = card + side;
    }

    function choose(changes) {
      Object.keys(changes).forEach(function (k) { st[k] = changes[k]; });
      st.index = 0;
      save("pop-picker", { cap: st.cap, focus: st.focus });
      sync();
      render();
    }

    timeBtns.forEach(function (b) {
      b.addEventListener("click", function () { choose({ cap: +b.getAttribute("data-pick-time") }); });
    });
    focusBtns.forEach(function (b) {
      b.addEventListener("click", function () { choose({ focus: b.getAttribute("data-pick-focus") }); });
    });
    out.addEventListener("click", function (e) {
      var next = e.target.closest("[data-pick-next]");
      var alt = e.target.closest("[data-pick-alt]");
      var jump = e.target.closest("[data-pick-jump]");
      var benchBtn = e.target.closest("[data-pick-bench]");
      if (next) {
        st.index += 1;
        render();
      } else if (alt) {
        st.index = +alt.getAttribute("data-pick-alt");
        render();
      } else if (benchBtn) {
        var unitId = benchBtn.getAttribute("data-pick-bench") || "";
        if (typeof root.__loadBenchUnit === "function") {
          root.__loadBenchUnit(unitId, true);
        } else if (typeof location !== "undefined") {
          location.href = "tools.html" + (unitId ? "?unit=" + encodeURIComponent(unitId) : "") + "#forge-coach";
        }
      } else if (jump && jumpToArmy(jump.getAttribute("data-pick-jump"), jump.getAttribute("data-pick-unit"))) {
        e.preventDefault();
      }
    });
    sync();
    render();
  }

  // ------------------------------------------------------------ build plan page

  function initPlan() {
    var d = readJSON("plan-data");
    if (!d) return;
    var deadlines = { target: new Date(parseDate(d.target).getTime() + DAY_MS) };
    if (d.event) deadlines.event = parseDate(d.event);

    function tickClock() {
      var now = new Date();
      Object.keys(deadlines).forEach(function (k) {
        var c = countdownParts(deadlines[k], now);
        setAll('[data-cd-days="' + k + '"]', String(c.days));
        setAll('[data-cd-clock="' + k + '"]', c.done
          ? (k === "event" ? "It's here. Have a great event!" : "Finish line reached")
          : round1(c.days / 7) + " weeks \u00b7 " + pad(c.hours) + "h " + pad(c.minutes) + "m " + pad(c.seconds) + "s");
      });
    }
    tickClock();
    setInterval(tickClock, 1000);

    var now = new Date();
    var p = pace(d.modelsLeft, d.minutesLeft, d.target, now);
    setAll('[data-pace="models"]', p.modelsPerWeek === null ? "\u2014" : p.modelsPerWeek.toFixed(1));
    setAll('[data-pace="hours"]', p.hoursPerWeek === null ? "\u2014" : p.hoursPerWeek.toFixed(1));

    var verdict = document.querySelector("[data-pace-verdict]");
    if (verdict) {
      var cap = d.capacityHours;
      var cls = "good";
      var text;
      if (!d.modelsLeft) text = "Everything is painted. Enjoy the event!";
      else if (p.days <= 0) { cls = "bad"; text = "Finish-by date has passed: use the buffer week"; }
      else if (cap && p.hoursPerWeek <= cap) text = "On pace: the plan's " + cap + " h a week covers it";
      else if (cap && p.hoursPerWeek <= cap * 1.5) { cls = "warn"; text = "A little above the plan's " + cap + " h a week: add a short session now and then"; }
      else if (cap) { cls = "bad"; text = "Behind: about " + p.hoursPerWeek + " h a week needed against " + cap + " planned"; }
      else { cls = p.hoursPerWeek <= 3 ? "good" : p.hoursPerWeek <= 6 ? "warn" : "bad"; text = "About " + p.hoursPerWeek + " h of hobby a week"; }
      verdict.className = "cd-verdict " + cls;
      verdict.textContent = text;
      verdict.hidden = false;
    }

    var today = isoDate(startOfDay(now));
    var current = (d.weeks || []).filter(function (w) { return w.start <= today && today <= w.end; })[0];
    var weekEl = document.querySelector("[data-this-week]");
    if (weekEl && current) {
      weekEl.innerHTML = "<strong>This week (" + niceDate(current.start) + "):</strong> " + esc(current.text) +
        (current.doneBy ? " \u2192 " + esc(current.doneBy) : "");
      weekEl.hidden = false;
    }

    var ticks = load(d.storageKey) || {};
    var boxes = [].slice.call(document.querySelectorAll("input[data-plan-tick]"));
    function paintTicks() {
      var w = 0, wt = 0, c = 0, ct = 0;
      boxes.forEach(function (b) {
        var key = b.getAttribute("data-plan-tick");
        var on = !!ticks[key];
        b.checked = on;
        var row = b.closest("tr, li");
        if (row) row.classList.toggle("is-ticked", on);
        if (key.charAt(0) === "w") { wt++; if (on) w++; } else { ct++; if (on) c++; }
      });
      setAll("[data-tick-summary]", w + " of " + wt + " weeks ticked" + (ct ? " \u00b7 " + c + " of " + ct + " checkpoints" : ""));
    }
    boxes.forEach(function (b) {
      b.addEventListener("change", function () {
        var key = b.getAttribute("data-plan-tick");
        if (b.checked) ticks[key] = isoDate(new Date());
        else delete ticks[key];
        save(d.storageKey, ticks);
        paintTicks();
      });
    });
    paintTicks();
  }

  // ------------------------------------------------------------ priority cards

  function initPrioCountdowns() {
    var now = new Date();
    document.querySelectorAll(".prio-countdown[data-event-date]").forEach(function (el) {
      var label = el.getAttribute("data-event-label");
      var left = +el.getAttribute("data-models-left");
      var target = el.getAttribute("data-target-date");
      var ev = countdownParts(parseDate(el.getAttribute("data-event-date")), now);
      var p = pace(left, +el.getAttribute("data-minutes-left"), target, now);
      var bits = [ev.done ? esc(label) + " is here" : "<b>" + ev.days + "</b> " + plural(ev.days, "day") + " to " + esc(label)];
      if (left && p.modelsPerWeek !== null) bits.push("<b>" + p.modelsPerWeek + "</b> models a week to finish by " + niceDate(target));
      var key = el.getAttribute("data-plan-key");
      if (key) {
        var t = load(key) || {};
        var n = Object.keys(t).filter(function (k) { return k.charAt(0) === "w"; }).length;
        bits.push("<b>" + n + "/" + el.getAttribute("data-plan-weeks") + "</b> weeks ticked");
      }
      var txt = el.querySelector(".pc-text");
      if (txt) txt.innerHTML = bits.join(" \u00b7 ");
    });
  }

  // ------------------------------------------------------------ Collection Timeline

  function initTimeline() {
    var svg = document.querySelector(".timeline-svg");
    if (!svg) return;
    var snaps = readJSON("timeline-data") || [];
    var readout = document.getElementById("timeline-readout");
    var modeBtns = [].slice.call(document.querySelectorAll("[data-tl-mode]"));
    modeBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        svg.setAttribute("data-mode", btn.getAttribute("data-tl-mode"));
        modeBtns.forEach(function (b) { b.setAttribute("aria-pressed", b === btn ? "true" : "false"); });
      });
    });
    function show(col) {
      var s = snaps[+col.getAttribute("data-i")];
      if (!s || !readout) return;
      svg.querySelectorAll(".tl-col.is-active").forEach(function (c) { c.classList.remove("is-active"); });
      col.classList.add("is-active");
      var parts = ["Painted", "Primed", "Built", "Unbuilt", "Not set"].filter(function (k) { return s.counts[k]; })
        .map(function (k) { return s.counts[k] + " " + k.toLowerCase(); });
      var pct = s.total ? Math.round((100 * (s.counts.Painted || 0)) / s.total) : 0;
      readout.textContent = s.when + (s.rev ? " \u00b7 " + s.rev : "") + " \u00b7 " + s.subject + " \u2014 " +
        s.total + " models (" + pct + "% painted): " + parts.join(", ");
    }
    svg.querySelectorAll(".tl-col").forEach(function (col) {
      ["mouseenter", "focus", "click"].forEach(function (ev) {
        col.addEventListener(ev, function () { show(col); });
      });
    });
  }

  // ------------------------------------------------------------ Interactive Hobby Bench

  var WHEEL_PALETTE = [
    "#8f4124", "#273545", "#a36c26", "#2c463c",
    "#6b2b30", "#3a344c", "#8c5723", "#253e4a",
    "#7c3426", "#314232", "#99652c", "#342d40"
  ];

  function filterWheelUnits(units, filterKey) {
    var list = units || [];
    if (filterKey === "priority") {
      return list.filter(function (u) { return !!u.prio; });
    }
    if (filterKey && filterKey.indexOf("plan:") === 0) {
      var planName = filterKey.slice(5);
      return list.filter(function (u) { return u.plan === planName; });
    }
    if (filterKey === "fyrd") {
      return list.filter(function (u) {
        return u.spearhead === "Magmic Fyrd" || u.plan === "magmic-fyrd";
      });
    }
    if (filterKey === "quick") {
      return list.filter(function (u) { return u.models <= 3; });
    }
    if (filterKey === "ready") {
      return list.filter(function (u) { return u.state === "Built" || u.state === "Primed"; });
    }
    return list.slice();
  }

  function formatTimer(totalSeconds) {
    var s = Math.max(0, Math.round(totalSeconds));
    var mins = Math.floor(s / 60);
    var secs = s % 60;
    return pad(mins) + ":" + pad(secs);
  }

  function prevDay(d) {
    return new Date(d.getFullYear(), d.getMonth(), d.getDate() - 1);
  }

  function computeStreak(sessions, now) {
    if (!sessions || !sessions.length) return 0;
    var days = {};
    sessions.forEach(function (entry) {
      if (entry && entry.date) days[entry.date] = true;
    });
    var today = startOfDay(now || new Date());
    var cursor = today;
    if (!days[isoDate(cursor)]) {
      cursor = prevDay(today);
      if (!days[isoDate(cursor)]) return 0;
    }
    var streak = 0;
    while (days[isoDate(cursor)]) {
      streak += 1;
      cursor = prevDay(cursor);
    }
    return streak;
  }

  function createForgeAudio() {
    var ctx = null;
    var enabled = false;

    function ensure() {
      if (!enabled) return null;
      try {
        var Ctor = root.AudioContext || root.webkitAudioContext;
        if (!Ctor) return null;
        if (!ctx) ctx = new Ctor();
        if ((ctx.state === "suspended" || ctx.state === "interrupted") && typeof ctx.resume === "function") {
          var p = ctx.resume();
          if (p && typeof p.catch === "function") p.catch(function () {});
        }
        return ctx;
      } catch (e) {
        return null;
      }
    }

    return {
      isEnabled: function () { return enabled; },
      toggle: function () {
        enabled = !enabled;
        if (enabled) ensure();
        return enabled;
      },
      playTick: function () {
        var c = ensure();
        if (!c) return;
        try {
          var t = c.currentTime;
          var osc = c.createOscillator();
          var g = c.createGain();
          osc.type = "triangle";
          osc.frequency.setValueAtTime(920, t);
          osc.frequency.exponentialRampToValueAtTime(280, t + 0.025);
          g.gain.setValueAtTime(0.08, t);
          g.gain.exponentialRampToValueAtTime(0.001, t + 0.028);
          osc.connect(g);
          g.connect(c.destination);
          osc.onended = function () { try { osc.disconnect(); g.disconnect(); } catch (e) {} };
          osc.start(t);
          osc.stop(t + 0.03);
        } catch (e) {}
      },
      playWin: function () {
        var c = ensure();
        if (!c) return;
        try {
          var notes = [523.25, 659.25, 783.99];
          notes.forEach(function (freq, idx) {
            var t = c.currentTime + idx * 0.07;
            var osc = c.createOscillator();
            var g = c.createGain();
            osc.type = "triangle";
            osc.frequency.setValueAtTime(freq, t);
            g.gain.setValueAtTime(0.09, t);
            g.gain.exponentialRampToValueAtTime(0.001, t + 0.42);
            osc.connect(g);
            g.connect(c.destination);
            osc.onended = function () { try { osc.disconnect(); g.disconnect(); } catch (e) {} };
            osc.start(t);
            osc.stop(t + 0.45);
          });
        } catch (e) {}
      },
      playChime: function () {
        var c = ensure();
        if (!c) return;
        try {
          var tones = [440, 659.25, 880];
          tones.forEach(function (freq, idx) {
            var t = c.currentTime + idx * 0.05;
            var osc = c.createOscillator();
            var g = c.createGain();
            osc.type = "sine";
            osc.frequency.setValueAtTime(freq, t);
            g.gain.setValueAtTime(0.1 / (idx + 1), t);
            g.gain.exponentialRampToValueAtTime(0.0008, t + 1.1);
            osc.connect(g);
            g.connect(c.destination);
            osc.onended = function () { try { osc.disconnect(); g.disconnect(); } catch (e) {} };
            osc.start(t);
            osc.stop(t + 1.15);
          });
        } catch (e) {}
      }
    };
  }

  function copyText(text, onDone) {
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

  function initRecipes() {
    var allBoxes = [].slice.call(document.querySelectorAll("input[data-recipe-step]"));
    var copyBtns = [].slice.call(document.querySelectorAll("[data-copy-recipe]"));
    var tabBtns = [].slice.call(document.querySelectorAll("[data-recipe-tab]"));
    if (!allBoxes.length && !copyBtns.length && !tabBtns.length) return;

    var checked = load("pop-bench-recipes") || {};

    function syncRecipeState() {
      var countsByRecipe = {};
      allBoxes.forEach(function (box) {
        var key = box.getAttribute("data-recipe-step");
        var on = !!checked[key];
        box.checked = on;
        var li = box.closest(".rc-step");
        if (li) li.classList.toggle("is-checked", on);
      });
      document.querySelectorAll(".recipe-card[data-recipe-id]").forEach(function (card) {
        var rid = card.getAttribute("data-recipe-id");
        var boxes = card.querySelectorAll("input[data-recipe-step]");
        var done = 0;
        boxes.forEach(function (b) { if (b.checked) done += 1; });
        countsByRecipe[rid] = done + "/" + boxes.length;
        var prog = card.querySelector("[data-recipe-progress]");
        if (prog) prog.textContent = done + "/" + boxes.length + " steps";
      });
    }

    allBoxes.forEach(function (box) {
      box.addEventListener("change", function () {
        var key = box.getAttribute("data-recipe-step");
        if (box.checked) checked[key] = 1;
        else delete checked[key];
        save("pop-bench-recipes", checked);
        syncRecipeState();
      });
    });

    copyBtns.forEach(function (btn) {
      var orig = btn.textContent;
      var resetTimer = null;
      btn.addEventListener("click", function () {
        var payload = btn.getAttribute("data-copy-recipe") || "";
        copyText(payload, function (ok) {
          if (resetTimer) clearTimeout(resetTimer);
          btn.textContent = ok ? "\u2713 Copied Paint List" : "Copy failed";
          resetTimer = setTimeout(function () {
            btn.textContent = orig;
            resetTimer = null;
          }, 1800);
        });
      });
    });

    if (tabBtns.length) {
      var benchWrap = document.getElementById("bench-recipes");
      function applyRecipeTab(armyKey) {
        tabBtns.forEach(function (b) {
          b.setAttribute("aria-pressed", b.getAttribute("data-recipe-tab") === armyKey ? "true" : "false");
        });
        if (!benchWrap) return;
        benchWrap.querySelectorAll(".recipe-card[data-recipe-army]").forEach(function (card) {
          var match = armyKey === "all" || card.getAttribute("data-recipe-army") === armyKey;
          card.hidden = !match;
        });
      }
      var initialTab = "all";
      tabBtns.forEach(function (b) {
        if (b.getAttribute("aria-pressed") === "true") initialTab = b.getAttribute("data-recipe-tab");
        b.addEventListener("click", function () {
          applyRecipeTab(b.getAttribute("data-recipe-tab"));
        });
      });
      applyRecipeTab(initialTab);
      document.addEventListener("pop:select-recipe-army", function (e) {
        var armyId = e && e.detail && e.detail.armyId;
        if (!armyId) return;
        var hasTab = tabBtns.some(function (b) { return b.getAttribute("data-recipe-tab") === armyId; });
        applyRecipeTab(hasTab ? armyId : "all");
      });
    }

    syncRecipeState();
  }

  function emitBenchEvent(name, detail) {
    if (typeof document === "undefined" || typeof CustomEvent !== "function") return;
    try {
      document.dispatchEvent(new CustomEvent(name, { detail: detail || {} }));
    } catch (e) {}
  }

  function resolveToolsTab(hashStr, searchStr, isMobile) {
    var cleanHash = String(hashStr || "").replace(/^#/, "").trim().toLowerCase();
    if (cleanHash === "hobby-bench" || cleanHash === "tool-hobby-bench") return "hobby-bench";
    if (cleanHash === "forge-coach") return "forge-coach";
    if (cleanHash === "paint-studio" || cleanHash === "bench-recipes" || cleanHash === "rack-studio") {
      return "paint-studio";
    }
    if (cleanHash === "all-tools" || cleanHash === "all") return "all";
    var qs = String(searchStr || "").replace(/^\?/, "");
    if (qs && /(?:^|&)unit=[^&]+/.test(qs)) return "forge-coach";
    return isMobile ? "hobby-bench" : "all";
  }

  function readUnitQueryParam() {
    if (typeof location === "undefined" || !location.search) return "";
    try {
      var params = new URLSearchParams(location.search);
      return params.get("unit") || "";
    } catch (e) {
      return "";
    }
  }

  function initNavToolsMenu() {
    var menu = document.getElementById("nav-tools-menu");
    if (!menu) return;
    document.addEventListener("click", function (e) {
      if (!menu.open) return;
      if (!menu.contains(e.target)) {
        menu.open = false;
      } else if (e.target && e.target.closest && e.target.closest(".nav-tool-item")) {
        menu.open = false;
      }
    });
    document.addEventListener("keydown", function (e) {
      if ((e.key === "Escape" || e.keyCode === 27) && menu.open) {
        menu.open = false;
      }
    });
  }

  function initBench() {
    var data = readJSON("bench-data");
    var benchEl = document.getElementById("hobby-bench");
    if (!data || !benchEl) return;
    var benchUnits = (data.units && data.units.length)
      ? data.units
      : (data.unitsRef ? ((readJSON(data.unitsRef) || {}).units || []) : []);
    if (!benchUnits.length) return;

    var audio = createForgeAudio();
    var soundBtn = document.getElementById("wheel-sound-btn");
    if (soundBtn) {
      soundBtn.addEventListener("click", function () {
        var on = audio.toggle();
        soundBtn.setAttribute("aria-pressed", on ? "true" : "false");
        soundBtn.textContent = on ? "🔊 Sound On" : "🔇 Sound Off";
        if (on) audio.playTick();
      });
    }

    // ---- Forge Session Timer & 8-Stage Batch Pipeline ----
    var unitSelect = document.getElementById("forge-unit-select");
    var customInput = document.getElementById("forge-custom-min");
    var ringProg = document.getElementById("forge-ring-progress");
    var ringWrap = ringProg ? ringProg.closest(".forge-ring-wrap") : null;
    var timeDisplay = document.getElementById("forge-time-display");
    var unitLabel = document.getElementById("forge-unit-label");
    var startBtn = document.getElementById("forge-start-btn");
    var resetBtn = document.getElementById("forge-reset-btn");
    var completeBtn = document.getElementById("forge-complete-btn");
    var pipeList = document.getElementById("forge-pipeline-list");
    var pipeProg = document.getElementById("forge-pipeline-progress");
    var streakBadge = document.getElementById("forge-streak-badge");
    var totalMinsEl = document.getElementById("forge-total-mins");
    var totalSessionsEl = document.getElementById("forge-total-sessions");
    var logList = document.getElementById("forge-log-list");
    var logResetBtn = document.getElementById("forge-log-reset");
    var presetBtns = [].slice.call(benchEl.querySelectorAll("[data-forge-preset]"));

    var CIRC = 2 * Math.PI * 76;
    var unitMap = {};
    benchUnits.forEach(function (u) { unitMap[u.id] = u; });

    var timer = {
      durationSec: 30 * 60,
      remainingSec: 30 * 60,
      running: false,
      endAt: 0,
      intervalId: null
    };

    var pipelineStore = load("pop-bench-pipeline") || {};
    var logStore = load("pop-bench-log");
    if (!Array.isArray(logStore)) logStore = [];

    function currentUnit() {
      var id = unitSelect ? unitSelect.value : "";
      return unitMap[id] || benchUnits[0];
    }

    function updateRingUI() {
      if (timeDisplay) timeDisplay.textContent = formatTimer(timer.remainingSec);
      if (ringProg) {
        var frac = timer.durationSec > 0 ? Math.max(0, Math.min(1, timer.remainingSec / timer.durationSec)) : 0;
        ringProg.style.strokeDasharray = CIRC.toFixed(2);
        ringProg.style.strokeDashoffset = timer.remainingSec <= 0 ? "0" : (CIRC * (1 - frac)).toFixed(2);
      }
      if (ringWrap) {
        ringWrap.classList.toggle("is-running", timer.running);
        ringWrap.classList.toggle("is-done", timer.remainingSec <= 0);
      }
      if (unitLabel) {
        var u = currentUnit();
        unitLabel.textContent = u ? u.unit : "Ready to forge";
      }
      if (startBtn) {
        startBtn.textContent = timer.running ? "\u23f8 Pause Session" : (timer.remainingSec < timer.durationSec && timer.remainingSec > 0 ? "\u25b6 Resume Session" : "\u25b6 Start Session");
      }
    }

    function stopTimer() {
      timer.running = false;
      if (timer.intervalId) {
        clearInterval(timer.intervalId);
        timer.intervalId = null;
      }
      updateRingUI();
    }

    function setDurationMinutes(mins) {
      var raw = typeof mins === "string" ? mins.trim() : mins;
      var parsed = raw === "" || raw === null || raw === undefined ? NaN : Number(raw);
      var clamped = isFinite(parsed) ? Math.max(1, Math.min(180, Math.round(parsed))) : 30;
      stopTimer();
      timer.durationSec = clamped * 60;
      timer.remainingSec = clamped * 60;
      if (customInput) customInput.value = String(clamped);
      presetBtns.forEach(function (b) {
        b.setAttribute("aria-pressed", +b.getAttribute("data-forge-preset") === clamped ? "true" : "false");
      });
      updateRingUI();
    }

    function renderLogUI() {
      var totalMins = 0;
      logStore.forEach(function (s) { totalMins += (+s.minutes || 0); });
      var streak = computeStreak(logStore, new Date());
      if (streakBadge) {
        streakBadge.textContent = streak > 0
          ? "🔥 " + streak + "-day streak"
          : "🔥 Ready to ignite";
      }
      if (totalMinsEl) {
        totalMinsEl.textContent = totalMins >= 60
          ? Math.floor(totalMins / 60) + "h " + (totalMins % 60) + "m"
          : totalMins + " min";
      }
      if (totalSessionsEl) totalSessionsEl.textContent = String(logStore.length);
      if (logList) {
        var recent = logStore.slice(-5).reverse();
        logList.innerHTML = recent.map(function (s) {
          return '<li class="forge-log-item"><span><strong>' + esc(s.unit) + "</strong> \u00b7 " + esc(s.army) +
            '</span><span class="forge-log-meta">' + esc(s.minutes + "m \u00b7 " + niceDate(s.date)) + "</span></li>";
        }).join("");
      }
    }

    function logSession(minutesOverride) {
      var u = currentUnit();
      var mins = minutesOverride || Math.max(1, Math.round(timer.durationSec / 60));
      logStore.push({
        unitId: u ? u.id : "",
        unit: u ? u.unit : "Hobby Session",
        army: u ? u.army : "",
        minutes: mins,
        date: isoDate(new Date())
      });
      if (logStore.length > 100) logStore = logStore.slice(-100);
      save("pop-bench-log", logStore);
      renderLogUI();
      emitBenchEvent("pop:forge-session-logged", { unit: u, minutes: mins });
    }

    function startTimer() {
      if (timer.running) return;
      if (timer.remainingSec <= 0) timer.remainingSec = timer.durationSec;
      timer.running = true;
      timer.endAt = Date.now() + timer.remainingSec * 1000;
      updateRingUI();
      timer.intervalId = setInterval(function () {
        var left = Math.ceil((timer.endAt - Date.now()) / 1000);
        if (left <= 0) {
          timer.remainingSec = 0;
          stopTimer();
          audio.playChime();
          logSession(Math.max(1, Math.round(timer.durationSec / 60)));
          return;
        }
        timer.remainingSec = left;
        updateRingUI();
      }, 250);
    }

    function renderPipelineUI() {
      if (!pipeList) return;
      var u = currentUnit();
      var key = u ? u.id : "";
      var unitChecks = pipelineStore[key] || {};
      var boxes = [].slice.call(pipeList.querySelectorAll("input[data-pipeline-step]"));
      var done = 0;
      boxes.forEach(function (box) {
        var step = box.getAttribute("data-pipeline-step");
        var on = !!unitChecks[step];
        box.checked = on;
        if (on) done += 1;
        var li = box.closest(".pipe-item");
        if (li) li.classList.toggle("is-done", on);
      });
      if (pipeProg) pipeProg.textContent = done + " / " + boxes.length + " stages";
    }

    if (pipeList) {
      pipeList.addEventListener("change", function (e) {
        var box = e.target.closest("input[data-pipeline-step]");
        if (!box) return;
        var u = currentUnit();
        if (!u) return;
        var step = box.getAttribute("data-pipeline-step");
        pipelineStore[u.id] = pipelineStore[u.id] || {};
        if (box.checked) pipelineStore[u.id][step] = 1;
        else delete pipelineStore[u.id][step];
        save("pop-bench-pipeline", pipelineStore);
        renderPipelineUI();
      });
    }

    if (unitSelect) {
      unitSelect.addEventListener("change", function () {
        updateRingUI();
        renderPipelineUI();
        emitBenchEvent("pop:bench-unit-change", { unit: currentUnit() });
      });
    }

    presetBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        setDurationMinutes(+btn.getAttribute("data-forge-preset"));
      });
    });

    if (customInput) {
      customInput.addEventListener("change", function () {
        setDurationMinutes(customInput.value);
      });
    }

    if (startBtn) {
      startBtn.addEventListener("click", function () {
        if (timer.running) stopTimer();
        else startTimer();
      });
    }

    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        stopTimer();
        timer.remainingSec = timer.durationSec;
        updateRingUI();
      });
    }

    if (completeBtn) {
      completeBtn.addEventListener("click", function () {
        var elapsedMin = Math.round((timer.durationSec - timer.remainingSec) / 60);
        var minsToLog = elapsedMin >= 1 ? elapsedMin : Math.max(1, Math.round(timer.durationSec / 60));
        stopTimer();
        timer.remainingSec = timer.durationSec;
        audio.playChime();
        logSession(minsToLog);
        updateRingUI();
      });
    }

    if (logResetBtn) {
      var confirmReset = false;
      var confirmTimer = null;
      logResetBtn.addEventListener("click", function () {
        if (!confirmReset) {
          confirmReset = true;
          logResetBtn.textContent = "Confirm Reset?";
          confirmTimer = setTimeout(function () {
            confirmReset = false;
            logResetBtn.textContent = "Reset Log";
          }, 4000);
          return;
        }
        if (confirmTimer) clearTimeout(confirmTimer);
        confirmReset = false;
        logResetBtn.textContent = "Reset Log";
        logStore = [];
        save("pop-bench-log", logStore);
        renderLogUI();
      });
    }

    function loadUnitIntoForge(unitId, shouldScroll) {
      if (unitSelect && unitMap[unitId]) {
        unitSelect.value = unitId;
        updateRingUI();
        renderPipelineUI();
        emitBenchEvent("pop:bench-unit-change", { unit: unitMap[unitId] });
      }
      if (typeof activateToolTab === "function" && activeToolTab === "hobby-bench") {
        activateToolTab("forge-coach", true);
      }
      if (shouldScroll) {
        var card = benchEl.querySelector(".forge-card");
        if (card && typeof card.scrollIntoView === "function") {
          card.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }
    }
    root.__loadBenchUnit = loadUnitIntoForge;

    // ---- Tools Page Tab Switcher (Hobby Bench / Forge Session Coach / Paint Recipe Studio) ----
    var tabBar = document.getElementById("tools-tabbar");
    var isTabbedTools = benchEl.getAttribute("data-tools-tabbed") === "1" && !!tabBar;
    var activeToolTab = "all";
    var toolTabBtns = isTabbedTools ? [].slice.call(tabBar.querySelectorAll("[data-tool-tab]")) : [];
    var toolSections = isTabbedTools ? [].slice.call(benchEl.querySelectorAll("[data-tool-section]")) : [];
    var benchGridEl = benchEl.querySelector(".bench-grid");
    var TOOL_HASH_MAP = {
      "hobby-bench": "#hobby-bench",
      "forge-coach": "#forge-coach",
      "paint-studio": "#paint-studio",
      "all": "#all-tools"
    };

    function activateToolTab(tabKey, updateHash) {
      if (!isTabbedTools) return;
      var valid = TOOL_HASH_MAP[tabKey] ? tabKey : "all";
      activeToolTab = valid;
      toolTabBtns.forEach(function (btn) {
        var on = btn.getAttribute("data-tool-tab") === valid;
        btn.setAttribute("aria-selected", on ? "true" : "false");
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      });
      var showWheel = valid === "all" || valid === "hobby-bench";
      var showForge = valid === "all" || valid === "forge-coach";
      var showPaint = valid === "all" || valid === "paint-studio";
      toolSections.forEach(function (sec) {
        var key = sec.getAttribute("data-tool-section");
        if (key === "hobby-bench") sec.hidden = !showWheel;
        else if (key === "forge-coach") sec.hidden = !showForge;
        else if (key === "paint-studio") sec.hidden = !showPaint;
      });
      if (benchGridEl) {
        benchGridEl.hidden = !showWheel && !showForge;
        benchGridEl.classList.toggle("bench-grid-single", (showWheel && !showForge) || (!showWheel && showForge));
      }
      benchEl.setAttribute("data-active-tool", valid);
      if (showWheel && typeof drawWheel === "function") {
        drawWheel();
      }
      if (updateHash && typeof history !== "undefined" && typeof history.replaceState === "function" &&
          typeof location !== "undefined" && String(location.hash || "").indexOf("#pop-sync=") !== 0) {
        try {
          history.replaceState(null, "", location.pathname + location.search + TOOL_HASH_MAP[valid]);
        } catch (e) {}
      }
    }

    if (isTabbedTools) {
      toolTabBtns.forEach(function (btn) {
        btn.addEventListener("click", function () {
          activateToolTab(btn.getAttribute("data-tool-tab"), true);
        });
      });
      if (typeof root.addEventListener === "function") {
        root.addEventListener("hashchange", function () {
          if (typeof location === "undefined" || String(location.hash || "").indexOf("#pop-sync=") === 0) return;
          var nextTab = resolveToolsTab(location.hash, location.search, root.innerWidth <= 780);
          activateToolTab(nextTab, false);
        });
      }
    }

    // ---- Spin the Pile Canvas 2D Prize Wheel ----
    var canvas = document.getElementById("wheel-canvas");
    var spinBtn = document.getElementById("wheel-spin-btn");
    var shuffleBtn = document.getElementById("wheel-shuffle-btn");
    var poolMeta = document.getElementById("wheel-pool-meta");
    var resultEl = document.getElementById("wheel-result");
    var filterBtns = [].slice.call(benchEl.querySelectorAll("[data-wheel-filter]"));

    var wheel = {
      filter: data.defaultFilter || "all",
      pool: [],
      slices: [],
      angle: 0,
      spinning: false,
      pointerDeflect: 0,
      sparks: [],
      lastSliceIndex: -1,
      rafId: null
    };

    function pickSlices(pool, shuffle) {
      var copy = pool.slice();
      if (shuffle) {
        for (var i = copy.length - 1; i > 0; i--) {
          var j = Math.floor(Math.random() * (i + 1));
          var tmp = copy[i];
          copy[i] = copy[j];
          copy[j] = tmp;
        }
      }
      return copy.slice(0, 12);
    }

    function stopWheelAnim() {
      if (wheel.rafId && root.cancelAnimationFrame) root.cancelAnimationFrame(wheel.rafId);
      wheel.rafId = null;
      wheel.sparks = [];
    }

    function syncWheelControls() {
      if (spinBtn) spinBtn.disabled = wheel.spinning || wheel.slices.length === 0;
      if (shuffleBtn) shuffleBtn.disabled = wheel.spinning || wheel.pool.length <= 1;
      filterBtns.forEach(function (b) { b.disabled = wheel.spinning; });
    }

    function setWheelFilter(key, shuffle) {
      stopWheelAnim();
      wheel.filter = key;
      wheel.pool = filterWheelUnits(benchUnits, key);
      wheel.slices = pickSlices(wheel.pool, !!shuffle);
      filterBtns.forEach(function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-wheel-filter") === key ? "true" : "false");
      });
      if (poolMeta) {
        if (!wheel.pool.length) {
          poolMeta.textContent = "No unfinished units match this filter.";
        } else if (wheel.pool.length > wheel.slices.length) {
          poolMeta.textContent = "Showing " + wheel.slices.length + " of " + wheel.pool.length + " units \u00b7 tap Shuffle Slices for a fresh set";
        } else {
          poolMeta.textContent = wheel.slices.length + " " + plural(wheel.slices.length, "unit") + " loaded on the wheel";
        }
      }
      syncWheelControls();
      drawWheel();
    }

    function currentSliceIndex() {
      var n = wheel.slices.length;
      if (!n) return -1;
      var step = (Math.PI * 2) / n;
      // Top pointer is at -PI/2 (270 deg).
      var norm = ((-Math.PI / 2 - wheel.angle) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2);
      return Math.floor(norm / step) % n;
    }

    function drawWheel() {
      if (!canvas || !canvas.getContext) return;
      var ctx = canvas.getContext("2d");
      if (!ctx) return;
      var dpr = root.devicePixelRatio || 1;
      var size = 340;
      var canvasPx = Math.round(size * dpr);
      if (canvas.width !== canvasPx || canvas.height !== canvasPx) {
        canvas.width = canvasPx;
        canvas.height = canvasPx;
      }
      ctx.save();
      ctx.scale(canvasPx / size, canvasPx / size);
      ctx.clearRect(0, 0, size, size);

      var cx = size / 2;
      var cy = size / 2 + 6;
      var r = 144;

      // Outer forge glow & brass rim
      ctx.beginPath();
      ctx.arc(cx, cy, r + 9, 0, Math.PI * 2);
      ctx.fillStyle = "#181410";
      ctx.fill();
      ctx.lineWidth = 4;
      ctx.strokeStyle = "#cfa65a";
      ctx.stroke();

      var n = wheel.slices.length;
      if (!n) {
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.fillStyle = "#1a1e24";
        ctx.fill();
        ctx.fillStyle = "#b9b3a7";
        ctx.font = "600 14px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("No units in this filter", cx, cy);
        ctx.restore();
        return;
      }

      var step = (Math.PI * 2) / n;
      for (var i = 0; i < n; i++) {
        var a0 = wheel.angle + i * step;
        var a1 = a0 + step;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.arc(cx, cy, r, a0, a1);
        ctx.closePath();
        ctx.fillStyle = WHEEL_PALETTE[i % WHEEL_PALETTE.length];
        ctx.fill();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = "rgba(241, 236, 227, 0.22)";
        ctx.stroke();

        // Slice label
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(a0 + step / 2);
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        ctx.fillStyle = "#f7f1e6";
        ctx.font = n <= 6 ? "600 12px system-ui, sans-serif" : "600 10.5px system-ui, sans-serif";
        var maxLabelW = r - 44;
        var lbl = wheel.slices[i].unit;
        if (ctx.measureText(lbl).width > maxLabelW) {
          while (lbl.length > 1 && ctx.measureText(lbl + "\u2026").width > maxLabelW) {
            lbl = lbl.slice(0, -1);
          }
          lbl = lbl + "\u2026";
        }
        ctx.fillText(lbl, r - 14, 0, maxLabelW);
        ctx.restore();

        // Brass peg on rim
        var px = cx + Math.cos(a0) * (r + 3);
        var py = cy + Math.sin(a0) * (r + 3);
        ctx.beginPath();
        ctx.arc(px, py, 3, 0, Math.PI * 2);
        ctx.fillStyle = "#f0cb7e";
        ctx.fill();
      }

      // Center forge hub
      ctx.beginPath();
      ctx.arc(cx, cy, 24, 0, Math.PI * 2);
      ctx.fillStyle = "#141210";
      ctx.fill();
      ctx.lineWidth = 3;
      ctx.strokeStyle = "#e09643";
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(cx, cy, 7, 0, Math.PI * 2);
      ctx.fillStyle = "#f0cb7e";
      ctx.fill();

      // Top brass pointer with slight peg deflection
      ctx.save();
      ctx.translate(cx, cy - r - 12);
      ctx.rotate(wheel.pointerDeflect);
      ctx.beginPath();
      ctx.moveTo(0, 24);
      ctx.lineTo(-10, -4);
      ctx.lineTo(10, -4);
      ctx.closePath();
      ctx.fillStyle = "#f0cb7e";
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = "#3a220c";
      ctx.stroke();
      ctx.restore();

      // Celebratory ember sparks
      for (var k = 0; k < wheel.sparks.length; k++) {
        var sp = wheel.sparks[k];
        ctx.beginPath();
        ctx.arc(sp.x, sp.y, sp.size, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(" + sp.rgb + "," + Math.max(0, sp.alpha).toFixed(2) + ")";
        ctx.fill();
      }

      ctx.restore();
    }

    function spawnSparks() {
      wheel.sparks = [];
      var colors = ["245,168,86", "255,217,102", "224,104,47", "241,236,227"];
      for (var i = 0; i < 28; i++) {
        var ang = Math.random() * Math.PI * 2;
        var spd = 1.6 + Math.random() * 4.2;
        wheel.sparks.push({
          x: 170,
          y: 36,
          vx: Math.cos(ang) * spd,
          vy: Math.sin(ang) * spd - 1.2,
          size: 1.8 + Math.random() * 2.6,
          alpha: 1,
          rgb: colors[i % colors.length]
        });
      }
      function animateSparks() {
        var alive = false;
        wheel.sparks.forEach(function (sp) {
          sp.x += sp.vx;
          sp.y += sp.vy;
          sp.vy += 0.12;
          sp.alpha -= 0.025;
          if (sp.alpha > 0) alive = true;
        });
        drawWheel();
        if (alive) {
          wheel.rafId = root.requestAnimationFrame(animateSparks);
        } else {
          wheel.sparks = [];
          drawWheel();
        }
      }
      if (typeof root.requestAnimationFrame === "function") {
        wheel.rafId = root.requestAnimationFrame(animateSparks);
      }
    }

    function showWheelWinner(u) {
      if (!resultEl || !u) return;
      resultEl.classList.add("has-pick");
      resultEl.innerHTML =
        '<div class="wheel-pick-top"><div>' +
        '<div class="wheel-pick-army">' + esc(u.army + " \u00b7 " + u.system + (u.spearhead ? " \u00b7 " + u.spearhead : "")) + "</div>" +
        '<h4 class="wheel-pick-unit">' + esc(u.unit) + "</h4></div>" +
        '<span class="pick-step" style="--c:' + (STEP_COLOR[u.step] || "var(--accent)") + '">' + esc(u.step) + "</span></div>" +
        '<div class="wheel-pick-meta">' +
        "<span><b>" + u.models + "</b> " + plural(u.models, "model") + "</span>" +
        '<span class="state-pill" style="--c:' + ((data.states && data.states[u.state]) || "var(--accent)") + '">' + esc(u.state) + "</span>" +
        "<span>\u2248 " + duration(u.stepMin) + " next step</span></div>" +
        '<button type="button" class="bench-primary-btn" data-bench-load-unit="' + esc(u.id) + '">Start Painting This Unit \u2192</button>';
    }

    function spinWheel() {
      if (wheel.spinning || !wheel.slices.length) return;
      stopWheelAnim();
      wheel.spinning = true;
      syncWheelControls();
      var reduceMotion = root.matchMedia && root.matchMedia("(prefers-reduced-motion: reduce)").matches;
      var startAngle = wheel.angle;
      var extraSpins = 4 + Math.floor(Math.random() * 3);
      var targetDelta = extraSpins * Math.PI * 2 + Math.random() * Math.PI * 2;
      var totalDur = reduceMotion ? 10 : 3400;
      var startTime = Date.now();
      wheel.lastSliceIndex = currentSliceIndex();

      function finishSpin() {
        wheel.angle = startAngle + targetDelta;
        wheel.pointerDeflect = 0;
        wheel.spinning = false;
        syncWheelControls();
        var idx = currentSliceIndex();
        var winner = wheel.slices[idx];
        audio.playWin();
        drawWheel();
        if (!reduceMotion) spawnSparks();
        showWheelWinner(winner);
      }

      if (reduceMotion || typeof root.requestAnimationFrame !== "function") {
        finishSpin();
        return;
      }

      function frame() {
        var elapsed = Date.now() - startTime;
        var t = Math.min(1, elapsed / totalDur);
        // Smooth quintic ease-out deceleration
        var ease = 1 - Math.pow(1 - t, 5);
        wheel.angle = startAngle + targetDelta * ease;
        var idx = currentSliceIndex();
        if (idx !== wheel.lastSliceIndex) {
          wheel.lastSliceIndex = idx;
          wheel.pointerDeflect = -0.24;
          audio.playTick();
        } else {
          wheel.pointerDeflect *= 0.82;
        }
        drawWheel();
        if (t < 1) {
          wheel.rafId = root.requestAnimationFrame(frame);
        } else {
          finishSpin();
        }
      }
      wheel.rafId = root.requestAnimationFrame(frame);
    }

    filterBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (wheel.spinning) return;
        setWheelFilter(btn.getAttribute("data-wheel-filter"), false);
      });
    });

    if (spinBtn) spinBtn.addEventListener("click", spinWheel);
    if (shuffleBtn) {
      shuffleBtn.addEventListener("click", function () {
        if (wheel.spinning) return;
        setWheelFilter(wheel.filter, true);
      });
    }

    if (resultEl) {
      resultEl.addEventListener("click", function (e) {
        var btn = e.target.closest("[data-bench-load-unit]");
        if (btn) loadUnitIntoForge(btn.getAttribute("data-bench-load-unit"), true);
      });
    }

    // Initial render
    var initialUnitId = readUnitQueryParam();
    if (initialUnitId && unitSelect && unitMap[initialUnitId]) {
      unitSelect.value = initialUnitId;
    }
    setWheelFilter(wheel.filter, false);
    updateRingUI();
    renderPipelineUI();
    renderLogUI();
    if (isTabbedTools && typeof location !== "undefined") {
      var initialTab = resolveToolsTab(location.hash, location.search, (root.innerWidth || 1024) <= 780);
      activateToolTab(initialTab, false);
    }
    emitBenchEvent("pop:bench-unit-change", { unit: currentUnit() });
  }

  var api = {
    parseDate: parseDate,
    daysUntil: daysUntil,
    pace: pace,
    countdownParts: countdownParts,
    planContext: planContext,
    scoreUnit: scoreUnit,
    rank: rank,
    sessionPlan: sessionPlan,
    filterWheelUnits: filterWheelUnits,
    formatTimer: formatTimer,
    computeStreak: computeStreak,
    resolveToolsTab: resolveToolsTab,
    _helpers: {
      esc: esc,
      load: load,
      save: save,
      readJSON: readJSON,
      copyText: copyText,
      niceDate: niceDate,
      isoDate: isoDate,
      startOfDay: startOfDay,
      plural: plural
    }
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.PileOfPotential = api;

  if (typeof document !== "undefined") {
    initNavToolsMenu();
    initPicker();
    initPlan();
    initPrioCountdowns();
    initTimeline();
    initRecipes();
    initBench();
  }
})(typeof window !== "undefined" ? window : this);
