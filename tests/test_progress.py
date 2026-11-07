"""progress.html: written on every save, live while a capture runs, and never part of the evidence."""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest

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

    def test_init_writes_a_reloading_page_without_an_estimate(self):
        page = self.page()
        self.assertIn('<meta http-equiv="refresh" content="5">', page)
        self.assertIn("<title>Verification progress · 0%</title>", page)
        self.assertIn("<b>SCOPE</b><span>Current phase</span>", page)
        self.assertIn("Shown once the first run is recorded", page)
        self.assertNotIn("<script", page)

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
        self.assertIn("<span>Expected end</span>", page)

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
        self.assertIn("<b>Done</b>", page)
        self.assertIn("<title>Verification progress · 100%</title>", page)

    def test_a_running_capture_is_shown_and_its_marker_removed(self):
        with progress.live(self.out, "e2e", "head", ["npx", "playwright", "test"], "UC-001"):
            page = self.page()
            self.assertIn("e2e/head UC-001 <code>npx playwright test</code>", page)
            self.assertTrue((self.out / progress.LIVE / f"{os.getpid()}.json").exists())
        self.assertFalse((self.out / progress.LIVE / f"{os.getpid()}.json").exists())
        progress.refresh(self.out)
        self.assertIn("No run is in progress", self.page())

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


if __name__ == "__main__":
    unittest.main()
