"""Paint recipes loader, paint-rack deduplicator, HTML renderers, and PaintRecipe Studio parser.

Python 3 standard library only. Source data lives in recipes.csv.
"""
import csv
import html
import re
from pathlib import Path

VALID_STAGES = ("Base", "Shade", "Contrast", "Layer", "Dry", "Highlight", "Technical")
PIPELINE_STAGES = ("Base", "Contrast", "Shade", "Layer", "Dry", "Highlight", "Technical")
STAGE_ORDER = {stage: idx for idx, stage in enumerate(PIPELINE_STAGES)}
STAGE_CANON = {stage.lower(): stage for stage in VALID_STAGES}
STAGE_ALIASES = {
    **STAGE_CANON,
    "basecoat": "Base",
    "wash": "Shade",
    "drybrush": "Dry",
    "edge": "Highlight",
    "edge highlight": "Highlight",
    "glaze": "Layer",
}

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

RECIPE_CSV_FIELDS = (
    "recipe_id",
    "game_system",
    "army",
    "plan",
    "title",
    "summary",
    "step_order",
    "stage",
    "paint",
    "brand",
    "hex",
    "note",
)

REQUIRED_FIELDS = (
    "recipe_id",
    "game_system",
    "army",
    "title",
    "step_order",
    "stage",
    "paint",
    "hex",
)

CHEVRON_SVG = (
    '<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5 7.5l5 5 5-5"/></svg>'
)

_MD_STEP_PREFIX_RE = re.compile(r"^\s*(?:(?:\d+[.)])|(?:[-*\u2022]))\s+(?:\[[ xX]\]\s+)?(?P<rest>.+?)\s*$")
_MD_STAGE_BRACKET_RE = re.compile(r"^\[(?P<stage>[^\]]+)\]\s*(?P<rest>.+)$")
_MD_STAGE_BOLD_RE = re.compile(r"^(?:\*\*|__)(?P<stage>[^*_]+?)(?::)?(?:\*\*|__)\s*:?\s*(?P<rest>.+)$")
_MD_STAGE_PLAIN_RE = re.compile(
    r"^(?P<stage>Basecoat|Base|Shade|Wash|Contrast|Layer|Drybrush|Dry|Edge\s+Highlight|Edge|Highlight|Technical)\s*:\s*(?P<rest>.+)$",
    re.I,
)
_MD_HEX_TOKEN_RE = re.compile(
    r"(?:\(\s*(?:(?P<brand_in_paren>[A-Za-z][A-Za-z0-9 '&.-]*?)\s*[,·|]\s*)?`?(?P<hex_paren>#[0-9A-Fa-f]{6})`?\s*\)"
    r"|`(?P<hex_tick>#[0-9A-Fa-f]{6})`"
    r"|(?P<hex_bare>#[0-9A-Fa-f]{6}))"
)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "unknown"


def esc(text) -> str:
    return html.escape(str(text))


def _clean(row: dict, key: str) -> str:
    return (row.get(key) or "").strip()


def load_recipes(
    recipes_path: Path,
    armies: list[dict],
    prios: list[dict],
    problems: list[str],
) -> list[dict]:
    """Read and validate recipes.csv into recipe dicts grouped by recipe_id."""
    path = Path(recipes_path)
    if not path.exists():
        return []

    army_lookup: dict[tuple[str, str], tuple[str, str]] = {}
    army_iter = armies.values() if isinstance(armies, dict) else (armies or ())
    for a in army_iter:
        sys_name = (a.get("system") or a.get("game_system") or "").strip()
        army_name = (a.get("army") or "").strip()
        if sys_name and army_name:
            army_lookup[(sys_name.lower(), army_name.lower())] = (sys_name, army_name)

    known_plans: set[str] = set()
    for p in prios or ():
        pname = (p.get("plan_name") or "").strip()
        if pname:
            known_plans.add(slug(pname))
        elif isinstance(p.get("plan"), str) and p["plan"].strip():
            known_plans.add(slug(p["plan"].strip()))
    plans_dir = path.parent / "plans"

    fname = path.name
    grouped: dict[str, dict] = {}
    recipe_order: list[str] = []

    with path.open(newline="", encoding="utf-8") as f:
        for line, row in enumerate(csv.DictReader(f), start=2):
            if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                continue

            row_problems: list[str] = []
            missing = [col for col in REQUIRED_FIELDS if not _clean(row, col)]
            if missing:
                row_problems.append(f"{fname} line {line}: missing required field(s): {', '.join(missing)}")

            recipe_id = _clean(row, "recipe_id")
            game_system = _clean(row, "game_system")
            army = _clean(row, "army")
            plan_raw = _clean(row, "plan")
            title = _clean(row, "title")
            summary = _clean(row, "summary")
            step_order_raw = _clean(row, "step_order")
            stage_raw = _clean(row, "stage")
            paint = _clean(row, "paint")
            brand = _clean(row, "brand")
            hex_raw = _clean(row, "hex")
            note = _clean(row, "note")

            step_order = 0
            if step_order_raw:
                try:
                    step_order = int(step_order_raw)
                    if step_order < 1:
                        row_problems.append(
                            f"{fname} line {line}: step_order {step_order_raw!r} must be a positive integer"
                        )
                except ValueError:
                    row_problems.append(f"{fname} line {line}: step_order {step_order_raw!r} is not an integer")

            stage = ""
            if stage_raw:
                stage = STAGE_CANON.get(stage_raw.lower(), "")
                if not stage:
                    row_problems.append(
                        f"{fname} line {line}: stage {stage_raw!r} is not one of {', '.join(VALID_STAGES)}"
                    )

            hex_val = ""
            if hex_raw:
                if not HEX_RE.match(hex_raw):
                    row_problems.append(f"{fname} line {line}: hex {hex_raw!r} must look like #RRGGBB")
                else:
                    hex_val = hex_raw.upper()

            sys_canon, army_canon = game_system, army
            if game_system and army:
                matched_army = army_lookup.get((game_system.lower(), army.lower()))
                if matched_army is None:
                    row_problems.append(f"{fname} line {line}: unknown army {game_system}/{army}")
                else:
                    sys_canon, army_canon = matched_army

            plan_slug = ""
            if plan_raw:
                plan_slug = slug(plan_raw)
                plan_file = plans_dir / f"{plan_slug}.csv"
                if plan_slug not in known_plans and not plan_file.exists():
                    row_problems.append(
                        f"{fname} line {line}: plan {plan_raw!r} does not match a known priority plan or plans/{plan_slug}.csv"
                    )

            if row_problems:
                problems.extend(row_problems)
                continue

            if recipe_id not in grouped:
                recipe_order.append(recipe_id)
                grouped[recipe_id] = {
                    "id": recipe_id,
                    "armyId": f"{slug(sys_canon)}-{slug(army_canon)}",
                    "army": army_canon,
                    "system": sys_canon,
                    "plan": plan_slug,
                    "title": title,
                    "summary": summary,
                    "_steps": [],
                }
            else:
                rec = grouped[recipe_id]
                if not rec["summary"] and summary:
                    rec["summary"] = summary
                if not rec["plan"] and plan_slug:
                    rec["plan"] = plan_slug

            grouped[recipe_id]["_steps"].append(
                (
                    step_order,
                    line,
                    {
                        "stage": stage,
                        "paint": paint,
                        "brand": brand,
                        "hex": hex_val,
                        "note": note,
                    },
                )
            )

    recipes: list[dict] = []
    for rid in recipe_order:
        rec = grouped[rid]
        ordered_steps = [step for _, _, step in sorted(rec.pop("_steps"), key=lambda item: (item[0], item[1]))]
        rec["steps"] = ordered_steps
        recipes.append(rec)
    return recipes


def dedupe_paints(recipes: list[dict]) -> list[dict]:
    """Deduplicate paints by (paint.lower(), brand.lower()) and sort by pipeline stage then paint name."""
    by_key: dict[tuple[str, str], dict] = {}
    for recipe in recipes:
        recipe_title = recipe.get("title") or recipe.get("id") or ""
        for step in recipe.get("steps", ()):
            paint = (step.get("paint") or "").strip()
            brand = (step.get("brand") or "").strip()
            if not paint:
                continue
            dedupe_id = (paint.lower(), brand.lower())
            stage = STAGE_CANON.get((step.get("stage") or "").strip().lower(), (step.get("stage") or "").strip())
            hex_val = (step.get("hex") or "").strip().upper()
            if dedupe_id not in by_key:
                key_src = f"{brand}-{paint}" if brand else paint
                by_key[dedupe_id] = {
                    "key": slug(key_src),
                    "paint": paint,
                    "brand": brand,
                    "hex": hex_val,
                    "stages": [],
                    "recipes": [],
                }
            entry = by_key[dedupe_id]
            if not entry["hex"] and hex_val:
                entry["hex"] = hex_val
            if stage and stage not in entry["stages"]:
                entry["stages"].append(stage)
            if recipe_title and recipe_title not in entry["recipes"]:
                entry["recipes"].append(recipe_title)

    paints: list[dict] = []
    for entry in by_key.values():
        entry["stages"].sort(key=lambda s: (STAGE_ORDER.get(s, 99), s.lower()))
        entry["count"] = len(entry["recipes"])
        paints.append(entry)

    paints.sort(
        key=lambda item: (
            min((STAGE_ORDER.get(s, 99) for s in item["stages"]), default=99),
            item["paint"].lower(),
            item["brand"].lower(),
        )
    )
    return paints


def render_recipe_card(recipe: dict, open_by_default: bool = False) -> str:
    """Render a single expandable Paint Recipe card with hex swatches, brand badge, step check-offs, and Copy button."""
    steps = recipe.get("steps", [])
    swatches = "".join(
        f'<span class="rc-mini-swatch" style="--sw:{esc(st["hex"])}" title="{esc(st["paint"])}"></span>'
        for st in steps
    )
    copy_lines = [f'{recipe["title"]} ({recipe["army"]})'] + [
        f'{i + 1}. [{st["stage"]}] {st["paint"]} ({st["hex"]}) - {st["note"]}'
        for i, st in enumerate(steps)
    ]
    copy_payload = "\n".join(copy_lines)
    steps_html = []
    for idx, st in enumerate(steps):
        step_key = f'{recipe["id"]}:{idx}'
        brand = (st.get("brand") or "").strip()
        brand_html = f'<span class="rc-brand">{esc(brand)}</span>' if brand else ""
        steps_html.append(
            '<li class="rc-step">'
            '<label class="rc-step-label">'
            f'<input type="checkbox" data-recipe-step="{esc(step_key)}" aria-label="{esc(st["stage"] + ": " + st["paint"])}">'
            '<span class="rc-check-box" aria-hidden="true"></span>'
            f'<span class="rc-swatch" style="--sw:{esc(st["hex"])}" aria-hidden="true"></span>'
            '<span class="rc-step-body">'
            f'<span class="rc-step-top"><span class="rc-stage">{esc(st["stage"])}</span>'
            f'<strong class="rc-paint">{esc(st["paint"])}</strong>'
            f'{brand_html}'
            f'<code class="rc-hex">{esc(st["hex"])}</code></span>'
            f'<span class="rc-note">{esc(st["note"])}</span>'
            '</span></label></li>'
        )
    open_attr = " open" if open_by_default else ""
    return (
        f'<details class="recipe-card" data-recipe-army="{esc(recipe["armyId"])}" data-recipe-id="{esc(recipe["id"])}"{open_attr}>'
        '<summary class="recipe-summary">'
        '<div class="recipe-head-left">'
        f'<span class="recipe-army-tag">{esc(recipe["army"])}</span>'
        f'<h4 class="recipe-title">{esc(recipe["title"])}</h4>'
        '</div>'
        '<div class="recipe-head-right">'
        f'<span class="rc-mini-strip" aria-hidden="true">{swatches}</span>'
        f'<span class="recipe-caret" aria-hidden="true">{CHEVRON_SVG}</span>'
        '</div></summary>'
        '<div class="recipe-body">'
        f'<p class="recipe-summary-text">{esc(recipe["summary"])}</p>'
        f'<ol class="recipe-steps">{"".join(steps_html)}</ol>'
        '<div class="recipe-foot">'
        f'<span class="rc-progress" data-recipe-progress="{esc(recipe["id"])}">0/{len(steps)} steps</span>'
        f'<button type="button" class="toggle-btn rc-copy-btn" data-copy-recipe="{esc(copy_payload)}">\U0001f4cb Copy Paint List</button>'
        '</div></div></details>'
    )


def render_army_recipes(army_id: str, recipes: list[dict]) -> str:
    """Render matching Paint Recipe cards inside an army section with a compact unique-paint count."""
    matched = [r for r in recipes if r.get("armyId") == army_id]
    if not matched:
        return ""
    paints = dedupe_paints(matched)
    cards = "".join(render_recipe_card(r, open_by_default=False) for r in matched)
    r_word = "recipe" if len(matched) == 1 else "recipes"
    p_word = "paint" if len(paints) == 1 else "paints"
    return (
        '<div class="army-recipes" aria-label="Curated paint recipes">'
        '<div class="army-recipes-head">'
        '<span class="army-recipes-kicker">\U0001f3a8 Curated Paint Recipes</span>'
        f'<span class="army-recipes-meta">{len(matched)} {r_word} \u00b7 {len(paints)} unique {p_word} \u00b7 swatches &amp; step check-offs</span>'
        '</div>'
        f'<div class="recipe-grid">{cards}</div>'
        '</div>'
    )


def render_paint_shopping_list(
    recipes: list[dict],
    scope_id: str,
    heading: str = "Paint Rack & Shopping List",
    subtitle: str = "",
) -> str:
    """Render an interactive deduplicated Paint Rack & Shopping List panel for a set of recipes."""
    paints = dedupe_paints(recipes)
    if not paints:
        return ""

    sid = slug(scope_id)
    prefix = sid if sid.startswith("rack-") else f"rack-{sid}"
    n_paints = len(paints)
    n_recipes = len(recipes)
    r_word = "recipe" if n_recipes == 1 else "recipes"
    p_word = "paint" if n_paints == 1 else "paints"
    sub_text = subtitle or (
        f"{n_paints} unique {p_word} across {n_recipes} {r_word} "
        "\u2014 tick off pots on your rack to build your shopping list."
    )

    items_html = []
    for p in paints:
        brand = p["brand"]
        brand_html = f'<span class="rack-brand">{esc(brand)}</span>' if brand else ""
        stage_pills = "".join(
            f'<span class="rack-stage rack-stage-{slug(st)}">{esc(st)}</span>'
            for st in p["stages"]
        )
        recipes_joined = ", ".join(p["recipes"])
        use_badge = (
            f'<span class="rack-use-count" title="Used in {p["count"]} recipes">\u00d7{p["count"]}</span>'
            if p["count"] > 1
            else ""
        )
        items_html.append(
            f'<li class="rack-item" data-rack-item="{esc(p["key"])}" '
            f'data-paint-name="{esc(p["paint"])}" '
            f'data-paint-brand="{esc(brand)}" '
            f'data-paint-hex="{esc(p["hex"])}" '
            f'data-paint-stages="{esc(",".join(p["stages"]))}" '
            f'data-paint-recipes="{esc(" | ".join(p["recipes"]))}">'
            '<label class="rack-label">'
            f'<input type="checkbox" data-rack-paint="{esc(p["key"])}" aria-label="{esc("Owned: " + p["paint"])}">'
            '<span class="rack-check-box" aria-hidden="true"></span>'
            f'<span class="rack-swatch" style="--sw:{esc(p["hex"])}" aria-hidden="true"></span>'
            '<span class="rack-item-body">'
            '<span class="rack-item-top">'
            f'<strong class="rack-paint-name">{esc(p["paint"])}</strong>'
            f'{brand_html}'
            f'<code class="rack-hex">{esc(p["hex"])}</code>'
            '<span class="rack-owned-badge" aria-hidden="true">Owned</span>'
            '</span>'
            '<span class="rack-item-meta">'
            f'<span class="rack-stages">{stage_pills}</span>'
            f'{use_badge}'
            f'<span class="rack-recipes" title="{esc(recipes_joined)}">{esc(recipes_joined)}</span>'
            '</span>'
            '</span></label></li>'
        )

    return (
        f'<section class="rack-panel" id="{prefix}" data-rack-scope="{esc(scope_id)}" '
        f'data-rack-title="{esc(heading)}" aria-label="{esc(heading)}">'
        '<div class="rack-head">'
        '<div class="rack-head-left">'
        '<div class="bench-card-kicker">\U0001f3a8 Paint Rack Checklist</div>'
        f'<h3 class="rack-title">{esc(heading)}</h3>'
        f'<p class="rack-subtitle">{esc(sub_text)}</p>'
        '</div>'
        '<div class="rack-head-right">'
        f'<div class="rack-summary" id="{prefix}-summary" data-rack-summary aria-live="polite">'
        f'<span class="rack-stat-owned" data-rack-owned>0</span> / '
        f'<span class="rack-stat-total" data-rack-total>{n_paints}</span> owned \u00b7 '
        f'<strong class="rack-stat-missing" data-rack-missing>{n_paints}</strong> to buy'
        '</div>'
        '<div class="rack-progress-bar" aria-hidden="true">'
        '<span class="rack-progress-fill" data-rack-fill style="width:0%"></span>'
        '</div>'
        '</div>'
        '</div>'
        '<div class="rack-toolbar">'
        '<div class="chip-row rack-filters" role="group" aria-label="Filter paint rack">'
        f'<button type="button" class="chip" data-rack-filter="all" aria-pressed="true">All ({n_paints})</button>'
        f'<button type="button" class="chip" data-rack-filter="missing" aria-pressed="false">Need to Buy ({n_paints})</button>'
        '<button type="button" class="chip" data-rack-filter="owned" aria-pressed="false">Owned (0)</button>'
        '</div>'
        '<div class="rack-actions">'
        '<button type="button" class="toggle-btn rack-copy-btn" data-rack-copy-missing>'
        '\U0001f6d2 Copy Shopping List (Missing)</button>'
        '<button type="button" class="toggle-btn rack-copy-btn" data-rack-copy-all>'
        '\U0001f4cb Copy Full List</button>'
        '</div>'
        '</div>'
        f'<ul class="rack-grid" id="{prefix}-list" data-rack-list>{"".join(items_html)}</ul>'
        f'<p class="rack-empty" id="{prefix}-empty" data-rack-empty hidden>All paints in your rack!</p>'
        '</section>'
    )


def _strip_md_inline(text: str) -> str:
    cleaned = text.strip()
    cleaned = re.sub(r"^(\*\*|__|\*|_)(.*)\1$", r"\2", cleaned).strip()
    return cleaned.strip("`").strip()


def _parse_step_line(line: str, default_brand: str = "Citadel") -> dict | None:
    m = _MD_STEP_PREFIX_RE.match(line)
    if not m:
        return None
    rest = m.group("rest").strip()

    stage_raw = ""
    for pat in (_MD_STAGE_BRACKET_RE, _MD_STAGE_BOLD_RE, _MD_STAGE_PLAIN_RE):
        sm = pat.match(rest)
        if sm:
            stage_raw = sm.group("stage").strip()
            rest = sm.group("rest").strip()
            break
    if not stage_raw:
        return None

    stage = STAGE_ALIASES.get(stage_raw.lower())
    if not stage:
        return None

    hm = _MD_HEX_TOKEN_RE.search(rest)
    if not hm:
        return None

    hex_val = (hm.group("hex_paren") or hm.group("hex_tick") or hm.group("hex_bare") or "").upper()
    brand = (hm.group("brand_in_paren") or "").strip() or default_brand
    paint_raw = rest[: hm.start()].strip()
    after_hex = rest[hm.end() :].strip()

    # Handle optional trailing brand bracket like "[Citadel]" or "(Vallejo)" before hex
    bm = re.search(r"\s*\[([^\]]+)\]\s*$", paint_raw)
    if bm and not hm.group("brand_in_paren"):
        brand = bm.group(1).strip()
        paint_raw = paint_raw[: bm.start()].strip()

    paint = _strip_md_inline(paint_raw).rstrip("-–—:·").strip()
    if not paint:
        return None

    note = re.sub(r"^[\s\-–—:|]+", "", after_hex).strip()
    return {
        "stage": stage,
        "paint": paint,
        "brand": brand,
        "hex": hex_val,
        "note": note,
    }


def parse_paint_studio_markdown(
    md_text: str,
    recipe_id: str,
    game_system: str,
    army: str,
    plan: str = "",
) -> list[dict]:
    """Parse Markdown exports from PaintRecipe Studio v2 into recipes.csv row dicts."""
    title = ""
    summary = ""
    parsed_steps: list[dict] = []
    seen_step = False

    for raw_line in md_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        step = _parse_step_line(line)
        if step is not None:
            seen_step = True
            parsed_steps.append(step)
            continue

        if seen_step:
            continue

        heading = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if heading and not title:
            title = _strip_md_inline(heading.group(1))
            continue

        if line.startswith(">"):
            quote = _strip_md_inline(line.lstrip(">").strip())
            if quote and not summary:
                summary = quote
            continue

        if not title:
            cand = _strip_md_inline(line)
            # Strip trailing "(Army Name)" when copying directly from a recipe card header
            suffix = f"({army})"
            if army and cand.lower().endswith(suffix.lower()):
                cand = cand[: -len(suffix)].strip()
            title = cand
        elif not summary:
            summary = _strip_md_inline(line)

    if not title:
        title = recipe_id.replace("-", " ").title()

    plan_val = slug(plan) if plan.strip() else ""
    rows: list[dict] = []
    for idx, step in enumerate(parsed_steps, start=1):
        rows.append(
            {
                "recipe_id": recipe_id,
                "game_system": game_system,
                "army": army,
                "plan": plan_val,
                "title": title,
                "summary": summary,
                "step_order": idx,
                "stage": step["stage"],
                "paint": step["paint"],
                "brand": step["brand"],
                "hex": step["hex"],
                "note": step["note"],
            }
        )
    return rows
