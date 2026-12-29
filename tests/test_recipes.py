#!/usr/bin/env python3
"""Unit tests for recipes.csv, pop/recipes.py, src/js/03-paint-rack.js, and src/css/03-paint-rack.css.

Run from the repository root:
  python3 -m unittest tests/test_recipes.py -v
"""
import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import summarize as S  # noqa: E402
from pop import recipes as R  # noqa: E402

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img",
    "input", "link", "meta", "source", "track", "wbr",
}


class TagChecker(HTMLParser):
    """Verify balanced tags and unique IDs in rendered HTML fragments."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.errors = []
        self.ids = Counter()

    def _record_id(self, attrs):
        for k, v in attrs:
            if k == "id":
                self.ids[v] += 1

    def handle_starttag(self, tag, attrs):
        self._record_id(attrs)
        if tag not in VOID_TAGS:
            self.stack.append((tag, self.getpos()))

    def handle_startendtag(self, tag, attrs):
        self._record_id(attrs)

    def handle_endtag(self, tag):
        if tag in VOID_TAGS:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}> at {self.getpos()}")
            return
        open_tag, pos = self.stack.pop()
        if open_tag != tag:
            self.errors.append(f"<{open_tag}> at {pos} closed by </{tag}> at {self.getpos()}")


def html_problems(fragment: str) -> tuple[list[str], Counter]:
    parser = TagChecker()
    parser.feed(fragment)
    parser.close()
    issues = list(parser.errors)
    issues.extend(f"unclosed <{t}> at {pos}" for t, pos in parser.stack)
    issues.extend(f"duplicate id {i!r}" for i, n in parser.ids.items() if n > 1)
    return issues, parser.ids


class RecipesCsvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.armies, cls.load_problems = S.load()
        cls.prios = S.load_priorities(cls.armies, cls.load_problems)
        cls.problems = []
        cls.recipes = R.load_recipes(HERE / "recipes.csv", cls.armies, cls.prios, cls.problems)

    def test_real_recipes_csv_loads_cleanly_with_coverage(self):
        self.assertEqual(self.problems, [])
        self.assertGreaterEqual(len(self.recipes), 15)
        unique_armies = {(r["system"], r["army"]) for r in self.recipes}
        self.assertGreaterEqual(len(unique_armies), 9)

    def test_all_nine_original_recipes_preserved_verbatim(self):
        by_id = {r["id"]: r for r in self.recipes}
        expected = [
            ("fyreslayers-flesh", "aos-fyreslayers", "Fyreslayers", "AoS", "magmic-fyrd", "Fyreslayer Flesh"),
            ("fyreslayers-runes", "aos-fyreslayers", "Fyreslayers", "AoS", "magmic-fyrd", "Volcanic Magma Runes"),
            ("fyreslayers-gold", "aos-fyreslayers", "Fyreslayers", "AoS", "magmic-fyrd", "Burnished Gold & Brass"),
            ("fyreslayers-base", "aos-fyreslayers", "Fyreslayers", "AoS", "magmic-fyrd", "Ash & Lava Base"),
            ("da-caliban-green", "40k-dark-angels", "Dark Angels", "40k", "", "Caliban Green Armor"),
            ("da-deathwing-bone", "40k-dark-angels", "Dark Angels", "40k", "", "Bone Deathwing"),
            ("da-crimson-robes", "40k-dark-angels", "Dark Angels", "40k", "", "Crimson Robes"),
            ("csm-black-gold", "40k-chaos-space-marines", "Chaos Space Marines", "40k", "", "Black & Gold Trim"),
            ("csm-warp-glow", "40k-chaos-space-marines", "Chaos Space Marines", "40k", "", "Warp Glow"),
        ]
        for rid, army_id, army, system, plan, title in expected:
            with self.subTest(recipe=rid):
                self.assertIn(rid, by_id)
                rec = by_id[rid]
                self.assertEqual(rec["armyId"], army_id)
                self.assertEqual(rec["army"], army)
                self.assertEqual(rec["system"], system)
                self.assertEqual(rec["plan"], plan)
                self.assertEqual(rec["title"], title)
                self.assertEqual(len(rec["steps"]), 4)
        # Spot-check exact notes & hex values including commas and embedded hex
        self.assertEqual(
            by_id["fyreslayers-base"]["steps"][3]["note"],
            "Lava channels, finished with Yriel Yellow (#FFD900) core",
        )
        self.assertEqual(by_id["da-caliban-green"]["steps"][0]["hex"], "#003D15")

    def test_six_new_army_recipes_present_and_valid(self):
        by_army = {(r["system"], r["army"]): r for r in self.recipes}
        expected_new = [
            ("40k", "Space Wolves", "Fenrisian Grey Armour"),
            ("AoS", "Stormcast Eternals", "Hammers of Sigmar Gold"),
            ("AoS", "Kruleboyz", "Swamp Orruk Skin"),
            ("AoS", "Lumineth Realm-lords", "Ymetrica Alabaster"),
            ("AoS", "Maggotkin of Nurgle", "Blightking Plague Armour"),
            ("AoS", "Skaven", "Clanrat Fur & Rags"),
        ]
        for system, army, title in expected_new:
            with self.subTest(army=f"{system}/{army}"):
                self.assertIn((system, army), by_army)
                rec = by_army[(system, army)]
                self.assertEqual(rec["title"], title)
                self.assertEqual(len(rec["steps"]), 4)
                for st in rec["steps"]:
                    self.assertIn(st["stage"], R.VALID_STAGES)
                    self.assertRegex(st["hex"], R.HEX_RE)
                    self.assertEqual(st["brand"], "Citadel")
                    self.assertTrue(st["paint"])
                    self.assertTrue(st["note"])

    def test_dedupe_paints_magmic_fyrd(self):
        fyrd_recipes = [r for r in self.recipes if r["plan"] == "magmic-fyrd"]
        self.assertEqual(len(fyrd_recipes), 4)
        paints = R.dedupe_paints(fyrd_recipes)
        self.assertEqual(len(paints), 15)
        troll = next(p for p in paints if p["paint"] == "Troll Slayer Orange")
        self.assertEqual(troll["key"], "citadel-troll-slayer-orange")
        self.assertEqual(troll["brand"], "Citadel")
        self.assertEqual(troll["hex"], "#F16C23")
        self.assertEqual(troll["count"], 2)
        self.assertEqual(troll["recipes"], ["Volcanic Magma Runes", "Ash & Lava Base"])
        self.assertEqual(troll["stages"], ["Layer", "Highlight"])

    def test_dedupe_paints_pipeline_order_and_brand_distinction(self):
        sample = [
            {
                "id": "r1",
                "title": "Test One",
                "steps": [
                    {"stage": "Technical", "paint": "Stirland Mud", "brand": "Citadel", "hex": "#4B3621", "note": ""},
                    {"stage": "Shade", "paint": "Nuln Oil", "brand": "Citadel", "hex": "#181A1C", "note": ""},
                    {"stage": "Contrast", "paint": "Apothecary White", "brand": "Citadel", "hex": "#C5CBD0", "note": ""},
                    {"stage": "Base", "paint": "Abaddon Black", "brand": "Citadel", "hex": "#18191B", "note": ""},
                    {"stage": "Base", "paint": "Abaddon Black", "brand": "Vallejo", "hex": "#111111", "note": ""},
                    {"stage": "Highlight", "paint": "White Scar", "brand": "Citadel", "hex": "#FFFFFF", "note": ""},
                    {"stage": "Dry", "paint": "Praxeti White", "brand": "Citadel", "hex": "#EEEEEE", "note": ""},
                    {"stage": "Layer", "paint": "Eshin Grey", "brand": "Citadel", "hex": "#4A4F54", "note": ""},
                ],
            },
            {
                "id": "r2",
                "title": "Test Two",
                "steps": [
                    {"stage": "Base", "paint": "abaddon black", "brand": "citadel", "hex": "#18191B", "note": ""},
                ],
            },
        ]
        paints = R.dedupe_paints(sample)
        self.assertEqual(len(paints), 8)
        stages = [p["stages"][0] for p in paints]
        self.assertEqual(stages, ["Base", "Base", "Contrast", "Shade", "Layer", "Dry", "Highlight", "Technical"])
        citadel_black = next(p for p in paints if p["brand"] == "Citadel" and p["paint"] == "Abaddon Black")
        vallejo_black = next(p for p in paints if p["brand"] == "Vallejo" and p["paint"] == "Abaddon Black")
        self.assertEqual(citadel_black["count"], 2)
        self.assertEqual(vallejo_black["count"], 1)


class RecipeValidationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.armies = [
            {"system": "40k", "army": "Dark Angels"},
            {"system": "AoS", "army": "Fyreslayers"},
        ]
        self.prios = [{"plan_name": "magmic-fyrd"}]

    def tearDown(self):
        self._tmp.cleanup()

    def _write_csv(self, rows: list[str]) -> Path:
        p = self.tmp / "recipes.csv"
        header = ",".join(R.RECIPE_CSV_FIELDS)
        p.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
        return p

    def test_validation_catches_invalid_rows(self):
        path = self._write_csv([
            "bad-hex,40k,Dark Angels,,Bad Hex,Summary,1,Base,Caliban Green,Citadel,#ZZZZZZ,Note",
            "bad-army,40k,Squats,,Unknown Army,Summary,1,Base,Caliban Green,Citadel,#003D15,Note",
            "bad-stage,40k,Dark Angels,,Unknown Stage,Summary,1,Glaze,Caliban Green,Citadel,#003D15,Note",
            "bad-order,40k,Dark Angels,,Bad Order,Summary,two,Base,Caliban Green,Citadel,#003D15,Note",
            "zero-order,40k,Dark Angels,,Zero Order,Summary,0,Base,Caliban Green,Citadel,#003D15,Note",
            "no-title,40k,Dark Angels,,,Summary,1,Base,Caliban Green,Citadel,#003D15,Note",
            "bad-plan,AoS,Fyreslayers,no-such-plan,Bad Plan,Summary,1,Base,Mephiston Red,Citadel,#9A1115,Note",
            "good-one,AoS,Fyreslayers,magmic-fyrd,Valid Recipe,Summary,2,Layer,Troll Slayer Orange,Citadel,#F16C23,Second",
            "good-one,AoS,Fyreslayers,magmic-fyrd,Valid Recipe,Summary,1,Base,Mephiston Red,Citadel,#9A1115,First",
        ])
        problems = []
        recipes = R.load_recipes(path, self.armies, self.prios, problems)
        joined = "\n".join(problems)
        self.assertIn("#ZZZZZZ", joined)
        self.assertIn("unknown army 40k/Squats", joined)
        self.assertIn("stage 'Glaze'", joined)
        self.assertIn("step_order 'two'", joined)
        self.assertIn("step_order '0'", joined)
        self.assertIn("missing required field(s): title", joined)
        self.assertIn("plan 'no-such-plan'", joined)
        # Only the valid recipe survives, with steps sorted by step_order
        self.assertEqual(len(recipes), 1)
        self.assertEqual([s["paint"] for s in recipes[0]["steps"]], ["Mephiston Red", "Troll Slayer Orange"])


class PaintStudioMarkdownParserTests(unittest.TestCase):
    def test_parses_numbered_format_and_roundtrips_embedded_hex(self):
        md = (
            "## Ash & Lava Base\n"
            "> Charred Aqshy basalt stone framing glowing lava fissures.\n\n"
            "1. [Base] Abaddon Black (#18191B) - Charred basalt rock and bevelled base rim\n"
            "2. [Layer] Eshin Grey (#4A4F54) - Heavy drybrush across textured volcanic stone\n"
            "3. [Highlight] Troll Slayer Orange (#F16C23) - Lava channels, finished with Yriel Yellow (#FFD900) core\n"
        )
        rows = R.parse_paint_studio_markdown(md, "fyreslayers-base", "AoS", "Fyreslayers", "magmic-fyrd")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["title"], "Ash & Lava Base")
        self.assertEqual(rows[0]["summary"], "Charred Aqshy basalt stone framing glowing lava fissures.")
        self.assertEqual(rows[0]["step_order"], 1)
        self.assertEqual(rows[0]["stage"], "Base")
        self.assertEqual(rows[0]["paint"], "Abaddon Black")
        self.assertEqual(rows[0]["brand"], "Citadel")
        self.assertEqual(rows[0]["hex"], "#18191B")
        self.assertEqual(rows[2]["hex"], "#F16C23")
        self.assertEqual(rows[2]["note"], "Lava channels, finished with Yriel Yellow (#FFD900) core")

    def test_parses_bulleted_bold_format_and_loads_via_csv(self):
        md = (
            "# Caliban Green Armor\n"
            "Classic moody First Legion power armor.\n"
            "- **Base:** Caliban Green (`#003D15`) — Smooth basecoat across panels\n"
            "- **Shade:** Nuln Oil (`#181A1C`) — Recess shade panel lines\n"
            "- **Layer:** Warpstone Glow (Vallejo, `#1E7332`) — Clean edge highlight\n"
        )
        rows = R.parse_paint_studio_markdown(md, "da-caliban", "40k", "Dark Angels")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["stage"], "Base")
        self.assertEqual(rows[0]["paint"], "Caliban Green")
        self.assertEqual(rows[0]["hex"], "#003D15")
        self.assertEqual(rows[0]["note"], "Smooth basecoat across panels")
        self.assertEqual(rows[2]["brand"], "Vallejo")
        self.assertEqual(rows[2]["hex"], "#1E7332")

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "recipes.csv"
            with csv_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=R.RECIPE_CSV_FIELDS)
                writer.writeheader()
                writer.writerows(rows)
            problems = []
            loaded = R.load_recipes(csv_path, [{"system": "40k", "army": "Dark Angels"}], [], problems)
            self.assertEqual(problems, [])
            self.assertEqual(len(loaded), 1)
            self.assertEqual(len(loaded[0]["steps"]), 3)


class HtmlAndCssTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, armies, problems = S.load()
        prios = S.load_priorities(armies, problems)
        cls.recipes = R.load_recipes(HERE / "recipes.csv", armies, prios, [])

    def test_render_recipe_card_and_army_recipes(self):
        fyrd = [r for r in self.recipes if r["plan"] == "magmic-fyrd"]
        card_open = R.render_recipe_card(fyrd[0], open_by_default=True)
        issues, _ = html_problems(card_open)
        self.assertEqual(issues, [])
        self.assertIn('data-recipe-army="aos-fyreslayers" data-recipe-id="fyreslayers-flesh" open', card_open)
        self.assertIn('data-copy-recipe="', card_open)
        self.assertIn('data-recipe-step="fyreslayers-flesh:0"', card_open)
        self.assertIn('class="rc-brand">Citadel</span>', card_open)

        army_html = R.render_army_recipes("aos-fyreslayers", self.recipes)
        issues2, _ = html_problems(army_html)
        self.assertEqual(issues2, [])
        self.assertIn("4 recipes", army_html)
        self.assertIn("15 unique paints", army_html)
        self.assertEqual(R.render_army_recipes("40k-necrons", self.recipes), "")

    def test_render_paint_shopping_list_balanced_and_unique_ids(self):
        fyrd = [r for r in self.recipes if r["plan"] == "magmic-fyrd"]
        plan_panel = R.render_paint_shopping_list(fyrd, scope_id="magmic-fyrd", heading="Magmic Fyrd Paint Rack")
        studio_panel = R.render_paint_shopping_list(self.recipes, scope_id="studio", heading="Studio Paint Rack")

        issues, ids = html_problems(plan_panel + studio_panel)
        self.assertEqual(issues, [])
        self.assertTrue(ids)
        for el_id in ids:
            self.assertTrue(el_id.startswith("rack-"), f"Expected rack- prefix on id {el_id!r}")

        self.assertIn('class="rack-panel"', plan_panel)
        self.assertIn('data-rack-scope="magmic-fyrd"', plan_panel)
        self.assertIn('data-rack-paint="citadel-troll-slayer-orange"', plan_panel)
        self.assertIn("data-rack-copy-missing", plan_panel)
        self.assertIn("data-rack-copy-all", plan_panel)
        self.assertIn("All (15)", plan_panel)
        self.assertIn("\u00d72", plan_panel)
        self.assertEqual(R.render_paint_shopping_list([], scope_id="empty"), "")

    def test_css_has_zero_external_urls(self):
        css = (HERE / "src" / "css" / "03-paint-rack.css").read_text(encoding="utf-8")
        self.assertNotIn("http://", css)
        self.assertNotIn("https://", css)
        self.assertIsNone(re.search(r"@import\s+url\(", css, re.I))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PaintRackJsTests(unittest.TestCase):
    JS_PATH = HERE / "src" / "js" / "03-paint-rack.js"

    def run_node(self, script: str, cwd: Path = HERE):
        res = subprocess.run(["node", "-e", script], cwd=cwd, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def test_syntax_and_safari_15_6_safety(self):
        res = subprocess.run(["node", "--check", str(self.JS_PATH)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        js_text = self.JS_PATH.read_text(encoding="utf-8")
        for forbidden in ("roundRect(", ".toSorted(", ".toReversed(", ".toSpliced(", ".findLast(", "Object.groupBy("):
            self.assertNotIn(forbidden, js_text)

    def test_rack_stats_and_format_shopping_list(self):
        out = self.run_node(
            'const m = require("./src/js/03-paint-rack.js");'
            'const paints = ['
            '  {key:"citadel-troll-slayer-orange", paint:"Troll Slayer Orange", brand:"Citadel", hex:"#F16C23", stages:["Layer","Highlight"]},'
            '  {key:"citadel-mephiston-red", paint:"Mephiston Red", brand:"Citadel", hex:"#9A1115", stages:["Base"]},'
            '  {key:"citadel-agrax-earthshade", paint:"Agrax Earthshade", brand:"Citadel", hex:"#3D2E1E", stages:["Shade"]}'
            '];'
            'const owned = {"citadel-mephiston-red": 1, "unrelated-paint": 1};'
            'const allOwned = {"citadel-troll-slayer-orange": 1, "citadel-mephiston-red": 1, "citadel-agrax-earthshade": 1};'
            'console.log(JSON.stringify({'
            '  stats: m.rackStats(paints, owned),'
            '  emptyStats: m.rackStats([], owned),'
            '  missingText: m.formatShoppingList(paints, owned, true, "Magmic Fyrd"),'
            '  fullText: m.formatShoppingList(paints, owned, false, "Magmic Fyrd"),'
            '  doneText: m.formatShoppingList(paints, allOwned, true, "Magmic Fyrd")'
            '}));'
        )
        self.assertEqual(out["stats"], {"total": 3, "owned": 1, "missing": 2})
        self.assertEqual(out["emptyStats"], {"total": 0, "owned": 0, "missing": 0})

        missing = out["missingText"]
        self.assertIn("Magmic Fyrd \u2014 Shopping List (2 to buy)", missing)
        self.assertNotIn("Mephiston Red", missing)
        self.assertIn("[ ] Agrax Earthshade (Citadel \u00b7 #3D2E1E)", missing)
        self.assertIn("[ ] Troll Slayer Orange (Citadel \u00b7 #F16C23)", missing)
        self.assertLess(missing.index("Shade"), missing.index("Layer"))

        full = out["fullText"]
        self.assertIn("Magmic Fyrd \u2014 Full Paint List (1/3 owned)", full)
        self.assertIn("[x] Mephiston Red (Citadel \u00b7 #9A1115)", full)
        self.assertIn("[ ] Agrax Earthshade (Citadel \u00b7 #3D2E1E)", full)
        self.assertLess(full.index("Base"), full.index("Shade"))
        self.assertLess(full.index("Shade"), full.index("Layer"))

        self.assertIn("All paints in your rack", out["doneText"])

    def test_bundled_with_hobby_js_preserves_all_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "hobby.js"
            part1 = (HERE / "src" / "js" / "01-hobby.js").read_text(encoding="utf-8")
            part3 = self.JS_PATH.read_text(encoding="utf-8")
            bundle.write_text(part1 + "\n\n" + part3, encoding="utf-8")
            chk = subprocess.run(["node", "--check", str(bundle)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stderr)
            out = self.run_node(
                'const h = require("./hobby.js");'
                'console.log(JSON.stringify({'
                '  hasRank: typeof h.rank === "function",'
                '  hasPace: typeof h.pace === "function",'
                '  hasRackStats: typeof h.rackStats === "function",'
                '  hasFormat: typeof h.formatShoppingList === "function",'
                '  stats: h.rackStats([{key:"a"},{key:"b"}], {a:1})'
                '}));',
                cwd=Path(tmp),
            )
            self.assertTrue(out["hasRank"])
            self.assertTrue(out["hasPace"])
            self.assertTrue(out["hasRackStats"])
            self.assertTrue(out["hasFormat"])
            self.assertEqual(out["stats"], {"total": 2, "owned": 1, "missing": 1})

    def test_browser_dom_sync_filters_storage_and_copy(self):
        script = r'''
const fs = require("fs");
const vm = require("vm");

function makeClassList() {
  const s = new Set();
  return {
    toggle(c, on) { if (on) s.add(c); else s.delete(c); },
    contains(c) { return s.has(c); }
  };
}
function makeEl(attrs = {}) {
  const listeners = {};
  return {
    attrs: Object.assign({}, attrs),
    checked: false,
    hidden: false,
    textContent: "",
    style: {},
    classList: makeClassList(),
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    emit(ev) { (listeners[ev] || []).forEach(fn => fn()); },
    querySelector() { return null; },
    querySelectorAll() { return []; }
  };
}
function makePanel(scope, title, paints) {
  const items = paints.map(p => {
    const cb = makeEl({"data-rack-paint": p.key});
    const li = makeEl({
      "data-rack-item": p.key,
      "data-paint-name": p.paint,
      "data-paint-brand": p.brand,
      "data-paint-hex": p.hex,
      "data-paint-stages": p.stages.join(","),
      "data-paint-recipes": p.recipes.join(" | ")
    });
    li.querySelector = sel => sel === "input[data-rack-paint]" ? cb : null;
    li._cb = cb;
    return li;
  });
  const filters = ["all", "missing", "owned"].map(k => makeEl({"data-rack-filter": k}));
  const ownedEl = makeEl(), totalEl = makeEl(), missingEl = makeEl(), fillEl = makeEl();
  const emptyEl = makeEl(); emptyEl.hidden = true;
  const copyMissing = makeEl(); copyMissing.textContent = "Copy Missing";
  const copyAll = makeEl(); copyAll.textContent = "Copy All";
  const panel = makeEl({"data-rack-scope": scope, "data-rack-title": title});
  panel.querySelectorAll = sel => {
    if (sel === ".rack-item[data-rack-item]") return items;
    if (sel === "[data-rack-filter]") return filters;
    return [];
  };
  panel.querySelector = sel => ({
    "[data-rack-owned]": ownedEl,
    "[data-rack-total]": totalEl,
    "[data-rack-missing]": missingEl,
    "[data-rack-fill]": fillEl,
    "[data-rack-empty]": emptyEl,
    "[data-rack-copy-missing]": copyMissing,
    "[data-rack-copy-all]": copyAll
  })[sel] || null;
  panel._items = items;
  panel._filters = filters;
  panel._ownedEl = ownedEl;
  panel._missingEl = missingEl;
  panel._fillEl = fillEl;
  panel._emptyEl = emptyEl;
  panel._copyMissing = copyMissing;
  panel._copyAll = copyAll;
  return panel;
}

const p1 = makePanel("plan", "Magmic Fyrd", [
  {key: "citadel-retributor-armour", paint: "Retributor Armour", brand: "Citadel", hex: "#C39E46", stages: ["Base"], recipes: ["Burnished Gold & Brass"]}
]);
const p2 = makePanel("studio", "Studio Rack", [
  {key: "citadel-retributor-armour", paint: "Retributor Armour", brand: "Citadel", hex: "#C39E46", stages: ["Base"], recipes: ["Burnished Gold & Brass"]},
  {key: "citadel-nuln-oil", paint: "Nuln Oil", brand: "Citadel", hex: "#181A1C", stages: ["Shade"], recipes: ["Caliban Green Armor"]}
]);

const store = {};
const copied = [];
const sandbox = {
  setTimeout: (fn) => 1,
  clearTimeout: () => {},
  localStorage: {
    getItem: k => Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null,
    setItem: (k, v) => { store[k] = String(v); }
  },
  document: {
    readyState: "complete",
    querySelectorAll: sel => sel === ".rack-panel[data-rack-scope]" ? [p1, p2] : []
  },
  addEventListener: () => {}
};
sandbox.window = sandbox;
sandbox.PileOfPotential = {
  _helpers: {
    load: k => JSON.parse(sandbox.localStorage.getItem(k) || "null"),
    save: (k, v) => sandbox.localStorage.setItem(k, JSON.stringify(v)),
    copyText: (txt, cb) => { copied.push(txt); cb(true); }
  }
};

vm.runInNewContext(fs.readFileSync("./src/js/03-paint-rack.js", "utf8"), sandbox);

// Toggle Retributor Armour in panel 1 -> must sync to panel 2 & localStorage
p1._items[0]._cb.checked = true;
p1._items[0]._cb.emit("change");

// Filter panel 1 to "missing" -> all paints owned, shows empty state
p1._filters[1].emit("click");

// Copy buttons on panel 2
p2._copyMissing.emit("click");
p2._copyAll.emit("click");

console.log(JSON.stringify({
  exportedOnWindow: typeof sandbox.PileOfPotential.rackStats === "function" && typeof sandbox.PileOfPotential.formatShoppingList === "function",
  stored: JSON.parse(store["pop-paint-rack"]),
  p2SyncedChecked: p2._items[0]._cb.checked,
  p2SyncedOwnedClass: p2._items[0].classList.contains("is-owned"),
  p2OwnedCount: p2._ownedEl.textContent,
  p2MissingCount: p2._missingEl.textContent,
  p1FillWidth: p1._fillEl.style.width,
  p1EmptyHidden: p1._emptyEl.hidden,
  p1EmptyText: p1._emptyEl.textContent,
  p1ItemHidden: p1._items[0].hidden,
  copiedMissing: copied[0],
  copiedAll: copied[1]
}));
'''
        out = self.run_node(script)
        self.assertTrue(out["exportedOnWindow"])
        self.assertEqual(out["stored"], {"citadel-retributor-armour": 1})
        self.assertTrue(out["p2SyncedChecked"])
        self.assertTrue(out["p2SyncedOwnedClass"])
        self.assertEqual(out["p2OwnedCount"], "1")
        self.assertEqual(out["p2MissingCount"], "1")
        self.assertEqual(out["p1FillWidth"], "100%")
        self.assertFalse(out["p1EmptyHidden"])
        self.assertEqual(out["p1EmptyText"], "All paints in your rack!")
        self.assertTrue(out["p1ItemHidden"])
        self.assertIn("Nuln Oil", out["copiedMissing"])
        self.assertNotIn("Retributor Armour", out["copiedMissing"])
        self.assertIn("[x] Retributor Armour", out["copiedAll"])
        self.assertIn("[ ] Nuln Oil", out["copiedAll"])


if __name__ == "__main__":
    unittest.main()
