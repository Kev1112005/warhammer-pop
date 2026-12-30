#!/usr/bin/env python3
"""Tests for the Tools navigation/page, in-site Pile Editor (add/edit/delete/advance),
and Direct Save to GitHub (SHA-256 safe).

Run from repo root:  python3 -m unittest tests/test_pile_editor.py -v
"""
from __future__ import annotations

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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import summarize as S  # noqa: E402
from pop import inventory_ops as OPS  # noqa: E402

REAL_INVENTORY = ROOT / "inventory.csv"
EDITOR_JS = ROOT / "src" / "js" / "06-pile-editor.js"
EDITOR_CSS = ROOT / "src" / "css" / "06-pile-editor.css"
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img",
    "input", "link", "meta", "source", "track", "wbr",
}


class TagChecker(HTMLParser):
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


class PythonPileCrudTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fields, self.rows = OPS.read_raw_rows(REAL_INVENTORY)

    def test_add_edit_delete_and_validation(self) -> None:
        before = [dict(r) for r in self.rows]

        # Add to existing army groups right after that army's last row
        add_da = OPS.add_row(self.rows, {
            "game_system": "40k",
            "army": "Dark Angels",
            "box": "Inner Circle Task Force",
            "spearhead": "",
            "unit_name": "Asmodai",
            "model_count": 1,
            "state": "Unbuilt",
            "notes": "Master of Repentance",
            "also_in": "",
        })
        self.assertEqual(self.rows, before)
        self.assertEqual(len(add_da["rows"]), len(self.rows) + 1)
        self.assertEqual(add_da["rows"][-1]["unit_name"], "Asmodai")
        self.assertEqual(OPS.validate_rows(add_da["rows"]), [])

        # Add to empty army (Necrons) appends cleanly
        add_nec = OPS.add_row(add_da["rows"], {
            "game_system": "40k",
            "army": "Necrons",
            "box": "Combat Patrol",
            "spearhead": "",
            "unit_name": "Necron Warriors",
            "model_count": 10,
            "state": "Built",
            "notes": "",
            "also_in": "",
        })
        self.assertEqual(add_nec["rows"][-1]["army"], "Necrons")
        self.assertEqual(add_nec["rows"][-1]["model_count"], "10")

        # Edit duplicate Chaos Terminators second occurrence specifically (lines 69 & 70 are identical)
        ct_rows = [r for r in self.rows if r["unit_name"] == "Chaos Terminators" and r["box"] == "Chaos Terminator Squad"]
        self.assertEqual(len(ct_rows), 2)
        edit_ct = OPS.edit_row(
            add_nec["rows"],
            dict(ct_rows[1], occurrence=1),
            dict(ct_rows[1], notes="Magnetized combi-weapons"),
        )
        ct_after = [r for r in edit_ct["rows"] if r["unit_name"] == "Chaos Terminators" and r["box"] == "Chaos Terminator Squad"]
        self.assertEqual(ct_after[0]["notes"], "")
        self.assertEqual(ct_after[1]["notes"], "Magnetized combi-weapons")

        # Delete the added Necron Warriors row
        del_nec = OPS.delete_row(edit_ct["rows"], add_nec["row"])
        self.assertEqual(len(del_nec["rows"]), len(edit_ct["rows"]) - 1)
        self.assertFalse(any(r["unit_name"] == "Necron Warriors" for r in del_nec["rows"]))

        # Invalid rows rejected
        with self.assertRaises(ValueError):
            OPS.add_row(self.rows, {"game_system": "40k", "army": "Orks", "unit_name": "Boyz", "model_count": 0, "state": "Unbuilt"})
        with self.assertRaises(ValueError):
            OPS.add_row(self.rows, {"game_system": "40k", "army": "Orks", "unit_name": "Boyz", "model_count": 5, "state": "Drybrushed"})
        with self.assertRaises(ValueError):
            OPS.add_row(self.rows, {"game_system": "40k", "army": "Orks", "unit_name": "Boyz", "model_count": 5, "state": "Unbuilt", "also_in": "badformat"})

    def test_apply_operations_mixed_and_html_fragments(self) -> None:
        _, armies, _ = S.load()
        ops = [
            {"op": "advance", "unit": "Vulkyn Flameseekers", "toState": "Built", "count": 3,
             "fromState": "Unbuilt", "army": "Fyreslayers", "system": "AoS", "spearhead": "Magmic Fyrd"},
            {"op": "add", "row": {
                "game_system": "40k", "army": "Necrons", "box": "Indomitus",
                "spearhead": "", "unit_name": "Overlord", "model_count": 1,
                "state": "Built", "notes": "Tachyon arrow", "also_in": "",
            }},
            {"op": "edit", "match": {
                "game_system": "40k", "army": "Dark Angels", "box": "Lion El'Jonson",
                "spearhead": "", "unit_name": "Lion El'Jonson", "model_count": 1,
                "state": "Primed", "notes": "", "also_in": "", "occurrence": 0,
            }, "row": {
                "game_system": "40k", "army": "Dark Angels", "box": "Lion El'Jonson",
                "spearhead": "", "unit_name": "Lion El'Jonson", "model_count": 1,
                "state": "Painted", "notes": "Display base done", "also_in": "",
            }},
            {"op": "delete", "match": {
                "game_system": "40k", "army": "Chaos Space Marines", "box": "Cypher",
                "spearhead": "", "unit_name": "Cypher", "model_count": 1,
                "state": "Unbuilt", "notes": "", "also_in": "", "occurrence": 0,
            }},
        ]
        res = OPS.apply_operations(self.rows, ops)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["applied"], 4)
        self.assertEqual(OPS.validate_rows(res["rows"]), [])
        self.assertIn("Overlord,1,Built", res["csv_text"])
        self.assertIn("Lion El'Jonson,1,Painted,Display base done", res["csv_text"])
        self.assertNotIn("Cypher,1,Unbuilt", res["csv_text"])

        # HTML fragments & payload size with armies metadata
        payload = OPS.staging_source_payload(REAL_INVENTORY, armies=armies)
        self.assertIn("armies", payload)
        self.assertIn("repo", payload)
        self.assertEqual(payload["repo"]["owner"], "Kev1112005")
        compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        self.assertLess(len(compact.encode("utf-8")), 20000)

        combined = OPS.render_edit_pile_banner() + "\n" + OPS.render_staging_drawer(REAL_INVENTORY, armies=armies)
        self.assertEqual(html_problems(combined), [])
        for hook in ("id=\"edit-pile-banner\"", "id=\"pile-editor-modal\"", "id=\"stage-tab-github\"", "id=\"stage-gh-push-btn\""):
            self.assertIn(hook, combined)

    def test_editor_css_clean_and_offline_safe(self) -> None:
        css = EDITOR_CSS.read_text(encoding="utf-8")
        self.assertNotRegex(css, r"https?://")
        self.assertIn(".tools-tabbar", css)
        self.assertIn(".edit-pile-banner", css)
        self.assertIn(".pe-dialog", css)
        self.assertIn("@media print", css)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PileEditorAndGitHubJsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls._tmp.name)
        (cls.dir / "hobby.js").write_text(S.load_hobby_js(), encoding="utf-8")
        _, armies, _ = S.load()
        cls.payload = OPS.staging_source_payload(REAL_INVENTORY, armies=armies)
        (cls.dir / "payload.json").write_text(json.dumps(cls.payload), encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def run_node(self, script: str):
        r = subprocess.run(["node", "-e", script], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_safari_15_6_safety_and_syntax(self) -> None:
        for path in (EDITOR_JS, self.dir / "hobby.js"):
            r = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
        src = EDITOR_JS.read_text(encoding="utf-8")
        for pat, desc in [
            (r"\?\.", "optional chaining"),
            (r"\?\?", "nullish coalescing"),
            (r"\.at\(", "Array.prototype.at"),
            (r"\.toSorted\(", "toSorted"),
            (r"Object\.hasOwn\b", "Object.hasOwn"),
            (r"Object\.groupBy\(", "Object.groupBy"),
            (r"\bstructuredClone\b", "structuredClone"),
            (r"\.replaceAll\(", "replaceAll"),
            (r"roundRect\(", "roundRect"),
        ]:
            self.assertIsNone(re.search(pat, src), f"Safari 15.6 unsafe: {desc}")

    def test_tools_tab_resolution_and_helpers(self) -> None:
        out = self.run_node(
            'const h = require("./hobby.js");'
            'console.log(JSON.stringify({'
            '  mobDefault: h.resolveToolsTab("", "", true),'
            '  deskDefault: h.resolveToolsTab("", "", false),'
            '  unitParam: h.resolveToolsTab("", "?unit=aos-fyreslayers--vulkyn", true),'
            '  benchHash: h.resolveToolsTab("#hobby-bench", "", false),'
            '  forgeHash: h.resolveToolsTab("#forge-coach", "", false),'
            '  paintHash: h.resolveToolsTab("#paint-studio", "", false),'
            '  rackHash: h.resolveToolsTab("#rack-studio", "", false),'
            '  allHash: h.resolveToolsTab("#all-tools", "", true),'
            '  sha1: h.isValidGitSha("1826c9c68aec560c43d5593180452756c6c6ae02"),'
            '  sha256: h.isValidGitSha("ffa640caf53e31dd6db97856496d1032b26867a8cd18e4cfabf6154b764f31fa"),'
            '  badSha: h.isValidGitSha("not-a-sha"),'
            '  slug1: h.parseRepoSlug("Kev1112005/warhammer-pop"),'
            '  slug2: h.parseRepoSlug("https://github.com/Kev1112005/warhammer-pop.git"),'
            '  badSlug: h.parseRepoSlug("just-one-part")'
            '}));'
        )
        self.assertEqual(out["mobDefault"], "hobby-bench")
        self.assertEqual(out["deskDefault"], "all")
        self.assertEqual(out["unitParam"], "forge-coach")
        self.assertEqual(out["benchHash"], "hobby-bench")
        self.assertEqual(out["forgeHash"], "forge-coach")
        self.assertEqual(out["paintHash"], "paint-studio")
        self.assertEqual(out["rackHash"], "paint-studio")
        self.assertEqual(out["allHash"], "all")
        self.assertTrue(out["sha1"])
        self.assertTrue(out["sha256"])
        self.assertFalse(out["badSha"])
        self.assertEqual(out["slug1"], {"owner": "Kev1112005", "repo": "warhammer-pop"})
        self.assertEqual(out["slug2"], {"owner": "Kev1112005", "repo": "warhammer-pop"})
        self.assertIsNone(out["badSlug"])

    def test_python_js_parity_mixed_crud_and_git_apply(self) -> None:
        fields, rows = OPS.read_raw_rows(REAL_INVENTORY)
        ops = [
            {"op": "advance", "unit": "Vulkyn Flameseekers", "toState": "Built", "count": 3,
             "fromState": "Unbuilt", "army": "Fyreslayers", "system": "AoS", "spearhead": "Magmic Fyrd"},
            {"op": "add", "row": {
                "game_system": "40k", "army": "Necrons", "box": "Combat Patrol",
                "spearhead": "", "unit_name": "Canoptek Doomstalker", "model_count": 1,
                "state": "Built", "notes": "Magnetized, ready to prime", "also_in": "",
            }},
            {"op": "edit", "match": {
                "game_system": "40k", "army": "Chaos Space Marines", "box": "Chaos Terminator Squad",
                "spearhead": "", "unit_name": "Chaos Terminators", "model_count": 5,
                "state": "Unbuilt", "notes": "", "also_in": "", "occurrence": 1,
            }, "row": {
                "game_system": "40k", "army": "Chaos Space Marines", "box": "Chaos Terminator Squad",
                "spearhead": "", "unit_name": "Chaos Terminators", "model_count": 5,
                "state": "Built", "notes": "Second squad assembled", "also_in": "",
            }},
            {"op": "delete", "match": {
                "game_system": "40k", "army": "Chaos Space Marines", "box": "Cypher",
                "spearhead": "", "unit_name": "Cypher", "model_count": 1,
                "state": "Unbuilt", "notes": "", "also_in": "", "occurrence": 0,
            }},
        ]
        py_res = OPS.apply_operations(rows, ops)
        self.assertEqual(py_res["errors"], [])

        js_res = self.run_node(
            f'const h = require("./hobby.js"), p = require("./payload.json");'
            f'const res = h.applyStagedUpdates(p, {json.dumps(ops)});'
            'const parsed = h.parseCsv(res.csvText);'
            'const problems = h.validateInventoryRows(parsed.fields, parsed.rows);'
            'const rawCt = h.findRawRowsForRenderedRow(p, {system:"40k",army:"Chaos Space Marines",unit:"Chaos Terminators",state:"Unbuilt",spearhead:""});'
            'console.log(JSON.stringify({res, problems, rawCtOccs: rawCt.map(m => [m.row.box, m.occurrence]), msg: h.buildCommitMessage('
            f'{json.dumps(ops)})}}));'
        )
        self.assertEqual(js_res["res"]["errors"], [])
        self.assertEqual(js_res["problems"], [])
        self.assertEqual(js_res["res"]["csvText"], py_res["csv_text"])
        self.assertEqual(
            js_res["rawCtOccs"],
            [["Chaos Terminator Squad", 0], ["Chaos Terminator Squad", 1], ["Combat Patrol magazine", 0]],
        )
        self.assertIn("Vulkyn Flameseekers -> Built", js_res["msg"])
        self.assertIn("add 1 Canoptek Doomstalker", js_res["msg"])

        if shutil.which("git"):
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
                (repo / "inventory.csv").write_text(OPS.serialize_rows(fields, rows), encoding="utf-8")
                patch = repo / "crud.patch"
                patch.write_text(js_res["res"]["unifiedDiff"], encoding="utf-8")
                r = subprocess.run(["git", "apply", str(patch)], cwd=repo, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual((repo / "inventory.csv").read_text(encoding="utf-8"), py_res["csv_text"])

    def test_github_commit_sha256_rebase_and_error_guards(self) -> None:
        script = r'''
const h = require("./hobby.js");
const baseCsv =
  "game_system,army,box,spearhead,unit_name,model_count,state,notes,also_in\n" +
  "AoS,Fyreslayers,Spearhead: Magmic Fyrd,Magmic Fyrd,Vulkyn Flameseekers,9,Unbuilt,,\n" +
  "40k,Dark Angels,Lion El'Jonson,,Lion El'Jonson,1,Primed,,\n";
// Simulate another device adding a Necron row concurrently on GitHub before we push!
const liveCsv = baseCsv + "40k,Necrons,Starter,,Skorpekh Destroyers,3,Built,Added on phone,\n";
const sha256 = "ffa640caf53e31dd6db97856496d1032b26867a8cd18e4cfabf6154b764f31fa";
// GitHub wraps base64 at 60 chars with newlines
const wrappedB64 = h.encodeUtf8Base64(liveCsv).replace(/(.{60})/g, "$1\n");

async function main() {
  let putPayload = null;
  let getCalls = 0;
  const okFetch = async (url, opts) => {
    if (opts.method === "GET") {
      getCalls += 1;
      return { ok: true, status: 200, json: async () => ({ sha: sha256, content: wrappedB64 }) };
    }
    if (opts.method === "PUT") {
      putPayload = JSON.parse(opts.body);
      return {
        ok: true,
        status: 200,
        json: async () => ({
          commit: {
            sha: "abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890",
            html_url: "https://github.com/Kev1112005/warhammer-pop/commit/abcdef1234567890"
          }
        })
      };
    }
    throw new Error("unexpected method");
  };

  const cfg = { token: "github_pat_test123", owner: "Kev1112005", repo: "warhammer-pop", branch: "main", path: "inventory.csv" };
  const ops = [
    { op: "advance", unit: "Vulkyn Flameseekers", army: "Fyreslayers", system: "AoS", spearhead: "Magmic Fyrd", fromState: "Unbuilt", toState: "Built", count: 3 },
    { op: "add", row: { game_system: "40k", army: "Grey Knights", box: "Combat Patrol", spearhead: "", unit_name: "Strike Squad", model_count: 5, state: "Unbuilt", notes: "Éclair — new kit", also_in: "" } }
  ];

  const okRes = await h.commitInventoryToGitHub(okFetch, cfg, ops, "Build 3 Flameseekers & add Strike Squad");
  const pushedCsv = putPayload ? h.decodeUtf8Base64(putPayload.content) : "";

  // 409 Conflict test
  const conflictFetch = async (url, opts) => {
    if (opts.method === "GET") return { ok: true, status: 200, json: async () => ({ sha: sha256, content: wrappedB64 }) };
    return { ok: false, status: 409, json: async () => ({ message: "sha does not match" }) };
  };
  const conflictRes = await h.commitInventoryToGitHub(conflictFetch, cfg, ops, "test");

  // Rebase failure must NOT call PUT
  let putCalledOnErr = false;
  const errFetch = async (url, opts) => {
    if (opts.method === "PUT") putCalledOnErr = true;
    return { ok: true, status: 200, json: async () => ({ sha: sha256, content: wrappedB64 }) };
  };
  const rebaseErr = await h.commitInventoryToGitHub(errFetch, cfg, [
    { op: "delete", match: { game_system: "40k", army: "Orks", unit_name: "Missing Unit", model_count: 5, state: "Unbuilt" } }
  ], "bad delete");

  // Auth 401 test
  const authFetch = async () => ({ ok: false, status: 401, json: async () => ({ message: "Bad credentials" }) });
  const authErr = await h.commitInventoryToGitHub(authFetch, cfg, ops, "test");

  // Token must NEVER leak in Sync & Backup bundle
  const mockStore = {
    "pop-github-config": JSON.stringify({ token: "github_pat_SUPERSECRET" }),
    "pop-staged-updates": JSON.stringify(ops)
  };
  const bundle = h.exportSyncBundle(mockStore);

  console.log(JSON.stringify({
    ok: okRes.ok,
    noop: okRes.noop,
    getCalls,
    putSha: putPayload && putPayload.sha,
    putBranch: putPayload && putPayload.branch,
    putMsg: putPayload && putPayload.message,
    preservedConcurrentRow: pushedCsv.includes("Skorpekh Destroyers,3,Built,Added on phone"),
    appliedAdvance: pushedCsv.includes("Vulkyn Flameseekers,3,Built"),
    appliedUtf8Add: pushedCsv.includes("Strike Squad,5,Unbuilt,Éclair — new kit"),
    conflictStage: conflictRes.stage,
    rebaseStage: rebaseErr.stage,
    putCalledOnErr,
    authStage: authErr.stage,
    tokenExcludedFromSyncKey: !h.isPopStorageKey("pop-github-config"),
    tokenExcludedFromBundle: !Object.prototype.hasOwnProperty.call(bundle.keys, "pop-github-config")
  }));
}
main().catch(e => { console.error(e); process.exit(1); });
'''
        out = self.run_node(script)
        self.assertTrue(out["ok"])
        self.assertFalse(out["noop"])
        self.assertEqual(out["getCalls"], 1)
        self.assertEqual(out["putSha"], "ffa640caf53e31dd6db97856496d1032b26867a8cd18e4cfabf6154b764f31fa")
        self.assertEqual(out["putBranch"], "main")
        self.assertEqual(out["putMsg"], "Build 3 Flameseekers & add Strike Squad")
        self.assertTrue(out["preservedConcurrentRow"])
        self.assertTrue(out["appliedAdvance"])
        self.assertTrue(out["appliedUtf8Add"])
        self.assertEqual(out["conflictStage"], "conflict")
        self.assertEqual(out["rebaseStage"], "rebase")
        self.assertFalse(out["putCalledOnErr"])
        self.assertEqual(out["authStage"], "auth")
        self.assertTrue(out["tokenExcludedFromSyncKey"])
        self.assertTrue(out["tokenExcludedFromBundle"])


if __name__ == "__main__":
    unittest.main()
