#!/usr/bin/env python3
"""Tests for Improvement #1: Bench -> inventory.csv loop (pop/inventory_ops.py,
src/js/02-staging.js, src/css/02-staging.css).

Run from repo root:  python3 -m unittest tests/test_staging.py -v
"""
from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pop import inventory_ops as OPS  # noqa: E402

REAL_INVENTORY = ROOT / "inventory.csv"
STAGING_JS = ROOT / "src" / "js" / "02-staging.js"
HOBBY_JS = ROOT / "src" / "js" / "01-hobby.js"
STAGING_CSS = ROOT / "src" / "css" / "02-staging.css"
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img",
    "input", "link", "meta", "source", "track", "wbr",
}


class TagChecker(HTMLParser):
    """Verify balanced HTML tags and unique element IDs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, tuple[int, int]]] = []
        self.errors: list[str] = []
        self.ids: Counter[str] = Counter()

    def _record_ids(self, attrs: list[tuple[str, str | None]]) -> None:
        for k, v in attrs:
            if k == "id" and v is not None:
                self.ids[v] += 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record_ids(attrs)
        if tag not in VOID_TAGS:
            self.stack.append((tag, self.getpos()))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._record_ids(attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}> at {self.getpos()}")
            return
        open_tag, pos = self.stack.pop()
        if open_tag != tag:
            self.errors.append(f"<{open_tag}> at {pos} closed by </{tag}> at {self.getpos()}")


def html_problems(fragment: str) -> list[str]:
    checker = TagChecker()
    checker.feed(fragment)
    checker.close()
    problems = list(checker.errors)
    problems += [f"unclosed <{t}> at {pos}" for t, pos in checker.stack]
    problems += [f"duplicate id {i!r}" for i, n in checker.ids.items() if n > 1]
    return problems


class InventoryOpsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fields, self.rows = OPS.read_raw_rows(REAL_INVENTORY)

    def test_constants_and_read_raw_rows(self) -> None:
        self.assertEqual(OPS.STATES, ("Unbuilt", "Built", "Primed", "Painted"))
        self.assertEqual(OPS.NEXT_STATE["Unbuilt"], "Built")
        self.assertEqual(OPS.NEXT_STATE["Built"], "Primed")
        self.assertEqual(OPS.NEXT_STATE["Primed"], "Painted")
        self.assertEqual(OPS.NEXT_STATE[""], "Unbuilt")
        self.assertEqual(OPS.NEXT_STATE["Not set"], "Unbuilt")
        self.assertEqual(tuple(self.fields), OPS.INVENTORY_FIELDS)
        self.assertGreater(len(self.rows), 100)
        # 8-field rows have also_in normalized to "", 9-field cross-listed rows preserved.
        for r in self.rows:
            self.assertEqual(tuple(r.keys()), OPS.INVENTORY_FIELDS)
            self.assertIsInstance(r["also_in"], str)
        kommandos = next(r for r in self.rows if r["unit_name"] == "Ork Kommandos")
        self.assertEqual(kommandos["also_in"], "40k/Orks")

    def test_serialize_rows_clean_lf_rfc4180(self) -> None:
        text = OPS.serialize_rows(self.fields, self.rows)
        self.assertNotIn("\r\n", text)
        self.assertTrue(text.endswith("\n"))
        self.assertIn('"Yndrasta, the Celestial Spear"', text)
        self.assertIn('"Kevin\'s wife\'s Spearhead, not his; partially painted"', text)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "roundtrip.csv"
            p.write_text(text, encoding="utf-8")
            fields2, rows2 = OPS.read_raw_rows(p)
        self.assertEqual(fields2, self.fields)
        self.assertEqual(rows2, self.rows)

    def test_full_move_in_place_and_apostrophe_preservation(self) -> None:
        before_snapshot = [dict(r) for r in self.rows]
        res = OPS.advance_rows(self.rows, "Lion El'Jonson", "painted")
        # Input rows must not be mutated.
        self.assertEqual(self.rows, before_snapshot)
        self.assertEqual(res["moved"], 1)
        self.assertEqual(res["from_state"], "Primed")
        self.assertEqual(res["to_state"], "Painted")
        self.assertEqual(res["unit"], "Lion El'Jonson")
        self.assertEqual(res["army"], "Dark Angels")
        self.assertEqual(res["system"], "40k")
        self.assertEqual(len(res["rows"]), len(self.rows))
        lion = next(r for r in res["rows"] if r["unit_name"] == "Lion El'Jonson")
        self.assertEqual(lion["state"], "Painted")
        self.assertEqual(lion["model_count"], "1")
        self.assertEqual(lion["box"], "Lion El'Jonson")
        self.assertIn("--- a/inventory.csv", res["diff"])
        self.assertIn("+++ b/inventory.csv", res["diff"])
        self.assertIn("-40k,Dark Angels,Lion El'Jonson,,Lion El'Jonson,1,Primed,,", res["diff"])
        self.assertIn("+40k,Dark Angels,Lion El'Jonson,,Lion El'Jonson,1,Painted,,", res["diff"])

    def test_partial_split_preserves_metadata_and_inserts_adjacent(self) -> None:
        res = OPS.advance_rows(self.rows, "Vulkyn Flameseekers", "Built", count=3)
        self.assertEqual(res["moved"], 3)
        self.assertEqual(res["from_state"], "Unbuilt")
        self.assertEqual(res["to_state"], "Built")
        self.assertEqual(len(res["rows"]), len(self.rows) + 1)

        indices = [
            i for i, r in enumerate(res["rows"])
            if r["unit_name"] == "Vulkyn Flameseekers"
        ]
        self.assertEqual(len(indices), 2)
        self.assertEqual(indices[1], indices[0] + 1)
        src_row, new_row = res["rows"][indices[0]], res["rows"][indices[1]]
        self.assertEqual((src_row["model_count"], src_row["state"]), ("6", "Unbuilt"))
        self.assertEqual((new_row["model_count"], new_row["state"]), ("3", "Built"))
        for col in ("game_system", "army", "box", "spearhead", "unit_name", "also_in"):
            self.assertEqual(new_row[col], src_row[col])
        self.assertEqual(new_row["spearhead"], "Magmic Fyrd")
        self.assertEqual(new_row["box"], "Spearhead: Magmic Fyrd")

    def test_merge_into_existing_target_row(self) -> None:
        # Deathwing Knights has 10 Unbuilt, 5 Painted, 5 Built in the same box.
        res1 = OPS.advance_rows(self.rows, "Deathwing Knights", "Built", count=3)
        self.assertEqual(res1["from_state"], "Unbuilt")
        self.assertEqual(res1["to_state"], "Built")
        self.assertEqual(len(res1["rows"]), len(self.rows))  # merged, no new row
        dwk = [r for r in res1["rows"] if r["unit_name"] == "Deathwing Knights"]
        by_state = {r["state"]: int(r["model_count"]) for r in dwk}
        self.assertEqual(by_state, {"Unbuilt": 7, "Built": 8, "Painted": 5})

        # Full move of all 8 Built -> Painted drops Built row and merges into existing 5 Painted -> 13 Painted.
        res2 = OPS.advance_rows(res1["rows"], "Deathwing Knights", "Painted", from_state="Built")
        self.assertEqual(res2["moved"], 8)
        self.assertEqual(len(res2["rows"]), len(res1["rows"]) - 1)
        dwk2 = [r for r in res2["rows"] if r["unit_name"] == "Deathwing Knights"]
        by_state2 = {r["state"]: int(r["model_count"]) for r in dwk2}
        self.assertEqual(by_state2, {"Unbuilt": 7, "Painted": 13})

    def test_multi_row_same_unit_decrement_and_merge(self) -> None:
        # Chaos Terminators has 5 (Chaos Terminator Squad) + 5 (Chaos Terminator Squad) + 5 (Combat Patrol magazine)
        res = OPS.advance_rows(self.rows, "Chaos Terminators", "Built", count=7)
        self.assertEqual(res["moved"], 7)
        ct = [r for r in res["rows"] if r["unit_name"] == "Chaos Terminators"]
        self.assertEqual(
            [(r["box"], int(r["model_count"]), r["state"]) for r in ct],
            [
                ("Chaos Terminator Squad", 7, "Built"),
                ("Chaos Terminator Squad", 3, "Unbuilt"),
                ("Combat Patrol magazine", 5, "Unbuilt"),
            ],
        )

    def test_disambiguation_from_army_spearhead_and_notes_also_in(self) -> None:
        # --from disambiguates multi-state unit (Deathwing Knights to Primed from Built vs default Unbuilt)
        default_res = OPS.advance_rows(self.rows, "Deathwing Knights", "Primed", count=2)
        self.assertEqual(default_res["from_state"], "Unbuilt")
        explicit_res = OPS.advance_rows(self.rows, "Deathwing Knights", "Primed", count=2, from_state="Built")
        self.assertEqual(explicit_res["from_state"], "Built")

        # --spearhead disambiguates Clanrats (Gnawfeast Clawpack vs Extras)
        with self.assertRaises(ValueError) as ctx:
            OPS.advance_rows(self.rows, "Clanrats", "Built", count=5)
        self.assertIn("--spearhead", str(ctx.exception))

        sh_res = OPS.advance_rows(self.rows, "Clanrats", "Built", count=5, spearhead="Gnawfeast Clawpack")
        self.assertEqual(sh_res["moved"], 5)
        extras_res = OPS.advance_rows(self.rows, "Clanrats", "Built", count=5, spearhead="")
        self.assertEqual(extras_res["moved"], 5)
        extras_built = [r for r in extras_res["rows"] if r["unit_name"] == "Clanrats" and r["state"] == "Built"]
        self.assertEqual(len(extras_built), 1)
        self.assertEqual(extras_built[0]["spearhead"], "")

        # --army disambiguates duplicate unit names across armies
        synth = [
            {k: "" for k in OPS.INVENTORY_FIELDS} | {
                "game_system": "40k", "army": "Dark Angels", "box": "Box A",
                "unit_name": "Shared Squad", "model_count": "5", "state": "Unbuilt",
            },
            {k: "" for k in OPS.INVENTORY_FIELDS} | {
                "game_system": "40k", "army": "Space Wolves", "box": "Box B",
                "unit_name": "Shared Squad", "model_count": "5", "state": "Unbuilt",
            },
        ]
        with self.assertRaises(ValueError) as amb_ctx:
            OPS.advance_rows(synth, "Shared Squad", "Built")
        self.assertIn("Ambiguous", str(amb_ctx.exception))
        sw_res = OPS.advance_rows(synth, "Shared Squad", "Built", army="Space Wolves")
        self.assertEqual(sw_res["army"], "Space Wolves")

        # Preserve also_in & cleanly append notes
        kom_res = OPS.advance_rows(self.rows, "Ork Kommandos", "Built", count=4, notes="Sub-assemblies glued")
        built_kom = next(r for r in kom_res["rows"] if r["unit_name"] == "Ork Kommandos" and r["state"] == "Built")
        self.assertEqual(built_kom["also_in"], "40k/Orks")
        self.assertEqual(built_kom["notes"], "Plus a Grot and a Bomb Squig; Sub-assemblies glued")

    def test_not_set_blank_state_and_quotes_in_csv(self) -> None:
        synth = [
            {k: "" for k in OPS.INVENTORY_FIELDS} | {
                "game_system": "AoS", "army": "Stormcast Eternals", "box": "Dominion",
                "spearhead": "Yndrasta's Spearhead", "unit_name": "Yndrasta, the Celestial Spear",
                "model_count": "1", "state": "", "notes": 'Contains "quotes", and commas',
            },
        ]
        res = OPS.advance_rows(synth, "Yndrasta", "Unbuilt")
        self.assertEqual(res["from_state"], "Not set")
        self.assertEqual(res["to_state"], "Unbuilt")
        out_csv = OPS.serialize_rows(list(OPS.INVENTORY_FIELDS), res["rows"])
        self.assertIn('"Yndrasta, the Celestial Spear"', out_csv)
        self.assertIn('"Contains ""quotes"", and commas"', out_csv)

    def test_error_conditions(self) -> None:
        with self.assertRaises(ValueError):
            OPS.advance_rows(self.rows, "", "Built")
        with self.assertRaises(ValueError):
            OPS.advance_rows(self.rows, "Vulkyn Flameseekers", "Glazed")
        with self.assertRaises(ValueError):
            OPS.advance_rows(self.rows, "Vulkyn Flameseekers", "Built", from_state="Glazed")
        with self.assertRaises(ValueError):
            OPS.advance_rows(self.rows, "Vulkyn Flameseekers", "Unbuilt", from_state="Unbuilt")
        with self.assertRaises(ValueError):
            OPS.advance_rows(self.rows, "Vulkyn Flameseekers", "Built", count=0)
        with self.assertRaises(ValueError):
            OPS.advance_rows(self.rows, "Vulkyn Flameseekers", "Built", count=99)
        with self.assertRaises(ValueError):
            OPS.advance_rows(self.rows, "Nonexistent Unit XYZ", "Built")
        # Ambiguous substring ("Captain" matches multiple Dark Angels Captains)
        with self.assertRaises(ValueError) as amb:
            OPS.advance_rows(self.rows, "Captain", "Primed")
        self.assertIn("Ambiguous", str(amb.exception))
        # Ambiguous source state when moving backwards with multiple later states (Built + Painted -> Unbuilt)
        no_unbuilt_dwk = [
            r for r in self.rows
            if not (r["unit_name"] == "Deathwing Knights" and r["state"] == "Unbuilt")
        ]
        with self.assertRaises(ValueError) as amb_from:
            OPS.advance_rows(no_unbuilt_dwk, "Deathwing Knights", "Unbuilt")
        self.assertIn("--from", str(amb_from.exception))

    def test_advance_inventory_file_dry_run_and_atomic_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_copy = Path(tmp) / "inventory.csv"
            shutil.copy2(REAL_INVENTORY, csv_copy)
            original_bytes = csv_copy.read_bytes()

            dry = OPS.advance_inventory_file(
                csv_copy, "Vulkyn Flameseekers", "Built", count=3, dry_run=True
            )
            self.assertEqual(dry["moved"], 3)
            self.assertEqual(csv_copy.read_bytes(), original_bytes)

            live = OPS.advance_inventory_file(
                csv_copy, "Vulkyn Flameseekers", "Built", count=3, dry_run=False
            )
            self.assertEqual(live["moved"], 3)
            self.assertNotEqual(csv_copy.read_bytes(), original_bytes)
            _, updated = OPS.read_raw_rows(csv_copy)
            vf = [(r["state"], int(r["model_count"])) for r in updated if r["unit_name"] == "Vulkyn Flameseekers"]
            self.assertEqual(vf, [("Unbuilt", 6), ("Built", 3)])

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_python_diff_applies_with_git_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            base_csv = OPS.serialize_rows(self.fields, self.rows)
            (repo / "inventory.csv").write_text(base_csv, encoding="utf-8")

            res = OPS.advance_rows(self.rows, "Vulkyn Flameseekers", "Built", count=3)
            patch = repo / "update.patch"
            patch.write_text(res["diff"], encoding="utf-8")
            chk = subprocess.run(
                ["git", "apply", "--check", str(patch)],
                cwd=repo, capture_output=True, text=True,
            )
            self.assertEqual(chk.returncode, 0, chk.stderr)


class StagingHtmlAndCssTests(unittest.TestCase):
    def test_compact_payload_size_and_shape(self) -> None:
        payload = OPS.staging_source_payload(REAL_INVENTORY)
        self.assertEqual(payload["fields"], list(OPS.INVENTORY_FIELDS))
        self.assertGreater(len(payload["rows"]), 100)
        self.assertIsInstance(payload["rows"][0], list)
        self.assertIsInstance(payload["rows"][0][5], int)
        compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        self.assertLess(len(compact.encode("utf-8")), 20000)

    def test_render_fragments_valid_html_and_unique_ids(self) -> None:
        forge_bar = OPS.render_forge_staging_bar()
        drawer = OPS.render_staging_drawer(REAL_INVENTORY)
        combined = forge_bar + "\n" + drawer
        self.assertEqual(html_problems(combined), [])

        for hook in (
            'id="stage-forge-strip"',
            'id="stage-forge-count"',
            'id="stage-forge-state"',
            'id="stage-forge-add-btn"',
            'id="stage-bar"',
            'id="stage-drawer"',
            'id="stage-pending-list"',
            'id="stage-output-cli"',
            'id="stage-output-csv"',
            'id="stage-output-patch"',
            'id="stage-source-data"',
        ):
            self.assertIn(hook, combined)

    def test_embedded_json_escapes_script_breakers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            evil_csv = Path(tmp) / "inventory.csv"
            evil_csv.write_text(
                "game_system,army,box,spearhead,unit_name,model_count,state,notes,also_in\n"
                '40k,Dark Angels,Box,,Test Unit,1,Unbuilt,"</script><img src=x> & fun",\n',
                encoding="utf-8",
            )
            drawer = OPS.render_staging_drawer(evil_csv)
            m = re.search(r'<script type="application/json" id="stage-source-data">(.*?)</script>', drawer, re.S)
            self.assertIsNotNone(m)
            raw_json = m.group(1)
            self.assertNotIn("</script>", raw_json)
            self.assertNotIn("<", raw_json)
            self.assertNotIn(">", raw_json)
            self.assertNotIn("&", raw_json)
            parsed = json.loads(raw_json)
            self.assertEqual(parsed["rows"][0][7], "</script><img src=x> & fun")

    def test_staging_css_has_hooks_and_no_external_urls(self) -> None:
        css = STAGING_CSS.read_text(encoding="utf-8")
        self.assertNotRegex(css, r"https?://")
        for selector in (
            ".stage-forge-strip",
            ".pipe-item.is-baseline",
            ".stage-bar",
            ".stage-drawer-panel",
            ".stage-row-badge",
        ):
            self.assertIn(selector, css)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class StagingJsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls._tmp.name)
        cls.payload = OPS.staging_source_payload(REAL_INVENTORY)
        (cls.dir / "payload.json").write_text(json.dumps(cls.payload), encoding="utf-8")
        # Also prepare a bundled hobby+staging copy to verify module.exports merging.
        bundled = (
            HOBBY_JS.read_text(encoding="utf-8").rstrip()
            + "\n\n"
            + STAGING_JS.read_text(encoding="utf-8").rstrip()
            + "\n"
        )
        (cls.dir / "bundled.js").write_text(bundled, encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def run_node(self, script: str) -> dict:
        r = subprocess.run(
            ["node", "-e", script],
            cwd=self.dir,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_node_syntax_and_safari_15_6_safety(self) -> None:
        r1 = subprocess.run(["node", "--check", str(STAGING_JS)], capture_output=True, text=True)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        r2 = subprocess.run(["node", "--check", str(self.dir / "bundled.js")], capture_output=True, text=True)
        self.assertEqual(r2.returncode, 0, r2.stderr)

        src = STAGING_JS.read_text(encoding="utf-8")
        for forbidden in (
            "roundRect(",
            ".toSorted(",
            ".toReversed(",
            ".toSpliced(",
            "Object.groupBy(",
            "Map.groupBy(",
            "structuredClone(",
        ):
            self.assertNotIn(forbidden, src)

    def test_bundled_exports_preserve_both_modules(self) -> None:
        out = self.run_node(
            'const b=require("./bundled.js");'
            'console.log(JSON.stringify({'
            'hasRank:typeof b.rank==="function",'
            'hasStreak:typeof b.computeStreak==="function",'
            'hasNext:typeof b.stageNextState==="function",'
            'hasApply:typeof b.applyStagedUpdates==="function",'
            'hasCsv:typeof b.csvEscape==="function",'
            'hasCli:typeof b.formatCliCommand==="function",'
            'hasPipe:typeof b.baselinePipelineStages==="function"'
            '}));'
        )
        self.assertTrue(all(out.values()), out)

    def test_pure_helpers_in_node(self) -> None:
        out = self.run_node(
            f'const s=require({json.dumps(str(STAGING_JS))});'
            'console.log(JSON.stringify({'
            'next:[s.stageNextState("Unbuilt"),s.stageNextState("Built"),s.stageNextState("Primed"),'
            's.stageNextState("Not set"),s.stageNextState(""),s.stageNextState("Painted")],'
            'pipe:{u:s.baselinePipelineStages("Unbuilt"),b:s.baselinePipelineStages("Built"),'
            'p:s.baselinePipelineStages("Primed"),d:s.baselinePipelineStages("Painted")},'
            'csv:[s.csvEscape("plain"),s.csvEscape("a, b"),s.csvEscape(\'say "hi"\'),s.csvEscape("Lion El\'Jonson")],'
            'cliLion:s.formatCliCommand({unit:"Lion El\'Jonson",toState:"Painted",count:1,fromState:"Primed",army:"Dark Angels",system:"40k"}),'
            'cliYndrasta:s.formatCliCommand({unit:"Yndrasta, the Celestial Spear",toState:"Built",count:1,fromState:"Unbuilt",army:"Stormcast Eternals",system:"AoS",spearhead:"Yndrasta\'s Spearhead"})'
            '}));'
        )
        self.assertEqual(out["next"], ["Built", "Primed", "Painted", "Unbuilt", "Unbuilt", ""])
        self.assertEqual(out["pipe"]["u"], [])
        self.assertEqual(out["pipe"]["b"], [0, 1, 2])
        self.assertEqual(out["pipe"]["p"], [0, 1, 2, 3])
        self.assertEqual(out["pipe"]["d"], [0, 1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(out["csv"], ["plain", '"a, b"', '"say ""hi"""', "Lion El'Jonson"])

        # Verify POSIX shell parsing of quoted apostrophes and commas!
        self.assertEqual(
            shlex.split(out["cliLion"]),
            [
                "python3", "summarize.py", "advance", "Lion El'Jonson", "Painted",
                "--count", "1", "--from", "Primed", "--army", "Dark Angels", "--system", "40k",
            ],
        )
        self.assertEqual(
            shlex.split(out["cliYndrasta"]),
            [
                "python3", "summarize.py", "advance", "Yndrasta, the Celestial Spear", "Built",
                "--count", "1", "--from", "Unbuilt", "--army", "Stormcast Eternals", "--system", "AoS",
                "--spearhead", "Yndrasta's Spearhead",
            ],
        )

    def test_js_matches_python_on_real_inventory_scenarios(self) -> None:
        fields, rows = OPS.read_raw_rows(REAL_INVENTORY)

        # Scenario 1: Partial split + apostrophe unit + comma-quoted Spearhead unit + multi-state merge
        py1 = OPS.advance_rows(rows, "Vulkyn Flameseekers", "Built", count=3, from_state="Unbuilt",
                               army="Fyreslayers", system="AoS", spearhead="Magmic Fyrd")
        py2 = OPS.advance_rows(py1["rows"], "Lion El'Jonson", "Painted", count=1, from_state="Primed",
                               army="Dark Angels", system="40k")
        py3 = OPS.advance_rows(py2["rows"], "Yndrasta, the Celestial Spear", "Built", count=1, from_state="Unbuilt",
                               army="Stormcast Eternals", system="AoS", spearhead="Yndrasta's Spearhead")
        py4 = OPS.advance_rows(py3["rows"], "Deathwing Knights", "Built", count=3, from_state="Unbuilt",
                               army="Dark Angels", system="40k")
        py5 = OPS.advance_rows(py4["rows"], "Deathwing Knights", "Painted", count=8, from_state="Built",
                               army="Dark Angels", system="40k")
        py6 = OPS.advance_rows(py5["rows"], "Clanrats", "Built", count=5, from_state="Unbuilt",
                               army="Skaven", system="AoS", spearhead="")
        expected_csv = OPS.serialize_rows(fields, py6["rows"])

        updates = [
            {"unit": "Vulkyn Flameseekers", "army": "Fyreslayers", "system": "AoS",
             "spearhead": "Magmic Fyrd", "fromState": "Unbuilt", "toState": "Built", "count": 3},
            {"unit": "Lion El'Jonson", "army": "Dark Angels", "system": "40k",
             "spearhead": "", "fromState": "Primed", "toState": "Painted", "count": 1},
            {"unit": "Yndrasta, the Celestial Spear", "army": "Stormcast Eternals", "system": "AoS",
             "spearhead": "Yndrasta's Spearhead", "fromState": "Unbuilt", "toState": "Built", "count": 1},
            {"unit": "Deathwing Knights", "army": "Dark Angels", "system": "40k",
             "spearhead": "", "fromState": "Unbuilt", "toState": "Built", "count": 3},
            {"unit": "Deathwing Knights", "army": "Dark Angels", "system": "40k",
             "spearhead": "", "fromState": "Built", "toState": "Painted", "count": 8},
            {"unit": "Clanrats", "army": "Skaven", "system": "AoS",
             "spearhead": "", "fromState": "Unbuilt", "toState": "Built", "count": 5},
        ]
        js_out = self.run_node(
            f'const s=require({json.dumps(str(STAGING_JS))}),p=require("./payload.json");'
            f'const res=s.applyStagedUpdates(p,{json.dumps(updates)});'
            'console.log(JSON.stringify(res));'
        )
        self.assertEqual(js_out["errors"], [])
        self.assertEqual(js_out["csvText"], expected_csv)
        self.assertEqual(len(js_out["cliCommands"]), 6)
        # Clanrats (Extras) CLI command explicitly disambiguates empty spearhead
        self.assertIn("--spearhead ''", js_out["cliCommands"][5])
        self.assertIn("6 staged updates", js_out["summary"])
        self.assertIn("--- a/inventory.csv", js_out["unifiedDiff"])
        self.assertIn("+++ b/inventory.csv", js_out["unifiedDiff"])

        # Verify the JS-generated unified diff applies cleanly via `git apply`!
        if shutil.which("git"):
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
                (repo / "inventory.csv").write_text(OPS.serialize_rows(fields, rows), encoding="utf-8")
                patch = repo / "js.patch"
                patch.write_text(js_out["unifiedDiff"], encoding="utf-8")
                r = subprocess.run(
                    ["git", "apply", str(patch)],
                    cwd=repo, capture_output=True, text=True,
                )
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual((repo / "inventory.csv").read_text(encoding="utf-8"), expected_csv)

    def test_js_graceful_errors_and_empty_updates(self) -> None:
        out = self.run_node(
            f'const s=require({json.dumps(str(STAGING_JS))}),p=require("./payload.json");'
            'const empty=s.applyStagedUpdates(p,[]);'
            'const mixed=s.applyStagedUpdates(p,['
            '  {unit:"Vulkyn Flameseekers",toState:"Built",count:99},'
            '  {unit:"Clanrats",toState:"Built",count:5},'
            '  {unit:"Vulkyn Flameseekers",army:"Fyreslayers",system:"AoS",spearhead:"Magmic Fyrd",fromState:"Unbuilt",toState:"Built",count:2}'
            ']);'
            'console.log(JSON.stringify({emptyDiff:empty.unifiedDiff,emptySummary:empty.summary,'
            'mixedErrors:mixed.errors.length,mixedCli:mixed.cliCommands.length,mixedSummary:mixed.summary}));'
        )
        self.assertEqual(out["emptyDiff"], "")
        self.assertEqual(out["emptySummary"], "No staged updates")
        self.assertEqual(out["mixedErrors"], 2)
        self.assertEqual(out["mixedCli"], 1)
        self.assertIn("1 staged update", out["mixedSummary"])
        self.assertIn("2 skipped", out["mixedSummary"])


if __name__ == "__main__":
    unittest.main()
