"""Progress records, report freshness and the safe update controls; no browser claims."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import test_pipeline as fixtures

import progress
import vrecord


class Progress(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.out = self.fixture.out
        shutil.rmtree(self.out)
        code, output = fixtures.quiet(fixtures.record.main, "init", str(self.out), "--feature", "cart total",
                                      "--repo", str(self.fixture.repo), "--head", "HEAD", "--base", "HEAD~1",
                                      "--lang", "en")
        self.assertEqual(code, 0, output)
        self.assertIn(f"progress {(self.out / progress.PAGE).resolve()}", output)

    def page(self):
        return (self.out / progress.PAGE).read_text()

    def items(self):
        record = vrecord.load(self.out)
        return dict(progress.phases(self.out, record, progress.TEXT["en"]))

    def test_init_provides_controlled_updates_and_a_local_file_fallback(self):
        page = self.page()
        self.assertNotIn('http-equiv="refresh"', page)
        self.assertIn("<title>Verification progress · 0%</title>", page)
        self.assertIn("<b>Define the scope</b><span>Next phase to check</span>", page)
        self.assertIn("Shown once the first run is recorded", page)
        self.assertIn('id="progress-toggle"', page)
        self.assertIn('id="progress-refresh"', page)
        self.assertIn('id="progress-status" role="status"', page)
        self.assertIn('data-update-error="The update failed.', page)
        self.assertIn("Local files need a full page reload", page)
        self.assertIn("Browser session storage is unavailable", page)
        self.assertIn('data-resume-reload="Start automatic reloads"', page)
        self.assertIn('<noscript><p class="nojs note">', page)
        self.assertIn('<a href="progress.html">Reload the page</a>', page)

    def test_every_save_counts_the_record_and_estimates_from_run_durations(self):
        self.assertEqual(self.fixture.merge_criterion()[0], 0)
        self.assertEqual(self.fixture.run_suite("unit", "head")[0], 0)
        items = self.items()
        self.assertEqual(items["SCOPE"], [("Criteria recorded", 1, 1, None)])
        self.assertIn(("unit/head run", 1, 1, "unit"), items["RUN"])
        self.assertIn(("Base run of the tests (results before the change)", 0, 1, "unit"), items["RUN"])
        self.assertIn(("e2e/head run", 0, 2, "e2e"), items["RUN"])
        self.assertEqual(progress.remaining_runs(items["RUN"]), {"unit": 1, "e2e": 2})
        record = vrecord.load(self.out)
        took = record["runs"][0]["duration_s"]
        # No e2e run yet: its runs are estimated from the median of every recorded run.
        self.assertEqual(progress.medians(record["runs"]), ({"unit": took}, took))
        page = self.page()
        self.assertIn(f'<b>{progress.duration(3 * took, "en")}</b><span>Run time left (estimate)</span>', page)
        self.assertIn("<span>Estimated run end</span>", page)

    def test_a_complete_record_stops_reloading(self):
        self.fixture.full_run()
        self.assertEqual(self.fixture.merge_criterion()[0], 0)
        code, output = self.fixture.gate()
        self.assertEqual(code, 0, output)
        items = self.items()
        unfinished = [(name, item) for name, group in items.items() for item in group if item[1] < item[2]]
        self.assertEqual(unfinished, [])
        page = self.page()
        self.assertNotIn('http-equiv="refresh"', page)
        self.assertIn("<b>Records complete</b>", page)
        self.assertIn('data-finished="true"', page)
        self.assertIn("Complete records do not necessarily mean verification passed.", page)
        self.assertIn("<title>Verification progress · 100%</title>", page)

    def test_report_links_and_report_completion_follow_the_record_digest(self):
        code, output = fixtures.quiet(fixtures.render.main, str(self.out))
        self.assertEqual(code, 0, output)
        digest, states = progress.report_states(self.out)
        self.assertEqual(digest, hashlib.sha256((self.out / vrecord.RECORD).read_bytes()).hexdigest())
        self.assertEqual(set(states.values()), {"ready"})
        self.assertIn(("Dashboard and summary rendered", 2, 2, None), self.items()["REPORT"])
        for filename, _ in progress.REPORTS:
            self.assertIn(f'href="{filename}"', self.page())

        # A real merge changes the record while all earlier HTML files remain on disk.
        self.assertEqual(self.fixture.merge({"decisions": ["Review still needed"]})[0], 0)
        self.assertEqual(set(progress.report_states(self.out)[1].values()), {"stale"})
        self.assertIn(("Dashboard and summary rendered", 0, 2, None), self.items()["REPORT"])
        self.assertIn("Regeneration needed", self.page())
        self.assertIn("This output cannot be matched to the current record.", self.page())
        self.assertIn('href="dashboard.html"', self.page())
        self.assertNotIn('class="report-ready"', self.page())

        code, output = fixtures.quiet(fixtures.render.main, str(self.out))
        self.assertEqual(code, 0, output)
        self.assertEqual(set(progress.report_states(self.out)[1].values()), {"ready"})

    def test_missing_unstamped_and_symlinked_reports_do_not_count_as_current(self):
        for filename, _ in progress.REPORTS:
            self.assertNotIn(f'href="{filename}"', self.page())
        self.assertIn("Not generated yet", self.page())
        (self.out / "dashboard.html").write_text("<!doctype html><html><head></head><body>old output</body></html>")
        (self.out / "summary.html").symlink_to(self.out / "dashboard.html")
        progress.refresh(self.out)
        self.assertEqual(progress.report_states(self.out)[1], {
            "dashboard.html": "stale", "summary.html": "unavailable", "test-report.html": "missing"})
        self.assertIn('href="dashboard.html"', self.page())
        self.assertNotIn('href="summary.html"', self.page())
        self.assertIn(("Dashboard and summary rendered", 0, 2, None), self.items()["REPORT"])

    def test_an_unreadable_report_explains_recovery_without_claiming_it_is_missing(self):
        code, output = fixtures.quiet(fixtures.render.main, str(self.out))
        self.assertEqual(code, 0, output)
        original = type(self.out).open

        def cannot_read_report(path, *args, **kwargs):
            if path.name == "dashboard.html":
                raise PermissionError("not readable")
            return original(path, *args, **kwargs)

        with patch.object(type(self.out), "open", cannot_read_report):
            progress.refresh(self.out)
            self.assertEqual(progress.report_states(self.out)[1]["dashboard.html"], "unavailable")
        self.assertIn("Cannot read this output", self.page())
        self.assertIn("Check file permissions and storage", self.page())
        self.assertNotIn('href="dashboard.html"', self.page())
        self.assertIn('href="summary.html"', self.page())

    def test_script_hash_matches_the_only_script_and_record_text_is_escaped(self):
        record = vrecord.load(self.out)
        record["meta"]["feature"] = '<script>alert("record")</script>'
        page = progress.page(self.out, record)
        scripts = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
        self.assertEqual(len(scripts), 1)
        digest = base64.b64encode(hashlib.sha256(scripts[0].encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{digest}'", page)
        self.assertIn("connect-src 'self'", page)
        self.assertNotIn('alert("record")', scripts[0])
        self.assertIn("&lt;script&gt;alert(&quot;record&quot;)&lt;/script&gt;", page)

    def test_both_languages_describe_each_phase_and_announce_its_record_state(self):
        self.assertEqual(set(progress.TEXT["ja"]), set(progress.TEXT["en"]))
        for language, text in progress.TEXT.items():
            self.assertEqual(set(text["phase_names"]), set(progress.PHASES))
            self.assertEqual(set(text["phase_notes"]), set(progress.PHASES))
            record = vrecord.load(self.out)
            record["meta"]["lang"] = language
            page = progress.page(self.out, record)
            self.assertIn(f'<html lang="{language}">', page)
            self.assertIn(text["phase_names"]["SCOPE"], page)
            self.assertIn(text["phase_notes"]["REPORT"], page)
            self.assertIn(f'<span class="status">{text["next_phase"]}</span>', page)
            self.assertIn(f'<span class="status">{text["waiting"]}</span>', page)
            self.assertIn('href="#progress-main"', page)
            self.assertIn('<progress value="0" max="3"', page)

    def test_a_running_capture_is_shown_and_its_marker_removed(self):
        with progress.live(self.out, "e2e", "head", ["npx", "playwright", "test"], "UC-001"):
            page = self.page()
            self.assertIn("e2e/head UC-001 <code>npx playwright test</code>", page)
            self.assertTrue((self.out / progress.LIVE / f"{os.getpid()}.json").exists())
        self.assertFalse((self.out / progress.LIVE / f"{os.getpid()}.json").exists())
        progress.refresh(self.out)
        self.assertIn("No run is in progress", self.page())

    def test_a_new_capture_keeps_updates_active_when_prior_records_are_complete(self):
        self.fixture.full_run()
        self.assertEqual(self.fixture.merge_criterion()[0], 0)
        self.assertEqual(self.fixture.gate()[0], 0)
        self.assertIn('data-finished="true"', self.page())
        with progress.live(self.out, "unit", "head", ["pytest"]):
            self.assertIn('data-finished="false"', self.page())
            self.assertIn("<b>Run the tests</b>", self.page())
            self.assertNotIn("<b>Records complete</b>", self.page())

    def test_the_watcher_keeps_rewriting_the_page_while_the_capture_lives(self):
        self.addCleanup(setattr, progress, "REFRESH_S", progress.REFRESH_S)
        progress.REFRESH_S = 0.1
        before = (self.out / progress.PAGE).stat().st_mtime_ns
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        watcher = subprocess.Popen([sys.executable, "-c", "import sys, progress; progress.REFRESH_S = 0.1; "
                                    f"progress.watch(sys.argv[1], {child.pid})", str(self.out)],
                                   cwd=fixtures.SCRIPTS)
        self.addCleanup(watcher.wait)
        deadline = time.monotonic() + 10
        while (self.out / progress.PAGE).stat().st_mtime_ns == before and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertNotEqual((self.out / progress.PAGE).stat().st_mtime_ns, before)
        child.kill()
        child.wait()
        self.assertEqual(watcher.wait(timeout=10), 0)

    def test_a_marker_of_a_gone_process_is_dropped(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        marker = self.out / progress.LIVE / f"{child.pid}.json"
        marker.write_text(json.dumps({"pid": child.pid, "level": "unit", "label": "head", "use_case": None,
                                      "command": "pytest", "started_epoch": time.time()}))
        self.assertEqual(progress.live_runs(self.out), [])
        self.assertFalse(marker.exists())

    def test_the_gate_accepts_the_page_and_its_markers(self):
        (self.out / progress.LIVE / "page.leftover.tmp").write_text("")
        code, output = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
        self.assertNotIn("unexpected output", output)


@unittest.skipUnless(shutil.which("node"), "node not installed; progress HTML and record states are tested without it")
class ProgressControls(unittest.TestCase):
    def test_update_controls_with_the_actual_embedded_script(self):
        """Exercise async transitions with a DOM adapter, independently of browser validation."""
        result = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("progress_controls.cjs"))],
                                input=progress.SCRIPT, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("21 control-state checks passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
