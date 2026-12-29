#!/usr/bin/env python3
"""Unit tests for pop/calendar_ics.py, pop/analytics.py, src/js/04-analytics.js,
and src/css/04-analytics.css.

Run: python3 -m unittest tests/test_analytics.py -v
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

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import summarize as S  # noqa: E402
from pop import analytics, calendar_ics  # noqa: E402

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
CSV_HEADER = "game_system,army,box,spearhead,unit_name,model_count,state,notes,also_in\n"


class TagChecker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors, self.ids = [], [], Counter()

    def _ids(self, attrs):
        for k, v in attrs:
            if k == "id":
                self.ids[v] += 1

    def handle_starttag(self, tag, attrs):
        self._ids(attrs)
        if tag not in VOID_TAGS:
            self.stack.append((tag, self.getpos()))

    def handle_startendtag(self, tag, attrs):
        self._ids(attrs)

    def handle_endtag(self, tag):
        if tag in VOID_TAGS:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}> at {self.getpos()}")
            return
        open_tag, pos = self.stack.pop()
        if open_tag != tag:
            self.errors.append(f"<{open_tag}> opened at {pos} closed by </{tag}> at {self.getpos()}")


def tag_problems(html_text: str) -> list[str]:
    p = TagChecker()
    p.feed(html_text)
    p.close()
    problems = list(p.errors)
    problems += [f"unclosed <{t}> opened at {pos}" for t, pos in p.stack]
    problems += [f"duplicate id {i!r}" for i, n in p.ids.items() if n > 1]
    return problems


def load_real_fyrd_prio() -> dict:
    _, armies, problems = S.load()
    prios = S.load_priorities(armies, problems)
    return next(p for p in prios if p["plan_name"] == "magmic-fyrd")


def unfold_ics(text: str) -> str:
    return text.replace("\r\n ", "")


def make_temp_git_repo(path: Path, commits: list[tuple[str, str, str]]) -> Path:
    """Create a temp git repo with (iso_date, subject, inventory_csv_text) commits."""
    path.mkdir(parents=True, exist_ok=True)
    git_base = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    for iso_date, subject, inv_text in commits:
        (path / "inventory.csv").write_text(inv_text, encoding="utf-8")
        subprocess.run(git_base + ["-C", str(path), "add", "inventory.csv"], check=True)
        env = dict(os.environ, GIT_COMMITTER_DATE=iso_date, GIT_AUTHOR_DATE=iso_date)
        subprocess.run(git_base + ["-C", str(path), "commit", "-q", "-m", subject], check=True, env=env)
    return path


# ---------------------------------------------------------------- .ics Calendar Tests

class CalendarIcsTests(unittest.TestCase):
    def test_plan_ics_filename(self):
        self.assertEqual(calendar_ics.plan_ics_filename("magmic-fyrd"), "plan-magmic-fyrd.ics")

    def test_escape_ics_text(self):
        raw = "Build \\ clean; prime, paint\nSecond line\r\nThird"
        self.assertEqual(
            calendar_ics.escape_ics_text(raw),
            r"Build \\ clean\; prime\, paint\nSecond line\nThird",
        )

    def test_fold_ics_line_utf8_safe_and_max_75_octets(self):
        self.assertEqual(calendar_ics.fold_ics_line("SHORT:ok"), "SHORT:ok")
        # Mix ASCII with 3-byte (★, —) and 4-byte (🏆) UTF-8 characters
        long_line = "SUMMARY:\U0001f3c6 \u2605 " + ("Fyreslayers \u2014 Magmic Fyrd " * 6)
        folded = calendar_ics.fold_ics_line(long_line)
        lines = folded.split("\r\n")
        self.assertGreater(len(lines), 1)
        for i, chunk in enumerate(lines):
            self.assertLessEqual(len(chunk.encode("utf-8")), 75, f"line {i} exceeds 75 bytes: {chunk!r}")
            if i > 0:
                self.assertTrue(chunk.startswith(" "), f"continuation line {i} missing leading space")
        self.assertEqual(unfold_ics(folded), long_line)

    def test_build_plan_ics_magmic_fyrd_rfc5545_and_deterministic(self):
        prio = load_real_fyrd_prio()
        ics1 = calendar_ics.build_plan_ics(prio)
        ics2 = calendar_ics.build_plan_ics(prio)

        # Strictly deterministic byte-for-byte
        self.assertEqual(ics1, ics2)

        # Strictly CRLF line endings (zero bare LF or CR)
        self.assertTrue(ics1.endswith("\r\n"))
        stripped = ics1.replace("\r\n", "")
        self.assertNotIn("\n", stripped)
        self.assertNotIn("\r", stripped)

        # Every single physical line <= 75 UTF-8 octets
        raw_lines = ics1.split("\r\n")[:-1]
        for idx, ln in enumerate(raw_lines, start=1):
            self.assertLessEqual(len(ln.encode("utf-8")), 75, f"line {idx} > 75 bytes: {ln!r}")

        unfolded = unfold_ics(ics1)
        self.assertTrue(unfolded.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertTrue(unfolded.endswith("END:VCALENDAR\r\n"))
        self.assertIn("PRODID:-//Warhammer PoP//Build Plan Calendar//EN\r\n", unfolded)
        self.assertIn("X-WR-CALNAME:Fyreslayers: Magmic Fyrd Spearhead Build Plan\r\n", unfolded)

        # 16 weeks + 3 checkpoints + 1 AdeptiCon event = 20 VEVENTs
        self.assertEqual(unfolded.count("BEGIN:VEVENT\r\n"), 20)
        self.assertEqual(unfolded.count("END:VEVENT\r\n"), 20)

        # All UIDs unique and deterministic
        uids = re.findall(r"^UID:([^\r\n]+)\r\n", unfolded, re.M)
        self.assertEqual(len(uids), 20)
        self.assertEqual(len(set(uids)), 20)
        self.assertIn("pop-magmic-fyrd-week-20261214@warhammer-pop.local", uids)
        self.assertIn("pop-magmic-fyrd-checkpoint-20270328@warhammer-pop.local", uids)
        self.assertIn("pop-magmic-fyrd-event-20270407@warhammer-pop.local", uids)

        # Deterministic DTSTAMP derived from earliest week date (2026-12-14)
        self.assertIn("DTSTAMP:20261214T000000Z", unfolded)

        # Checkpoints have ★ Checkpoint summary and -P1D DISPLAY alarm
        self.assertEqual(unfolded.count("TRIGGER:-P1D\r\n"), 3)
        self.assertIn("SUMMARY:\u2605 Checkpoint: Fyreslayers: Magmic Fyrd Spearhead \u2014 Everything built and primed", unfolded)

        # AdeptiCon event has 🏆 summary and -P7D alarm
        self.assertEqual(unfolded.count("TRIGGER:-P7D\r\n"), 1)
        self.assertIn("DTSTART;VALUE=DATE:20270407\r\n", unfolded)
        self.assertIn("SUMMARY:\U0001f3c6 AdeptiCon 2027 (Build and paint)\r\n", unfolded)

        # No wall-clock today leaked into DTSTAMP or anywhere unless today is in the plan CSV
        today = datetime.date.today()
        today_compact = f"{today:%Y%m%d}"
        plan_dates = {
            f"{d:%Y%m%d}"
            for w in prio["plan"]["week"] + prio["plan"]["checkpoint"]
            for d in (w["date"], w["date"] + datetime.timedelta(days=1))
        }
        if prio["due_date"]:
            plan_dates.add(f"{prio['due_date']:%Y%m%d}")
            plan_dates.add(f"{prio['due_date'] + datetime.timedelta(days=1):%Y%m%d}")
        if today_compact not in plan_dates:
            self.assertNotIn(today_compact, unfolded)

    def test_render_calendar_button(self):
        btn = calendar_ics.render_calendar_button("magmic-fyrd")
        self.assertIn('class="toggle-btn cal-ics-btn"', btn)
        self.assertIn('href="plan-magmic-fyrd.ics"', btn)
        self.assertIn('download="plan-magmic-fyrd.ics"', btn)
        self.assertIn("\U0001f4c5 Add Plan to Calendar (.ics)", btn)
        self.assertEqual(tag_problems(btn), [])
        self.assertEqual(calendar_ics.render_calendar_button(""), "")


# ---------------------------------------------------------------- Net Pile Velocity Tests

class VelocityTests(unittest.TestCase):
    def _snap(self, date_str: str, painted: int, unbuilt: int, built: int = 0, primed: int = 0):
        return {
            "rev": "abc1234" if date_str else "",
            "date": date_str,
            "subject": "update",
            "counts": {"Painted": painted, "Primed": primed, "Built": built, "Unbuilt": unbuilt, "Not set": 0},
        }

    def test_empty_and_single_snapshot(self):
        for snaps in ([], [self._snap("2026-12-01T12:00:00+00:00", 5, 10)]):
            vel = analytics.compute_velocity(snaps)
            self.assertEqual(vel["models_added"], 0)
            self.assertEqual(vel["models_removed"], 0)
            self.assertEqual(vel["models_painted"], 0)
            self.assertIsNone(vel["painted_per_week"])
            self.assertEqual(vel["burn_rate_label"], "Steady")
            self.assertEqual(analytics.render_velocity_strip(snaps), "")

    def test_shrinking_positive_velocity_with_add_and_remove(self):
        snaps = [
            self._snap("2026-12-01T00:00:00+00:00", painted=10, unbuilt=40),  # total 50, unpainted 40
            self._snap("2026-12-08T00:00:00+00:00", painted=16, unbuilt=38),  # +4 added, +6 painted (total 54)
            self._snap("2026-12-15T00:00:00+00:00", painted=22, unbuilt=30),  # -2 removed, +6 painted (total 52)
        ]
        v = analytics.compute_velocity(snaps)
        self.assertEqual(v["models_added"], 4)
        self.assertEqual(v["models_removed"], 2)
        self.assertEqual(v["models_painted"], 12)
        self.assertEqual(v["unpainted_change"], -10)
        self.assertEqual(v["span_days"], 14.0)
        self.assertEqual(v["painted_per_week"], 6.0)
        self.assertEqual(v["added_per_week"], 2.0)
        self.assertEqual(v["net_per_week"], 4.0)
        self.assertEqual(v["burn_rate_label"], "Shrinking")

    def test_growing_negative_velocity(self):
        snaps = [
            self._snap("2026-12-01T00:00:00+00:00", painted=10, unbuilt=20),
            self._snap("2026-12-15T00:00:00+00:00", painted=12, unbuilt=38),  # +20 added, +2 painted
        ]
        v = analytics.compute_velocity(snaps)
        self.assertEqual(v["models_added"], 20)
        self.assertEqual(v["models_painted"], 2)
        self.assertEqual(v["unpainted_change"], 18)
        self.assertEqual(v["painted_per_week"], 1.0)
        self.assertEqual(v["added_per_week"], 10.0)
        self.assertEqual(v["net_per_week"], -9.0)
        self.assertEqual(v["burn_rate_label"], "Growing")

    def test_steady_zero_velocity_and_ignores_undated_now_for_span(self):
        snaps = [
            self._snap("2026-12-01T00:00:00+00:00", painted=10, unbuilt=20),
            self._snap("2026-12-08T00:00:00+00:00", painted=15, unbuilt=20),  # +5 added, +5 painted
            self._snap("", painted=15, unbuilt=20),  # undated working copy
        ]
        v = analytics.compute_velocity(snaps)
        self.assertEqual(v["span_days"], 7.0)
        self.assertEqual(v["net_per_week"], 0.0)
        self.assertEqual(v["unpainted_change"], 0)
        self.assertEqual(v["burn_rate_label"], "Steady")

    def test_render_velocity_strip_normal_and_short_span(self):
        long_snaps = [
            self._snap("2026-12-01T00:00:00+00:00", painted=5, unbuilt=20),
            self._snap("2026-12-15T00:00:00+00:00", painted=15, unbuilt=14),
        ]
        html_out = analytics.render_velocity_strip(long_snaps)
        self.assertEqual(tag_problems(html_out), [])
        self.assertIn('class="vel-strip"', html_out)
        self.assertIn("New Plastic Added", html_out)
        self.assertIn("Net Unpainted Change", html_out)
        self.assertIn("Trailing Paint Rate", html_out)
        self.assertIn("5.0", html_out)
        self.assertIn("models/wk", html_out)
        self.assertNotIn(datetime.date.today().isoformat(), html_out)

        short_snaps = [
            self._snap("2026-12-11T10:00:00+00:00", painted=5, unbuilt=20),
            self._snap("2026-12-11T18:00:00+00:00", painted=8, unbuilt=17),
        ]
        short_html = analytics.render_velocity_strip(short_snaps)
        self.assertEqual(tag_problems(short_html), [])
        self.assertIn("Building history...", short_html)


# ---------------------------------------------------------------- Burn-Down Parser & Curve Tests

class BurndownCurveTests(unittest.TestCase):
    def test_parse_done_by_target_variants(self):
        cases = [
            ("5 painted", 16, {"stage": "Painted", "models": 5}),
            ("6 painted", 16, {"stage": "Painted", "models": 6}),
            ("9 painted", 16, {"stage": "Painted", "models": 9}),
            ("12 painted", 16, {"stage": "Painted", "models": 12}),
            ("15 painted", 16, {"stage": "Painted", "models": 15}),
            ("All 16 painted", 16, {"stage": "Painted", "models": 16}),
            ("All 16 built", 16, {"stage": "Built", "models": 16}),
            ("10 built", 16, {"stage": "Built", "models": 10}),
            ("Magmadroth built", 16, {"stage": "Built", "models": 1}),
            ("All primed", 16, {"stage": "Primed", "models": 16}),
            ("Ready to travel", 16, {"stage": "Painted", "models": 16}),
            ("", 16, None),
            ("Just hobby vibes", 16, None),
        ]
        for raw, total, expected in cases:
            with self.subTest(done_by=raw):
                self.assertEqual(analytics.parse_done_by_target(raw, total), expected)

    def test_build_planned_curve_real_magmic_fyrd(self):
        prio = load_real_fyrd_prio()
        curve = analytics.build_planned_curve(prio["plan"], 16)
        self.assertEqual(len(curve), 16)
        self.assertEqual(curve[0]["weekStart"], "2026-12-14")
        self.assertEqual(curve[0]["plannedPainted"], 0)
        self.assertEqual(curve[0]["plannedRemaining"], 16)
        self.assertEqual(curve[-1]["plannedPainted"], 16)
        self.assertEqual(curve[-1]["plannedRemaining"], 0)

        by_start = {pt["weekStart"]: pt for pt in curve}
        self.assertEqual(by_start["2027-01-18"]["plannedPainted"], 5)
        self.assertEqual(by_start["2027-02-08"]["plannedPainted"], 6)
        self.assertEqual(by_start["2027-02-22"]["plannedPainted"], 9)
        self.assertEqual(by_start["2027-02-22"]["plannedRemaining"], 7)
        self.assertEqual(by_start["2027-03-01"]["plannedPainted"], 12)
        self.assertEqual(by_start["2027-03-15"]["plannedPainted"], 15)
        self.assertEqual(by_start["2027-03-22"]["plannedPainted"], 16)
        self.assertEqual(by_start["2027-03-29"]["plannedRemaining"], 0)

        # Monotonic progression
        for prev, curr in zip(curve, curve[1:]):
            self.assertLessEqual(prev["plannedPainted"], curr["plannedPainted"])
            self.assertGreaterEqual(prev["plannedRemaining"], curr["plannedRemaining"])

    def test_build_planned_curve_without_explicit_painted_anchors(self):
        plan = {
            "week": [
                {"date": datetime.date(2027, 1, 4), "text": "Build", "done_by": "All built"},
                {"date": datetime.date(2027, 1, 11), "text": "Paint batch 1", "done_by": ""},
                {"date": datetime.date(2027, 1, 18), "text": "Paint batch 2", "done_by": ""},
            ]
        }
        curve = analytics.build_planned_curve(plan, 10)
        self.assertEqual(len(curve), 3)
        self.assertEqual(curve[0]["plannedPainted"], 0)
        self.assertEqual(curve[1]["plannedPainted"], 5)
        self.assertEqual(curve[2]["plannedPainted"], 10)
        self.assertEqual(curve[2]["plannedRemaining"], 0)


# ---------------------------------------------------------------- Priority Git History Tests

class PriorityHistoryTests(unittest.TestCase):
    def test_read_priority_history_filters_army_and_deduplicates(self):
        prio = load_real_fyrd_prio()
        c1 = (
            CSV_HEADER
            + "40k,Dark Angels,Box,,Intercessors,10,Painted,\n"
        )
        c2 = (
            c1
            + "AoS,Fyreslayers,Spearhead: Magmic Fyrd,Magmic Fyrd,Auric Runefather on Magmadroth,1,Unbuilt,\n"
            + "AoS,Fyreslayers,Spearhead: Magmic Fyrd,Magmic Fyrd,Auric Runesmiter,1,Unbuilt,\n"
            + "AoS,Fyreslayers,Spearhead: Magmic Fyrd,Magmic Fyrd,Vulkyn Flameseekers,9,Unbuilt,\n"
            + "AoS,Fyreslayers,Spearhead: Magmic Fyrd,Magmic Fyrd,Auric Hearthguard,5,Unbuilt,\n"
            + "AoS,Fyreslayers,Extras,,Vulkite Berzerkers,10,Painted,\n"
        )
        c3_unrelated = c2 + "40k,Orks,Box,,Boyz,10,Built,\n"
        c4_progress = (
            CSV_HEADER
            + "40k,Dark Angels,Box,,Intercessors,10,Painted,\n"
            + "AoS,Fyreslayers,Spearhead: Magmic Fyrd,Magmic Fyrd,Auric Runefather on Magmadroth,1,Built,\n"
            + "AoS,Fyreslayers,Spearhead: Magmic Fyrd,Magmic Fyrd,Auric Runesmiter,1,Primed,\n"
            + "AoS,Fyreslayers,Spearhead: Magmic Fyrd,Magmic Fyrd,Vulkyn Flameseekers,9,Unbuilt,\n"
            + "AoS,Fyreslayers,Spearhead: Magmic Fyrd,Magmic Fyrd,Auric Hearthguard,5,Painted,\n"
            + "AoS,Fyreslayers,Extras,,Vulkite Berzerkers,10,Painted,\n"
        )

        with tempfile.TemporaryDirectory() as tmp:
            repo = make_temp_git_repo(
                Path(tmp) / "repo",
                [
                    ("2026-12-10T12:00:00+00:00", "Add Dark Angels only", c1),
                    ("2026-12-14T18:00:00+00:00", "Add Magmic Fyrd", c2),
                    ("2026-12-20T18:00:00+00:00", "Add Orks (unrelated)", c3_unrelated),
                    ("2027-01-18T20:00:00+00:00", "Paint Hearthguard, build Magmadroth", c4_progress),
                ],
            )
            snaps = analytics.read_priority_history(repo, prio)
            self.assertEqual(len(snaps), 2)
            self.assertEqual(snaps[0]["date"], "2026-12-14")
            self.assertEqual(snaps[0]["total"], 16)
            self.assertEqual(snaps[0]["unbuilt"], 16)
            self.assertEqual(snaps[0]["painted"], 0)
            self.assertEqual(snaps[0]["remaining"], 16)

            self.assertEqual(snaps[1]["date"], "2027-01-18")
            self.assertEqual(snaps[1]["total"], 16)
            self.assertEqual(snaps[1]["painted"], 5)
            self.assertEqual(snaps[1]["primed"], 1)
            self.assertEqual(snaps[1]["built"], 1)
            self.assertEqual(snaps[1]["unbuilt"], 9)
            self.assertEqual(snaps[1]["remaining"], 11)

            # Working copy appended when different from HEAD
            working = [
                {"system": "AoS", "army": "Fyreslayers", "spearhead": "Magmic Fyrd", "unit": "Auric Hearthguard", "models": 5, "state": "Painted"},
                {"system": "AoS", "army": "Fyreslayers", "spearhead": "Magmic Fyrd", "unit": "Auric Runefather on Magmadroth", "models": 1, "state": "Painted"},
                {"system": "AoS", "army": "Fyreslayers", "spearhead": "Magmic Fyrd", "unit": "Auric Runesmiter", "models": 1, "state": "Primed"},
                {"system": "AoS", "army": "Fyreslayers", "spearhead": "Magmic Fyrd", "unit": "Vulkyn Flameseekers", "models": 9, "state": "Unbuilt"},
                {"system": "40k", "army": "Orks", "spearhead": "", "unit": "Boyz", "models": 10, "state": "Painted"},
            ]
            snaps_wc = analytics.read_priority_history(repo, prio, current_units=working)
            self.assertEqual(len(snaps_wc), 3)
            self.assertEqual(snaps_wc[-1]["date"], "")
            self.assertEqual(snaps_wc[-1]["painted"], 6)
            self.assertEqual(snaps_wc[-1]["remaining"], 10)

    def test_read_priority_history_non_git_dir_returns_empty(self):
        prio = load_real_fyrd_prio()
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(analytics.read_priority_history(Path(tmp), prio), [])

    def test_read_priority_history_and_velocity_on_real_sha256_repo(self):
        prio = load_real_fyrd_prio()
        snaps = analytics.read_priority_history(HERE, prio)
        self.assertGreaterEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["total"], 16)
        # Also verify compute_velocity + render_velocity_strip on real Collection Timeline snapshots
        _, armies, _ = S.load()
        all_snaps, _ = S.load_history(None, armies)
        if len(all_snaps) >= 2:
            vel = analytics.compute_velocity(all_snaps)
            self.assertIn(vel["burn_rate_label"], ("Shrinking", "Growing", "Steady"))
            strip = analytics.render_velocity_strip(all_snaps)
            self.assertEqual(tag_problems(strip), [])
            self.assertIn('id="vel-strip"', strip)


# ---------------------------------------------------------------- Burn-Down Render & CSS Tests

class BurndownRenderTests(unittest.TestCase):
    def test_render_plan_burndown_structure_json_and_no_today(self):
        prio = load_real_fyrd_prio()
        history = [
            {"date": "2026-12-11", "rev": "1111111", "subject": "Init", "total": 16, "painted": 0, "primed": 0, "built": 0, "unbuilt": 16, "remaining": 16},
            {"date": "2027-01-19", "rev": "2222222", "subject": "Hearthguard done", "total": 16, "painted": 5, "primed": 11, "built": 0, "unbuilt": 0, "remaining": 11},
        ]
        html_out = analytics.render_plan_burndown(prio, history)
        self.assertEqual(tag_problems(html_out), [])
        self.assertIn('id="bd-panel"', html_out)
        self.assertIn('class="bd-planned"', html_out)
        self.assertIn('class="bd-actual"', html_out)
        self.assertIn('class="bd-checkpoint"', html_out)
        self.assertIn('id="bd-today-line"', html_out)
        self.assertIn('id="bd-today-label"', html_out)
        self.assertIn('id="bd-readout"', html_out)
        self.assertIn("hidden/>", html_out)

        # 16 hit columns with data-bd-i="0".."15"
        hit_indices = re.findall(r'class="bd-hit" data-bd-i="(\d+)" tabindex="0"', html_out)
        self.assertEqual(hit_indices, [str(i) for i in range(16)])

        # Valid JSON block
        m = re.search(r'<script type="application/json" id="bd-data">(.*?)</script>', html_out, re.S)
        self.assertIsNotNone(m)
        data = json.loads(m.group(1))
        self.assertEqual(data["start"], "2026-12-14")
        self.assertEqual(data["end"], "2027-04-07")
        self.assertEqual(data["total"], 16)
        self.assertEqual(len(data["weeks"]), 16)
        self.assertEqual(len(data["actual"]), 2)
        self.assertEqual(len(data["checkpoints"]), 3)

        # Also works cleanly when history is empty (no git repo)
        html_empty = analytics.render_plan_burndown(prio, [])
        self.assertEqual(tag_problems(html_empty), [])
        self.assertIn('class="bd-actual"', html_empty)

        # No generation date unless today is literally one of the plan dates
        today = datetime.date.today().isoformat()
        plan_dates = {
            d.isoformat()
            for w, end in S.plan_week_rows(prio["plan"])
            for d in (w["date"], end)
        }
        if today not in plan_dates and today != "2027-04-07":
            self.assertNotIn(today, html_out)
            self.assertNotIn(today, html_empty)

    def test_render_plan_burndown_escapes_script_special_chars(self):
        prio = load_real_fyrd_prio()
        mutated = dict(prio, plan=dict(prio["plan"], week=[dict(prio["plan"]["week"][0], text="Paint </script> & <tag>")]))
        html_out = analytics.render_plan_burndown(mutated, [])
        self.assertEqual(tag_problems(html_out), [])
        m = re.search(r'<script type="application/json" id="bd-data">(.*?)</script>', html_out, re.S)
        self.assertIsNotNone(m)
        self.assertNotIn("</script>", m.group(1))
        data = json.loads(m.group(1))
        self.assertEqual(data["weeks"][0]["text"], "Paint </script> & <tag>")

    def test_analytics_css_has_zero_external_urls(self):
        css = (HERE / "src" / "css" / "04-analytics.css").read_text(encoding="utf-8")
        self.assertNotIn("fonts.googleapis.com", css)
        self.assertIsNone(re.search(r"url\(\s*['\"]?https?://", css, re.I))
        self.assertIsNone(re.search(r"@import\s+url\(\s*['\"]?https?://", css, re.I))


# ---------------------------------------------------------------- Node JS Tests

@unittest.skipUnless(shutil.which("node"), "node is not installed")
class AnalyticsJsTests(unittest.TestCase):
    JS_PATH = HERE / "src" / "js" / "04-analytics.js"

    def run_node(self, script: str, env: dict | None = None):
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_syntax_and_safari_15_6_safety(self):
        r = subprocess.run(["node", "--check", str(self.JS_PATH)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

        src = self.JS_PATH.read_text(encoding="utf-8")
        # Guard against post-Safari 15.6 / non-ES5 syntax hazards
        for pattern, desc in [
            (r"\?\.", "optional chaining"),
            (r"\?\?", "nullish coalescing"),
            (r"\.at\(", "Array.prototype.at"),
            (r"\(\?<=", "regex lookbehind"),
            (r"Object\.hasOwn\b", "Object.hasOwn"),
            (r"\.replaceAll\(", "String.prototype.replaceAll"),
            (r"\bstructuredClone\b", "structuredClone"),
        ]:
            self.assertIsNone(re.search(pattern, src), f"Unsafe for Safari 15.6 ({desc})")

    def test_burndown_today_x_and_readout_helpers(self):
        js_str = json.dumps(str(self.JS_PATH))
        out = self.run_node(
            f"const a = require({js_str});"
            "console.log(JSON.stringify({"
            "before: a.burndownTodayX('2026-12-14','2027-04-07',52,884,new Date(2026,11,10,12)),"
            "after: a.burndownTodayX('2026-12-14','2027-04-07',52,884,new Date(2027,3,10,12)),"
            "start: a.burndownTodayX('2026-12-14','2027-04-07',52,884,new Date(2026,11,14,18)),"
            "end: a.burndownTodayX('2026-12-14','2027-04-07',52,884,new Date(2027,3,7,9)),"
            "mid: a.burndownTodayX('2027-01-01','2027-01-11',100,200,new Date(2027,0,6,15)),"
            "readout: a.formatBurndownReadout({label:'Feb 22',plannedPainted:9,plannedRemaining:7,text:'Finish Flameseekers 1 to 3. Start 4 to 6.'}),"
            "fallback: a.formatBurndownReadout({weekStart:'2027-03-01',plannedPainted:12,plannedRemaining:4,doneBy:'12 painted'})"
            "}));"
        )
        self.assertIsNone(out["before"])
        self.assertIsNone(out["after"])
        self.assertEqual(out["start"], 52)
        self.assertEqual(out["end"], 936)
        self.assertEqual(out["mid"], 200)
        self.assertEqual(
            out["readout"],
            "Week of Feb 22 \u00b7 Target: 9/16 painted (7 left) \u00b7 Finish Flameseekers 1 to 3. Start 4 to 6.",
        )
        self.assertEqual(
            out["fallback"],
            "Week of Mar 1 \u00b7 Target: 12/16 painted (4 left) \u00b7 12 painted",
        )

    def test_burndown_today_x_dst_spring_forward(self):
        env = dict(os.environ, TZ="America/Chicago")
        js_str = json.dumps(str(self.JS_PATH))
        out = self.run_node(
            f"const a = require({js_str});"
            "console.log(JSON.stringify({"
            "mid: a.burndownTodayX('2027-03-10','2027-03-20',50,100,new Date(2027,2,15,12))"
            "}));",
            env=env,
        )
        self.assertEqual(out["mid"], 100)

    def test_bundled_with_hobby_js_preserves_all_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "hobby.js"
            combined = (
                (HERE / "src" / "js" / "01-hobby.js").read_text(encoding="utf-8")
                + "\n"
                + self.JS_PATH.read_text(encoding="utf-8")
            )
            bundle.write_text(combined, encoding="utf-8")
            out = self.run_node(
                f"const a = require({json.dumps(str(bundle))});"
                "console.log(JSON.stringify({"
                "hasRank: typeof a.rank === 'function',"
                "hasPace: typeof a.pace === 'function',"
                "hasTodayX: typeof a.burndownTodayX === 'function',"
                "hasReadout: typeof a.formatBurndownReadout === 'function'"
                "}));"
            )
            self.assertEqual(out, {"hasRank": True, "hasPace": True, "hasTodayX": True, "hasReadout": True})

    def test_browser_wiring_mock_dom(self):
        prio = load_real_fyrd_prio()
        html_out = analytics.render_plan_burndown(prio, [])
        m = re.search(r'<script type="application/json" id="bd-data">(.*?)</script>', html_out, re.S)
        self.assertIsNotNone(m)
        bd_json = m.group(1)
        script = f"""
const fs = require("fs");
const vm = require("vm");
function makeEl(id, attrs) {{
  const a = Object.assign({{}}, attrs || {{}});
  const listeners = {{}};
  const cls = new Set();
  return {{
    id: id || "",
    hidden: !!a.hidden,
    textContent: a.textContent || "",
    attrs: a,
    getAttribute: (k) => (k in a ? a[k] : null),
    setAttribute: (k, v) => {{ a[k] = String(v); }},
    removeAttribute: (k) => {{ delete a[k]; }},
    addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    dispatch: (ev, payload) => {{ (listeners[ev] || []).forEach(fn => fn(payload || {{}})); }},
    classList: {{
      toggle: (c, on) => {{ if (on) cls.add(c); else cls.delete(c); }},
      contains: (c) => cls.has(c)
    }}
  }};
}}
const dataEl = makeEl("bd-data", {{ textContent: {json.dumps(bd_json)} }});
const todayLine = makeEl("bd-today-line", {{ hidden: true }});
const todayLabel = makeEl("bd-today-label", {{ hidden: true }});
const readout = makeEl("bd-readout", {{ textContent: "initial" }});
const hits = [];
const dots = [];
for (let i = 0; i < 16; i++) {{
  hits.push(makeEl("", {{ "data-bd-i": String(i) }}));
  dots.push(makeEl("", {{ "data-bd-dot": String(i) }}));
}}
const panel = makeEl("bd-panel");
panel.querySelectorAll = (sel) => (sel === ".bd-hit" ? hits : sel === ".bd-planned-dot" ? dots : []);
const byId = {{ "bd-panel": panel, "bd-data": dataEl, "bd-today-line": todayLine, "bd-today-label": todayLabel, "bd-readout": readout }};
// Pin Date to 2027-02-22 (inside plan window) so Today line unhides deterministically
const RealDate = Date;
function FakeDate(...args) {{
  if (!args.length) return new RealDate(2027, 1, 22, 12, 0, 0);
  return new RealDate(...args);
}}
FakeDate.prototype = RealDate.prototype;
FakeDate.now = () => new RealDate(2027, 1, 22, 12, 0, 0).getTime();
const sandbox = {{
  window: {{}},
  Date: FakeDate,
  document: {{
    readyState: "complete",
    getElementById: (id) => byId[id] || null
  }}
}};
sandbox.window = sandbox;
vm.runInNewContext(fs.readFileSync({json.dumps(str(self.JS_PATH))}, "utf8"), sandbox);
hits[10].dispatch("click");
console.log(JSON.stringify({{
  todayHidden: todayLine.hidden,
  todayX1: parseFloat(todayLine.attrs.x1),
  labelHidden: todayLabel.hidden,
  readout: readout.textContent,
  hit10Active: hits[10].classList.contains("is-active"),
  dot10Active: dots[10].classList.contains("is-active"),
  exported: typeof sandbox.PileOfPotential.burndownTodayX === "function"
}}));
"""
        out = self.run_node(script)
        self.assertFalse(out["todayHidden"])
        self.assertFalse(out["labelHidden"])
        self.assertGreater(out["todayX1"], 52)
        self.assertLess(out["todayX1"], 936)
        self.assertIn("Week of Feb 22", out["readout"])
        self.assertIn("Target: 9/16 painted (7 left)", out["readout"])
        self.assertTrue(out["hit10Active"])
        self.assertTrue(out["dot10Active"])
        self.assertTrue(out["exported"])


if __name__ == "__main__":
    unittest.main()
