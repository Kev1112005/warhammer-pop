#!/usr/bin/env python3
"""Tests for Improvement #4: Offline PWA, Portable State Sync, and Print Workbench Sheets.

Run from the repository root:
    python3 -m unittest tests/test_pwa_sync.py -v
"""

import datetime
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

from pop import pwa  # noqa: E402

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SAFARI_UNSAFE = ("roundRect(", ".toSorted(", "Object.groupBy(")


class TagChecker(HTMLParser):
    """Records unclosed, stray, mismatched tags and duplicate IDs."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.errors = []
        self.ids = Counter()

    def _record_ids(self, attrs):
        for k, v in attrs:
            if k == "id":
                self.ids[v] += 1

    def handle_starttag(self, tag, attrs):
        self._record_ids(attrs)
        if tag not in VOID:
            self.stack.append((tag, self.getpos()))

    def handle_startendtag(self, tag, attrs):
        self._record_ids(attrs)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}> at {self.getpos()}")
            return
        open_tag, pos = self.stack.pop()
        if open_tag != tag:
            self.errors.append(f"<{open_tag}> opened at {pos} closed by </{tag}> at {self.getpos()}")


def html_problems(fragment: str) -> tuple[list[str], Counter]:
    checker = TagChecker()
    checker.feed(fragment)
    checker.close()
    problems = list(checker.errors)
    problems += [f"unclosed <{t}> opened at {pos}" for t, pos in checker.stack]
    problems += [f"duplicate id {i!r}" for i, n in checker.ids.items() if n > 1]
    return problems, checker.ids


class PwaPythonTests(unittest.TestCase):
    def test_pwa_icon_svg(self):
        svg = pwa.PWA_ICON_SVG
        self.assertIn('viewBox="0 0 512 512"', svg)
        self.assertIn("#121418", svg)
        self.assertIn("#cfa65a", svg)
        self.assertNotIn("href=\"http", svg.lower())
        self.assertNotIn("src=\"http", svg.lower())
        self.assertNotIn("url(http", svg.lower())

    def test_build_manifest(self):
        raw = pwa.build_manifest()
        data = json.loads(raw)
        self.assertEqual(data["name"], "Warhammer Pile of Potential")
        self.assertEqual(data["short_name"], "Warhammer PoP")
        self.assertEqual(data["description"], "Personal Warhammer miniature archive, Hobby Bench, and build plans.")
        self.assertEqual(data["start_url"], "./index.html")
        self.assertEqual(data["scope"], "./")
        self.assertEqual(data["display"], "standalone")
        self.assertEqual(data["background_color"], "#121418")
        self.assertEqual(data["theme_color"], "#121418")
        self.assertEqual(
            data["icons"],
            [{"src": "assets/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}],
        )
        # No external URLs and no dates
        self.assertIsNone(re.search(r"https?://", raw, re.I))
        self.assertNotIn(datetime.date.today().isoformat(), raw)
        self.assertIsNone(re.search(r"\b20\d{2}-\d{2}-\d{2}\b", raw))
        # Deterministic output
        self.assertEqual(raw, pwa.build_manifest())

    def test_compute_cache_version_determinism_and_sensitivity(self):
        files_a = {
            "index.html": b"<html>hello</html>",
            "assets/style.css": b"body{color:#fff}",
            "assets/app.js": b"console.log(1);",
        }
        files_b = {
            "assets/app.js": b"console.log(1);",
            "index.html": b"<html>hello</html>",
            "assets/style.css": b"body{color:#fff}",
        }
        ver_a = pwa.compute_cache_version(files_a)
        ver_b = pwa.compute_cache_version(files_b)
        self.assertEqual(ver_a, ver_b)
        self.assertRegex(ver_a, r"^[0-9a-f]{12}$")

        # Changing a single byte must produce a new version hash
        files_changed = dict(files_a)
        files_changed["assets/app.js"] = b"console.log(2);"
        self.assertNotEqual(ver_a, pwa.compute_cache_version(files_changed))

        # Renaming a path must produce a new version hash
        files_renamed = {
            "home.html": b"<html>hello</html>",
            "assets/style.css": b"body{color:#fff}",
            "assets/app.js": b"console.log(1);",
        }
        self.assertNotEqual(ver_a, pwa.compute_cache_version(files_renamed))

    def test_write_pwa_files_temp_docs(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / "docs"
            assets = docs / "assets"
            assets.mkdir(parents=True)
            (docs / "index.html").write_text("<!doctype html><html><body>Home</body></html>", encoding="utf-8")
            (docs / "plan-magmic-fyrd.html").write_text("<!doctype html><html><body>Plan</body></html>", encoding="utf-8")
            (docs / "plan-magmic-fyrd.ics").write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
            (assets / "style.css").write_text("body { background: #0e1013; }\n", encoding="utf-8")
            (assets / "hobby.css").write_text(".bench-panel {}\n", encoding="utf-8")
            (assets / "app.js").write_text("(function(){})();\n", encoding="utf-8")
            (assets / "hobby.js").write_text("(function(){})();\n", encoding="utf-8")
            (assets / "hero_home.jpg").write_bytes(b"\xff\xd8\xff\xe0fakejpg")

            info = pwa.write_pwa_files(docs)
            self.assertRegex(info["version"], r"^[0-9a-f]{12}$")
            # 8 pre-existing files + icon.svg + manifest.webmanifest = 10 precached files
            self.assertEqual(info["precache_count"], 10)

            manifest_path = docs / "manifest.webmanifest"
            icon_path = assets / "icon.svg"
            sw_path = docs / "sw.js"
            self.assertTrue(manifest_path.is_file())
            self.assertTrue(icon_path.is_file())
            self.assertTrue(sw_path.is_file())

            sw_text = sw_path.read_text(encoding="utf-8")
            self.assertIn(f'"warhammer-pop-{info["version"]}"', sw_text)
            for expected_path in (
                '"./index.html"',
                '"./plan-magmic-fyrd.html"',
                '"./plan-magmic-fyrd.ics"',
                '"./manifest.webmanifest"',
                '"./assets/icon.svg"',
                '"./assets/style.css"',
                '"./assets/hobby.css"',
                '"./assets/app.js"',
                '"./assets/hobby.js"',
                '"./assets/hero_home.jpg"',
            ):
                self.assertIn(expected_path, sw_text)
            self.assertNotIn('"./sw.js"', sw_text)

            # No generation date and Safari 15.6 safe
            self.assertNotIn(datetime.date.today().isoformat(), sw_text)
            for bad in SAFARI_UNSAFE:
                self.assertNotIn(bad, sw_text)

            # Re-running write_pwa_files is byte-for-byte deterministic (sw.js excluded from hash)
            info2 = pwa.write_pwa_files(docs)
            self.assertEqual(info, info2)
            self.assertEqual(sw_text, sw_path.read_text(encoding="utf-8"))

            # Verify sw.js syntax with node --check
            if shutil.which("node"):
                proc = subprocess.run(["node", "--check", str(sw_path)], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_render_html_helpers_balanced_and_unique_ids(self):
        modal = pwa.render_sync_modal()
        trigger = pwa.render_sync_trigger()
        print_btn = pwa.render_print_button()
        print_custom = pwa.render_print_button('Print <Fyrd> & "Recipes"')

        combined = modal + "\n" + trigger + "\n" + print_btn + "\n" + print_custom
        problems, ids = html_problems(combined)
        self.assertEqual(problems, [])

        # All IDs must be unique and prefixed with sync-
        self.assertIn("sync-modal", ids)
        self.assertIn("sync-import-banner", ids)
        self.assertIn("sync-open-btn", ids)
        for elem_id in ids:
            self.assertTrue(elem_id.startswith("sync-"), f"Unexpected non-sync ID: {elem_id}")

        self.assertIn('data-sync-open', trigger)
        self.assertIn('id="sync-open-btn"', trigger)
        self.assertIn("⇄ Sync &amp; Backup", trigger)
        self.assertIn('data-print-sheet', print_btn)
        self.assertIn("🖨️ Print Bench Sheet", print_btn)
        self.assertIn("Print &lt;Fyrd&gt; &amp; &quot;Recipes&quot;", print_custom)
        self.assertIsNone(re.search(r"https?://", combined, re.I))
        self.assertNotIn(datetime.date.today().isoformat(), combined)

    def test_sync_print_css_rules_and_no_external_urls(self):
        css_path = ROOT / "src" / "css" / "05-sync-print.css"
        self.assertTrue(css_path.is_file())
        css = css_path.read_text(encoding="utf-8")
        self.assertIn("@media print", css)
        self.assertIn("print-color-adjust: exact", css)
        self.assertIn("-webkit-print-color-adjust: exact", css)
        for swatch_sel in (".rc-swatch", ".state-pill", ".bar i", ".rack-swatch"):
            self.assertIn(swatch_sel, css)
        for hidden_sel in (
            ".site-nav",
            ".hero-bg",
            ".hero-scrim",
            ".filter-shell",
            ".picker-panel",
            ".wheel-card",
            ".forge-card",
            ".realm-grid",
            ".site-footer",
            "#stage-bar",
            "#stage-drawer",
            "#sync-modal",
            "#sync-import-banner",
            ".print-bench-btn",
            ".cal-ics-btn",
            ".rc-copy-btn",
            ".toggle-btn",
            ".link-btn",
        ):
            self.assertIn(hidden_sel, css)
        self.assertIn("break-inside: avoid", css)
        self.assertIn("9.5pt", css)
        self.assertIsNone(re.search(r"https?://", css, re.I))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SyncJsNodeTests(unittest.TestCase):
    JS_PATH = ROOT / "src" / "js" / "05-sync-pwa.js"

    def run_node(self, script: str):
        proc = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_js_syntax_and_safari_15_6_safety(self):
        self.assertTrue(self.JS_PATH.is_file())
        proc = subprocess.run(["node", "--check", str(self.JS_PATH)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js_text = self.JS_PATH.read_text(encoding="utf-8")
        for bad in SAFARI_UNSAFE:
            self.assertNotIn(bad, js_text)
        self.assertIsNone(re.search(r"https?://", js_text, re.I))

    def test_storage_key_matcher_and_export_bundle(self):
        out = self.run_node(
            'const s = require("./src/js/05-sync-pwa.js");'
            'const storeData = {'
            '  "pop-picker": JSON.stringify({ cap: 60, focus: "smart" }),'
            '  "pop-plan:magmic-fyrd": JSON.stringify({ "w:2026-12-14": "2026-12-18" }),'
            '  "pop-bench-recipes": JSON.stringify({ "fyreslayers-flesh:0": 1 }),'
            '  "pop-bench-pipeline": JSON.stringify({}),'
            '  "pop-bench-log": JSON.stringify([]),'
            '  "pop-paint-rack": "{bad json",'
            '  "pop-staged-updates": JSON.stringify([{ unitId: "u1", state: "Built" }]),'
            '  "unrelated-key": JSON.stringify({ ignore: true })'
            '};'
            'const keys = Object.keys(storeData);'
            'const mockStorage = {'
            '  get length() { return keys.length; },'
            '  key(i) { return keys[i]; },'
            '  getItem(k) { return storeData[k]; }'
            '};'
            'console.log(JSON.stringify({'
            '  valid: ['
            '    s.isPopStorageKey("pop-picker"),'
            '    s.isPopStorageKey("pop-bench-recipes"),'
            '    s.isPopStorageKey("pop-bench-pipeline"),'
            '    s.isPopStorageKey("pop-bench-log"),'
            '    s.isPopStorageKey("pop-paint-rack"),'
            '    s.isPopStorageKey("pop-staged-updates"),'
            '    s.isPopStorageKey("pop-plan:magmic-fyrd")'
            '  ],'
            '  invalid: ['
            '    s.isPopStorageKey("pop-plan:"),'
            '    s.isPopStorageKey("other"),'
            '    s.isPopStorageKey(""),'
            '    s.isPopStorageKey(null)'
            '  ],'
            '  bundle: s.exportSyncBundle(mockStorage)'
            '}));'
        )
        self.assertTrue(all(out["valid"]))
        self.assertFalse(any(out["invalid"]))
        self.assertEqual(out["bundle"]["v"], 1)
        self.assertEqual(
            sorted(out["bundle"]["keys"].keys()),
            ["pop-bench-recipes", "pop-picker", "pop-plan:magmic-fyrd", "pop-staged-updates"],
        )
        self.assertEqual(out["bundle"]["keys"]["pop-picker"], {"cap": 60, "focus": "smart"})

    def test_merge_and_replace_modes(self):
        out = self.run_node(
            'const s = require("./src/js/05-sync-pwa.js");'
            'const current = {'
            '  "pop-picker": { cap: 60, focus: "smart" },'
            '  "pop-plan:magmic-fyrd": { "w:2026-12-14": "2026-12-18" },'
            '  "pop-bench-recipes": { "r1:0": 1 },'
            '  "pop-bench-pipeline": { "u1": { "clip": 1 }, "u2": { "prime": 1 } },'
            '  "pop-paint-rack": { "khorne-red": "have" },'
            '  "pop-bench-log": ['
            '    { date: "2026-12-20", unitId: "u1", unit: "Flameseekers", minutes: 30 },'
            '    { date: "2026-12-21", unitId: "u2", unit: "Runefather", minutes: 45 }'
            '  ],'
            '  "pop-staged-updates": ['
            '    { unitId: "u1", state: "Built" },'
            '    { unitId: "u2", state: "Primed" }'
            '  ]'
            '};'
            'const incoming = {'
            '  "pop-picker": { cap: 30, focus: "paint" },'
            '  "pop-plan:magmic-fyrd": { "w:2026-12-21": "2026-12-24" },'
            '  "pop-bench-recipes": { "r1:1": 1 },'
            '  "pop-bench-pipeline": { "u1": { "prime": 1 }, "u3": { "base": 1 } },'
            '  "pop-paint-rack": { "retributor-armour": "need" },'
            '  "pop-bench-log": ['
            '    { date: "2026-12-20", unitId: "u1", unit: "Flameseekers", minutes: 30 },'
            '    { date: "2026-12-20", unitId: "u1", unit: "Flameseekers", minutes: 60 },'
            '    { date: "2026-12-22", unitId: "u3", unit: "Hearthguard", minutes: 30 }'
            '  ],'
            '  "pop-staged-updates": ['
            '    { unitId: "u1", state: "Built" },'
            '    { unitId: "u3", state: "Painted" }'
            '  ],'
            '  "bogus-key": { bad: true }'
            '};'
            'const merged = s.mergeSyncBundle(current, incoming, "merge");'
            'const replaced = s.mergeSyncBundle(current, incoming, "replace");'
            'console.log(JSON.stringify({ merged, replaced, currentUnmutated: current["pop-bench-pipeline"].u1 }));'
        )
        m = out["merged"]
        self.assertEqual(m["pop-picker"], {"cap": 30, "focus": "paint"})
        self.assertEqual(
            m["pop-plan:magmic-fyrd"],
            {"w:2026-12-14": "2026-12-18", "w:2026-12-21": "2026-12-24"},
        )
        self.assertEqual(m["pop-bench-recipes"], {"r1:0": 1, "r1:1": 1})
        self.assertEqual(
            m["pop-bench-pipeline"],
            {"u1": {"clip": 1, "prime": 1}, "u2": {"prime": 1}, "u3": {"base": 1}},
        )
        self.assertEqual(m["pop-paint-rack"], {"khorne-red": "have", "retributor-armour": "need"})
        # Duplicate (2026-12-20, u1, 30) deduplicated; distinct minutes (60) kept
        self.assertEqual(len(m["pop-bench-log"]), 4)
        self.assertEqual(
            [(e["date"], e["unitId"], e["minutes"]) for e in m["pop-bench-log"]],
            [
                ("2026-12-20", "u1", 30),
                ("2026-12-20", "u1", 60),
                ("2026-12-21", "u2", 45),
                ("2026-12-22", "u3", 30),
            ],
        )
        self.assertEqual(len(m["pop-staged-updates"]), 3)
        self.assertNotIn("bogus-key", m)
        # Replace mode drops current-only keys/entries and ignores bogus-key
        r = out["replaced"]
        self.assertEqual(r["pop-plan:magmic-fyrd"], {"w:2026-12-21": "2026-12-24"})
        self.assertEqual(r["pop-paint-rack"], {"retributor-armour": "need"})
        self.assertNotIn("u2", r["pop-bench-pipeline"])
        self.assertNotIn("bogus-key", r)
        # Inputs were not mutated
        self.assertEqual(out["currentUnmutated"], {"clip": 1})

    def test_utf8_round_trip_and_browser_fallback_and_rejection(self):
        out = self.run_node(
            'const s = require("./src/js/05-sync-pwa.js");'
            'const bundle = {'
            '  v: 1,'
            '  keys: {'
            '    "pop-picker": { cap: 45, focus: "smart" },'
            '    "pop-bench-log": [{ date: "2026-12-24", unitId: "fyrd-1", unit: "🔥 Éclair — Über Flameseekers 🖌️", minutes: 45 }],'
            '    "pop-paint-rack": { "citadel-mephiston": { note: "2 thin coats → naïve glaze" } }'
            '  }'
            '};'
            'const encodedNode = s.encodeSyncPayload(bundle);'
            'const decodedNode = s.decodeSyncPayload(encodedNode);'
            # Also test browser btoa/atob path by hiding global Buffer inside a VM context
            'const vm = require("vm");'
            'const fs = require("fs");'
            'const code = fs.readFileSync("./src/js/05-sync-pwa.js", "utf8");'
            'const sandbox = { window: {}, btoa: globalThis.btoa, atob: globalThis.atob };'
            'sandbox.window = sandbox;'
            'vm.runInNewContext(code, sandbox);'
            'const encodedBrowser = sandbox.PileOfPotential.encodeSyncPayload(bundle);'
            'const decodedBrowser = sandbox.PileOfPotential.decodeSyncPayload(encodedNode);'
            'const decodedCross = s.decodeSyncPayload(encodedBrowser);'
            # Malformed / oversized rejection checks
            'const wrongVer = Buffer.from(JSON.stringify({ v: 2, keys: {} }), "utf8").toString("base64url");'
            'const arrayKeys = Buffer.from(JSON.stringify({ v: 1, keys: [] }), "utf8").toString("base64url");'
            'const badJson = Buffer.from("{not json", "utf8").toString("base64url");'
            'const oversized = "A".repeat(70000);'
            'console.log(JSON.stringify({'
            '  isBase64Url: /^[A-Za-z0-9_-]+$/.test(encodedNode),'
            '  parity: encodedNode === encodedBrowser,'
            '  decodedNode, decodedBrowser, decodedCross,'
            '  rejected: ['
            '    s.decodeSyncPayload(""),'
            '    s.decodeSyncPayload(null),'
            '    s.decodeSyncPayload("not!valid+base64/="),'
            '    s.decodeSyncPayload("A"),'
            '    s.decodeSyncPayload(wrongVer),'
            '    s.decodeSyncPayload(arrayKeys),'
            '    s.decodeSyncPayload(badJson),'
            '    s.decodeSyncPayload(oversized)'
            '  ]'
            '}));'
        )
        self.assertTrue(out["isBase64Url"])
        self.assertTrue(out["parity"])
        self.assertEqual(out["decodedNode"], out["decodedBrowser"])
        self.assertEqual(out["decodedNode"], out["decodedCross"])
        self.assertEqual(
            out["decodedNode"]["keys"]["pop-bench-log"][0]["unit"],
            "🔥 Éclair — Über Flameseekers 🖌️",
        )
        self.assertEqual(
            out["decodedNode"]["keys"]["pop-paint-rack"]["citadel-mephiston"]["note"],
            "2 thin coats → naïve glaze",
        )
        self.assertTrue(all(x is None for x in out["rejected"]))

    def test_bundled_with_hobby_js_exports_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp) / "bundled.js"
            combined = (
                (ROOT / "src" / "js" / "01-hobby.js").read_text(encoding="utf-8")
                + "\n"
                + self.JS_PATH.read_text(encoding="utf-8")
            )
            bundle_path.write_text(combined, encoding="utf-8")
            chk = subprocess.run(["node", "--check", str(bundle_path)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stderr)
            out = self.run_node(
                f'const api = require({json.dumps(str(bundle_path))});'
                'console.log(JSON.stringify({'
                '  hasHobby: typeof api.pace === "function" && typeof api.computeStreak === "function",'
                '  hasSync: typeof api.exportSyncBundle === "function" && typeof api.mergeSyncBundle === "function" && '
                '           typeof api.encodeSyncPayload === "function" && typeof api.decodeSyncPayload === "function" && '
                '           typeof api.isPopStorageKey === "function"'
                '}));'
            )
            self.assertTrue(out["hasHobby"])
            self.assertTrue(out["hasSync"])

    def test_sw_registration_guard_and_print_expand_restore(self):
        out = self.run_node(
            'const vm = require("vm"), fs = require("fs");'
            'const code = fs.readFileSync("./src/js/05-sync-pwa.js", "utf8");'
            'function runEnv(loc) {'
            '  const registered = [];'
            '  const listeners = {};'
            '  const docListeners = {};'
            '  let printed = 0;'
            '  const cards = ['
            '    { hidden: false, open: false },'
            '    { hidden: false, open: true },'
            '    { hidden: true, open: false }'
            '  ];'
            '  const sandbox = {'
            '    location: loc,'
            '    navigator: { serviceWorker: { register(p) { registered.push(p); return Promise.resolve(); } } },'
            '    document: {'
            '      body: { classList: { add() {}, remove() {} } },'
            '      getElementById() { return null; },'
            '      querySelectorAll(sel) { return sel === "details.recipe-card" ? cards : []; },'
            '      addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); }'
            '    },'
            '    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },'
            '    print() { printed += 1; }'
            '  };'
            '  sandbox.window = sandbox;'
            '  vm.runInNewContext(code, sandbox);'
            '  const clickEvent = { target: { closest(s) { return s === "[data-print-sheet]" ? {} : null; } }, preventDefault() {} };'
            '  (docListeners.click || []).forEach(fn => fn(clickEvent));'
            '  const duringPrint = cards.map(c => c.open);'
            '  (listeners.afterprint || []).forEach(fn => fn());'
            '  const afterPrint = cards.map(c => c.open);'
            '  return { registered, printed, duringPrint, afterPrint };'
            '}'
            'console.log(JSON.stringify({'
            '  fileProto: runEnv({ protocol: "file:", hostname: "", hash: "" }),'
            '  httpsProto: runEnv({ protocol: "https:", hostname: "kev1112005.github.io", hash: "" }),'
            '  localhostProto: runEnv({ protocol: "http:", hostname: "localhost", hash: "" })'
            '}));'
        )
        self.assertEqual(out["fileProto"]["registered"], [])
        self.assertEqual(out["httpsProto"]["registered"], ["./sw.js"])
        self.assertEqual(out["localhostProto"]["registered"], ["./sw.js"])
        self.assertEqual(out["httpsProto"]["printed"], 1)
        # Collapsed visible card opened during print, already-open stayed open, hidden stayed closed
        self.assertEqual(out["httpsProto"]["duringPrint"], [True, True, False])
        # After print, only the temporarily-opened card was restored to closed
        self.assertEqual(out["httpsProto"]["afterPrint"], [False, True, False])


if __name__ == "__main__":
    unittest.main()
