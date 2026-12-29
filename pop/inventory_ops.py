"""Inventory progression and browser-staging helpers for Warhammer PoP.

Python 3 standard library only. Provides:
- Raw CSV reading & RFC-4180 serialization preserving row order.
- Smart split-and-merge state advancement (`advance_rows`, `advance_inventory_file`)
  with unified diff generation.
- Compact JSON payload and HTML fragments for the Forge Bench staging strip
  and Sync-to-Repo drawer (`staging_source_payload`, `render_forge_staging_bar`,
  `render_staging_drawer`).
"""
from __future__ import annotations

import csv
import difflib
import io
import json
import os
import tempfile
from pathlib import Path

STATES = ("Unbuilt", "Built", "Primed", "Painted")
NEXT_STATE = {
    "Unbuilt": "Built",
    "Built": "Primed",
    "Primed": "Painted",
    "": "Unbuilt",
    "Not set": "Unbuilt",
}
INVENTORY_FIELDS = (
    "game_system",
    "army",
    "box",
    "spearhead",
    "unit_name",
    "model_count",
    "state",
    "notes",
    "also_in",
)

NOT_SET = "Not set"
_STATE_RANK = {NOT_SET: -1, "Unbuilt": 0, "Built": 1, "Primed": 2, "Painted": 3}
_CANONICAL_STATES = {s.lower(): s for s in STATES}


def _row_state(row: dict) -> str:
    raw = (row.get("state") or "").strip()
    if raw.lower() in ("", "not set", "unknown", "?"):
        return NOT_SET
    return _CANONICAL_STATES.get(raw.lower(), raw.capitalize())


def _normalize_target_state(raw: str) -> str:
    cleaned = (raw or "").strip()
    norm = _CANONICAL_STATES.get(cleaned.lower())
    if norm is None:
        raise ValueError(
            f"Invalid target state {raw!r}; expected one of {', '.join(STATES)}."
        )
    return norm


def _normalize_source_state(raw: str) -> str:
    cleaned = (raw or "").strip()
    low = cleaned.lower()
    if low in ("", "not set", "unknown", "?"):
        return NOT_SET
    norm = _CANONICAL_STATES.get(low)
    if norm is None:
        raise ValueError(
            f"Invalid source state {raw!r}; expected one of {', '.join(STATES)}, or 'Not set'."
        )
    return norm


def _merge_notes(existing: str, extra: str | None) -> str:
    if extra is None:
        return existing or ""
    cleaned_extra = extra.strip()
    if not cleaned_extra:
        return ""
    cleaned_existing = (existing or "").strip()
    if not cleaned_existing:
        return cleaned_extra
    if cleaned_extra.lower() in cleaned_existing.lower():
        return cleaned_existing
    return f"{cleaned_existing}; {cleaned_extra}"


def _dest_key(row: dict, state: str) -> tuple[str, ...]:
    return (
        (row.get("game_system") or "").strip(),
        (row.get("army") or "").strip(),
        (row.get("box") or "").strip(),
        (row.get("spearhead") or "").strip(),
        (row.get("unit_name") or "").strip().lower(),
        state,
        (row.get("also_in") or "").strip(),
    )


def _filter_scope(
    indexed: list[tuple[int, dict]],
    field: str,
    value: str | None,
    *,
    allow_empty_exact: bool = False,
) -> list[tuple[int, dict]]:
    if value is None:
        return indexed
    v = value.strip()
    if not v:
        if allow_empty_exact:
            return [(i, r) for i, r in indexed if (r.get(field) or "").strip() == ""]
        return indexed
    v_low = v.lower()
    exact = [(i, r) for i, r in indexed if (r.get(field) or "").strip().lower() == v_low]
    if exact:
        return exact
    return [(i, r) for i, r in indexed if v_low in (r.get(field) or "").strip().lower()]


def _json_script(element_id: str, data) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/json" id="{element_id}">{text}</script>'


def read_raw_rows(csv_path: Path) -> tuple[list[str], list[dict]]:
    """Read inventory.csv preserving exact row order and columns.

    Normalizes missing trailing columns (such as `also_in` on 8-field rows) to "".
    """
    path = Path(csv_path)
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames) if reader.fieldnames else list(INVENTORY_FIELDS)
        rows: list[dict] = []
        for raw in reader:
            if not any((v or "").strip() for k, v in raw.items() if k is not None and isinstance(v, str)):
                continue
            row = {field: ("" if raw.get(field) is None else raw.get(field)) for field in fieldnames}
            rows.append(row)
    return fieldnames, rows


def serialize_rows(fieldnames: list[str], rows: list[dict]) -> str:
    """Serialize rows as clean RFC-4180 CSV with LF line endings."""
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=list(fieldnames),
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL,
        extrasaction="ignore",
    )
    writer.writeheader()
    for row in rows:
        writer.writerow({field: ("" if row.get(field) is None else row.get(field)) for field in fieldnames})
    return buf.getvalue()


def advance_rows(
    rows: list[dict],
    unit_query: str,
    to_state: str,
    *,
    count: int | None = None,
    from_state: str | None = None,
    army: str | None = None,
    system: str | None = None,
    spearhead: str | None = None,
    notes: str | None = None,
) -> dict:
    """Advance models of a unit to `to_state` with smart split & merge.

    Does not mutate `rows`. Returns a dict with updated rows, summary, and unified diff.
    """
    query = (unit_query or "").strip()
    if not query:
        raise ValueError("Unit query cannot be empty.")

    norm_to = _normalize_target_state(to_state)
    norm_from_explicit = _normalize_source_state(from_state) if from_state is not None else None
    if norm_from_explicit is not None and norm_from_explicit == norm_to:
        raise ValueError(f"Source state and target state are both {norm_to!r}.")

    indexed = list(enumerate(rows))
    scoped = _filter_scope(indexed, "game_system", system)
    scoped = _filter_scope(scoped, "army", army)
    scoped = _filter_scope(scoped, "spearhead", spearhead, allow_empty_exact=True)

    q_low = query.lower()
    exact_matches = [(i, r) for i, r in scoped if (r.get("unit_name") or "").strip().lower() == q_low]
    if exact_matches:
        matched = exact_matches
    else:
        matched = [(i, r) for i, r in scoped if q_low in (r.get("unit_name") or "").strip().lower()]

    if not matched:
        all_names = sorted({(r.get("unit_name") or "").strip() for r in rows if (r.get("unit_name") or "").strip()})
        suggestions = difflib.get_close_matches(query, all_names, n=5, cutoff=0.4)
        hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
        raise ValueError(f"No unit matching {unit_query!r}.{hint}")

    distinct_units: dict[tuple[str, str, str], str] = {}
    for _, r in matched:
        sys_val = (r.get("game_system") or "").strip()
        army_val = (r.get("army") or "").strip()
        unit_val = (r.get("unit_name") or "").strip()
        key = (sys_val.lower(), army_val.lower(), unit_val.lower())
        distinct_units.setdefault(key, f"{unit_val} ({sys_val} / {army_val})")

    if len(distinct_units) > 1:
        listing = ", ".join(distinct_units.values())
        raise ValueError(
            f"Ambiguous unit query {unit_query!r} matches multiple units: {listing}. "
            "Use a more exact name or pass --army / --system."
        )

    matched_unit_name = (matched[0][1].get("unit_name") or "").strip()
    matched_army = (matched[0][1].get("army") or "").strip()
    matched_system = (matched[0][1].get("game_system") or "").strip()

    if norm_from_explicit is not None:
        actual_from = norm_from_explicit
        source_rows = [(i, r) for i, r in matched if _row_state(r) == actual_from]
        if not source_rows:
            avail_states = sorted({_row_state(r) for _, r in matched}, key=lambda s: _STATE_RANK.get(s, 99))
            raise ValueError(
                f"No {actual_from!r} models found for {matched_unit_name!r} "
                f"(available states: {', '.join(avail_states)})."
            )
    else:
        non_target = [(i, r) for i, r in matched if _row_state(r) != norm_to]
        if not non_target:
            raise ValueError(f"All matched models of {matched_unit_name!r} are already {norm_to}.")
        present_states = sorted(
            {_row_state(r) for _, r in non_target},
            key=lambda s: _STATE_RANK.get(s, 99),
        )
        if len(present_states) == 1:
            actual_from = present_states[0]
        else:
            target_rank = _STATE_RANK[norm_to]
            earlier = [s for s in present_states if _STATE_RANK.get(s, 99) < target_rank]
            if earlier:
                actual_from = earlier[0]
            else:
                raise ValueError(
                    f"Ambiguous source state for {matched_unit_name!r} "
                    f"(states: {', '.join(present_states)}); pass --from to choose one."
                )
        source_rows = [(i, r) for i, r in non_target if _row_state(r) == actual_from]

    distinct_spearheads = sorted({(r.get("spearhead") or "").strip() for _, r in source_rows})
    if len(distinct_spearheads) > 1 and spearhead is None:
        labels = [sh if sh else "(no spearhead / Extras)" for sh in distinct_spearheads]
        raise ValueError(
            f"Ambiguous spearhead scope for {matched_unit_name!r} ({actual_from}): "
            f"{', '.join(labels)}. Pass --spearhead to disambiguate."
        )

    available = sum(int((r.get("model_count") or "0").strip()) for _, r in source_rows)
    if available <= 0:
        raise ValueError(f"Matched row(s) for {matched_unit_name!r} ({actual_from}) have 0 models.")

    if count is None:
        move_count = available
    else:
        if isinstance(count, bool) or not isinstance(count, int):
            raise ValueError(f"count must be a positive integer (got {count!r}).")
        if count < 1:
            raise ValueError(f"count must be at least 1 (got {count}).")
        if count > available:
            raise ValueError(
                f"Cannot move {count} models of {matched_unit_name!r} ({actual_from}); "
                f"only {available} available."
            )
        move_count = count

    # Work on fresh row copies so the input list is never mutated.
    work = [dict(r) for r in rows]
    src_refs = [work[i] for i, _ in source_rows]

    remaining = move_count
    for src in src_refs:
        if remaining <= 0:
            break
        avail = int((src.get("model_count") or "0").strip())
        if avail <= 0:
            continue
        take = min(avail, remaining)
        remaining -= take
        left = avail - take
        target_key = _dest_key(src, norm_to)

        dest = None
        for candidate in work:
            if candidate is not src and _dest_key(candidate, _row_state(candidate)) == target_key:
                dest = candidate
                break

        if dest is not None:
            dest_count = int((dest.get("model_count") or "0").strip())
            dest["model_count"] = str(dest_count + take)
            if notes is not None:
                dest["notes"] = _merge_notes(dest.get("notes", ""), notes)
            if left == 0:
                work.remove(src)
            else:
                src["model_count"] = str(left)
        else:
            new_row = dict(src)
            new_row["model_count"] = str(take)
            new_row["state"] = norm_to
            new_row["notes"] = _merge_notes(src.get("notes", ""), notes)
            pos = work.index(src)
            if left == 0:
                work[pos] = new_row
            else:
                src["model_count"] = str(left)
                work.insert(pos + 1, new_row)

    fieldnames = list(INVENTORY_FIELDS)
    if rows:
        for k in rows[0].keys():
            if k and k not in fieldnames:
                fieldnames.append(k)

    before_csv = serialize_rows(fieldnames, rows)
    after_csv = serialize_rows(fieldnames, work)
    diff_str = "".join(
        difflib.unified_diff(
            before_csv.splitlines(keepends=True),
            after_csv.splitlines(keepends=True),
            fromfile="a/inventory.csv",
            tofile="b/inventory.csv",
        )
    )

    model_word = "model" if move_count == 1 else "models"
    summary = (
        f"Moved {move_count} {model_word} of {matched_unit_name} "
        f"({matched_system} / {matched_army}): {actual_from} -> {norm_to}"
    )
    return {
        "rows": work,
        "moved": move_count,
        "from_state": actual_from,
        "to_state": norm_to,
        "unit": matched_unit_name,
        "army": matched_army,
        "system": matched_system,
        "summary": summary,
        "diff": diff_str,
    }


def advance_inventory_file(
    csv_path: Path,
    unit_query: str,
    to_state: str,
    *,
    count: int | None = None,
    from_state: str | None = None,
    army: str | None = None,
    system: str | None = None,
    spearhead: str | None = None,
    notes: str | None = None,
    dry_run: bool = False,
) -> dict:
    """Advance unit progress in `csv_path`, writing atomically unless `dry_run=True`."""
    path = Path(csv_path)
    fieldnames, rows = read_raw_rows(path)
    result = advance_rows(
        rows,
        unit_query,
        to_state,
        count=count,
        from_state=from_state,
        army=army,
        system=system,
        spearhead=spearhead,
        notes=notes,
    )
    if not dry_run:
        text = serialize_rows(fieldnames, result["rows"])
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(text)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, path)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
    return result


def staging_source_payload(csv_path: Path) -> dict:
    """Build a compact array-of-arrays JSON payload representing `inventory.csv`."""
    fieldnames, rows = read_raw_rows(Path(csv_path))
    compact_rows = []
    for row in rows:
        item = []
        for field in fieldnames:
            val = row.get(field, "")
            if field == "model_count":
                try:
                    item.append(int((val or "0").strip()))
                except ValueError:
                    item.append(0)
            else:
                item.append(val)
        compact_rows.append(item)
    return {"fields": fieldnames, "rows": compact_rows}


def render_forge_staging_bar() -> str:
    """Render the compact bench-to-repo staging strip for the Forge Timer card."""
    state_opts = "".join(
        f'<option value="{s}">{s}</option>' for s in STATES
    )
    return (
        '<div class="stage-forge-strip" id="stage-forge-strip" aria-label="Stage unit progress for inventory.csv">'
        '<div class="stage-forge-head">'
        '<span class="filter-label">Stage Progress to Repo</span>'
        '<span class="stage-forge-hint" id="stage-forge-hint">Staged locally until you sync to <code>inventory.csv</code></span>'
        '</div>'
        '<div class="stage-forge-controls">'
        '<label class="stage-forge-field" for="stage-forge-count">'
        '<span>Move</span>'
        '<input type="number" id="stage-forge-count" class="stage-count-input" min="1" max="1" value="1" aria-label="Models to advance">'
        '<span class="stage-forge-max" id="stage-forge-max">of 1</span>'
        '</label>'
        '<span class="stage-arrow" aria-hidden="true">\u2192</span>'
        '<label class="stage-forge-field" for="stage-forge-state">'
        '<span class="stage-sr-only">Target state</span>'
        f'<select id="stage-forge-state" class="stage-state-select" aria-label="Target painting state">{state_opts}</select>'
        '</label>'
        '<button type="button" class="bench-primary-btn stage-add-btn" id="stage-forge-add-btn">\uff0b Stage Progress</button>'
        '</div>'
        '<div class="stage-forge-status" id="stage-forge-status" aria-live="polite"></div>'
        '</div>'
    )


def render_staging_drawer(csv_path: Path) -> str:
    """Render the floating Sync-to-Repo bar, Sync Drawer modal, and compact source payload."""
    payload = staging_source_payload(Path(csv_path))
    return (
        '<div class="stage-bar" id="stage-bar" role="region" aria-label="Pending inventory updates" hidden>'
        '<div class="stage-bar-inner">'
        '<div class="stage-bar-info">'
        '<span class="stage-bar-dot" aria-hidden="true"></span>'
        '<strong id="stage-bar-count">0 staged updates</strong>'
        '<span class="stage-bar-sub" id="stage-bar-sub">Ready to sync back to <code>inventory.csv</code></span>'
        '</div>'
        '<div class="stage-bar-actions">'
        '<button type="button" class="bench-primary-btn stage-open-btn" id="stage-open-drawer-btn">Open Sync Drawer</button>'
        '<button type="button" class="toggle-btn stage-bar-clear-btn" id="stage-bar-clear-btn">Clear</button>'
        '</div>'
        '</div>'
        '</div>'

        '<div class="stage-drawer-backdrop" id="stage-drawer" role="dialog" aria-modal="true" '
        'aria-labelledby="stage-drawer-title" hidden>'
        '<div class="stage-drawer-panel">'
        '<div class="stage-drawer-head">'
        '<div>'
        '<div class="bench-card-kicker">Bench \u2192 Repo Sync</div>'
        '<h2 class="stage-drawer-title" id="stage-drawer-title">Sync Staged Progress to <code>inventory.csv</code></h2>'
        '</div>'
        '<button type="button" class="toggle-btn stage-close-btn" id="stage-drawer-close" aria-label="Close Sync Drawer">\u2715 Close</button>'
        '</div>'

        '<div class="stage-drawer-summary" id="stage-drawer-summary" aria-live="polite"></div>'

        '<div class="stage-pending-section">'
        '<div class="stage-section-head">'
        '<span class="filter-label">Pending Staged Transitions</span>'
        '<button type="button" class="link-btn" id="stage-clear-all-btn">Clear All</button>'
        '</div>'
        '<ul class="stage-pending-list" id="stage-pending-list"></ul>'
        '</div>'

        '<div class="stage-tabs" role="tablist" aria-label="Sync output formats">'
        '<button type="button" class="chip" role="tab" id="stage-tab-cli" data-stage-tab="cli" '
        'aria-selected="true" aria-controls="stage-panel-cli">CLI Commands</button>'
        '<button type="button" class="chip" role="tab" id="stage-tab-csv" data-stage-tab="csv" '
        'aria-selected="false" aria-controls="stage-panel-csv">Updated inventory.csv</button>'
        '<button type="button" class="chip" role="tab" id="stage-tab-patch" data-stage-tab="patch" '
        'aria-selected="false" aria-controls="stage-panel-patch">Unified Git Patch</button>'
        '</div>'

        '<div class="stage-tab-panels">'
        '<div class="stage-tab-panel" id="stage-panel-cli" role="tabpanel" aria-labelledby="stage-tab-cli" data-stage-panel="cli">'
        '<div class="stage-panel-bar">'
        '<span class="stage-panel-hint">Run in your local repository checkout, then commit &amp; push:</span>'
        '<button type="button" class="toggle-btn" id="stage-copy-cli-btn">Copy CLI</button>'
        '</div>'
        '<pre class="stage-code"><code id="stage-output-cli"></code></pre>'
        '</div>'

        '<div class="stage-tab-panel" id="stage-panel-csv" role="tabpanel" aria-labelledby="stage-tab-csv" data-stage-panel="csv" hidden>'
        '<div class="stage-panel-bar">'
        '<span class="stage-panel-hint">Replace <code>inventory.csv</code> in your repository root:</span>'
        '<div class="stage-panel-btns">'
        '<button type="button" class="bench-primary-btn" id="stage-download-csv-btn">\u2b07 Download inventory.csv</button>'
        '<button type="button" class="toggle-btn" id="stage-copy-csv-btn">Copy CSV</button>'
        '</div>'
        '</div>'
        '<pre class="stage-code"><code id="stage-output-csv"></code></pre>'
        '</div>'

        '<div class="stage-tab-panel" id="stage-panel-patch" role="tabpanel" aria-labelledby="stage-tab-patch" data-stage-panel="patch" hidden>'
        '<div class="stage-panel-bar">'
        '<span class="stage-panel-hint">Pipe into <code>git apply</code> from your repository root:</span>'
        '<button type="button" class="toggle-btn" id="stage-copy-patch-btn">Copy Patch</button>'
        '</div>'
        '<pre class="stage-code"><code id="stage-output-patch"></code></pre>'
        '</div>'
        '</div>'
        '</div>'
        '</div>'
        f'{_json_script("stage-source-data", payload)}'
    )
