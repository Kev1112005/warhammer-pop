"""Inventory progression, editing, and browser-staging helpers for Warhammer PoP.

Python 3 standard library only. Provides:
- Raw CSV reading & RFC-4180 serialization preserving row order.
- Smart split-and-merge state advancement (`advance_rows`, `advance_inventory_file`)
  plus full row add/edit/delete operations (`add_row`, `edit_row`, `delete_row`,
  `apply_operations`, `validate_rows`) with unified diff generation.
- Compact JSON payload and HTML fragments for the Forge Bench staging strip,
  in-site Pile Editor modal, and Save-to-GitHub / Sync-to-Repo drawer.
"""
from __future__ import annotations

import csv
import difflib
import html
import io
import json
import os
import tempfile
from pathlib import Path

STATES = ("Unbuilt", "Built", "Primed", "Painted")
GAME_SYSTEMS = ("40k", "AoS", "Kill Team", "Warcry")
DEFAULT_REPO = {
    "owner": "Kev1112005",
    "repo": "warhammer-pop",
    "branch": "main",
    "path": "inventory.csv",
}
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


def _normalize_row_dict(raw: dict, *, require_positive_count: bool = True) -> dict:
    """Normalize and validate one inventory row dict matching `summarize.py --check` rules."""
    if not isinstance(raw, dict):
        raise ValueError("Row must be an object.")
    sys_val = str(raw.get("game_system") or "").strip()
    army_val = str(raw.get("army") or "").strip()
    unit_val = str(raw.get("unit_name") or "").strip()
    if not sys_val:
        raise ValueError("game_system is required.")
    if not army_val:
        raise ValueError("army is required.")
    if not unit_val:
        raise ValueError("unit_name is required.")

    raw_count = raw.get("model_count", "")
    if isinstance(raw_count, bool):
        raise ValueError(f"model_count must be an integer (got {raw_count!r}).")
    try:
        count = int(str(raw_count).strip())
    except (TypeError, ValueError):
        raise ValueError(f"model_count {raw_count!r} is not an integer.")
    if require_positive_count and count < 1:
        raise ValueError(f"model_count must be at least 1 (got {count}).")
    if count < 0:
        raise ValueError(f"model_count cannot be negative (got {count}).")

    raw_state = str(raw.get("state") or "").strip()
    low_state = raw_state.lower()
    if low_state in ("", "not set", "unknown", "?"):
        canon_state = ""
    elif low_state in _CANONICAL_STATES:
        canon_state = _CANONICAL_STATES[low_state]
    else:
        raise ValueError(
            f"state {raw_state!r} is not one of {', '.join(STATES)} (or blank for Not set)."
        )

    also_raw = str(raw.get("also_in") or "").strip()
    also_clean_parts: list[str] = []
    if also_raw:
        for token in also_raw.split(";"):
            tok = token.strip()
            if not tok:
                continue
            s_part, sep, a_part = tok.partition("/")
            if not sep or not s_part.strip() or not a_part.strip():
                raise ValueError(f"also_in {tok!r} must look like 40k/Orks.")
            also_clean_parts.append(f"{s_part.strip()}/{a_part.strip()}")

    return {
        "game_system": sys_val,
        "army": army_val,
        "box": str(raw.get("box") or "").strip(),
        "spearhead": str(raw.get("spearhead") or "").strip(),
        "unit_name": unit_val,
        "model_count": str(count),
        "state": canon_state,
        "notes": str(raw.get("notes") or "").strip(),
        "also_in": "; ".join(also_clean_parts),
    }


def validate_rows(rows: list[dict]) -> list[str]:
    """Validate all inventory rows, returning a list of error strings (empty if valid)."""
    problems: list[str] = []
    for idx, row in enumerate(rows, start=2):
        try:
            _normalize_row_dict(row, require_positive_count=False)
        except ValueError as exc:
            problems.append(f"inventory.csv line {idx}: {exc}")
    return problems


def _row_signature(row: dict) -> tuple[str, ...]:
    raw_count = row.get("model_count", "0")
    try:
        cnt = str(int(str(raw_count).strip() or "0"))
    except (TypeError, ValueError):
        cnt = str(raw_count).strip()
    return (
        (row.get("game_system") or "").strip().lower(),
        (row.get("army") or "").strip().lower(),
        (row.get("box") or "").strip(),
        (row.get("spearhead") or "").strip(),
        (row.get("unit_name") or "").strip().lower(),
        cnt,
        _row_state(row),
        (row.get("notes") or "").strip(),
        (row.get("also_in") or "").strip(),
    )


def _find_matching_index(rows: list[dict], match: dict) -> int:
    if not isinstance(match, dict):
        raise ValueError("Match criteria must be an object.")
    want = _row_signature(match)
    hits = [i for i, r in enumerate(rows) if _row_signature(r) == want]
    if not hits:
        label = (match.get("unit_name") or match.get("unit") or "row").strip()
        raise ValueError(f"Matching row for {label!r} not found in inventory.csv.")
    occ = match.get("occurrence", 0)
    try:
        occ_idx = int(occ)
    except (TypeError, ValueError):
        occ_idx = 0
    if 0 <= occ_idx < len(hits):
        return hits[occ_idx]
    return hits[0]


def _fieldnames_for(rows: list[dict]) -> list[str]:
    fieldnames = list(INVENTORY_FIELDS)
    if rows:
        for k in rows[0].keys():
            if k and k not in fieldnames:
                fieldnames.append(k)
    return fieldnames


def _unified_diff(fieldnames: list[str], before: list[dict], after: list[dict]) -> str:
    before_csv = serialize_rows(fieldnames, before)
    after_csv = serialize_rows(fieldnames, after)
    return "".join(
        difflib.unified_diff(
            before_csv.splitlines(keepends=True),
            after_csv.splitlines(keepends=True),
            fromfile="a/inventory.csv",
            tofile="b/inventory.csv",
        )
    )


def _insert_index_for_army(rows: list[dict], game_system: str, army: str) -> int:
    sys_low = game_system.strip().lower()
    army_low = army.strip().lower()
    last_match = -1
    for i, r in enumerate(rows):
        if (
            (r.get("game_system") or "").strip().lower() == sys_low
            and (r.get("army") or "").strip().lower() == army_low
        ):
            last_match = i
    return last_match + 1 if last_match != -1 else len(rows)


def add_row(rows: list[dict], new_row: dict) -> dict:
    """Insert a validated unit row grouped with its army without mutating `rows`."""
    clean = _normalize_row_dict(new_row, require_positive_count=True)
    work = [dict(r) for r in rows]
    insert_at = _insert_index_for_army(work, clean["game_system"], clean["army"])
    work.insert(insert_at, clean)
    fieldnames = _fieldnames_for(rows or work)
    state_lbl = clean["state"] or NOT_SET
    return {
        "rows": work,
        "row": clean,
        "summary": f"Added {clean['model_count']} {clean['unit_name']} ({clean['game_system']} / {clean['army']}, {state_lbl})",
        "diff": _unified_diff(fieldnames, rows, work),
    }


def edit_row(rows: list[dict], match: dict, updated_row: dict) -> dict:
    """Update a matching row in place (or relocate if its army changed) without mutating `rows`."""
    clean = _normalize_row_dict(updated_row, require_positive_count=True)
    work = [dict(r) for r in rows]
    idx = _find_matching_index(work, match)
    old = work[idx]
    same_army = (
        (old.get("game_system") or "").strip().lower() == clean["game_system"].lower()
        and (old.get("army") or "").strip().lower() == clean["army"].lower()
    )
    if same_army:
        work[idx] = clean
    else:
        work.pop(idx)
        insert_at = _insert_index_for_army(work, clean["game_system"], clean["army"])
        work.insert(insert_at, clean)
    fieldnames = _fieldnames_for(rows)
    return {
        "rows": work,
        "row": clean,
        "summary": f"Updated {clean['unit_name']} ({clean['game_system']} / {clean['army']})",
        "diff": _unified_diff(fieldnames, rows, work),
    }


def delete_row(rows: list[dict], match: dict) -> dict:
    """Remove a matching row without mutating `rows`."""
    work = [dict(r) for r in rows]
    idx = _find_matching_index(work, match)
    removed = work.pop(idx)
    fieldnames = _fieldnames_for(rows)
    return {
        "rows": work,
        "removed": removed,
        "summary": (
            f"Removed {removed.get('model_count', '')} {removed.get('unit_name', '')} "
            f"({removed.get('game_system', '')} / {removed.get('army', '')})"
        ).strip(),
        "diff": _unified_diff(fieldnames, rows, work),
    }


def apply_operations(rows: list[dict], operations: list[dict]) -> dict:
    """Apply a mixed sequence of advance/add/edit/delete operations cleanly."""
    work = [dict(r) for r in rows]
    errors: list[dict] = []
    applied = 0
    for idx, op_item in enumerate(operations or ()):
        item = op_item or {}
        kind = str(item.get("op") or "advance").strip().lower()
        try:
            if kind == "advance":
                res = advance_rows(
                    work,
                    item.get("unit", ""),
                    item.get("toState") or item.get("to_state") or "",
                    count=item.get("count"),
                    from_state=item.get("fromState") if "fromState" in item else item.get("from_state"),
                    army=item.get("army"),
                    system=item.get("system"),
                    spearhead=item.get("spearhead"),
                    notes=item.get("notes"),
                )
                work = res["rows"]
                applied += 1
            elif kind == "add":
                res = add_row(work, item.get("row") or {})
                work = res["rows"]
                applied += 1
            elif kind == "edit":
                res = edit_row(work, item.get("match") or {}, item.get("row") or {})
                work = res["rows"]
                applied += 1
            elif kind == "delete":
                res = delete_row(work, item.get("match") or {})
                work = res["rows"]
                applied += 1
            else:
                raise ValueError(f"Unsupported inventory operation {kind!r}.")
        except ValueError as exc:
            errors.append({"index": idx, "operation": item, "reason": str(exc)})

    fieldnames = _fieldnames_for(rows or work)
    diff = _unified_diff(fieldnames, rows, work)
    summary = (
        f"{applied} staged {'change' if applied == 1 else 'changes'}"
        + (f" ({len(errors)} skipped)" if errors else "")
        if applied
        else (f"0 changes applied ({len(errors)} skipped)" if errors else "No staged changes")
    )
    return {
        "rows": work,
        "applied": applied,
        "errors": errors,
        "summary": summary,
        "diff": diff,
        "csv_text": serialize_rows(fieldnames, work),
    }


def staging_source_payload(
    csv_path: Path,
    armies: list[dict] | None = None,
    repo_info: dict | None = None,
) -> dict:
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
    payload: dict = {
        "fields": fieldnames,
        "rows": compact_rows,
        "repo": dict(repo_info or DEFAULT_REPO),
    }
    if armies is not None:
        payload["armies"] = [
            [
                str(a.get("system") or a.get("game_system") or ""),
                str(a.get("army") or ""),
                str(a.get("owner") or ""),
            ]
            for a in armies
        ]
    return payload


def render_edit_pile_banner() -> str:
    """Render the slim banner shown while Edit Pile mode is active on collection pages."""
    return (
        '<div class="edit-pile-banner" id="edit-pile-banner" role="region" '
        'aria-label="Pile editing controls" hidden>'
        '<div class="edit-pile-banner-copy">'
        '<span class="edit-pile-dot" aria-hidden="true"></span>'
        '<span><strong>Edit Pile Mode</strong> · Tap any unit to advance, split, edit, or delete.</span>'
        '</div>'
        '<div class="edit-pile-banner-actions">'
        '<button type="button" class="bench-primary-btn edit-banner-btn" id="edit-banner-add-btn" data-pile-add="1">\uff0b Add Unit</button>'
        '<button type="button" class="toggle-btn edit-banner-btn" id="edit-banner-save-btn" data-open-stage-drawer="1" hidden>Save Changes</button>'
        '<button type="button" class="toggle-btn edit-banner-btn" id="edit-banner-done-btn" data-pile-edit-done="1">Done</button>'
        '</div>'
        '</div>'
    )


def render_pile_editor_modal() -> str:
    """Render the mobile-friendly Add / Advance / Edit / Delete unit modal dialog."""
    sys_opts = "".join(f'<option value="{html.escape(s)}">{html.escape(s)}</option>' for s in GAME_SYSTEMS)
    state_opts = "".join(f'<option value="{s}">{s}</option>' for s in STATES) + '<option value="">Not set</option>'
    state_btns = "".join(
        f'<button type="button" class="chip pe-state-btn" data-pe-target-state="{s}" aria-pressed="false">{s}</button>'
        for s in STATES
    )
    return (
        '<div class="pe-backdrop" id="pile-editor-modal" role="dialog" aria-modal="true" '
        'aria-labelledby="pe-title" hidden>'
        '<div class="pe-dialog">'
        '<div class="pe-head">'
        '<div>'
        '<div class="bench-card-kicker" id="pe-kicker">Pile Inventory Editor</div>'
        '<h2 class="pe-title" id="pe-title">Edit Unit</h2>'
        '</div>'
        '<button type="button" class="toggle-btn stage-close-btn" id="pe-close-btn" aria-label="Close editor">\u2715 Close</button>'
        '</div>'

        '<p class="pe-cross-notice" id="pe-cross-notice" hidden></p>'

        '<div class="pe-mode-tabs" id="pe-mode-tabs" role="tablist" aria-label="Edit mode" hidden>'
        '<button type="button" class="chip" role="tab" id="pe-tab-advance" data-pe-mode="advance" aria-selected="true">Move / Split Progress</button>'
        '<button type="button" class="chip" role="tab" id="pe-tab-details" data-pe-mode="details" aria-selected="false">Edit Details / Delete</button>'
        '</div>'

        '<form class="pe-form" id="pe-form-advance" hidden>'
        '<p class="pe-adv-current" id="pe-adv-current"></p>'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-adv-count">How many models to move?</label>'
        '<div class="pe-adv-count-row">'
        '<input type="number" id="pe-adv-count" class="pe-input pe-count-input" min="1" max="1" value="1" required>'
        '<div class="chip-row pe-presets" id="pe-adv-presets"></div>'
        '</div>'
        '</div>'
        '<div class="pe-field">'
        '<span class="filter-label">New Painting State</span>'
        f'<div class="chip-row pe-state-choices" id="pe-adv-states" role="group" aria-label="Target state">{state_btns}</div>'
        '</div>'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-adv-notes">Optional note to attach</label>'
        '<input type="text" id="pe-adv-notes" class="pe-input" placeholder="e.g. Basecoated, magnetized arms">'
        '</div>'
        '<p class="pe-error" id="pe-adv-error" role="alert" hidden></p>'
        '<div class="pe-actions">'
        '<button type="button" class="toggle-btn" id="pe-adv-cancel">Cancel</button>'
        '<button type="submit" class="bench-primary-btn" id="pe-adv-submit">Stage Progress Move</button>'
        '</div>'
        '</form>'

        '<form class="pe-form" id="pe-form-details">'
        '<div class="pe-field" id="pe-row-picker-wrap" hidden>'
        '<label class="filter-label" for="pe-row-picker">Source row in inventory.csv (merged unit)</label>'
        '<select id="pe-row-picker" class="pe-input"></select>'
        '</div>'
        '<div class="pe-grid-2">'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-sys">Game System</label>'
        f'<select id="pe-sys" class="pe-input" required>{sys_opts}</select>'
        '</div>'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-army">Army</label>'
        '<select id="pe-army" class="pe-input" required></select>'
        '<input type="text" id="pe-army-custom" class="pe-input pe-army-custom" placeholder="Enter new army name" hidden>'
        '</div>'
        '</div>'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-unit">Unit Name</label>'
        '<input type="text" id="pe-unit" class="pe-input" placeholder="e.g. Intercessors" required>'
        '</div>'
        '<div class="pe-grid-2">'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-count">Model Count</label>'
        '<input type="number" id="pe-count" class="pe-input" min="1" value="1" required>'
        '</div>'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-state">Painting State</label>'
        f'<select id="pe-state" class="pe-input">{state_opts}</select>'
        '</div>'
        '</div>'
        '<div class="pe-grid-2">'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-box">Box / Source</label>'
        '<input type="text" id="pe-box" class="pe-input" list="pe-box-list" placeholder="e.g. Skaventide, Combat Patrol">'
        '<datalist id="pe-box-list"></datalist>'
        '</div>'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-spearhead">Spearhead (AoS only)</label>'
        '<input type="text" id="pe-spearhead" class="pe-input" list="pe-spearhead-list" placeholder="Blank for non-Spearhead">'
        '<datalist id="pe-spearhead-list"></datalist>'
        '</div>'
        '</div>'
        '<div class="pe-grid-2">'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-notes">Notes</label>'
        '<input type="text" id="pe-notes" class="pe-input" placeholder="Optional notes">'
        '</div>'
        '<div class="pe-field">'
        '<label class="filter-label" for="pe-also">Also In (optional)</label>'
        '<input type="text" id="pe-also" class="pe-input" placeholder="e.g. 40k/Orks">'
        '</div>'
        '</div>'
        '<p class="pe-error" id="pe-error" role="alert" hidden></p>'
        '<div class="pe-actions pe-actions-split">'
        '<button type="button" class="toggle-btn pe-delete-btn" id="pe-delete-btn" hidden>Delete Unit</button>'
        '<div class="pe-actions-right">'
        '<button type="button" class="toggle-btn" id="pe-cancel-btn">Cancel</button>'
        '<button type="submit" class="bench-primary-btn" id="pe-save-btn">Stage Edit</button>'
        '</div>'
        '</div>'
        '</form>'
        '</div>'
        '</div>'
    )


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


def render_staging_drawer(
    csv_path: Path,
    armies: list[dict] | None = None,
    repo_info: dict | None = None,
) -> str:
    """Render the floating Save/Sync bar, Save-to-GitHub Drawer modal, Pile Editor modal, and source payload."""
    repo = dict(repo_info or DEFAULT_REPO)
    payload = staging_source_payload(Path(csv_path), armies=armies, repo_info=repo)
    repo_slug = f"{repo['owner']}/{repo['repo']}"
    branch = repo["branch"]
    gh_edit_url = f"https://github.com/{repo['owner']}/{repo['repo']}/edit/{branch}/{repo['path']}"
    return (
        '<div class="stage-bar" id="stage-bar" role="region" aria-label="Pending inventory updates" hidden>'
        '<div class="stage-bar-inner">'
        '<div class="stage-bar-info">'
        '<span class="stage-bar-dot" aria-hidden="true"></span>'
        '<strong id="stage-bar-count">0 staged updates</strong>'
        '<span class="stage-bar-sub" id="stage-bar-sub">Ready to save to <code>inventory.csv</code></span>'
        '</div>'
        '<div class="stage-bar-actions">'
        '<button type="button" class="bench-primary-btn stage-open-btn" id="stage-open-drawer-btn">Review &amp; Save</button>'
        '<button type="button" class="toggle-btn stage-bar-clear-btn" id="stage-bar-clear-btn">Clear</button>'
        '</div>'
        '</div>'
        '</div>'

        '<div class="stage-drawer-backdrop" id="stage-drawer" role="dialog" aria-modal="true" '
        'aria-labelledby="stage-drawer-title" hidden>'
        '<div class="stage-drawer-panel">'
        '<div class="stage-drawer-head">'
        '<div>'
        '<div class="bench-card-kicker">Pile \u2192 Repo Sync</div>'
        '<h2 class="stage-drawer-title" id="stage-drawer-title">Save Changes to <code>inventory.csv</code></h2>'
        '</div>'
        '<button type="button" class="toggle-btn stage-close-btn" id="stage-drawer-close" aria-label="Close Sync Drawer">\u2715 Close</button>'
        '</div>'

        '<div class="stage-drawer-summary" id="stage-drawer-summary" aria-live="polite"></div>'

        '<div class="stage-pending-section">'
        '<div class="stage-section-head">'
        '<span class="filter-label">Pending Inventory Changes</span>'
        '<button type="button" class="link-btn" id="stage-clear-all-btn">Clear All</button>'
        '</div>'
        '<ul class="stage-pending-list" id="stage-pending-list"></ul>'
        '</div>'

        '<div class="stage-tabs" role="tablist" aria-label="Save and export methods">'
        '<button type="button" class="chip" role="tab" id="stage-tab-github" data-stage-tab="github" '
        'aria-selected="true" aria-controls="stage-panel-github">Save to GitHub</button>'
        '<button type="button" class="chip" role="tab" id="stage-tab-csv" data-stage-tab="csv" '
        'aria-selected="false" aria-controls="stage-panel-csv">Updated inventory.csv</button>'
        '<button type="button" class="chip" role="tab" id="stage-tab-patch" data-stage-tab="patch" '
        'aria-selected="false" aria-controls="stage-panel-patch">Unified Git Patch</button>'
        '<button type="button" class="chip" role="tab" id="stage-tab-cli" data-stage-tab="cli" '
        'aria-selected="false" aria-controls="stage-panel-cli">CLI Commands</button>'
        '</div>'

        '<div class="stage-tab-panels">'
        '<div class="stage-tab-panel" id="stage-panel-github" role="tabpanel" aria-labelledby="stage-tab-github" data-stage-panel="github">'
        '<div class="gh-conn-bar">'
        '<span class="gh-conn-badge" id="stage-gh-conn-badge">Not connected to GitHub</span>'
        f'<a class="link-btn" id="stage-gh-web-link" href="{html.escape(gh_edit_url)}" target="_blank" rel="noopener">Open in GitHub Editor \u2197</a>'
        '</div>'
        '<details class="gh-setup-card" id="stage-gh-setup">'
        '<summary class="gh-setup-summary">GitHub Token Setup (one-time per device)</summary>'
        '<div class="gh-setup-body">'
        '<p class="gh-setup-help">Commit edits straight to <code>main</code> so GitHub Actions automatically rebuilds and publishes the site (~1 min). '
        'Create a <a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener">Fine-Grained Personal Access Token \u2197</a> '
        f'scoped only to <code>{html.escape(repo_slug)}</code> with <strong>Contents: Read and write</strong>.</p>'
        '<div class="pe-field">'
        '<label class="filter-label" for="stage-gh-token">GitHub Personal Access Token</label>'
        '<input type="password" id="stage-gh-token" class="pe-input" autocomplete="off" spellcheck="false" placeholder="github_pat_...">'
        '</div>'
        '<div class="pe-grid-2">'
        '<div class="pe-field">'
        '<label class="filter-label" for="stage-gh-repo">Repository</label>'
        f'<input type="text" id="stage-gh-repo" class="pe-input" value="{html.escape(repo_slug)}" autocomplete="off">'
        '</div>'
        '<div class="pe-field">'
        '<label class="filter-label" for="stage-gh-branch">Branch</label>'
        f'<input type="text" id="stage-gh-branch" class="pe-input" value="{html.escape(branch)}" autocomplete="off">'
        '</div>'
        '</div>'
        '<div class="gh-setup-actions">'
        '<button type="button" class="bench-primary-btn" id="stage-gh-save-token">Test &amp; Save Token</button>'
        '<button type="button" class="toggle-btn" id="stage-gh-clear-token" hidden>Disconnect</button>'
        '</div>'
        '<p class="gh-status-line" id="stage-gh-setup-status" role="status" aria-live="polite"></p>'
        '<p class="gh-security-note">Stored only in this browser&apos;s localStorage. Never sent anywhere except <code>api.github.com</code> and excluded from Sync &amp; Backup exports.</p>'
        '</div>'
        '</details>'

        '<div class="gh-commit-box">'
        '<div class="pe-field">'
        '<label class="filter-label" for="stage-gh-msg">Commit Message</label>'
        '<input type="text" id="stage-gh-msg" class="pe-input" placeholder="Update inventory.csv from Warhammer PoP">'
        '</div>'
        '<div class="gh-commit-actions">'
        '<button type="button" class="bench-primary-btn" id="stage-gh-push-btn">\u2b06 Commit &amp; Push to GitHub</button>'
        '</div>'
        '<div class="gh-status-line" id="stage-gh-status" role="status" aria-live="polite"></div>'
        '</div>'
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

        '<div class="stage-tab-panel" id="stage-panel-cli" role="tabpanel" aria-labelledby="stage-tab-cli" data-stage-panel="cli" hidden>'
        '<div class="stage-panel-bar">'
        '<span class="stage-panel-hint">Run in your local repository checkout, then commit &amp; push:</span>'
        '<button type="button" class="toggle-btn" id="stage-copy-cli-btn">Copy CLI</button>'
        '</div>'
        '<pre class="stage-code"><code id="stage-output-cli"></code></pre>'
        '</div>'
        '</div>'
        '</div>'
        '</div>'
        f'{render_pile_editor_modal()}'
        f'{_json_script("stage-source-data", payload)}'
    )
