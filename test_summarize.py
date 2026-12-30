#!/usr/bin/env python3
"""Tests for summarize.py: the CSV check, the generated pages, Tonight's Hobby Picker
data, the git history timeline, and the countdown and pace sums.

Run from this folder:  python3 -m unittest test_summarize.py -v

Pages are generated in a temporary copy of the project, so running the tests never
touches docs/, armies/, SUMMARY.md or README.md here.
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import summarize as S  # noqa: E402

REPO = HERE
TONIGHT = datetime.date(2026, 12, 24)
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


# ---------------------------------------------------------------- helpers

class TagChecker(HTMLParser):
    """Records unclosed, stray and mismatched tags, and duplicate ids."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors, self.ids = [], [], Counter()

    def _ids(self, attrs):
        for k, v in attrs:
            if k == "id":
                self.ids[v] += 1

    def handle_starttag(self, tag, attrs):
        self._ids(attrs)
        if tag not in VOID:
            self.stack.append((tag, self.getpos()))

    def handle_startendtag(self, tag, attrs):  # <rect ... /> and friends
        self._ids(attrs)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}> at {self.getpos()}")
            return
        open_tag, pos = self.stack.pop()
        if open_tag != tag:
            self.errors.append(f"<{open_tag}> opened at {pos} closed by </{tag}> at {self.getpos()}")


def tag_problems(text):
    p = TagChecker()
    p.feed(text)
    p.close()
    problems = list(p.errors)
    problems += [f"unclosed <{t}> opened at {pos}" for t, pos in p.stack]
    problems += [f"duplicate id {i!r}" for i, n in p.ids.items() if n > 1]
    return problems


def json_block(text, element_id):
    m = re.search(rf'<script type="application/json" id="{element_id}">(.*?)</script>', text, re.S)
    if not m:
        raise AssertionError(f"no {element_id} block")
    return json.loads(m.group(1))


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def make_repo(path: Path, versions, armies_csv=None):
    """A throwaway git repository with one commit per inventory.csv version."""
    path.mkdir(parents=True, exist_ok=True)
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    if armies_csv:
        (path / "armies.csv").write_text(armies_csv, encoding="utf-8")
    for i, (message, text) in enumerate(versions):
        (path / "inventory.csv").write_text(text, encoding="utf-8")
        subprocess.run(git + ["-C", str(path), "add", "-A"], check=True)
        env = dict(os.environ, GIT_COMMITTER_DATE=f"2026-12-{10 + i:02d}T20:00:00+00:00",
                   GIT_AUTHOR_DATE=f"2026-12-{10 + i:02d}T20:00:00+00:00")
        subprocess.run(git + ["-C", str(path), "commit", "-q", "-m", message], check=True, env=env)
    return path


HEADER = "game_system,army,box,spearhead,unit_name,model_count,state,notes,also_in\n"
V1 = HEADER + "40k,Dark Angels,Box,,Intercessors,10,Unbuilt,\n40k,Dark Angels,Box,,Hellblasters,10,Built,\n"
V2 = HEADER + "40k,Dark Angels,Box,,Intercessors,10,Primed,\n40k,Dark Angels,Box,,Hellblasters,10,Painted,\n"
V2_NOTES = V2.replace("Painted,\n", "Painted,Lovely\n")  # notes-only edit: same totals
V3 = V2 + "AoS,Daughters of Khaine,Spearhead,Heartflayer Troupe,Witch Aelves,10,Primed,wife's\n" \
          "AoS,Fyreslayers,Spearhead,Magmic Fyrd,Vulkyn Flameseekers,9,Built,\n"


def copy_project(dest: Path):
    for name in ("summarize.py", "armies.csv", "inventory.csv", "priorities.csv", "README.md"):
        shutil.copy2(HERE / name, dest / name)
    if (HERE / "recipes.csv").exists():
        shutil.copy2(HERE / "recipes.csv", dest / "recipes.csv")
    shutil.copytree(HERE / "plans", dest / "plans")
    if (HERE / "pop").exists():
        shutil.copytree(HERE / "pop", dest / "pop")
    if (HERE / "src").exists():
        shutil.copytree(HERE / "src", dest / "src")
    (dest / "docs").mkdir()
    shutil.copytree(HERE / "docs" / "assets", dest / "docs" / "assets",
                    ignore=shutil.ignore_patterns("hobby.css", "hobby.js"))


# ---------------------------------------------------------------- --check

class CheckTests(unittest.TestCase):
    def test_check_passes_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            copy_project(tmp)
            r = run([sys.executable, "summarize.py", "--check"], tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stderr, "")
            self.assertFalse((tmp / "SUMMARY.md").exists())
            self.assertFalse((tmp / "docs" / "index.html").exists())
            self.assertFalse((tmp / "docs" / "assets" / "hobby.js").exists())

    def test_check_flags_bad_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            copy_project(tmp)
            with (tmp / "inventory.csv").open("a", encoding="utf-8") as f:
                f.write("40k,Dark Angels,Box,,Typo Squad,ten,Paintd,\n")
            r = run([sys.executable, "summarize.py", "--check"], tmp)
            self.assertEqual(r.returncode, 1)
            self.assertIn("is not one of", r.stderr)

    def test_help_mentions_history_flag(self):
        r = run([sys.executable, "summarize.py", "--help"], HERE)
        self.assertEqual(r.returncode, 0)
        self.assertIn("--history-repo", r.stdout)


# ---------------------------------------------------------------- full generation

class GeneratedSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.proj = cls.tmp / "project"
        cls.proj.mkdir()
        copy_project(cls.proj)
        cls.repo = make_repo(cls.tmp / "history", [("first", V1), ("second", V2), ("third", V3)])
        cls.result = run([sys.executable, "summarize.py", "--history-repo", str(cls.repo)], cls.proj)
        cls.docs = cls.proj / "docs"
        cls.pages = {p.name: p.read_text(encoding="utf-8") for p in cls.docs.glob("*.html")}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_run_succeeds(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)
        self.assertIn("Timeline: 4 snapshots", self.result.stdout)  # 3 commits + the working copy
        self.assertIn("models to paint by Mar 28", self.result.stdout)

    def test_all_pages_and_assets_written(self):
        for name in ("index.html", "tools.html", "40k.html", "aos.html", "kill-team.html", "warcry.html", "plan-magmic-fyrd.html"):
            self.assertIn(name, self.pages)
        for asset in ("hobby.css", "hobby.js", "style.css", "app.js"):
            self.assertTrue((self.docs / "assets" / asset).exists(), asset)
        self.assertEqual((self.docs / "assets" / "hobby.js").read_text(encoding="utf-8"), S.HOBBY_JS)

    def test_no_broken_or_unclosed_tags(self):
        for name, text in self.pages.items():
            with self.subTest(page=name):
                self.assertEqual(tag_problems(text), [])
                self.assertTrue(text.startswith("<!doctype html>"))
                self.assertIn('href="assets/hobby.css"', text)
                self.assertIn('src="assets/hobby.js"', text)

    def test_existing_pages_still_complete(self):
        index = self.pages["index.html"]
        _, armies, problems = S.load()
        prios = S.load_priorities(armies, problems)
        self.assertIn("Current Painting Priorities", index)
        self.assertIn("Complete Collection", index)
        self.assertEqual(index.count('class="army-section'), len(armies))
        self.assertIn('src="assets/app.js"', index)
        self.assertTrue((self.proj / "SUMMARY.md").exists())
        self.assertTrue((self.proj / "armies" / "40k" / "dark-angels.md").exists())
        self.assertIn(S.progress(prios[0]["units"]), (self.proj / "README.md").read_text(encoding="utf-8"))

    def test_hobby_picker_panel_and_json(self):
        index = self.pages["index.html"]
        self.assertIn('id="hobby-picker"', index)
        for value in ("30", "60", "120"):
            self.assertIn(f'data-pick-time="{value}"', index)
        for focus in ("smart", "priority", "build", "prime", "paint", "quick"):
            self.assertIn(f'data-pick-focus="{focus}"', index)
        data = json_block(index, "hobby-data")
        self.assertEqual(set(data), {"minutes", "states", "units", "plans"})
        units = data["units"]
        self.assertGreater(len(units), 50)
        ids = [u["id"] for u in units]
        self.assertEqual(len(ids), len(set(ids)))
        section_ids = set(re.findall(r'<section id="([^"]+)" class="army-section', index))
        for u in units:
            self.assertNotEqual(u["state"], "Painted")
            self.assertNotEqual(u["army"], "Daughters of Khaine")  # Kevin's wife's
            self.assertIn(u["step"], ("Build", "Prime", "Paint", "Check"))
            self.assertIn(u["armyId"], section_ids)
            self.assertTrue(u["sysHref"].endswith("#" + u["armyId"]))
            self.assertGreater(u["stepMin"], 0)
            self.assertGreaterEqual(u["leftMin"], u["stepMin"])
        fyrd = [u for u in units if u["spearhead"] == "Magmic Fyrd"]
        self.assertEqual(sum(u["models"] for u in fyrd), 16)
        self.assertTrue(all(u["prio"] == 1 and u["plan"] == "magmic-fyrd" for u in fyrd))
        self.assertTrue(any(u["main"] and u["army"] == "Dark Angels" and u["step"] == "Paint" for u in units))
        plan = data["plans"][0]
        self.assertEqual(plan["href"], "plan-magmic-fyrd.html")
        week = next(w for w in plan["weeks"] if w["start"] == "2026-12-21")
        self.assertEqual(week["steps"], ["Build"])
        self.assertEqual([i for i in week["units"] if "flameseekers" in i], week["units"])
        self.assertEqual(len(week["units"]), 1)

    def test_timeline_on_home_page(self):
        index = self.pages["index.html"]
        self.assertIn('id="collection-timeline"', index)
        self.assertEqual(index.count('class="tl-col"'), 4)
        snaps = json_block(index, "timeline-data")
        self.assertEqual([s["subject"] for s in snaps[:3]], ["first", "second", "third"])
        self.assertEqual(snaps[2]["counts"]["Built"], 9)  # Daughters of Khaine left out
        self.assertEqual(snaps[2]["total"], 29)
        # The project's inventory.csv isn't committed in that repo, so it closes the chart as "Now",
        # and the last bar always matches the totals on the page.
        units, _, _ = S.load()
        c = S.counts(units)
        self.assertEqual(snaps[-1]["when"], "Now")
        self.assertEqual(snaps[-1]["total"], sum(u["models"] for u in units))
        self.assertEqual(snaps[-1]["counts"]["Painted"], c["Painted"][1])

    def test_plan_page_countdown_pace_and_ticks(self):
        page = self.pages["plan-magmic-fyrd.html"]
        data = json_block(page, "plan-data")
        _, armies, problems = S.load()
        fyrd = next(p for p in S.load_priorities(armies, problems) if p["plan_name"] == "magmic-fyrd")
        fc = S.counts(fyrd["units"])
        expected_left = sum(m for _, m in fc.values()) - fc["Painted"][1]
        expected_mins = sum(S.minutes_left(u) for u in fyrd["units"])
        self.assertEqual(data["target"], "2027-03-28")
        self.assertEqual(data["event"], "2027-04-07")
        self.assertEqual(data["eventName"], "AdeptiCon 2027")
        self.assertEqual(data["modelsLeft"], expected_left)
        self.assertEqual(data["minutesLeft"], expected_mins)
        self.assertEqual(data["capacityHours"], 3.0)
        self.assertEqual(data["storageKey"], "pop-plan:magmic-fyrd")
        self.assertIn("AdeptiCon 2027 opens", page)
        self.assertIn('data-cd-days="target"', page)
        self.assertIn('data-cd-days="event"', page)
        self.assertIn('data-pace="models"', page)
        self.assertIn('data-pace="hours"', page)
        keys = re.findall(r'data-plan-tick="([^"]+)"', page)
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(sum(k.startswith("w:") for k in keys), len(data["weeks"]))
        self.assertEqual(sum(k.startswith("c:") for k in keys), 3)
        self.assertIn("w:2026-12-21", keys)
        self.assertIn("c:2027-03-28", keys)

    def test_priority_cards_have_countdown(self):
        for name in ("index.html", "aos.html"):
            with self.subTest(page=name):
                page = self.pages[name]
                self.assertIn('data-event-date="2027-04-07"', page)
                self.assertIn('data-target-date="2027-03-28"', page)
                self.assertIn('data-plan-key="pop-plan:magmic-fyrd"', page)

    def test_no_generation_date_in_pages(self):
        # Pages only change when the CSVs do; the browser works out today's countdown.
        today = datetime.date.today().isoformat()
        _, armies, problems = S.load()
        prios = S.load_priorities(armies, problems)
        plan_dates = {
            d.isoformat()
            for p in prios if p["plan"]
            for w, end in S.plan_week_rows(p["plan"])
            for d in (w["date"], end)
        }
        csv_text = (HERE / "priorities.csv").read_text(encoding="utf-8") + "".join(
            p.read_text(encoding="utf-8") for p in (HERE / "plans").glob("*.csv")
        )
        if today not in csv_text and today not in plan_dates:
            for text in self.pages.values():
                self.assertNotIn(today, text)

    def test_zero_external_cdn_or_remote_fonts(self):
        for name, text in self.pages.items():
            with self.subTest(page=name):
                self.assertNotIn("fonts.googleapis.com", text)
                self.assertNotIn("fonts.gstatic.com", text)
                self.assertIsNone(re.search(r'<(?:link|script)\b[^>]+(?:href|src)="https?://', text, re.I))
        for css_name in ("style.css", "hobby.css"):
            css_text = (self.docs / "assets" / css_name).read_text(encoding="utf-8")
            with self.subTest(css=css_name):
                self.assertNotIn("fonts.googleapis.com", css_text)
                self.assertIsNone(re.search(r'@import\s+url\(["\']?https?://', css_text, re.I))

    def test_hobby_bench_embedded_on_tools_and_plan_pages(self):
        # Home page stays lean on mobile: Hobby Bench / Forge Coach / Paint Recipe Studio live in Tools.
        index = self.pages["index.html"]
        self.assertNotIn('id="hobby-bench"', index)
        self.assertNotIn('id="rack-studio"', index)
        for name, text in self.pages.items():
            with self.subTest(nav_page=name):
                self.assertIn('id="nav-tools-menu"', text)
                self.assertIn('href="tools.html#hobby-bench"', text)
                self.assertIn('href="tools.html#forge-coach"', text)
                self.assertIn('href="tools.html#paint-studio"', text)

        for page_name, expected_filter in (
            ("tools.html", "all"),
            ("plan-magmic-fyrd.html", "plan:magmic-fyrd"),
        ):
            with self.subTest(page=page_name):
                html_text = self.pages[page_name]
                self.assertIn('id="hobby-bench"', html_text)
                self.assertIn('id="wheel-canvas"', html_text)
                self.assertIn('id="forge-coach"', html_text)
                self.assertIn('id="forge-unit-select"', html_text)
                self.assertIn('id="forge-pipeline-list"', html_text)
                self.assertIn('id="bench-recipes"', html_text)
                self.assertIn('id="paint-studio"', html_text)
                bdata = json_block(html_text, "bench-data")
                self.assertEqual(bdata["defaultFilter"], expected_filter)
                self.assertEqual(len(bdata["stages"]), 8)
                self.assertEqual([p["minutes"] for p in bdata["presets"]], [15, 30, 45, 60])
                self.assertGreaterEqual(len(bdata["recipes"]), 9)
                self.assertGreater(len(bdata["units"]), 0)

    def test_paint_recipe_cards_and_army_surfacing(self):
        index = self.pages["index.html"]
        self.assertIn("Fyreslayer Flesh", index)
        self.assertIn("Volcanic Magma Runes", index)
        self.assertIn("Burnished Gold &amp; Brass", index)
        self.assertIn("Ash &amp; Lava Base", index)
        self.assertIn("Caliban Green Armor", index)
        self.assertIn("Bone Deathwing", index)
        self.assertIn("Crimson Robes", index)
        self.assertIn("Black &amp; Gold Trim", index)
        self.assertIn("Warp Glow", index)
        self.assertIn('data-copy-recipe="', index)
        # Matching recipes automatically surfaced on realm pages and plan page
        aos_page = self.pages["aos.html"]
        self.assertIn("Fyreslayer Flesh", aos_page)
        self.assertNotIn("Caliban Green Armor", aos_page)
        page_40k = self.pages["40k.html"]
        self.assertIn("Caliban Green Armor", page_40k)
        self.assertIn("Black &amp; Gold Trim", page_40k)
        self.assertNotIn("Fyreslayer Flesh", page_40k)
        plan_page = self.pages["plan-magmic-fyrd.html"]
        self.assertIn('data-recipe-army="aos-fyreslayers" data-recipe-id="fyreslayers-flesh" open', plan_page)

    def test_safari_15_6_js_safety(self):
        js_paths = [self.docs / "assets" / "app.js", self.docs / "assets" / "hobby.js", self.docs / "sw.js"]
        if (HERE / "src" / "js").exists():
            js_paths.extend(sorted((HERE / "src" / "js").glob("*.js")))
        for js_path in js_paths:
            js_text = js_path.read_text(encoding="utf-8")
            with self.subTest(js=js_path.name):
                self.assertNotIn("roundRect(", js_text)
                self.assertNotIn(".toSorted(", js_text)
                self.assertNotIn("Object.groupBy(", js_text)

    def test_integrated_new_features_in_generated_site(self):
        # ICS calendar feed + PWA manifest + icon + service worker generated
        ics_path = self.docs / "plan-magmic-fyrd.ics"
        self.assertTrue(ics_path.exists())
        ics_text = ics_path.read_text(encoding="utf-8")
        self.assertIn("BEGIN:VCALENDAR", ics_text)
        self.assertIn("DTSTART;VALUE=DATE:20270407", ics_text)

        manifest_path = self.docs / "manifest.webmanifest"
        self.assertTrue(manifest_path.exists())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["display"], "standalone")
        self.assertTrue((self.docs / "assets" / "icon.svg").exists())

        sw_path = self.docs / "sw.js"
        self.assertTrue(sw_path.exists())
        sw_text = sw_path.read_text(encoding="utf-8")
        self.assertIn("./tools.html", sw_text)
        self.assertIn("./plan-magmic-fyrd.ics", sw_text)
        self.assertIn("./manifest.webmanifest", sw_text)
        self.assertIn("./assets/icon.svg", sw_text)
        if shutil.which("node"):
            r = subprocess.run(["node", "--check", str(sw_path)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

        # Home page includes velocity strip, mobile filter toggle, editable pile controls, staging drawer, and PWA sync modal
        index = self.pages["index.html"]
        for needle in (
            'rel="manifest" href="manifest.webmanifest"',
            'id="vel-strip"',
            'id="mobile-filter-toggle"',
            'id="edit-pile-toggle"',
            'id="edit-pile-banner"',
            'id="pile-editor-modal"',
            'id="stage-bar"',
            'id="stage-drawer"',
            'id="stage-tab-github"',
            'id="sync-modal"',
            'id="sync-open-btn"',
            "Fenrisian Grey Armour",
        ):
            self.assertIn(needle, index)

        # Dedicated Tools page includes tab switcher, Hobby Bench, Forge Session Coach, Paint Recipe Studio & Studio Paint Rack
        tools_page = self.pages["tools.html"]
        for needle in (
            'id="tools-tabbar"',
            'id="hobby-bench"',
            'id="forge-coach"',
            'id="paint-studio"',
            'id="rack-studio"',
            'id="stage-forge-strip"',
            'id="stage-bar"',
            'id="stage-drawer"',
            'id="sync-modal"',
        ):
            self.assertIn(needle, tools_page)

        # Realm pages also support in-site pile editing and saving back to GitHub
        for realm in ("40k.html", "aos.html", "kill-team.html", "warcry.html"):
            with self.subTest(realm=realm):
                rp = self.pages[realm]
                self.assertIn('id="edit-pile-toggle"', rp)
                self.assertIn('id="pile-editor-modal"', rp)
                self.assertIn('id="stage-drawer"', rp)
                self.assertIn('data-row-edit="1"', rp)

        # Plan page includes burn-down chart, ICS download, print button, and focused shopping list
        plan_page = self.pages["plan-magmic-fyrd.html"]
        for needle in (
            'id="bd-panel"',
            'id="bd-svg"',
            'href="plan-magmic-fyrd.ics"',
            'id="rack-magmic-fyrd"',
            'data-print-sheet',
            'id="stage-drawer"',
            'id="sync-modal"',
        ):
            self.assertIn(needle, plan_page)

    def test_cli_advance_dry_run_and_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_proj = Path(tmp) / "proj"
            tmp_proj.mkdir()
            copy_project(tmp_proj)
            before = (tmp_proj / "inventory.csv").read_text(encoding="utf-8")

            r_dry = run(
                [sys.executable, "summarize.py", "advance", "Vulkyn Flameseekers", "--to", "Built", "--count", "3", "--dry-run"],
                tmp_proj,
            )
            self.assertEqual(r_dry.returncode, 0, r_dry.stderr)
            self.assertIn("Vulkyn Flameseekers", r_dry.stdout)
            self.assertEqual((tmp_proj / "inventory.csv").read_text(encoding="utf-8"), before)

            r_apply = run(
                [sys.executable, "summarize.py", "advance", "Vulkyn Flameseekers", "--to", "Built", "--count", "3"],
                tmp_proj,
            )
            self.assertEqual(r_apply.returncode, 0, r_apply.stderr)
            after = (tmp_proj / "inventory.csv").read_text(encoding="utf-8")
            self.assertNotEqual(after, before)
            self.assertIn("Vulkyn Flameseekers,3,Built", after)
            self.assertIn("Vulkyn Flameseekers,6,Unbuilt", after)
            self.assertTrue((tmp_proj / "docs" / "plan-magmic-fyrd.html").exists())
            r_chk = run([sys.executable, "summarize.py", "--check"], tmp_proj)
            self.assertEqual(r_chk.returncode, 0, r_chk.stderr)


# ---------------------------------------------------------------- git history

class HistoryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_snapshots_oldest_first_and_deduped(self):
        repo = make_repo(self.tmp / "r", [("one", V1), ("notes", V1.replace("Built,", "Built,hmm")), ("two", V2)])
        snaps = S.read_history(repo)
        self.assertEqual([s["subject"] for s in snaps], ["one", "two"])
        self.assertEqual(snaps[0]["counts"]["Unbuilt"], 10)
        self.assertEqual(snaps[1]["counts"]["Painted"], 10)
        self.assertTrue(snaps[0]["date"].startswith("2026-12-10"))

    def test_owner_armies_skipped_and_working_copy_added(self):
        repo = make_repo(self.tmp / "r", [("one", V1), ("two", V3)])
        skip = {("aos", "daughters of khaine")}
        current = S.count_states(V3 + "40k,Dark Angels,Box,,Azrael,1,Painted,\n", skip)
        snaps = S.read_history(repo, skip, current)
        self.assertEqual(len(snaps), 3)
        self.assertEqual(snaps[1]["counts"]["Primed"], 10)
        self.assertEqual(snaps[-1]["subject"], "Working copy, not committed yet")
        self.assertEqual(snaps[-1]["counts"]["Painted"], 11)
        self.assertEqual(S.snapshot_when(snaps[-1]), ("Now", ""))
        self.assertEqual(len(S.read_history(repo, skip, S.count_states(V3, skip))), 2)

    def test_not_a_repo_or_too_little_history(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        self.assertFalse(S.is_git_repo(plain))
        self.assertEqual(S.read_history(plain), [])
        self.assertFalse(S.is_git_repo(self.tmp / "missing"))
        one = make_repo(self.tmp / "one", [("only", V1)])
        snaps = S.read_history(one)
        self.assertEqual(len(snaps), 1)
        self.assertEqual(S.render_timeline(snaps), "")

    def test_cli_skips_timeline_gracefully(self):
        proj = self.tmp / "p"
        proj.mkdir()
        copy_project(proj)
        r = run([sys.executable, "summarize.py", "--history-repo", str(self.tmp / "nope")], proj)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("not a git repository", r.stderr)
        self.assertIn("Timeline: skipped", r.stdout)
        index = (proj / "docs" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="collection-timeline"', index)
        self.assertIn('id="hobby-picker"', index)
        self.assertEqual(tag_problems(index), [])

    def test_count_states_copes_with_old_layouts(self):
        old = "game_system,faction,unit_name,model_count,state,notes\n" \
              "40k,Orks,Boyz,20,,\n40k,Orks,Nobz,x,Built,\n40k,Orks,Trukk,1,Wrecked,\n40k,Orks,Meks,3,primed,\n"
        c = S.count_states(old, {("40k", "grey knights")})
        self.assertEqual(c[S.NOT_SET], 20)
        self.assertEqual(c["Primed"], 3)
        self.assertEqual(sum(c.values()), 23)
        self.assertEqual(sum(S.count_states(old, {("40k", "orks")}).values()), 0)

    def test_render_timeline_svg(self):
        snaps = [{"rev": "abc1234", "date": f"2026-12-{d}T10:00:00+00:00", "subject": f"s{d}",
                  "counts": {"Unbuilt": 10 - i, "Built": 0, "Primed": i, "Painted": i * 2, S.NOT_SET: 0}}
                 for i, d in enumerate((11, 11, 12, 19))]
        out = S.render_timeline(snaps)
        self.assertEqual(tag_problems(out), [])
        self.assertEqual(out.count('class="tl-col"'), 4)
        self.assertIn("<svg", out)
        self.assertIn("Dec 11", out)
        self.assertIn("Dec 19", out)
        self.assertIn("+6 since Dec 11", out)  # painted went from 0 to 6
        self.assertEqual(S.nice_ceiling(312), 400)
        self.assertEqual(S.nice_ceiling(7), 8)

    @unittest.skipUnless(S.is_git_repo(REPO), "not inside a git repository")
    def test_real_history(self):
        _, armies, _ = S.load()
        skip = {(a["system"].lower(), a["army"].lower()) for a in armies if a["owner"]}
        snaps = S.read_history(REPO, skip)
        self.assertGreaterEqual(len(snaps), 2)
        head = S.count_states(S.git(REPO, "show", "HEAD:inventory.csv"), skip)
        self.assertEqual(snaps[-1]["counts"], head)
        self.assertTrue(all(sum(s["counts"].values()) for s in snaps))


# ---------------------------------------------------------------- countdown and pace

class PaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        units, armies, problems = S.load()
        cls.prios = S.load_priorities(armies, problems)
        cls.fyrd = cls.prios[0]

    def test_days_until(self):
        self.assertEqual(S.days_until(datetime.date(2027, 3, 28), TONIGHT), 94)
        self.assertEqual(S.days_until(datetime.date(2027, 4, 7), TONIGHT), 104)
        self.assertEqual(S.days_until(TONIGHT, TONIGHT), 0)

    def test_estimates(self):
        self.assertEqual(S.model_scale("Auric Runefather on Magmadroth"), 4)
        self.assertEqual(S.model_scale("Redemptor Dreadnought"), 4)
        self.assertEqual(S.model_scale("Outriders"), 2)
        self.assertEqual(S.model_scale("Vulkyn Flameseekers"), 1)
        self.assertEqual(S.step_minutes("Prime", 5), 45)
        self.assertEqual(S.step_minutes("Paint", 0), 0)
        unbuilt_fyrd = [dict(u, state="Unbuilt") for u in self.fyrd["units"]]
        self.assertEqual(sum(S.minutes_left(u) for u in unbuilt_fyrd), 2454)  # ~41 h, the plan says ~40

    def test_magmic_fyrd_pace_tonight(self):
        target, event, name = S.prio_targets(self.fyrd)
        self.assertEqual((target, event, name), (datetime.date(2027, 3, 28), datetime.date(2027, 4, 7), "AdeptiCon 2027"))
        p = S.pace(16, 2454, target, TONIGHT)
        self.assertEqual(p, {"days": 94, "weeks": 13.4, "models_per_week": 1.2, "hours_per_week": 3.0, "hours_left": 40.9})
        self.assertEqual(S.plan_capacity_hours(self.fyrd["plan"]), 3.0)

    def test_pace_on_and_after_deadline(self):
        d = datetime.date(2027, 3, 28)
        for today in (d, d + datetime.timedelta(days=3)):
            p = S.pace(4, 600, d, today)
            self.assertIsNone(p["models_per_week"])
            self.assertIsNone(p["hours_per_week"])
            self.assertEqual(p["weeks"], 0)
        self.assertEqual(S.pace(7, 420, d, d - datetime.timedelta(days=7))["models_per_week"], 7.0)

    def test_round_half_up(self):
        self.assertEqual(S.round1(0.25), 0.3)
        self.assertEqual(S.round1(1.149), 1.1)
        self.assertEqual(S.round1(2.05), 2.1)

    def test_prio_targets_without_plan(self):
        p = {"due_date": datetime.date(2027, 6, 1), "notes": "", "plan": None}
        self.assertEqual(S.prio_targets(p), (datetime.date(2027, 6, 1), datetime.date(2027, 6, 1), ""))
        self.assertEqual(S.prio_targets({"due_date": None, "notes": "", "plan": None}), (None, None, ""))

    def test_plan_focus(self):
        focus = {f["start"].isoformat(): f for f in S.plan_focus(self.fyrd["plan"], self.fyrd["units"])}
        names = lambda key: sorted(u["unit"] for u in focus[key]["units"])  # noqa: E731
        self.assertEqual(names("2026-12-14"), ["Auric Runefather on Magmadroth"])
        self.assertEqual(names("2026-12-21"), ["Vulkyn Flameseekers"])
        self.assertEqual(focus["2026-12-21"]["steps"], ["Build"])
        self.assertTrue(focus["2026-12-28"]["all"])
        self.assertEqual(focus["2027-01-04"]["steps"], ["Prime", "Paint"])
        self.assertEqual(names("2027-02-15"), ["Vulkyn Flameseekers"])  # "Flameseekers 1 to 3."
        self.assertEqual(focus["2027-02-15"]["steps"], ["Paint"])      # carried on from the week before
        self.assertEqual(focus["2027-03-29"]["units"], [])
        self.assertEqual(focus["2027-03-29"]["end"], datetime.date(2027, 4, 4))


# ---------------------------------------------------------------- hobby.js under node

@unittest.skipUnless(shutil.which("node"), "node is not installed")
class HobbyJsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls._tmp.name)
        (tmp / "hobby.js").write_text(S.HOBBY_JS, encoding="utf-8")
        units, armies, problems = S.load()
        prios = S.load_priorities(armies, problems)
        # Keep Magmic Fyrd unbuilt in this fixture so the Dec 24 / Jan 20 plan scenarios stay deterministic
        # even after Kevin begins building and painting the Spearhead.
        for u in units:
            if u["spearhead"] == "Magmic Fyrd":
                u["state"] = "Unbuilt"
        (tmp / "data.json").write_text(json.dumps(S.hobby_picker_data(units, armies, prios)), encoding="utf-8")
        cls.dir = tmp

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def node(self, script):
        r = subprocess.run(["node", "-e", script], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_syntax(self):
        r = subprocess.run(["node", "--check", "hobby.js"], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        r2 = subprocess.run(["node", "--check", str(HERE / "docs" / "assets" / "app.js")], capture_output=True, text=True)
        self.assertEqual(r2.returncode, 0, r2.stderr)

    def test_hobby_bench_helpers(self):
        out = self.node(
            'const a=require("./hobby.js"),d=require("./data.json");'
            'const prio=a.filterWheelUnits(d.units,"priority");'
            'const plan=a.filterWheelUnits(d.units,"plan:magmic-fyrd");'
            'const fyrd=a.filterWheelUnits(d.units,"fyrd");'
            'const quick=a.filterWheelUnits(d.units,"quick");'
            'const ready=a.filterWheelUnits(d.units,"ready");'
            'const streak=a.computeStreak([{date:"2026-12-22"},{date:"2026-12-23"},{date:"2026-12-24"}],new Date(2026,11,24,18));'
            'const broken=a.computeStreak([{date:"2026-12-20"}],new Date(2026,11,24,18));'
            'console.log(JSON.stringify({'
            'prioLen:prio.length,planLen:plan.length,fyrdLen:fyrd.length,quickOk:quick.every(u=>u.models<=3),'
            'readyOk:ready.every(u=>u.state==="Built"||u.state==="Primed"),'
            'fmt:[a.formatTimer(1800),a.formatTimer(65),a.formatTimer(0)],'
            'streak:streak,broken:broken}))'
        )
        self.assertEqual(out["prioLen"], 4)
        self.assertEqual(out["planLen"], 4)
        self.assertEqual(out["fyrdLen"], 4)
        self.assertTrue(out["quickOk"])
        self.assertTrue(out["readyOk"])
        self.assertEqual(out["fmt"], ["30:00", "01:05", "00:00"])
        self.assertEqual(out["streak"], 3)
        self.assertEqual(out["broken"], 0)

    def test_compute_streak_across_dst_spring_forward(self):
        env = dict(os.environ, TZ="America/Chicago")
        script = (
            'const a=require("./hobby.js");'
            'const three=a.computeStreak('
            '[{date:"2027-03-13"},{date:"2027-03-14"},{date:"2027-03-15"}],'
            'new Date(2027,2,15,18));'
            'const yesterdayOnly=a.computeStreak('
            '[{date:"2027-03-14"}],'
            'new Date(2027,2,15,18));'
            'console.log(JSON.stringify({three:three,yesterdayOnly:yesterdayOnly}));'
        )
        r = subprocess.run(["node", "-e", script], cwd=self.dir, capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["three"], 3)
        self.assertEqual(out["yesterdayOnly"], 1)

    def test_tonights_smart_pick_follows_the_plan(self):
        out = self.node(
            'const a=require("./hobby.js"),d=require("./data.json"),now=new Date(2026,11,24,20);'
            'const r=a.rank(d,"smart",60,now),top=r.picks[0];'
            'console.log(JSON.stringify({unit:top.unit.unit,tags:top.tags.map(t=>t[0]),'
            'text:a.sessionPlan(top.unit,60,d.minutes).text,n:r.picks.length,'
            'paint:a.rank(d,"paint",60,now).picks.every(p=>p.unit.step==="Paint"),'
            'quick:a.rank(d,"quick",30,now).picks.every(p=>p.unit.stepMin<=30),'
            'again:a.rank(d,"smart",60,now).picks.map(p=>p.unit.id).join()===r.picks.map(p=>p.unit.id).join()}))')
        self.assertEqual(out["unit"], "Vulkyn Flameseekers")
        self.assertIn("prio", out["tags"])
        self.assertIn("plan", out["tags"])
        self.assertEqual(out["text"], "Clip, clean and build 3 of the 9 Vulkyn Flameseekers.")
        self.assertGreater(out["n"], 50)
        self.assertTrue(out["paint"])
        self.assertTrue(out["quick"])
        self.assertTrue(out["again"])  # deterministic

    def test_catch_up_after_a_missed_week(self):
        out = self.node(
            'const a=require("./hobby.js"),d=require("./data.json");'
            'const r=a.rank(d,"priority",60,new Date(2027,0,20,20));'
            'console.log(JSON.stringify(r.picks.map(p=>[p.unit.unit,p.tags.map(t=>t[0])])))')
        self.assertTrue(all("late" in tags for _, tags in out))  # nothing built yet by Jan 20

    def test_bundled_hobby_js_exports_all_modules(self):
        out = self.node(
            'const a=require("./hobby.js");'
            'const keys=["rank","pace","filterWheelUnits","computeStreak","resolveToolsTab",'
            '"applyStagedUpdates","formatCliCommand","baselinePipelineStages","parseCsv",'
            '"validateInventoryRows","buildCommitMessage",'
            '"rackStats","formatShoppingList","burndownTodayX","formatBurndownReadout",'
            '"exportSyncBundle","mergeSyncBundle","encodeSyncPayload","decodeSyncPayload",'
            '"encodeUtf8Base64","decodeUtf8Base64","parseRepoSlug","isValidGitSha",'
            '"findRawRowsForRenderedRow","commitInventoryToGitHub"];'
            'console.log(JSON.stringify(keys.filter(k=>typeof a[k]!=="function")))'
        )
        self.assertEqual(out, [])

    def test_pace_matches_python(self):
        out = self.node(
            'const a=require("./hobby.js");'
            'console.log(JSON.stringify([a.pace(16,2454,"2027-03-28",new Date(2026,11,24,23,59)),'
            'a.pace(5,600,"2027-03-28",new Date(2027,2,28,9)),a.daysUntil("2027-04-07",new Date(2026,11,24,6))]))')
        self.assertEqual(out[0], {"days": 94, "weeks": 13.4, "modelsPerWeek": 1.2, "hoursPerWeek": 3, "hoursLeft": 40.9})
        self.assertIsNone(out[1]["modelsPerWeek"])
        self.assertEqual(out[2], 104)
        py = S.pace(16, 2454, datetime.date(2027, 3, 28), TONIGHT)
        self.assertEqual((py["models_per_week"], py["hours_per_week"]), (out[0]["modelsPerWeek"], out[0]["hoursPerWeek"]))


if __name__ == "__main__":
    unittest.main()
