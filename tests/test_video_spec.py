"""An untracked recording spec counts as use-case evidence without being committed."""
import json
import os
import sys
import unittest
from unittest import mock

import test_pipeline as fixtures
import test_scenario_capture as capture_fixtures

import render
import scenarios
from validation import validate_record
from vrecord import RecordError, artifact_problems, clean_head_runs, load, run_evidence_problems

SPEC = "e2e/order.spec.py"
HELPER = "e2e/recording.py"


class VideoSpec(unittest.TestCase):
    def setUp(self):
        capture_fixtures.ScenarioCapture.setUp(self)
        self.write(self.repo)

    def write(self, checkout, helper="CLIP = 'raw'\n"):
        (checkout / "e2e").mkdir(exist_ok=True)
        (checkout / SPEC).write_text(capture_fixtures.SCENARIO_SUITE)
        (checkout / HELPER).write_text(helper)

    def worktree(self, name, revision):
        path = self.tmp / name
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(path), revision)
        self.write(path)
        return path

    def capture(self, label="head", cwd=None, files=(SPEC, HELPER), command=SPEC, use_case=True):
        args = [str(self.out), "--level", "e2e", "--label", label, "--junit", "out/junit.xml", "--collect", "out"]
        if use_case:
            args += ["--use-case", "UC-001", "--scenario-results", "out/scenario.json"]
        if cwd:
            args += ["--cwd", str(cwd)]
        for name in files:
            args += ["--video-spec", str(name)]
        with mock.patch.dict(os.environ, {"SCENARIO_MODE": "normal"}):
            return fixtures.quiet(fixtures.run_capture.main, *args, "--", sys.executable, command)

    def invalid(self):
        record = load(self.out)
        return run_evidence_problems(self.out, record, artifact_problems(self.out, record))

    def test_uncommitted_recordings_count_at_head_and_base_and_falsify_in_a_mutant(self):
        mutant = self.worktree("mutant", "HEAD")
        (mutant / "status.txt").write_text("fail\n")
        for label, cwd in (("head", None), ("head", None), ("base", self.worktree("base", "HEAD~1")),
                           ("mutant", mutant)):
            code, message = self.capture(label, cwd)
            self.assertEqual(code, 0, message)
        record = load(self.out)
        runs = {run["id"]: run for run in record["runs"]}
        self.assertEqual(len(clean_head_runs(runs, "e2e", record["meta"])), 2)
        self.assertEqual(self.invalid(), {})
        artifacts = {art["id"]: art for art in record["artifacts"]}
        for run in runs.values():
            self.assertEqual(run["video_spec"], [SPEC, HELPER])
            self.assertEqual((self.out / artifacts[run["video_spec_artifacts"][0]]["path"]).read_text(),
                             capture_fixtures.SCENARIO_SUITE)
        attempts = scenarios.evaluate_use_cases(self.out, record)["UC-001"]["attempts"]
        self.assertEqual([a["status"] for a in attempts if a["run"]["label"] == "head"], ["ok", "ok"])
        fixtures.quiet(render.main, str(self.out))
        self.assertIn("video spec", (self.out / "dashboard.html").read_text())

    def test_an_unnamed_uncommitted_file_still_makes_the_run_dirty(self):
        code, message = self.capture(files=(SPEC,))
        self.assertEqual(code, 3, message)
        self.assertIn(HELPER, load(self.out)["runs"][-1]["dirty_reason"])

    def test_every_run_of_a_use_case_uses_the_first_runs_files(self):
        self.assertEqual(self.capture()[0], 0)
        base = self.worktree("base", "HEAD~1")
        self.write(base, helper="CLIP = 'other'\n")
        code, message = self.capture("base", base)
        self.assertEqual(code, 1, message)
        self.assertIn(f"differ from RUN-001's ({HELPER})", message)
        self.assertEqual(len(load(self.out)["runs"]), 1)

    def test_an_altered_copy_or_hash_makes_the_run_unusable(self):
        self.assertEqual(self.capture()[0], 0)
        record = load(self.out)
        run = record["runs"][0]
        run["video_spec_sha256"][SPEC] = "0" * 64
        self.assertIn("video_spec_artifacts", run_evidence_problems(self.out, record, {})["RUN-001"])
        copy = next(a for a in record["artifacts"] if a["id"] == run["video_spec_artifacts"][0])
        (self.out / copy["path"]).write_text("changed")
        self.assertIn("video_spec_artifacts", self.invalid()["RUN-001"])

    def test_refuses_files_that_are_not_an_untracked_spec_and_its_helpers(self):
        (self.repo / "helper.py").write_text("")
        (self.repo / "e2e/conftest.py").write_text("")
        outside = self.tmp.resolve() / "outside.spec.py"
        outside.write_text("")
        for files, options, expected in (
                ((SPEC, HELPER), {"use_case": False}, "belongs to a use-case attempt"),
                ((SPEC,), {"command": "scenario_suite.py"}, "does not name this video spec"),
                ((HELPER,), {}, "names the video's test spec"),
                ((SPEC, SPEC), {}, "names each video file once"),
                ((SPEC, "e2e/missing.py"), {}, "names an existing file"),
                ((SPEC, "scenario_suite.py"), {}, "is tracked"),
                ((SPEC, "helper.py"), {}, "stays in the spec's directory"),
                ((SPEC, "e2e/conftest.py"), {}, "not test configuration"),
                ((outside,), {"command": str(outside)}, "inside the checkout")):
            with self.subTest(expected=expected):
                code, message = self.capture(files=files, **options)
                self.assertEqual(code, 1, message)
                self.assertIn(expected, message)
        self.assertEqual(load(self.out)["runs"], [])

    def test_a_record_needs_a_hash_and_a_copy_for_each_file(self):
        self.assertEqual(self.capture()[0], 0)
        for key in ("video_spec_sha256", "video_spec_artifacts", "scenario"):
            with self.subTest(key=key):
                record = json.loads((self.out / "verification.json").read_text())
                del record["runs"][0][key]
                with self.assertRaises(RecordError):
                    validate_record(record)


if __name__ == "__main__":
    unittest.main()
