/* Warhammer Pile of Potential — Interactive Filtering, Live Stats & Navigation */
(function () {
  "use strict";

  var ALL_STATES = ["unbuilt", "built", "primed", "painted", "not-set"];
  var STATE_CSS = {
    unbuilt: "var(--state-unbuilt)",
    built: "var(--state-built)",
    primed: "var(--state-primed)",
    painted: "var(--state-painted)",
    "not-set": "var(--state-not-set)",
  };
  var STATE_LABELS = {
    unbuilt: "Unbuilt",
    built: "Built",
    primed: "Primed",
    painted: "Painted",
    "not-set": "Not set",
  };

  var body = document.body;
  var pageKind = body.dataset.page || "home"; // "home" or system slug
  var sections = Array.prototype.slice.call(document.querySelectorAll("section.army-section"));
  var systemDividers = Array.prototype.slice.call(document.querySelectorAll(".system-divider"));

  if (!sections.length) return;

  var st = {
    sys: "all",
    army: "all",
    state: "all",
    scope: "all", // "all" | "spearhead" | "extras"
    prio: "all",  // "all" | "only"
    owner: "show", // "show" | "hide"
    q: "",
  };

  var searchInput = document.getElementById("search-input");
  var searchClear = document.getElementById("search-clear");
  var showingEl = document.getElementById("showing-summary");
  var resetBtn = document.getElementById("reset-filters");
  var collapseAllBtn = document.getElementById("toggle-collapse-all");
  var globalEmptyEl = document.getElementById("global-empty");
  var filterShell = document.getElementById("filters");
  var mobileFilterToggle = document.getElementById("mobile-filter-toggle");
  var mobileFilterBadge = document.getElementById("mobile-filter-badge");
  var userTouchedCollapse = false;

  function emptyCounts() {
    var c = {};
    ALL_STATES.forEach(function (s) {
      c[s] = { units: 0, models: 0 };
    });
    return c;
  }

  function buildBarHTML(c) {
    var total = 0;
    ALL_STATES.forEach(function (s) {
      total += c[s].models;
    });
    if (!total) return "";
    return ALL_STATES.map(function (s) {
      var m = c[s].models;
      if (!m) return "";
      var pct = ((100 * m) / total).toFixed(2);
      return '<i style="--c:' + STATE_CSS[s] + ";width:" + pct + '%" title="' + STATE_LABELS[s] + ": " + m + ' models"></i>';
    }).join("");
  }

  function readHash() {
    var raw = location.hash ? location.hash.slice(1) : "";
    if (!raw || raw.indexOf("pop-sync=") === 0) return;
    // Support plain anchor like #aos-fyreslayers as well as key=val params
    if (raw.indexOf("=") === -1) {
      var target = document.getElementById(raw);
      if (target && target.classList.contains("army-section")) {
        st.army = target.dataset.army || "all";
      }
      return;
    }
    var h = new URLSearchParams(raw);
    st.sys = h.get("sys") || "all";
    st.army = h.get("army") || "all";
    st.state = h.get("state") || "all";
    st.scope = h.get("scope") || "all";
    st.prio = h.get("prio") || "all";
    st.owner = h.get("owner") || "show";
    st.q = h.get("q") || "";
    if (searchInput) searchInput.value = st.q;
  }

  function writeHash() {
    if (location.hash && location.hash.indexOf("#pop-sync=") === 0) return;
    var p = new URLSearchParams();
    if (st.sys !== "all") p.set("sys", st.sys);
    if (st.army !== "all") p.set("army", st.army);
    if (st.state !== "all") p.set("state", st.state);
    if (st.scope !== "all") p.set("scope", st.scope);
    if (st.prio !== "all") p.set("prio", st.prio);
    if (st.owner !== "show") p.set("owner", st.owner);
    if (st.q.trim()) p.set("q", st.q.trim());
    var qs = p.toString();
    var nextUrl = qs ? "#" + qs : location.pathname + location.search;
    try {
      history.replaceState(null, "", nextUrl);
    } catch (_) {
      // Ignore on restricted file:// origins
    }
  }

  function shouldIncludeRowInPageTotals(tr) {
    // Partner / other-owner armies stay out of aggregate totals unless that specific army is selected
    if (tr.dataset.excluded === "1" && st.army === "all") return false;
    // Cross-listed copies avoid double counting on Home when viewing across all systems/armies
    if (tr.dataset.cross === "1" && pageKind === "home" && st.army === "all" && st.sys === "all") {
      return false;
    }
    return true;
  }

  function syncControls() {
    // System filter chips (Home)
    document.querySelectorAll('[data-filter="sys"] button').forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(btn.dataset.v === st.sys));
    });

    // Army filter chips (both flat and grouped)
    var armyMatched = false;
    document.querySelectorAll('[data-filter="army"] button[data-v]').forEach(function (btn) {
      var on = btn.dataset.v === st.army;
      if (on) armyMatched = true;
      btn.setAttribute("aria-pressed", String(on));
    });
    if (!armyMatched && st.army !== "all") {
      st.army = "all";
      document.querySelectorAll('[data-filter="army"] button[data-v="all"]').forEach(function (btn) {
        btn.setAttribute("aria-pressed", "true");
      });
    }

    // Show/hide system boxes inside Home army picker when a system filter is active
    document.querySelectorAll(".army-group-box[data-sys]").forEach(function (box) {
      box.hidden = st.sys !== "all" && box.dataset.sys !== st.sys;
    });

    // State filter chips + hero KPI cards
    document.querySelectorAll('[data-filter="state"] button[data-v], .kpi-card[data-state-filter]').forEach(function (btn) {
      var val = btn.dataset.v || btn.dataset.stateFilter;
      btn.setAttribute("aria-pressed", String(val === st.state));
    });

    // Scope segmented control (All / Spearhead Only / Extras Only)
    document.querySelectorAll('[data-filter="scope"] button[data-v]').forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(btn.dataset.v === st.scope));
    });

    // Priorities toggle
    document.querySelectorAll('[data-toggle="prio"]').forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(st.prio === "only"));
    });

    // Partner/owner toggle
    document.querySelectorAll('[data-toggle="owner"]').forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(st.owner === "hide"));
    });

    if (searchClear) {
      searchClear.hidden = !st.q;
    }

    if (mobileFilterBadge) {
      var activeChipCount =
        (st.sys !== "all" ? 1 : 0) +
        (st.army !== "all" ? 1 : 0) +
        (st.state !== "all" ? 1 : 0);
      mobileFilterBadge.textContent = String(activeChipCount);
      mobileFilterBadge.hidden = activeChipCount === 0;
    }
  }

  function plural(n, singular, pluralForm) {
    return n + " " + (n === 1 ? singular : pluralForm || singular + "s");
  }

  function updateArmyChrome(sec, scopeCounts) {
    var totalModels = 0;
    var totalUnits = 0;
    ALL_STATES.forEach(function (s) {
      totalModels += scopeCounts[s].models;
      totalUnits += scopeCounts[s].units;
    });

    var subEl = sec.querySelector(".army-count-text");
    if (subEl) {
      if (totalUnits === 0 && sec.dataset.hasUnits === "0") {
        subEl.textContent = "0 units · 0 models";
      } else {
        var pct = totalModels ? Math.round((100 * scopeCounts.painted.models) / totalModels) : 0;
        subEl.textContent = plural(totalUnits, "unit") + " · " + plural(totalModels, "model") + " · " + pct + "% painted";
      }
    }

    var barEl = sec.querySelector(".army-bar");
    if (barEl) {
      barEl.innerHTML = buildBarHTML(scopeCounts);
    }

    var miniWrap = sec.querySelector(".army-mini-stats");
    if (miniWrap) {
      miniWrap.innerHTML = ALL_STATES.map(function (s) {
        var m = scopeCounts[s].models;
        if (!m) return "";
        return (
          '<span class="mini-pill" title="' +
          STATE_LABELS[s] +
          '"><i style="--c:' +
          STATE_CSS[s] +
          '"></i>' +
          m +
          " " +
          STATE_LABELS[s] +
          "</span>"
        );
      }).join("");
    }
  }

  function updateHeroMetrics(scopeCounts, hiddenExtrasModels) {
    var totalModels = 0;
    var totalUnits = 0;
    ALL_STATES.forEach(function (s) {
      totalModels += scopeCounts[s].models;
      totalUnits += scopeCounts[s].units;
    });
    var painted = scopeCounts.painted.models;
    var pct = totalModels ? Math.round((100 * painted) / totalModels) : 0;

    var pctEl = document.getElementById("hero-pct");
    if (pctEl) pctEl.textContent = pct + "%";

    var barEl = document.getElementById("hero-bar");
    if (barEl) barEl.innerHTML = buildBarHTML(scopeCounts);

    var metaEl = document.getElementById("hero-meta");
    if (metaEl) {
      var text = painted + " of " + totalModels + " models painted · " + plural(totalUnits, "unit");
      if (st.scope === "spearhead" && hiddenExtrasModels > 0) {
        text += " (" + hiddenExtrasModels + " non-Spearhead extras hidden)";
      }
      metaEl.textContent = text;
    }

    // Update hero KPI cards & state filter counts
    ALL_STATES.forEach(function (s) {
      var card = document.querySelector('.kpi-card[data-state-filter="' + s + '"]');
      if (card) {
        var num = card.querySelector(".kpi-num");
        var units = card.querySelector(".kpi-units");
        if (num) num.textContent = String(scopeCounts[s].models);
        if (units) units.textContent = plural(scopeCounts[s].units, "unit");
      }
      var chipCount = document.querySelector('[data-filter="state"] button[data-v="' + s + '"] .chip-count');
      if (chipCount) {
        chipCount.textContent = String(scopeCounts[s].models);
      }
    });
    var allChipCount = document.querySelector('[data-filter="state"] button[data-v="all"] .chip-count');
    if (allChipCount) {
      allChipCount.textContent = String(totalModels);
    }
  }

  function apply() {
    syncControls();

    var query = st.q.trim().toLowerCase();
    var scopeTotals = emptyCounts();
    var visibleUnits = 0;
    var visibleModels = 0;
    var visibleSections = 0;
    var hiddenExtrasModels = 0;
    var sysVisibleCounts = {};

    sections.forEach(function (sec) {
      var secSys = sec.dataset.sys || "";
      var secArmy = sec.dataset.army || "";
      var isOtherOwner = sec.dataset.otherOwner === "1";

      var ownerOk = !(st.owner === "hide" && isOtherOwner);
      var sysOk = st.sys === "all" || secSys === st.sys;
      var armyOk = st.army === "all" || secArmy === st.army;
      var sectionEligible = ownerOk && sysOk && armyOk;

      var armyScopeCounts = emptyCounts();
      var armyChipModels = 0;
      var visRowsInSection = 0;
      var rows = Array.prototype.slice.call(sec.querySelectorAll("tr[data-state]"));

      rows.forEach(function (tr) {
        var rowState = tr.dataset.state;
        var rowModels = parseInt(tr.dataset.models || "0", 10) || 0;
        var isSpearhead = tr.dataset.spearhead === "1";
        var isPrio = tr.dataset.prio === "1";
        var searchBlob = tr.dataset.search || "";

        var prioOk = st.prio === "all" || isPrio;
        var queryOk = !query || searchBlob.indexOf(query) !== -1;

        // Track how many extra models are hidden specifically by Spearhead Only
        if (sectionEligible && prioOk && queryOk && st.scope === "spearhead" && !isSpearhead && shouldIncludeRowInPageTotals(tr)) {
          hiddenExtrasModels += rowModels;
        }

        var scopeOk =
          st.scope === "all" ||
          (st.scope === "spearhead" && isSpearhead) ||
          (st.scope === "extras" && !isSpearhead);

        if (prioOk && queryOk && scopeOk) {
          armyChipModels += rowModels;
        }

        var matchesNonState = sectionEligible && prioOk && queryOk && scopeOk;
        if (matchesNonState) {
          armyScopeCounts[rowState].units += 1;
          armyScopeCounts[rowState].models += rowModels;
          if (shouldIncludeRowInPageTotals(tr)) {
            scopeTotals[rowState].units += 1;
            scopeTotals[rowState].models += rowModels;
          }
        }

        var stateOk = st.state === "all" || rowState === st.state;
        var rowVisible = matchesNonState && stateOk;
        tr.hidden = !rowVisible;
        if (rowVisible) {
          visRowsInSection += 1;
          if (shouldIncludeRowInPageTotals(tr)) {
            visibleUnits += 1;
            visibleModels += rowModels;
          }
        }
      });

      // Keep army filter chip counts aligned with current scope/prio/search
      var armyChipCount = document.querySelector('[data-filter="army"] button[data-v="' + secArmy + '"] .chip-count');
      if (armyChipCount) {
        armyChipCount.textContent = String(armyChipModels);
      }

      // Update group visibility & per-group visible counts
      sec.querySelectorAll(".grp").forEach(function (g) {
        if (g.classList.contains("staged-preview-grp")) {
          g.hidden = false;
          return;
        }
        var visInGrp = g.querySelectorAll("tr[data-state]:not([hidden])");
        g.hidden = visInGrp.length === 0;
      });

      updateArmyChrome(sec, armyScopeCounts);

      var noMatchEl = sec.querySelector(".nomatch");
      if (noMatchEl) {
        noMatchEl.hidden = !(sectionEligible && rows.length > 0 && visRowsInSection === 0);
      }

      var hasActiveRowFilter =
        st.state !== "all" || st.prio !== "all" || st.scope !== "all" || Boolean(query);

      // Hide army section if ineligible, or if row-level filter matched nothing while browsing multiple armies
      var hideSec =
        !sectionEligible ||
        (st.army === "all" && hasActiveRowFilter && visRowsInSection === 0);

      sec.hidden = hideSec;
      if (!hideSec) {
        visibleSections += 1;
        sysVisibleCounts[secSys] = (sysVisibleCounts[secSys] || 0) + 1;
      }
    });

    // Show/hide system dividers on Home page
    systemDividers.forEach(function (div) {
      var s = div.dataset.sys;
      div.hidden = !sysVisibleCounts[s];
    });

    updateHeroMetrics(scopeTotals, hiddenExtrasModels);

    if (globalEmptyEl) {
      globalEmptyEl.hidden = visibleSections > 0;
    }

    var isFiltered =
      st.sys !== "all" ||
      st.army !== "all" ||
      st.state !== "all" ||
      st.scope !== "all" ||
      st.prio !== "all" ||
      st.owner !== "show" ||
      Boolean(query);

    if (resetBtn) {
      resetBtn.hidden = !isFiltered;
    }

    if (showingEl) {
      var parts = [
        "Showing " +
          plural(visibleUnits, "unit") +
          " · " +
          plural(visibleModels, "model") +
          " across " +
          plural(visibleSections, "army", "armies"),
      ];
      if (st.scope === "spearhead") {
        parts.push("Spearhead models only" + (hiddenExtrasModels ? " (" + hiddenExtrasModels + " extras hidden)" : ""));
      } else if (st.scope === "extras") {
        parts.push("Non-Spearhead extras only");
      }
      if (st.prio === "only") parts.push("Priorities only");
      if (query) parts.push('Matching "' + st.q.trim() + '"');
      showingEl.textContent = parts.join(" · ");
    }

    if (isFiltered && !userTouchedCollapse) {
      sections.forEach(function (sec) {
        if (!sec.hidden) sec.classList.remove("collapsed");
      });
    }

    updateCollapseButtonLabel();
    writeHash();
  }

  function updateCollapseButtonLabel() {
    if (!collapseAllBtn) return;
    var visible = sections.filter(function (s) {
      return !s.hidden;
    });
    var anyExpanded = visible.some(function (s) {
      return !s.classList.contains("collapsed");
    });
    collapseAllBtn.textContent = anyExpanded ? "Collapse all" : "Expand all";
  }

  // Wire up filter controls
  document.querySelectorAll('[data-filter="sys"]').forEach(function (wrap) {
    wrap.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-v]");
      if (!b) return;
      st.sys = b.dataset.v;
      // Clear specific army if it doesn't belong to newly chosen system
      if (st.sys !== "all" && st.army !== "all") {
        var matching = document.querySelector('section.army-section[data-army="' + st.army + '"]');
        if (matching && matching.dataset.sys !== st.sys) st.army = "all";
      }
      apply();
    });
  });

  document.querySelectorAll('[data-filter="army"]').forEach(function (wrap) {
    wrap.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-v]");
      if (!b) return;
      var next = b.dataset.v;
      st.army = st.army === next && next !== "all" ? "all" : next;
      apply();
      if (st.army !== "all") {
        var sec = document.querySelector('section.army-section[data-army="' + st.army + '"]');
        if (sec) sec.classList.remove("collapsed");
      }
    });
  });

  document.querySelectorAll('[data-filter="state"]').forEach(function (wrap) {
    wrap.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-v]");
      if (!b) return;
      var next = b.dataset.v;
      st.state = st.state === next && next !== "all" ? "all" : next;
      apply();
    });
  });

  // Hero KPI cards double as instant state filters
  document.querySelectorAll(".kpi-card[data-state-filter]").forEach(function (card) {
    card.addEventListener("click", function () {
      var next = card.dataset.stateFilter;
      st.state = st.state === next ? "all" : next;
      apply();
    });
  });

  // Scope segmented buttons (All / Spearhead Only / Extras Only)
  document.querySelectorAll('[data-filter="scope"]').forEach(function (wrap) {
    wrap.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-v]");
      if (!b) return;
      st.scope = b.dataset.v;
      apply();
    });
  });

  // Priorities toggle
  document.querySelectorAll('[data-toggle="prio"]').forEach(function (btn) {
    btn.addEventListener("click", function () {
      st.prio = st.prio === "only" ? "all" : "only";
      apply();
    });
  });

  // Hide/show partner armies toggle
  document.querySelectorAll('[data-toggle="owner"]').forEach(function (btn) {
    btn.addEventListener("click", function () {
      st.owner = st.owner === "hide" ? "show" : "hide";
      apply();
    });
  });

  // Search box
  if (searchInput) {
    searchInput.addEventListener("input", function () {
      st.q = searchInput.value;
      apply();
    });
  }
  if (searchClear) {
    searchClear.addEventListener("click", function () {
      st.q = "";
      if (searchInput) {
        searchInput.value = "";
        searchInput.focus();
      }
      apply();
    });
  }

  // Reset filters
  function resetAll() {
    st.sys = "all";
    st.army = "all";
    st.state = "all";
    st.scope = "all";
    st.prio = "all";
    st.owner = "show";
    st.q = "";
    if (searchInput) searchInput.value = "";
    apply();
  }
  if (resetBtn) resetBtn.addEventListener("click", resetAll);
  var emptyResetBtn = document.getElementById("empty-reset-btn");
  if (emptyResetBtn) emptyResetBtn.addEventListener("click", resetAll);

  // Army section collapse/expand
  sections.forEach(function (sec) {
    var hdr = sec.querySelector(".army-header");
    if (!hdr) return;
    hdr.addEventListener("click", function (e) {
      if (e.target && e.target.closest && e.target.closest("button, a")) return;
      userTouchedCollapse = true;
      sec.classList.toggle("collapsed");
      updateCollapseButtonLabel();
    });
  });

  if (mobileFilterToggle && filterShell) {
    mobileFilterToggle.addEventListener("click", function () {
      var open = filterShell.classList.toggle("filters-open");
      mobileFilterToggle.setAttribute("aria-expanded", String(open));
    });
  }

  if (collapseAllBtn) {
    collapseAllBtn.addEventListener("click", function () {
      userTouchedCollapse = true;
      var visible = sections.filter(function (s) {
        return !s.hidden;
      });
      var anyExpanded = visible.some(function (s) {
        return !s.classList.contains("collapsed");
      });
      visible.forEach(function (s) {
        s.classList.toggle("collapsed", anyExpanded);
      });
      updateCollapseButtonLabel();
    });
  }

  // Spearhead Readiness cards -> focus that army in Spearhead Only mode
  document.querySelectorAll(".sh-card[data-jump-army]").forEach(function (card) {
    card.addEventListener("click", function () {
      var armyId = card.dataset.jumpArmy;
      st.army = armyId;
      st.scope = "spearhead";
      st.state = "all";
      st.owner = "show";
      apply();
      var target = document.getElementById(armyId);
      if (target) {
        target.classList.remove("collapsed");
        target.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
  });

  // Priority card jump links -> select army & scroll smoothly if on same page
  document.querySelectorAll("[data-jump-prio]").forEach(function (link) {
    link.addEventListener("click", function (e) {
      var armyId = link.dataset.jumpPrio;
      var target = document.getElementById(armyId);
      if (!target) return; // Allow cross-page href navigation
      e.preventDefault();
      st.army = armyId;
      st.prio = "only";
      st.state = "all";
      apply();
      target.classList.remove("collapsed");
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });

  readHash();
  // On mobile Home (All Forces) with no active filter, start army cards collapsed so 23 armies stay fast to scan.
  var hasInitialFilter =
    st.sys !== "all" ||
    st.army !== "all" ||
    st.state !== "all" ||
    st.scope !== "all" ||
    st.prio !== "all" ||
    Boolean(st.q.trim());
  if (pageKind === "home" && !hasInitialFilter && window.innerWidth <= 780) {
    sections.forEach(function (sec) {
      sec.classList.add("collapsed");
    });
  }
  apply();
  document.addEventListener("pop:refresh-filters", apply);
})();
