"""RFC 5545 subscribable .ics calendar feed generator for Warhammer PoP build plans.

Stdlib-only and strictly deterministic: never reads wall-clock time so
regenerating site artifacts never dirties git.
"""
import datetime
import html
import re

DEFAULT_SITE_URL = "https://kev1112005.github.io/warhammer-pop/"
CRLF = "\r\n"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-") or "plan"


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


def _nice_date(d: datetime.date) -> str:
    return f"{d:%b} {d.day}"


def _short_text(text: str, fallback: str = "", max_len: int = 68) -> str:
    """Concise single-line clause for calendar event SUMMARY lines."""
    raw = " ".join(str(text or "").split()).strip()
    if not raw:
        raw = " ".join(str(fallback or "").split()).strip()
    if not raw:
        return "Hobby milestone"
    # Prefer the first sentence when it is clear and informative.
    first = re.split(r"(?<=[.!?])\s+", raw, maxsplit=1)[0].rstrip(".")
    chosen = first if len(first) >= 8 else raw.rstrip(".")
    if len(chosen) <= max_len:
        return chosen
    cut = chosen[: max_len - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return (cut or chosen[: max_len - 1]) + "\u2026"


def _event_name(prio: dict) -> str:
    m = re.search(r"\bfor\s+([^()]+?)\s*(?:\(|$)", str(prio.get("notes") or ""), re.I)
    return m.group(1).strip() if m else ""


def plan_ics_filename(plan_name: str) -> str:
    return f"plan-{plan_name}.ics"


def escape_ics_text(text: str) -> str:
    """Escape TEXT values per RFC 5545 Section 3.3.11."""
    s = str(text or "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\\", "\\\\")
    s = s.replace(";", "\\;")
    s = s.replace(",", "\\,")
    s = s.replace("\n", "\\n")
    return s


def fold_ics_line(line: str) -> str:
    """Fold a single RFC 5545 content line so every line is <= 75 UTF-8 octets."""
    raw = str(line or "")
    if len(raw.encode("utf-8")) <= 75:
        return raw
    parts = []
    buf = []
    byte_len = 0
    for ch in raw:
        ch_bytes = len(ch.encode("utf-8"))
        if buf and byte_len + ch_bytes > 75:
            parts.append("".join(buf))
            buf = [" ", ch]
            byte_len = 1 + ch_bytes
        else:
            buf.append(ch)
            byte_len += ch_bytes
    if buf:
        parts.append("".join(buf))
    return CRLF.join(parts)


def _week_rows(plan: dict) -> list[tuple[dict, datetime.date, datetime.date]]:
    weeks = []
    for row in (plan or {}).get("week") or []:
        d = _as_date(row.get("date"))
        if d is not None:
            weeks.append((row, d))
    weeks.sort(key=lambda item: item[1])
    out = []
    for i, (row, start) in enumerate(weeks):
        if i + 1 < len(weeks):
            end = weeks[i + 1][1] - datetime.timedelta(days=1)
            if end < start:
                end = start
        else:
            end = start + datetime.timedelta(days=6)
        out.append((row, start, end))
    return out


def _unique_uid(base: str, seen: set[str]) -> str:
    uid = f"{base}@warhammer-pop.local"
    if uid not in seen:
        seen.add(uid)
        return uid
    n = 2
    while f"{base}-{n}@warhammer-pop.local" in seen:
        n += 1
    uid = f"{base}-{n}@warhammer-pop.local"
    seen.add(uid)
    return uid


def build_plan_ics(prio: dict, site_url: str = DEFAULT_SITE_URL) -> str:
    """Build a deterministic, RFC 5545 compliant .ics calendar for a build plan."""
    plan = prio.get("plan") or {}
    what = str(prio.get("what") or "Build Plan").strip()
    goal = str(prio.get("goal") or "").strip()
    notes = str(prio.get("notes") or "").strip()
    plan_name = str(prio.get("plan_name") or "").strip()
    slug_name = _slug(plan_name or what)
    due_date = _as_date(prio.get("due_date") or prio.get("due"))

    weeks = _week_rows(plan)
    checkpoints = []
    for cp in plan.get("checkpoint") or []:
        d = _as_date(cp.get("date"))
        if d is not None:
            checkpoints.append((cp, d))
    checkpoints.sort(key=lambda item: item[1])

    # Strictly deterministic DTSTAMP from the plan's earliest date (never wall-clock today).
    all_dates = [start for _, start, _ in weeks] + [d for _, d in checkpoints]
    if due_date is not None:
        all_dates.append(due_date)
    stamp_date = min(all_dates) if all_dates else datetime.date(2026, 1, 1)
    dtstamp = f"{stamp_date:%Y%m%d}T000000Z"

    base_url = (site_url or DEFAULT_SITE_URL).rstrip("/") + "/"
    plan_url = f"{base_url}plan-{plan_name}.html" if plan_name else base_url

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Warhammer PoP//Build Plan Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_ics_text(f'{what} Build Plan')}",
    ]

    seen_uids: set[str] = set()

    # 1. Weekly plan milestones (all-day event on Monday start date).
    for row, start, end in weeks:
        next_day = start + datetime.timedelta(days=1)
        text = str(row.get("text") or "").strip()
        done_by = str(row.get("done_by") or "").strip()
        short_goal = _short_text(text, fallback=done_by)
        uid = _unique_uid(f"pop-{slug_name}-week-{start:%Y%m%d}", seen_uids)

        desc_parts = []
        if text:
            desc_parts.append(text)
        if done_by:
            desc_parts.append(f"Done by end of week: {done_by}")
        desc_parts.append(f"Week span: {_nice_date(start)} - {_nice_date(end)}")
        desc_parts.append(f"Build plan: {plan_url}")

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
            f"DTEND;VALUE=DATE:{next_day:%Y%m%d}",
            f"SUMMARY:{escape_ics_text(f'[PoP] {what}: {short_goal}')}",
            f"DESCRIPTION:{escape_ics_text(chr(10).join(desc_parts))}",
            f"URL:{plan_url}",
            "CATEGORIES:Warhammer PoP,Build Plan",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ])

    # 2. Checkpoints with a 1-day-prior DISPLAY alarm.
    for cp, d in checkpoints:
        next_day = d + datetime.timedelta(days=1)
        text = str(cp.get("text") or "").strip()
        short_cp = _short_text(text, fallback="Checkpoint")
        uid = _unique_uid(f"pop-{slug_name}-checkpoint-{d:%Y%m%d}", seen_uids)

        desc_parts = [f"Checkpoint for {what}"]
        if text:
            desc_parts.append(text)
        desc_parts.append(f"Build plan: {plan_url}")

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;VALUE=DATE:{d:%Y%m%d}",
            f"DTEND;VALUE=DATE:{next_day:%Y%m%d}",
            f"SUMMARY:{escape_ics_text(f'\u2605 Checkpoint: {what} \u2014 {short_cp}')}",
            f"DESCRIPTION:{escape_ics_text(chr(10).join(desc_parts))}",
            f"URL:{plan_url}",
            "CATEGORIES:Warhammer PoP,Checkpoint",
            "TRANSP:TRANSPARENT",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            "TRIGGER:-P1D",
            f"DESCRIPTION:{escape_ics_text(f'Checkpoint tomorrow: {what} \u2014 {short_cp}')}",
            "END:VALARM",
            "END:VEVENT",
        ])

    # 3. Target / event due date with a 7-day-prior DISPLAY alarm.
    if due_date is not None:
        next_day = due_date + datetime.timedelta(days=1)
        ev_name = _event_name(prio) or what
        summary = f"\U0001f3c6 {ev_name} ({goal})" if goal else f"\U0001f3c6 {ev_name}"
        uid = _unique_uid(f"pop-{slug_name}-event-{due_date:%Y%m%d}", seen_uids)

        desc_parts = [what]
        if goal:
            desc_parts.append(f"Goal: {goal}")
        if notes:
            desc_parts.append(notes)
        desc_parts.append(f"Build plan: {plan_url}")

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;VALUE=DATE:{due_date:%Y%m%d}",
            f"DTEND;VALUE=DATE:{next_day:%Y%m%d}",
            f"SUMMARY:{escape_ics_text(summary)}",
            f"DESCRIPTION:{escape_ics_text(chr(10).join(desc_parts))}",
            f"URL:{plan_url}",
            "CATEGORIES:Warhammer PoP,Event",
            "TRANSP:TRANSPARENT",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            "TRIGGER:-P7D",
            f"DESCRIPTION:{escape_ics_text(f'7 days until {ev_name}: {what}')}",
            "END:VALARM",
            "END:VEVENT",
        ])

    lines.append("END:VCALENDAR")
    return CRLF.join(fold_ics_line(line) for line in lines) + CRLF


def render_calendar_button(plan_name: str, label: str = "Add Plan to Calendar (.ics)") -> str:
    """Render a clean download/subscribe button linking to the plan's .ics file."""
    if not plan_name:
        return ""
    fname = plan_ics_filename(plan_name)
    esc_f = html.escape(fname, quote=True)
    return (
        f'<a class="toggle-btn cal-ics-btn" href="{esc_f}" download="{esc_f}">'
        f'\U0001f4c5 {html.escape(label)}</a>'
    )
