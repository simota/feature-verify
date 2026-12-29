"""Integration checks of fresh, run-owned cross-application evidence capture."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

import test_pipeline as fixtures

from vrecord import load, safe_artifact_path


SCENARIO_SUITE = textwrap.dedent('''\
    import json, os, sys
    from pathlib import Path
    mode = os.environ.get("SCENARIO_MODE", "normal")
    before = Path("status.txt").read_text().strip() == "fail" and "SCENARIO_PASS" not in os.environ
    result = Path("out")
    result.mkdir(exist_ok=True)
    body = "<failure message='feature missing'/>" if before else ""
    (result / "junit.xml").write_text(
        "<testsuites><testsuite name='journey'><testcase classname='journey' name='order'>"
        + body + "</testcase></testsuite></testsuites>")
    actual = {"state": "missing" if before else "pending", "same_order": True}
    correlation = "order-" + os.environ["FEATURE_VERIFY_RUN_TOKEN"][:12]
    if mode != "stale-attachment":
        (result / "db.json").write_text(json.dumps({"correlation_id": correlation, "actual": actual}))
    for name in ("shop", "admin"):
        (result / (name + ".webm")).write_bytes(b"\\x1a\\x45\\xdf\\xa3video" + name.encode())
    checkpoints = [
        {"id": "CP-001", "correlation_id": correlation, "actual": actual,
         "video": {"path": "out/shop.webm", "start_s": 0, "end_s": 2}},
        {"id": "CP-002", "correlation_id": correlation, "actual": actual,
         "evidence": ["out/db.json"]},
        {"id": "CP-003", "correlation_id": correlation, "actual": actual,
         "video": {"path": "out/admin.webm", "start_s": 0, "end_s": 2}},
    ]
    if mode == "missing-db":
        checkpoints.pop(1)
    if mode == "extra-key":
        (result / "db.json").write_text(json.dumps({"correlation_id": correlation, "actual": actual, "observed": 1}))
    if mode == "wrong-value":
        checkpoints[0]["actual"] = {"state": "paid", "same_order": True}
    if mode == "foreign-correlation":
        checkpoints[1]["correlation_id"] = "another-order"
    if mode == "outside-path":
        checkpoints[1]["evidence"] = ["../outside.json"]
    if mode in ("symlink", "symlink-loop"):
        (result / "db.json").unlink()
        (result / "db.json").symlink_to("db.json" if mode == "symlink-loop" else Path("../outside.json").resolve())
    if mode == "not-video":
        checkpoints[0]["video"]["path"] = "out/db.json"
    manifest = {"use_case": os.environ["FEATURE_VERIFY_USE_CASE"],
                "run_token": "old-token" if mode == "wrong-token" else os.environ["FEATURE_VERIFY_RUN_TOKEN"],
                "correlation_id": correlation,
                "systems": {"shop": "v0" if before else "v1", "db": "v0" if before else "v1",
                            "admin": "v0" if before else "v1"},
                "checkpoints": checkpoints}
    if mode == "wrong-revision":
        manifest["systems"]["db"] = "v7"
    if mode != "stale-manifest":
        (result / "scenario.json").write_text(json.dumps(manifest))
    sys.exit(1 if before else 0)
''')


def plan():
    return {
        "id": "UC-001", "title": "Place and inspect an order", "criteria": ["AC-001"],
        "systems": [{"id": name, "name": name.title(), "kind": kind,
                     "revisions": {"before": "v0", "after": "v1"}}
                    for name, kind in (("shop", "ui"), ("db", "database"), ("admin", "admin"))],
        "checkpoints": [{"id": f"CP-{index:03d}", "system": name, "criterion": "AC-001",
                         "description": f"Check the same order in {name}", "test": "journey::order",
                         "expected": {"before": {"state": "missing", "same_order": True},
                                      "after": {"state": "pending", "same_order": True}}}
                        for index, name in enumerate(("shop", "db", "admin"), 1)],
    }


class ScenarioCapture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "app"
        self.repo.mkdir()
        fixtures.git(self.repo, "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text("out/\n")
        (self.repo / "scenario_suite.py").write_text(SCENARIO_SUITE)
        (self.repo / "status.txt").write_text("fail\n")
        fixtures.git(self.repo, "add", ".")
        fixtures.git(self.repo, "commit", "-q", "-m", "base")
        (self.repo / "status.txt").write_text("pass\n")
        fixtures.git(self.repo, "commit", "-q", "-am", "feature")
        self.out = self.tmp / "report"
        code, message = fixtures.quiet(fixtures.record.main, "init", str(self.out),
                                       "--repo", str(self.repo), "--head", "HEAD", "--base", "HEAD~1",
                                       "--feature", "cross-application order", "--lang", "en",
                                       "--require-use-cases")
        self.assertEqual(code, 0, message)
        fragment = self.tmp / "plan.json"
        fragment.write_text(json.dumps({"criteria": [{"id": "AC-001", "statement": "Order is consistent",
                                                       "levels": ["e2e"]}], "use_cases": [plan()]}))
        code, message = fixtures.quiet(fixtures.record.main, "merge", str(self.out), str(fragment))
        self.assertEqual(code, 0, message)

    def capture(self, mode="normal", label="head", cwd=None, options=()):
        args = [str(self.out), "--level", "e2e", "--label", label, "--junit", "out/junit.xml",
                "--collect", "out", "--use-case", "UC-001", "--scenario-results", "out/scenario.json"]
        if cwd:
            args += ["--cwd", str(cwd)]
        with mock.patch.dict(os.environ, {"SCENARIO_MODE": mode}):
            return fixtures.quiet(fixtures.run_capture.main, *args, *options, "--",
                                  sys.executable, "scenario_suite.py")

    def test_a_ui_checkpoint_no_video_expectation_can_review_is_named_at_merge(self):
        def merge(expected):
            fragment = self.tmp / "expected.json"
            fragment.write_text(json.dumps({"criteria": [{"id": "AC-001", "levels": ["e2e", "video"], "expected": expected}]}))
            code, message = fixtures.quiet(fixtures.record.main, "merge", str(self.out), str(fragment))
            self.assertEqual(code, 0, message)
            return message
        self.assertIn("AC-001 has the UI checkpoint UC-001 CP-001 but no expected before:video:",
                      merge({"video": "The order is listed"}))
        self.assertNotIn("UI checkpoint", merge({"before:video": "No order is listed"}))

    def test_captures_raw_manifest_and_database_values_with_owned_video_bindings(self):
        code, message = self.capture()
        self.assertEqual(code, 0, message)
        record = load(self.out)
        run = record["runs"][-1]
        scenario = run["scenario"]
        self.assertEqual(scenario["use_case"], "UC-001")
        self.assertEqual(scenario["manifest"]["run_token"], scenario["run_token"])
        artifacts = {art["id"]: art for art in record["artifacts"]}
        captured = json.loads(safe_artifact_path(self.out, artifacts[scenario["manifest_artifact"]]["path"]).read_text())
        self.assertEqual(captured, scenario["manifest"])
        raw = json.loads(safe_artifact_path(self.out, artifacts[scenario["source_artifact"]]["path"]).read_text())
        self.assertEqual(raw["checkpoints"][0]["video"]["path"], "out/shop.webm")
        for checkpoint in captured["checkpoints"]:
            identifiers = checkpoint.get("evidence", [])
            if "video" in checkpoint:
                identifiers += [checkpoint["video"]["artifact"]]
                self.assertNotIn("path", checkpoint["video"])
            for identifier in identifiers:
                self.assertEqual(artifacts[identifier]["run"], run["id"])
                self.assertEqual(artifacts[identifier]["commit"], run["commit"])
        self.assertEqual(len([art for art in artifacts.values() if art["kind"] == "video"]), 2)

    def test_each_attempt_gets_its_own_token_and_retains_old_recordings(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.capture()[0], 0)
        record = load(self.out)
        self.assertEqual(len(record["runs"]), 2)
        self.assertNotEqual(*[run["scenario"]["run_token"] for run in record["runs"]])
        self.assertEqual(len([art for art in record["artifacts"] if art["kind"] == "video"]), 4)

    def test_replayed_token_is_recorded_as_an_unusable_attempt(self):
        code, message = self.capture("wrong-token")
        self.assertEqual(code, 3, message)
        run = load(self.out)["runs"][-1]
        self.assertIn("run token", run["scenario_problem"])
        self.assertIn("source_artifact", run["scenario"])
        self.assertNotIn("manifest", run["scenario"])

    def test_recent_unchanged_manifest_or_attachment_cannot_be_reused(self):
        self.assertEqual(self.capture()[0], 0)
        for mode in ("stale-manifest", "stale-attachment"):
            with self.subTest(mode=mode):
                code, message = self.capture(mode)
                self.assertEqual(code, 3, message)
                self.assertIn("not written by this run", load(self.out)["runs"][-1]["scenario_problem"])

    def test_invalid_file_references_do_not_erase_the_executed_run(self):
        (self.tmp / "outside.json").write_text("{}")
        for mode in ("outside-path", "symlink", "symlink-loop", "not-video"):
            with self.subTest(mode=mode):
                previous = len(load(self.out)["runs"])
                code, message = self.capture(mode)
                self.assertEqual(code, 3, message)
                record = load(self.out)
                self.assertEqual(len(record["runs"]), previous + 1)
                self.assertTrue(record["runs"][-1]["scenario_problem"])
                link = self.repo / "out" / "db.json"
                if link.is_symlink():
                    link.unlink()

    def test_missing_checkpoint_is_preserved_for_the_evaluator(self):
        code, message = self.capture("missing-db")
        self.assertEqual(code, 3, message)
        self.assertIn("CP-002 (AC-001): checkpoint was not captured", message)
        self.assertIn("UNUSABLE scenario", message)
        run = load(self.out)["runs"][-1]
        self.assertEqual([cp["id"] for cp in run["scenario"]["manifest"]["checkpoints"]], ["CP-001", "CP-003"])

    def test_an_attempt_the_gate_would_reject_says_so_when_it_is_recorded(self):
        for mode, said in (("extra-key", "evidence JSON disagrees"), ("wrong-revision", "system revisions do not match"),
                           ("foreign-correlation", "another correlation_id")):
            with self.subTest(mode=mode):
                code, message = self.capture(mode)
                self.assertEqual(code, 3, message)
                self.assertIn(said, message)
                self.assertIn("this head use-case attempt does not count", message)

    def test_a_usable_attempt_and_a_real_mismatch_are_told_apart_from_a_harness_gap(self):
        code, message = self.capture()
        self.assertEqual((code, "scenario UC-001: usable after attempt" in message), (0, True), message)
        self.assertIn("no screen-transition steps in the manifest", message)
        manifest = load(self.out)["runs"][0]["scenario"]["manifest"]
        self.assertNotIn("steps", manifest)
        code, message = self.capture("wrong-value")
        self.assertEqual(code, 0, message)
        self.assertIn('actual {"same_order": true, "state": "paid"}, planned {"same_order": true, "state": "pending"}', message)
        self.assertIn("FAILED scenario (AC-001)", message)
        self.assertNotIn("UNUSABLE", message)

    def test_a_rehearsal_gives_the_same_diagnosis_and_leaves_the_record_alone(self):
        before = {path: path.read_bytes() for path in self.out.rglob("*") if path.is_file()}
        for mode, expected, said in (("normal", 0, "the harness is ready"), ("wrong-revision", 3, "fix the cause"),
                                     ("wrong-value", 0, "FAILED scenario (AC-001)")):
            with self.subTest(mode=mode):
                code, message = self.capture(mode, options=("--rehearse",))
                self.assertEqual(code, expected, message)
                self.assertIn(said, message)
                self.assertIn("REHEARSAL: nothing above was recorded", message)
        self.assertEqual(before, {path: path.read_bytes() for path in self.out.rglob("*") if path.is_file()})
        # A rehearsal after a recorded attempt is still judged alone.
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.capture(options=("--rehearse",))[0], 0)
        self.assertEqual(len(load(self.out)["runs"]), 1)

    def test_a_rehearsal_at_base_accepts_checkpoints_the_old_code_cannot_reach(self):
        base = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
        code, message = self.capture("missing-db", label="base", cwd=base, options=("--rehearse",))
        self.assertEqual(code, 0, message)
        self.assertIn("usable before attempt", message)

    def test_only_a_use_case_or_demo_run_can_be_rehearsed(self):
        code, message = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                                       "--junit", "out/junit.xml", "--rehearse", "--", sys.executable, "scenario_suite.py")
        self.assertEqual(code, 1, message)
        self.assertIn("--rehearse belongs to", message)

    def test_base_failure_keeps_its_before_recordings(self):
        base = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
        code, message = self.capture(label="base", cwd=base)
        self.assertEqual(code, 0, message)
        run = load(self.out)["runs"][-1]
        self.assertEqual(run["exit_code"], 1)
        self.assertEqual(run["scenario"]["manifest"]["checkpoints"][1]["actual"]["state"], "missing")

    def test_a_scenario_gap_does_not_replace_a_mutant_runs_own_outcome(self):
        # A mutant is never a use-case attempt: its exit code and diagnosis are its tests'.
        mutant = self.tmp / "mutant"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(mutant), "HEAD")
        for status, expected, said in (("fail", 0, "never a use-case attempt"), ("other", 3, "NO COUNTEREXAMPLE")):
            with self.subTest(status=status):
                (mutant / "status.txt").write_text(status + "\n")
                code, message = self.capture("stale-manifest", label="mutant", cwd=mutant)
                self.assertEqual(code, expected, message)
                self.assertIn(said, message)
                self.assertNotIn("UNUSABLE scenario", message)
                self.assertIn("not written by this run", load(self.out)["runs"][-1]["scenario_problem"])

    def test_a_base_scenario_gap_still_names_a_base_that_proves_nothing(self):
        base = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
        with mock.patch.dict(os.environ, {"SCENARIO_PASS": "1"}):
            code, message = self.capture("stale-manifest", label="base", cwd=base)
        self.assertEqual(code, 3, message)
        self.assertIn("UNUSABLE scenario", message)
        self.assertIn("NO COUNTEREXAMPLE (every case passed)", message)

    def test_unplanned_use_case_is_refused_before_running(self):
        code, message = self.capture(options=("--use-case", "UC-099"))
        self.assertEqual(code, 1, message)
        self.assertIn("plan", message)
        self.assertEqual(load(self.out)["runs"], [])

    def test_required_use_case_cannot_be_omitted_from_an_e2e_run(self):
        code, message = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "e2e", "--label", "head",
                                       "--junit", "out/junit.xml", "--", sys.executable, "scenario_suite.py")
        self.assertEqual(code, 1, message)
        self.assertIn("requires --use-case", message)
        self.assertEqual(load(self.out)["runs"], [])


if __name__ == "__main__":
    unittest.main()
