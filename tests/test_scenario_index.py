"""Checkpoint lookup scales with captured cases without relaxing unique-test evidence."""
import json
import os
import unittest
from unittest import mock

import test_scenario_capture as fixtures

from junit import parse_junit
import scenarios
import vrecord


class IndexedScenarios(unittest.TestCase):
    setUp = fixtures.ScenarioCapture.setUp
    capture = fixtures.ScenarioCapture.capture

    def captured(self):
        code, message = self.capture()
        self.assertEqual(code, 0, message)
        return vrecord.load(self.out)

    def rewrite_junit(self, record, xml):
        run = record["runs"][0]
        artifact = next(a for a in record["artifacts"] if a["id"] == run["junit_artifact"])
        path = vrecord.safe_artifact_path(self.out, artifact["path"])
        path.write_text(xml, encoding="utf-8")
        artifact.update(sha256=vrecord.sha256_file(path), bytes=path.stat().st_size)
        run["junit"] = parse_junit(path)
        run["exit_code"] = int(bool(run["junit"]["failures"] or run["junit"]["errors"]))
        # This fixture rewrites a captured report. Keep its capture-time file
        # binding consistent too, so the index tests still exercise valid
        # evidence rather than an unrelated missing-snapshot rejection.
        paths = vrecord.capture_junit_paths(run["junit"], vrecord.run_root(run), run["cwd"])
        if paths:
            snapshot = self.tmp / "rewritten-junit-paths.json"
            snapshot.write_text(json.dumps({"version": 2, "root": vrecord.run_root(run),
                                            "cwd": run["cwd"], "junit_sha256": artifact["sha256"],
                                            "paths": paths}), encoding="utf-8")
            run["junit_paths_artifact"] = vrecord.register_artifact(
                self.out, record, snapshot, "other", run=run["id"], commit=run["commit"])["id"]

    def select(self, record, selector):
        plan = record["use_cases"][0]
        for checkpoint in plan["checkpoints"]:
            checkpoint["test"] = selector
        record["runs"][0]["scenario"]["plan_sha256"] = scenarios.plan_digest(plan)

    def attempt(self, record, review=False):
        if review:
            return scenarios.review_context(self.out, record, "UC-001", record["runs"][0]["id"])
        return scenarios.evaluate_use_cases(self.out, record, require_video=False)["UC-001"]["attempts"][0]

    def test_many_cases_are_scanned_once_for_all_checkpoints_and_review(self):
        record = self.captured()
        count = 200
        # classname and file produce the same spelling for one case. That case
        # must stay unique while unrelated cases are indexed only once per call.
        self.rewrite_junit(record, "<testsuite><testcase classname='journey' name='order' file='journey'/>"
                           + "".join(f"<testcase classname='other' name='case_{i}'/>"
                                     for i in range(count - 1)) + "</testsuite>")
        for review in (False, True):
            with self.subTest(review=review):
                with mock.patch.object(vrecord, "case_selectors", wraps=vrecord.case_selectors) as selected:
                    with mock.patch.object(scenarios, "case_selectors", selected):
                        result = self.attempt(record, review)
                self.assertEqual(result["status"], "ok", result["problems"])
                self.assertTrue(all(cp["status"] == "ok" for cp in result["checkpoints"]))
                # Work-count bounds catch a return to cases x checkpoints without
                # depending on machine-specific timing thresholds.
                self.assertLessEqual(selected.call_count, count)

    def test_duplicate_and_short_selectors_remain_ambiguous(self):
        record = self.captured()
        case = "<testcase classname='journey' name='order'/>"
        for label, xml, selector in (
                ("identical retries", f"<testsuite>{case}{case}</testsuite>", "journey::order"),
                ("short name", "<testsuite>" + case
                 + "<testcase classname='another' name='order'/></testsuite>", "order"),
                ("projects", "<testsuites><testsuite hostname='chromium'>" + case
                 + "</testsuite><testsuite hostname='firefox'>" + case + "</testsuite></testsuites>", "journey::order")):
            with self.subTest(label=label):
                self.rewrite_junit(record, xml)
                self.select(record, selector)
                result = self.attempt(record)
                self.assertEqual(result["status"], "weak", result["problems"])
                self.assertTrue(all("planned test does not identify one case in this run" in cp["problems"]
                                    for cp in result["checkpoints"]))

    def test_project_selector_still_selects_the_exact_project(self):
        record = self.captured()
        case = "<testcase classname='journey' name='order'/>"
        self.rewrite_junit(record, "<testsuites><testsuite hostname='chromium'>" + case
                           + "</testsuite><testsuite hostname='firefox'>" + case + "</testsuite></testsuites>")
        self.select(record, "chromium::journey::order")
        result = self.attempt(record)
        self.assertEqual(result["status"], "ok", result["problems"])

    def test_legacy_cases_are_restored_before_evaluation_and_review_indexing(self):
        record = self.captured()
        self.rewrite_junit(record, "<testsuite hostname='chromium'>"
                           "<testcase classname='journey' name='order'/></testsuite>")
        self.select(record, "chromium::journey::order")
        run = record["runs"][0]
        for review in (False, True):
            with self.subTest(review=review):
                run["junit"] = vrecord.without_fields(run["junit"], ("suite", "message"))
                result = self.attempt(record, review)
                self.assertEqual(result["status"], "ok", result["problems"])
                self.assertEqual(run["junit"]["cases"][0]["suite"], "chromium")

    def test_repeated_evaluation_sees_changed_case_status_and_duplicates(self):
        record = self.captured()
        self.assertEqual(self.attempt(record)["status"], "ok")
        self.rewrite_junit(record, "<testsuite><testcase classname='journey' name='order'>"
                           "<failure message='order lost'/></testcase></testsuite>")
        result = self.attempt(record)
        self.assertEqual(result["status"], "failed", result["problems"])
        self.assertIn("AC-001", result["failed_criteria"])
        self.rewrite_junit(record, "<testsuite><testcase classname='journey' name='order'/>"
                           "<testcase classname='journey' name='order'/></testsuite>")
        result = self.attempt(record)
        self.assertEqual(result["status"], "weak", result["problems"])

    def test_equal_length_junit_tampering_is_rechecked(self):
        record = self.captured()
        self.assertEqual(self.attempt(record)["status"], "ok")
        run = record["runs"][0]
        artifact = next(a for a in record["artifacts"] if a["id"] == run["junit_artifact"])
        path = vrecord.safe_artifact_path(self.out, artifact["path"])
        stat = path.stat()
        path.write_bytes(path.read_bytes().replace(b"order", b"other"))
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        result = self.attempt(record)
        self.assertEqual(result["status"], "weak", result["problems"])
        self.assertFalse(result["integrity_ok"])


if __name__ == "__main__":
    unittest.main()
