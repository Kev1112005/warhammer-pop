"""Net pile velocity analytics and planned-vs-actual build plan burn-down charts.

Stdlib-only and strictly deterministic: never embeds wall-clock today/now dates
in generated HTML or SVG (the browser positions the live 'Today' line).
"""
import csv
import datetime
import html
import io
import json
import math
import re
import subprocess
from pathlib import Path

STATES = ("Unbuilt", "Built", "Primed", "Painted")
NOT_SET = "Not set"
ALL_STATES = STATES + (NOT_SET,)


def _esc(text) -> str:
    return html.escape(str(text or ""), quote=True)


def _clean(row: dict, key: str) -> str:
    return (row.get(key) or "").strip()


def _parse_state(raw: str) -> str:
    low = (raw or "").strip().lower()
    return NOT_SET if low in ("", "not set", "unknown", "?") else raw.strip().capitalize()


def _round1(x: float) -> float:
    if x == 0:
        return 0.0
    return math.copysign(math.floor(abs(x) * 10 + 0.5) / 10, x)


def _nice_date(d: datetime.date) -> str:
    return f"{d:%b} {d.day}"


def _as_date(value) -> datetime.date | None:
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return datetime.date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def _parse_timestamp(value: str) -> datetime.datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        d = _as_date(raw)
        if d is None:
            return None
        return datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _json_script(element_id: str, data) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/json" id="{element_id}">{text}</script>'


def _git(repo: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return done.stdout.decode("utf-8", errors="replace")


def _is_git_repo(path: Path) -> bool:
    return Path(path).is_dir() and (_git(Path(path), "rev-parse", "--is-inside-work-tree") or "").strip() == "true"


# ---------------------------------------------------------------- A. Net Pile Velocity

def _snap_total(snap: dict) -> int:
    return sum(int(v or 0) for v in (snap.get("counts") or {}).values())


def _snap_painted(snap: dict) -> int:
    return int((snap.get("counts") or {}).get("Painted", 0) or 0)


def compute_velocity(snapshots: list[dict]) -> dict:
    """Compute net pile velocity & flow across deduplicated inventory.csv snapshots."""
    if len(snapshots) < 2:
        return {
            "models_added": 0,
            "models_removed": 0,
            "models_painted": 0,
            "unpainted_change": 0,
            "span_days": 0.0,
            "painted_per_week": None,
            "added_per_week": None,
            "net_per_week": None,
            "burn_rate_label": "Steady",
            "first_date": "",
            "last_date": "",
            "snapshots": len(snapshots),
        }

    models_added = 0
    models_removed = 0
    for prev, curr in zip(snapshots, snapshots[1:]):
        prev_total = _snap_total(prev)
        curr_total = _snap_total(curr)
        total_delta = curr_total - prev_total
        if total_delta > 0:
            models_added += total_delta
        elif total_delta < 0:
            models_removed += -total_delta

    first, last = snapshots[0], snapshots[-1]
    first_total, last_total = _snap_total(first), _snap_total(last)
    first_painted, last_painted = _snap_painted(first), _snap_painted(last)
    models_painted = last_painted - first_painted
    unpainted_change = (last_total - last_painted) - (first_total - first_painted)

    dated = []
    for snap in snapshots:
        ts = _parse_timestamp(snap.get("date", ""))
        if ts is not None:
            dated.append((ts, snap))

    if len(dated) >= 2:
        first_ts, last_ts = dated[0][0], dated[-1][0]
        span_days = max(0.0, (last_ts - first_ts).total_seconds() / 86400.0)
        first_date = first_ts.date().isoformat()
        last_date = last_ts.date().isoformat()
    elif len(dated) == 1:
        span_days = 0.0
        first_date = last_date = dated[0][0].date().isoformat()
    else:
        span_days = 0.0
        first_date = last_date = ""

    painted_per_week = None
    added_per_week = None
    net_per_week = None
    if span_days >= 2.0:
        weeks = span_days / 7.0
        painted_per_week = _round1(models_painted / weeks)
        added_per_week = _round1(models_added / weeks)
        net_per_week = _round1(painted_per_week - added_per_week)

    if net_per_week is not None:
        if net_per_week > 0:
            burn_rate_label = "Shrinking"
        elif net_per_week < 0:
            burn_rate_label = "Growing"
        elif unpainted_change < 0:
            burn_rate_label = "Shrinking"
        elif unpainted_change > 0:
            burn_rate_label = "Growing"
        else:
            burn_rate_label = "Steady"
    else:
        if unpainted_change < 0:
            burn_rate_label = "Shrinking"
        elif unpainted_change > 0:
            burn_rate_label = "Growing"
        else:
            burn_rate_label = "Steady"

    return {
        "models_added": models_added,
        "models_removed": models_removed,
        "models_painted": models_painted,
        "unpainted_change": unpainted_change,
        "span_days": _round1(span_days),
        "painted_per_week": painted_per_week,
        "added_per_week": added_per_week,
        "net_per_week": net_per_week,
        "burn_rate_label": burn_rate_label,
        "first_date": first_date,
        "last_date": last_date,
        "snapshots": len(snapshots),
    }


def render_velocity_strip(snapshots: list[dict]) -> str:
    """Render a 4-tile Pile Velocity & Flow strip for the Collection Timeline."""
    if len(snapshots) < 2:
        return ""
    v = compute_velocity(snapshots)
    label = v["burn_rate_label"]
    badge_cls = f"vel-badge vel-{label.lower()}"

    painted_val = f"{v['models_painted']:+d}"
    painted_cls = "vel-num vel-good" if v["models_painted"] > 0 else "vel-num"
    span_note = (
        f"over {round(v['span_days'])} days"
        if v["span_days"] >= 2.0
        else "since first snapshot"
    )

    added_val = f"+{v['models_added']}"
    added_sub = (
        f"{v['models_removed']} removed"
        if v["models_removed"]
        else "new kits logged"
    )

    unpainted_val = f"{v['unpainted_change']:+d}"
    if v["unpainted_change"] < 0:
        unpainted_cls = "vel-num vel-good"
        unpainted_sub = "Pile shrinking"
    elif v["unpainted_change"] > 0:
        unpainted_cls = "vel-num vel-warn"
        unpainted_sub = "Pile growing"
    else:
        unpainted_cls = "vel-num"
        unpainted_sub = "Pile steady"

    if v["span_days"] >= 2.0 and v["painted_per_week"] is not None:
        rate_html = (
            f'<span class="vel-num">{v["painted_per_week"]:.1f}</span>'
            '<span class="vel-unit">models/wk</span>'
            f'<span class="vel-sub">net {v["net_per_week"]:+.1f}/wk vs +{v["added_per_week"]:.1f} added</span>'
        )
    else:
        rate_html = (
            '<span class="vel-num vel-num-pending">Building history...</span>'
            '<span class="vel-unit">models/wk</span>'
            '<span class="vel-sub">Needs 2+ days of git history</span>'
        )

    tiles = [
        (
            '<div class="vel-tile">'
            '<span class="vel-label">Painted</span>'
            f'<span class="{painted_cls}">{_esc(painted_val)}</span>'
            '<span class="vel-unit">models</span>'
            f'<span class="vel-sub">{_esc(span_note)}</span>'
            '</div>'
        ),
        (
            '<div class="vel-tile">'
            '<span class="vel-label">New Plastic Added</span>'
            f'<span class="vel-num">{_esc(added_val)}</span>'
            '<span class="vel-unit">models</span>'
            f'<span class="vel-sub">{_esc(added_sub)}</span>'
            '</div>'
        ),
        (
            '<div class="vel-tile">'
            '<span class="vel-label">Net Unpainted Change</span>'
            f'<span class="{unpainted_cls}">{_esc(unpainted_val)}</span>'
            '<span class="vel-unit">models</span>'
            f'<span class="vel-sub">{_esc(unpainted_sub)}</span>'
            '</div>'
        ),
        (
            '<div class="vel-tile">'
            '<span class="vel-label">Trailing Paint Rate</span>'
            f'{rate_html}'
            '</div>'
        ),
    ]

    return (
        '<div class="vel-strip" id="vel-strip" aria-label="Pile velocity and flow">'
        '<div class="vel-head">'
        '<span class="vel-title">Pile Velocity &amp; Flow</span>'
        f'<span class="{badge_cls}">{_esc(label)}</span>'
        '</div>'
        f'<div class="vel-grid">{"".join(tiles)}</div>'
        '</div>'
    )


# ---------------------------------------------------------------- B. Burn-Down Chart

_NUM_RX = re.compile(r"\b(\d+)\b")
_ALL_RX = re.compile(r"\b(all|everything)\b", re.I)
_PAINTED_RX = re.compile(r"\bpainted\b", re.I)
_PRIMED_RX = re.compile(r"\b(primed|undercoated)\b", re.I)
_BUILT_RX = re.compile(r"\b(built|assembled|clipped)\b", re.I)
_READY_RX = re.compile(r"\b(ready(?:\s+to\s+\w+)?|all\s+done|complete[d]?|finished|tabletop\s+ready)\b", re.I)


def parse_done_by_target(done_by: str, total_models: int) -> dict | None:
    """Parse a plan week's done_by milestone string into {'stage', 'models'}."""
    s = str(done_by or "").strip()
    if not s:
        return None
    total = max(0, int(total_models or 0))

    def _extract_count(text: str) -> int:
        m = _NUM_RX.search(text)
        if m:
            n = int(m.group(1))
            return min(total, n) if total > 0 else n
        if _ALL_RX.search(text):
            return total
        return min(total, 1) if total > 0 else 1

    if _PAINTED_RX.search(s):
        return {"stage": "Painted", "models": _extract_count(s)}
    if _PRIMED_RX.search(s):
        return {"stage": "Primed", "models": _extract_count(s)}
    if _BUILT_RX.search(s):
        return {"stage": "Built", "models": _extract_count(s)}
    if _READY_RX.search(s):
        return {"stage": "Painted", "models": total}
    return None


def _plan_week_rows(plan: dict) -> list[tuple[dict, datetime.date, datetime.date]]:
    rows = []
    for w in (plan or {}).get("week") or []:
        d = _as_date(w.get("date"))
        if d is not None:
            rows.append((w, d))
    rows.sort(key=lambda item: item[1])
    out = []
    for i, (w, start) in enumerate(rows):
        if i + 1 < len(rows):
            end = rows[i + 1][1] - datetime.timedelta(days=1)
            if end < start:
                end = start
        else:
            end = start + datetime.timedelta(days=6)
        out.append((w, start, end))
    return out


def build_planned_curve(plan: dict, total_models: int) -> list[dict]:
    """Walk plan['week'] chronologically and compute weekly planned painted/remaining."""
    weeks = _plan_week_rows(plan)
    if not weeks:
        return []
    total = max(0, int(total_models or 0))
    parsed = [parse_done_by_target(w.get("done_by", ""), total) for w, _, _ in weeks]
    has_painted_anchors = any(t and t["stage"] == "Painted" for t in parsed)

    planned_painted: list[int] = [0] * len(weeks)
    if has_painted_anchors:
        cur = 0
        last_anchor_idx = -1
        for i, target in enumerate(parsed):
            if target and target["stage"] == "Painted":
                cur = max(cur, min(total, target["models"]))
                last_anchor_idx = i
            planned_painted[i] = cur
        # If the final anchor is below total, ramp linearly through the remaining weeks.
        if total > 0 and cur < total and last_anchor_idx < len(weeks) - 1:
            rem_weeks = len(weeks) - 1 - last_anchor_idx
            for step in range(1, rem_weeks + 1):
                idx = last_anchor_idx + step
                planned_painted[idx] = min(total, cur + round((total - cur) * step / rem_weeks))
    else:
        # No explicit Painted milestones: start ramping after any initial Built/Primed prefix.
        paint_start = 0
        for i, target in enumerate(parsed):
            if target and target["stage"] in ("Built", "Primed"):
                paint_start = i + 1
            else:
                break
        if paint_start >= len(weeks):
            paint_start = 0
        paint_span = len(weeks) - paint_start
        for i in range(paint_start, len(weeks)):
            step = i - paint_start + 1
            planned_painted[i] = min(total, round(total * step / paint_span)) if total > 0 else 0

    curve = []
    for i, (w, start, end) in enumerate(weeks):
        pp = planned_painted[i]
        curve.append({
            "date": end.isoformat(),
            "weekStart": start.isoformat(),
            "label": _nice_date(start),
            "plannedPainted": pp,
            "plannedRemaining": max(0, total - pp),
            "total": total,
            "doneBy": str(w.get("done_by") or "").strip(),
            "text": str(w.get("text") or "").strip(),
        })
    return curve


def _priority_filters(prio: dict) -> tuple[str, str, str, str]:
    """Extract lowercase (game_system, army, spearhead, unit_name) filters for a priority."""
    army_obj = prio.get("army")
    if isinstance(army_obj, dict):
        game_system = str(prio.get("game_system") or army_obj.get("system") or "").strip()
        army_name = str(army_obj.get("army") or "").strip()
    else:
        game_system = str(prio.get("game_system") or "").strip()
        army_name = str(army_obj or "").strip()

    units = prio.get("units") or []
    if not game_system and units:
        game_system = str(units[0].get("system") or "").strip()
    if not army_name and units:
        army_name = str(units[0].get("army") or "").strip()

    spearhead = str(prio.get("spearhead") or "").strip()
    unit_name = str(prio.get("unit_name") or "").strip()

    # summarize.py's load_priorities constructs:
    # what = army + (f": {spear} Spearhead" if spear else "") + (f": {unit}" if unit else "")
    if not spearhead and not unit_name:
        what = str(prio.get("what") or "").strip()
        prefix = f"{army_name}: "
        if army_name and what.lower().startswith(prefix.lower()):
            tail = what[len(prefix):].strip()
            parts = [p.strip() for p in tail.split(":") if p.strip()]
            for part in parts:
                if not spearhead and part.lower().endswith(" spearhead"):
                    spearhead = part[:-len(" spearhead")].strip()
                elif not unit_name:
                    unit_name = part
        # Cross-check against matched units when available.
        if units:
            unit_spears = {str(u.get("spearhead") or "").strip().lower() for u in units}
            unit_names = {str(u.get("unit") or "").strip().lower() for u in units}
            if spearhead and spearhead.lower() not in unit_spears:
                spearhead = ""
            if unit_name and unit_name.lower() not in unit_names:
                unit_name = ""

    return game_system.lower(), army_name.lower(), spearhead.lower(), unit_name.lower()


def _count_priority_csv(text: str, filters: tuple[str, str, str, str]) -> dict[str, int]:
    t_sys, t_army, t_spear, t_unit = filters
    c = {s: 0 for s in ALL_STATES}
    for row in csv.DictReader(io.StringIO(text)):
        row_sys = _clean(row, "game_system").lower()
        row_army = (_clean(row, "army") or _clean(row, "faction")).lower()
        row_spear = _clean(row, "spearhead").lower()
        row_unit = _clean(row, "unit_name").lower()
        if t_sys and row_sys != t_sys:
            continue
        if t_army and row_army != t_army:
            continue
        if t_spear and row_spear != t_spear:
            continue
        if t_unit and row_unit != t_unit:
            continue
        state = _parse_state(_clean(row, "state"))
        if state not in c:
            continue
        try:
            models = int(_clean(row, "model_count") or 0)
        except ValueError:
            continue
        c[state] += models
    return c


def _snapshot_from_counts(date_iso: str, rev: str, subject: str, c: dict[str, int]) -> dict:
    total = sum(c.values())
    painted = c["Painted"]
    return {
        "date": date_iso,
        "rev": rev,
        "subject": subject,
        "total": total,
        "painted": painted,
        "primed": c["Primed"],
        "built": c["Built"],
        "unbuilt": c["Unbuilt"],
        "remaining": total - painted,
    }


def _state_sig(snap: dict) -> tuple[int, int, int, int, int]:
    return (snap["total"], snap["painted"], snap["primed"], snap["built"], snap["unbuilt"])


def read_priority_history(repo: Path, prio: dict, current_units: list[dict] | None = None) -> list[dict]:
    """Read deduplicated chronological git snapshots of inventory.csv for one priority."""
    repo_path = Path(repo)
    if not _is_git_repo(repo_path):
        return []
    filters = _priority_filters(prio)
    log = _git(repo_path, "log", "--format=%H%x1f%cI%x1f%s", "--", "inventory.csv")
    snaps: list[dict] = []
    for line in reversed((log or "").splitlines()):
        rev, raw_date, subject = (line.split("\x1f") + ["", ""])[:3]
        text = _git(repo_path, "show", f"{rev}:./inventory.csv")
        if text is None:
            continue
        c = _count_priority_csv(text, filters)
        total = sum(c.values())
        if total <= 0:
            continue
        d = _as_date(raw_date)
        date_iso = d.isoformat() if d is not None else raw_date[:10]
        snap = _snapshot_from_counts(date_iso, rev[:7], subject, c)
        if snaps and _state_sig(snaps[-1]) == _state_sig(snap):
            continue
        snaps.append(snap)

    if snaps and current_units is not None:
        t_sys, t_army, t_spear, t_unit = filters
        cur = {s: 0 for s in ALL_STATES}
        for u in current_units:
            if u.get("cross"):
                continue
            if t_sys and str(u.get("system") or "").strip().lower() != t_sys:
                continue
            if t_army and str(u.get("army") or "").strip().lower() != t_army:
                continue
            if t_spear and str(u.get("spearhead") or "").strip().lower() != t_spear:
                continue
            if t_unit and str(u.get("unit") or "").strip().lower() != t_unit:
                continue
            st = _parse_state(str(u.get("state") or ""))
            if st in cur:
                cur[st] += int(u.get("models") or 0)
        if sum(cur.values()) > 0:
            cur_snap = _snapshot_from_counts("", "", "Working copy, not committed yet", cur)
            if _state_sig(snaps[-1]) != _state_sig(cur_snap):
                snaps.append(cur_snap)

    return snaps


def _event_date(prio: dict) -> datetime.date | None:
    return _as_date(prio.get("due_date") or prio.get("due"))


def _event_name(prio: dict) -> str:
    m = re.search(r"\bfor\s+([^()]+?)\s*(?:\(|$)", str(prio.get("notes") or ""), re.I)
    return m.group(1).strip() if m else ""


def render_plan_burndown(prio: dict, history: list[dict]) -> str:
    """Render an inline SVG Planned vs. Actual Burn-Down Chart for a build plan page."""
    plan = prio.get("plan") or {}
    weeks = _plan_week_rows(plan)
    if not weeks:
        return ""

    units = prio.get("units") or []
    total_models = sum(int(u.get("models") or 0) for u in units)
    current_painted = sum(
        int(u.get("models") or 0) for u in units if _parse_state(str(u.get("state") or "")) == "Painted"
    )
    if total_models <= 0 and history:
        total_models = max(int(h.get("total") or 0) for h in history)
        current_painted = int(history[-1].get("painted") or 0)
    if total_models <= 0:
        return ""
    current_remaining = max(0, total_models - current_painted)

    curve = build_planned_curve(plan, total_models)
    if not curve:
        return ""

    start_date = weeks[0][1]
    last_week_end = weeks[-1][2]
    ev_date = _event_date(prio)
    ev_name = _event_name(prio)
    end_date = max(last_week_end, ev_date) if (ev_date and ev_date >= last_week_end) else last_week_end
    span_days = max(1, (end_date - start_date).days)

    W, H = 960, 300
    L, R, T, B = 52, 24, 26, 44
    pw, ph = W - L - R, H - T - B

    def x_for(d: datetime.date) -> float:
        frac = (d - start_date).days / span_days
        frac = max(0.0, min(1.0, frac))
        return L + pw * frac

    def y_for(remaining: float) -> float:
        frac = max(0.0, min(1.0, remaining / total_models))
        return T + ph * (1.0 - frac)

    # Y-axis horizontal grid lines (0 up to total_models)
    grid_svg = []
    y_steps = 4 if total_models >= 4 else max(1, total_models)
    for i in range(y_steps + 1):
        val = total_models * i / y_steps
        y = y_for(val)
        label_txt = f"{val:g}" if abs(val - round(val)) < 1e-6 else f"{val:.1f}"
        grid_svg.append(
            f'<line class="bd-grid" x1="{L}" y1="{y:.1f}" x2="{W - R}" y2="{y:.1f}"/>'
            f'<text class="bd-y" x="{L - 10}" y="{y + 4:.1f}">{label_txt}</text>'
        )

    # X-axis labels at week starts, spaced >= 62px apart to prevent crowding.
    x_labels_svg = []
    last_lbl_x = -999.0
    for _, w_start, _ in weeks:
        cx = x_for(w_start)
        if cx - last_lbl_x >= 62:
            x_labels_svg.append(
                f'<line class="bd-tick" x1="{cx:.1f}" y1="{T + ph}" x2="{cx:.1f}" y2="{T + ph + 5}"/>'
                f'<text class="bd-x" x="{cx:.1f}" y="{T + ph + 20}">{_esc(_nice_date(w_start))}</text>'
            )
            last_lbl_x = cx
    if ev_date is not None and ev_date > weeks[-1][1]:
        ev_x = x_for(ev_date)
        if ev_x - last_lbl_x >= 46:
            x_labels_svg.append(
                f'<line class="bd-tick" x1="{ev_x:.1f}" y1="{T + ph}" x2="{ev_x:.1f}" y2="{T + ph + 5}"/>'
                f'<text class="bd-x" x="{ev_x:.1f}" y="{T + ph + 20}">{_esc(_nice_date(ev_date))}</text>'
            )

    # Planned burn-down polyline + week milestone dots
    planned_coords = [(x_for(start_date), y_for(total_models))]
    planned_dots_svg = []
    for i, pt in enumerate(curve):
        px = x_for(datetime.date.fromisoformat(pt["date"]))
        py = y_for(pt["plannedRemaining"])
        planned_coords.append((px, py))
        planned_dots_svg.append(
            f'<circle class="bd-planned-dot" data-bd-dot="{i}" cx="{px:.2f}" cy="{py:.2f}" r="3.5"/>'
        )
    planned_points_str = " ".join(f"{x:.2f},{y:.2f}" for x, y in planned_coords)
    area_points_str = f"{L:.2f},{T + ph:.2f} {planned_points_str} {planned_coords[-1][0]:.2f},{T + ph:.2f}"
    planned_svg = (
        f'<polygon class="bd-planned-area" points="{area_points_str}"/>'
        f'<polyline class="bd-planned" points="{planned_points_str}"/>'
        f'{"".join(planned_dots_svg)}'
    )

    # Actual remaining polyline + dots from git history (clamped to [start_date, end_date]).
    # Collapse pre-plan commits to start_date and same-day commits to the day's latest state.
    actual_by_day: dict[datetime.date, dict] = {}
    working_copy_rem = None
    for snap in history or []:
        d = _as_date(snap.get("date"))
        rem = int(snap.get("remaining", max(0, int(snap.get("total", total_models)) - int(snap.get("painted", 0)))))
        if d is None:
            working_copy_rem = rem
            continue
        clamped = start_date if d < start_date else (end_date if d > end_date else d)
        actual_by_day[clamped] = {
            "date": clamped.isoformat(),
            "origDate": d.isoformat(),
            "remaining": rem,
            "painted": int(snap.get("painted") or 0),
            "total": int(snap.get("total") or total_models),
            "subject": str(snap.get("subject") or ""),
        }

    actual_records = [actual_by_day[d] for d in sorted(actual_by_day)]
    actual_coords = [(x_for(datetime.date.fromisoformat(r["date"])), y_for(r["remaining"]), r) for r in actual_records]

    actual_svg_parts = []
    if len(actual_coords) >= 2:
        pts = " ".join(f"{x:.2f},{y:.2f}" for x, y, _ in actual_coords)
        actual_svg_parts.append(f'<polyline class="bd-actual" points="{pts}"/>')
        for x, y, rec in actual_coords:
            title = f"{_nice_date(datetime.date.fromisoformat(rec['origDate']))}: {rec['remaining']} remaining ({rec['painted']}/{rec['total']} painted)"
            actual_svg_parts.append(
                f'<circle class="bd-actual-dot" cx="{x:.2f}" cy="{y:.2f}" r="4.5"><title>{_esc(title)}</title></circle>'
            )
    else:
        # Flat actual baseline across week 1 when no progress commits exist yet.
        base_rem = actual_coords[0][2]["remaining"] if actual_coords else current_remaining
        base_painted = actual_coords[0][2]["painted"] if actual_coords else current_painted
        x0 = x_for(start_date)
        x1 = x_for(weeks[0][2])
        y0 = y_for(base_rem)
        actual_svg_parts.append(f'<polyline class="bd-actual" points="{x0:.2f},{y0:.2f} {x1:.2f},{y0:.2f}"/>')
        title = f"Start: {base_rem} remaining ({base_painted}/{total_models} painted)"
        actual_svg_parts.append(
            f'<circle class="bd-actual-dot" cx="{x0:.2f}" cy="{y0:.2f}" r="4.5"><title>{_esc(title)}</title></circle>'
        )

    # Checkpoint diamond markers along top rail + subtle vertical guide.
    cp_svg = []
    cp_payload = []
    for cp in sorted(plan.get("checkpoint") or [], key=lambda r: _as_date(r.get("date")) or start_date):
        cd = _as_date(cp.get("date"))
        if cd is None:
            continue
        cx = x_for(cd)
        cy = T + 7
        text = str(cp.get("text") or "").strip()
        diamond = f"{cx:.1f},{cy - 5.5:.1f} {cx + 5.5:.1f},{cy:.1f} {cx:.1f},{cy + 5.5:.1f} {cx - 5.5:.1f},{cy:.1f}"
        cp_svg.append(
            f'<line class="bd-checkpoint-guide" x1="{cx:.1f}" y1="{cy + 6:.1f}" x2="{cx:.1f}" y2="{T + ph}"/>'
            f'<polygon class="bd-checkpoint" points="{diamond}">'
            f'<title>Checkpoint {_esc(_nice_date(cd))}: {_esc(text)}</title></polygon>'
        )
        cp_payload.append({"date": cd.isoformat(), "label": _nice_date(cd), "text": text})

    # Event marker line (if event date is present).
    event_svg = ""
    if ev_date is not None:
        ex = x_for(ev_date)
        ev_lbl = ev_name or "Due"
        event_svg = (
            f'<line class="bd-event-line" x1="{ex:.1f}" y1="{T}" x2="{ex:.1f}" y2="{T + ph}"/>'
            f'<text class="bd-event-lbl" x="{ex - 4:.1f}" y="{T + 12}" text-anchor="end">{_esc(ev_lbl)}</text>'
        )

    # Interactive hover/tap hit columns for every plan week.
    hits_svg = []
    for i, pt in enumerate(curve):
        ws = datetime.date.fromisoformat(pt["weekStart"])
        we = datetime.date.fromisoformat(pt["date"])
        hx0 = x_for(ws)
        hx1 = x_for(we)
        hw = max(8.0, hx1 - hx0)
        if hx0 + hw > L + pw:
            hw = max(4.0, (L + pw) - hx0)
        tip = (
            f"Week of {pt['label']}: target {pt['plannedPainted']}/{total_models} painted "
            f"({pt['plannedRemaining']} left)"
            + (f" - {pt['text']}" if pt["text"] else "")
        )
        hits_svg.append(
            f'<rect class="bd-hit" data-bd-i="{i}" tabindex="0" role="button" '
            f'aria-label="{_esc(tip)}" x="{hx0:.2f}" y="{T}" width="{hw:.2f}" height="{ph}">'
            f'<title>{_esc(tip)}</title></rect>'
        )

    # Empty live 'Today' markers (hidden until 04-analytics.js positions them in the browser).
    today_svg = (
        f'<line id="bd-today-line" class="bd-today" x1="0" y1="{T}" x2="0" y2="{T + ph}" hidden/>'
        f'<text id="bd-today-label" class="bd-today-lbl" x="0" y="{T - 7}" hidden>Today</text>'
    )

    payload = {
        "start": start_date.isoformat(),
        "end": end_date.isoformat(),
        "leftX": L,
        "plotWidth": pw,
        "total": total_models,
        "currentRemaining": current_remaining,
        "workingCopyRemaining": working_copy_rem,
        "weeks": curve,
        "actual": actual_records,
        "checkpoints": cp_payload,
    }

    summary = (
        f"Planned vs actual burn-down from {_nice_date(start_date)} to {_nice_date(end_date)}: "
        f"{current_remaining} of {total_models} models remaining to paint"
    )
    what = str(prio.get("what") or "Build plan")

    return (
        '<section class="burndown-panel" id="bd-panel" aria-label="Planned vs. actual burn-down chart">'
        '<div class="bd-head">'
        '<div>'
        '<div class="picker-kicker">Planned vs. Actual Burn-Down</div>'
        f'<h2 class="picker-title">{_esc(what)}</h2>'
        '</div>'
        f'<span class="picker-sub">{current_remaining} of {total_models} models remaining to paint</span>'
        '</div>'
        '<div class="bd-scroll">'
        f'<svg class="bd-svg" id="bd-svg" viewBox="0 0 {W} {H}" role="img" aria-label="{_esc(summary)}">'
        f'{"".join(grid_svg)}'
        f'{event_svg}'
        f'{"".join(cp_svg)}'
        f'{planned_svg}'
        f'{"".join(actual_svg_parts)}'
        f'{today_svg}'
        f'{"".join(x_labels_svg)}'
        f'<text class="bd-axis-title" x="{L}" y="{T - 9}">Models remaining to paint</text>'
        f'{"".join(hits_svg)}'
        '</svg>'
        '</div>'
        '<div class="bd-foot">'
        '<div class="bd-legend">'
        '<span class="bd-key"><i class="bd-swatch-planned"></i>Planned remaining</span>'
        '<span class="bd-key"><i class="bd-swatch-actual"></i>Actual remaining</span>'
        '<span class="bd-key"><i class="bd-swatch-cp"></i>Checkpoint</span>'
        '<span class="bd-key"><i class="bd-swatch-today"></i>Today (live)</span>'
        '</div>'
        '<div class="bd-readout" id="bd-readout">Hover or tap a week to inspect the target milestone.</div>'
        '</div>'
        f'{_json_script("bd-data", payload)}'
        '</section>'
    )
