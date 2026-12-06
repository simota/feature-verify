"""Optional diagnostics cannot overturn a completed evidence operation."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
import unittest
from unittest.mock import patch

import test_pipeline as fixtures

import progress
import vrecord


class ProgressResilience(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.out = self.fixture.out

    def marker(self, **changes):
        entry = {"pid": os.getpid(), "level": "unit", "label": "head", "use_case": None,
                 "command": "known-progress", "started_epoch": time.time() - 3}
        entry.update(changes)
        return entry

    def saved(self):
        return (self.out / vrecord.RECORD).read_bytes()

    def page(self):
        return (self.out / progress.PAGE).read_text(encoding="utf-8")

    def test_generated_bad_markers_do_not_block_a_valid_merge_or_hide_a_good_marker(self):
        good = self.marker()
        directory = self.out / progress.LIVE
        (directory / "good.json").write_text(json.dumps(good), encoding="utf-8")
        bad_path = directory / "damaged.json"
        invalid = [None, False, 7, "not an object", []]
        for field in ("pid", "level", "label", "command", "started_epoch"):
            entry = self.marker()
            del entry[field]
            invalid.append(entry)
        replacements = {
            "pid": [None, False, True, 0, -1, 1.5, str(os.getpid()), [], {}, 10 ** 400],
            "level": [None, False, 2, [], {}, "", "visual", "unknown"],
            "label": [None, False, 2, [], {}, "", "unknown"],
            "command": [None, False, 2, [], {}, "", "   "],
            "use_case": [False, 2, [], {}, "", "   "],
            "started_epoch": [None, False, True, -1, [], {}, "yesterday", float("nan"),
                              float("inf"), -float("inf"), 10 ** 400, time.time() + 3600],
        }
        for field, values in replacements.items():
            invalid.extend(self.marker(**{field: value}) for value in values)
        for number, entry in enumerate(invalid):
            with self.subTest(case=number):
                raw = json.dumps(entry).encode()
                bad_path.write_bytes(raw)
                before = vrecord.load(self.out)
                decision = "Valid merge after damaged diagnostic %d" % number
                code, output = self.fixture.merge({"decisions": [decision]})
                self.assertEqual(code, 0, output)
                after = vrecord.load(self.out)
                expected = copy.deepcopy(before)
                expected["decisions"].append(decision)
                self.assertEqual(after, expected)
                self.assertEqual(progress.live_runs(self.out), [good])
                self.assertIn("known-progress", self.page())
                self.assertEqual(bad_path.read_bytes(), raw)

    def test_unreadable_diagnostic_json_is_ignored_without_changing_evidence(self):
        path = self.out / progress.LIVE / "damaged.json"
        for raw in (b"{", b"\xff", ("[" * 1500 + "0" + "]" * 1500).encode()):
            with self.subTest(prefix=raw[:20]):
                path.write_bytes(raw)
                before = self.saved()
                code, output = fixtures.quiet(progress.main, str(self.out))
                self.assertEqual(code, 0, output)
                self.assertEqual(self.saved(), before)
                self.assertEqual(path.read_bytes(), raw)
                self.assertIn('id="progress-main"', self.page())

    def test_supported_markers_keep_each_capture_kind_and_escape_its_text(self):
        path = self.out / progress.LIVE / "running.json"
        for level in ("unit", "e2e", "output", "perf"):
            for label in ("head", "base", "mutant"):
                with self.subTest(level=level, label=label):
                    entry = self.marker(level=level, label=label, use_case="UC-001",
                                        command="test <script>", extra="future metadata")
                    path.write_text(json.dumps(entry), encoding="utf-8")
                    self.assertEqual(progress.live_runs(self.out), [entry])
                    page = progress.page(self.out, vrecord.load(self.out))
                    self.assertIn(level + "/" + label + " UC-001", page)
                    self.assertIn("test &lt;script&gt;", page)
                    self.assertNotIn("<code>test <script>", page)

    def test_missing_or_unusable_duration_samples_do_not_replace_known_measurements(self):
        good = [{"level": "unit", "duration_s": 2}, {"level": "unit", "duration_s": 4},
                {"level": "e2e", "duration_s": 9}]
        for value in (None, False, True, "2", [], {}, -1, float("nan"), float("inf"), 10 ** 400):
            with self.subTest(value=str(value)[:40]):
                runs = good + [{"level": "unit"}, {"level": "unit", "duration_s": value}]
                self.assertEqual(progress.medians(runs), ({"unit": 3, "e2e": 9}, 4))
        self.assertEqual(progress.medians([{"level": "unit"}]), ({}, None))
        self.assertEqual(progress.medians([{"level": "unit", "duration_s": 0}]), ({"unit": 0}, 0))

    def test_legacy_run_without_optional_duration_remains_saved_and_counted(self):
        self.assertEqual(self.fixture.run_suite("unit", "head")[0], 0)
        record = vrecord.load(self.out)
        del record["runs"][0]["duration_s"]
        vrecord.save(self.out, record)
        self.assertEqual(vrecord.load(self.out), record)
        code, output = self.fixture.merge({"decisions": ["Legacy run kept"]})
        self.assertEqual(code, 0, output)
        self.assertEqual(vrecord.load(self.out)["runs"], record["runs"])
        self.assertNotIn("duration_s", vrecord.load(self.out)["runs"][0])
        self.assertIn('id="progress-overview"', self.page())

    def test_unsupported_creation_timestamps_only_remove_the_elapsed_diagnostic(self):
        original = vrecord.load(self.out)
        for language in ("en", "ja"):
            for created in ("not-a-date", "0000-01-01", "99999-01-01", "0001-01-01",
                            "9999-12-31T23:59:59-23:59"):
                with self.subTest(language=language, created=created):
                    record = copy.deepcopy(original)
                    record["meta"].update(lang=language, created=created)
                    # These timestamps satisfy the public record schema, including legacy data.
                    (self.out / vrecord.RECORD).write_text(json.dumps(record), encoding="utf-8")
                    self.assertEqual(vrecord.load(self.out), record)
                    code, output = self.fixture.merge({"decisions": ["Timestamp left unchanged"]})
                    self.assertEqual(code, 0, output)
                    self.assertEqual(vrecord.load(self.out)["meta"]["created"], created)
                    page = self.page()
                    self.assertIn('<html lang="' + language + '">', page)
                    self.assertIn('id="progress-overview"', page)
                    self.assertNotIn("<span>" + progress.TEXT[language]["elapsed"] + "</span>", page)

    def test_supported_creation_timestamp_still_shows_elapsed_time(self):
        record = vrecord.load(self.out)
        record["meta"].update(lang="en", created="2024-01-01T00:00:00Z")
        page = progress.page(self.out, record, now=1704067210)
        self.assertIn("<b>10s</b><span>Elapsed since start</span>", page)

    def test_unrepresentable_estimates_leave_the_record_and_progress_available(self):
        self.assertEqual(self.fixture.run_suite("unit", "head")[0], 0)
        self.assertEqual(self.fixture.merge({"criteria": [{"id": "AC-001", "statement": "Cart works",
                                                           "levels": ["unit", "e2e"]}]})[0], 0)
        record = vrecord.load(self.out)
        for value in (1e20, 1e308, sys.float_info.max):
            with self.subTest(value=value):
                record["runs"][0]["duration_s"] = value
                vrecord.save(self.out, record)
                self.assertEqual(vrecord.load(self.out), record)
                self.assertIn('id="progress-overview"', self.page())
                self.assertNotIn("<span>" + progress.TEXT[record["meta"].get("lang", "ja")]["finish"] + "</span>",
                                 self.page())
        by_level, overall = progress.medians([{"level": "unit", "duration_s": sys.float_info.max}] * 2)
        self.assertEqual((by_level, overall), ({}, None))

    def test_completed_failure_and_its_evidence_survive_damaged_diagnostics_and_retry(self):
        marker = self.out / progress.LIVE / "left-by-command.json"
        script = ("import json,os,sys; from pathlib import Path; "
                  "Path(%r).write_text(json.dumps({'pid':os.getppid()})); "
                  "os.environ['SUITE_STATUS']='fail'; "
                  "sys.argv=['suite.py',%r]; "
                  "exec(compile(Path('suite.py').read_text(),'suite.py','exec'))") % (str(marker), fixtures.PNG.hex())
        code, output = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                                      "--junit", "out/junit.xml", "--collect", "out/media",
                                      "--", sys.executable, "-c", script)
        self.assertEqual(code, 0, output)
        first = vrecord.load(self.out)
        self.assertEqual(first["runs"][0]["exit_code"], 1)
        artifacts = {a["id"]: a for a in first["artifacts"]}
        self.assertEqual(artifacts[first["runs"][0]["log"]]["kind"], "log")
        self.assertEqual(artifacts[first["runs"][0]["junit_artifact"]]["kind"], "junit")
        hashes = {a["path"]: hashlib.sha256((self.out / a["path"]).read_bytes()).hexdigest()
                  for a in first["artifacts"]}
        self.assertEqual(self.fixture.run_suite("unit", "head")[0], 0)
        self.assertEqual(self.fixture.merge({"criteria": [{"id": "AC-001", "statement": "Cart works", "levels": ["unit"],
                                                           "checks": [{"level": "unit", "run": "RUN-002", "test": "cart::test_total"}],
                                                           "verdict": "Failed"}],
                                             "limitations": ["AC-001: a recorded head run failed"]})[0], 0)
        current = vrecord.load(self.out)
        self.assertEqual(current["runs"][0], first["runs"][0])
        self.assertEqual(vrecord.evaluate_all(self.out, current)[0]["AC-001"]["computed"], "Failed")
        self.assertEqual(hashes, {path: hashlib.sha256((self.out / path).read_bytes()).hexdigest() for path in hashes})

    def test_unavailable_optional_watcher_does_not_stop_the_capture_body(self):
        with patch.object(progress.subprocess, "Popen", side_effect=OSError("watcher unavailable")):
            with progress.live(self.out, "unit", "head", ["test"]):
                self.assertTrue((self.out / progress.LIVE / (str(os.getpid()) + ".json")).exists())
        self.assertFalse((self.out / progress.LIVE / (str(os.getpid()) + ".json")).exists())

    def test_marker_cleanup_failure_does_not_overturn_the_completed_body(self):
        with progress.live(self.out, "perf", "head", ["probe"]):
            shutil.rmtree(self.out / progress.LIVE)
            (self.out / progress.LIVE).write_text("diagnostic directory was replaced")
        code, output = self.fixture.merge({"decisions": ["Completed despite unavailable diagnostics"]})
        self.assertEqual(code, 0, output)
        self.assertIn("warning: progress.html not updated", output)
        self.assertIn("Completed despite unavailable diagnostics", vrecord.load(self.out)["decisions"])

    def test_unexpected_programming_errors_are_not_silenced(self):
        with patch.object(progress, "page", side_effect=RuntimeError("unexpected programming error")):
            with self.assertRaisesRegex(RuntimeError, "unexpected programming error"):
                progress.refresh(self.out)


if __name__ == "__main__":
    unittest.main()
