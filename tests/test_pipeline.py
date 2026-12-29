"""End-to-end checks of the capture → merge → render → gate pipeline.

Each test builds a throwaway Git repository whose "test suite" is a small
Python script that writes JUnit XML (and a screenshot) the way pytest, Vitest
or Playwright would, so no real test framework or browser is needed.
"""
import contextlib
import io
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import shutil
import tempfile
import textwrap
import time
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "feature-verify" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import artifact_capture  # noqa: E402
import contract_check  # noqa: E402
import record  # noqa: E402
import render  # noqa: E402
import run_capture  # noqa: E402
import vrecord  # noqa: E402

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6390abb0f90f00035c01d2752aab940000000049454e44ae426082")
# The same 1×1 picture in another colour: what the base runs and before captures show.
PNG_BEFORE = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                           "1f15c4890000000d49444154789c63382127f71f0004ba02043e571fc70000000049454e44ae426082")
# The first bytes of a WebM file: enough for a capture to be taken for a video.
WEBM = b"\x1a\x45\xdf\xa3video"
# What AC-001 must show after the change and, as `before:` keys, before it.
EXPECTED = {"visual": "total 1,200", "video": "total updates to 1,200",
            "before:visual": "no total", "before:video": "total never appears"}

SUITE = textwrap.dedent("""\
    import os, sys, time
    from pathlib import Path
    status = os.environ.get("SUITE_STATUS") or Path("status.txt").read_text().strip()
    body = "" if status in ("pass", "hang") else "<failure message='boom'/>"
    Path("out").mkdir(exist_ok=True)
    Path("out/junit.xml").write_text(
        "<testsuites><testsuite name='s'>"
        "<testcase classname='cart' name='test_total'>" + body + "</testcase>"
        "<testcase classname='cart' name='test_other'/>"
        + ("" if status == "broken" else "</testsuite></testsuites>"))
    Path("out/media").mkdir(exist_ok=True)
    Path("out/media/cart.png").write_bytes(bytes.fromhex(sys.argv[1]))
    if status == "hang":
        time.sleep(30)
    sys.exit(0 if status in ("pass", "hang") else 1)
""")


def git(repo, *args):
    # The developer's own commit.gpgsign would sign every throwaway commit (slow, or a passphrase prompt),
    # and each commit would start a check whether the new repository needs maintenance.
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "maintenance.auto=false", "-c", "gc.auto=0", *args],
                   check=True, capture_output=True)


def quiet(func, *args):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
        code = func(list(args))
    return code, buffer.getvalue()


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "app"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text("out/\n")
        (self.repo / "suite.py").write_text(SUITE)
        (self.repo / "status.txt").write_text("fail\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "base")
        (self.repo / "status.txt").write_text("pass\n")
        git(self.repo, "commit", "-q", "-am", "feature")
        self.out = self.tmp / "report"
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()
        self.assertEqual(quiet(record.main, "init", str(self.out), "--feature", "cart total",
                               "--repo", str(self.repo), "--head", "HEAD", "--base", "HEAD~1")[0], 0)

    def run_suite(self, level, label, cwd=None, status=None, extra=(), command=()):
        env = dict(os.environ)
        if status:
            os.environ["SUITE_STATUS"] = status
        try:
            args = [str(self.out), "--level", level, "--label", label, "--junit", "out/junit.xml",
                    "--collect", "out/media", *extra]
            if cwd:
                args += ["--cwd", str(cwd)]
            picture = PNG_BEFORE if label == "base" else PNG
            return quiet(run_capture.main, *args, "--", sys.executable, "suite.py", picture.hex(), *command)
        finally:
            os.environ.clear()
            os.environ.update(env)

    def head_worktree(self):
        """A worktree at the pinned head: mutant runs break the feature there, never in the repo."""
        tree = self.tmp / "mutant"
        git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
        return tree

    def base_worktree(self):
        tree = self.tmp / "base"
        if not tree.exists():
            git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")
        return tree

    def merge(self, fragment):
        path = self.scratch / f"frag-{time.time_ns()}.json"
        path.write_text(json.dumps(fragment))
        return quiet(record.main, "merge", str(self.out), str(path))

    def criterion(self, **overrides):
        c = {"id": "AC-001", "statement": "The cart shows the total", "levels": ["unit", "e2e", "visual", "video"],
             "checks": [{"run": "RUN-001", "test": "cart::test_total", "level": "unit", "proof": True},
                        {"run": "RUN-002", "test": "cart.test_total", "level": "e2e"}],
             "observations": [{"artifact": "ART-006", "level": "visual", "expected": "total 1,200",
                               "observed": "total 1,200", "matches": True, "reviewer": "agent"},
                              {"artifact": "ART-014", "level": "video", "expected": "total updates to 1,200",
                               "observed": "total updates to 1,200", "matches": True, "reviewer": "agent"},
                              {"artifact": "ART-012", "level": "visual", "state": "before", "expected": "no total",
                               "observed": "no total", "matches": True, "reviewer": "agent"},
                              {"artifact": "ART-016", "level": "video", "state": "before",
                               "expected": "total never appears", "observed": "total never appears",
                               "matches": True, "reviewer": "agent"}],
             "verdict": "Verified"}
        c.update(overrides)
        return c

    def merge_criterion(self, **overrides):
        """Merge `expected` first, as PLAN does, then the evidence."""
        first = self.merge({"criteria": [{"id": "AC-001", "statement": "The cart shows the total",
                                          "levels": ["unit", "e2e", "visual", "video"],
                                          "expected": EXPECTED}]})
        self.assertEqual(first[0], 0, first[1])
        return self.merge({"criteria": [self.criterion(**overrides)]})

    def full_run(self):
        self.assertEqual(self.run_suite("unit", "head")[0], 0)   # RUN-001: ART-001 log, 002 junit, 003 png
        self.assertEqual(self.run_suite("e2e", "head")[0], 0)    # RUN-002: ART-004..006
        self.assertEqual(self.run_suite("e2e", "head")[0], 0)    # RUN-003: ART-007..009
        self.assertEqual(self.run_suite("unit", "base", cwd=self.base_worktree())[0], 0)  # RUN-004 red, ART-012 png
        self.capture_video()                                     # ART-013 video, ART-014 its keyframe
        self.capture_video("before")                             # ART-015 video at base, ART-016 its keyframe

    def capture_video(self, state="after"):
        """A manual video at the pinned head (or base) and one keyframe of it, as keyframes.py would register."""
        video = self.scratch / f"clip-{state}.webm"
        video.write_bytes(WEBM + state.encode())
        repo = ["--state", "before", "--repo", str(self.base_worktree())] if state == "before" else []
        code, output = quiet(artifact_capture.main, str(self.out), "--kind", "video", *repo, str(video))
        self.assertEqual(code, 0, output)
        frame = self.scratch / f"frame-{state}.png"
        frame.write_bytes(PNG_BEFORE if state == "before" else PNG)
        with vrecord.locked(self.out):
            record_ = vrecord.load(self.out)
            source = record_["artifacts"][-1]
            vrecord.register_artifact(self.out, record_, frame, "keyframe", derived_from=source["id"],
                                      commit=source["commit"], at_s=1.0)
            vrecord.save(self.out, record_)

    def gate(self):
        quiet(render.main, str(self.out))
        return quiet(contract_check.main, str(self.out))

    def test_complete_evidence_passes(self):
        self.full_run()
        self.assertEqual(self.merge_criterion()[0], 0)
        code, output = self.gate()
        self.assertEqual(code, 0, output)
        page = (self.out / "dashboard.html").read_text()
        self.assertIn("evidence/screenshot/ART-006-cart.png", page)

    def test_an_assessor_init_left_empty_can_be_named_once(self):
        # `init` without --assessor records "": a merge may name the assessor, never rename one.
        self.assertEqual(vrecord.load(self.out)["meta"]["assessor"], "")
        code, text = self.merge({"meta": {"assessor": "Host (model-x)"}})
        self.assertEqual(code, 0, text)
        before = (self.out / vrecord.RECORD).read_bytes()
        for renamed in ("someone else", ""):
            code, text = self.merge({"meta": {"assessor": renamed}})
            self.assertEqual(code, 1, text)
            self.assertIn("meta.assessor is recorded and cannot change", text)
        self.assertEqual((self.out / vrecord.RECORD).read_bytes(), before)

    def test_tampered_screenshot_is_caught(self):
        self.full_run()
        self.merge_criterion()
        (self.out / "evidence/screenshot/ART-006-cart.png").write_bytes(b"edited")
        code, output = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("no longer matches its captured SHA-256", output)

    def test_proof_without_failing_base_is_not_verified(self):
        self.run_suite("unit", "head")
        self.run_suite("e2e", "head")
        self.run_suite("e2e", "head")
        self.merge_criterion()
        code, output = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("never shown to fail without the feature", output)

    def test_single_e2e_run_is_not_enough(self):
        self.run_suite("unit", "head")
        self.run_suite("e2e", "head")
        self.run_suite("unit", "base", cwd=self.base_worktree())
        self.merge_criterion(
            checks=[{"run": "RUN-001", "test": "cart::test_total", "level": "unit"},
                    {"run": "RUN-002", "test": "cart::test_total", "level": "e2e"}])
        code, output = self.gate()
        self.assertIn("2 are required", output)

    def test_failing_head_run_forces_failed(self):
        self.full_run()
        self.run_suite("e2e", "head", status="fail")  # RUN-005: flaky e2e
        self.merge_criterion()
        code, output = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("evidence shows a failure", output)
        self.merge({"criteria": [{"id": "AC-001", "verdict": "Failed"}],
                    "limitations": ["AC-001 e2e is flaky (RUN-005)"]})
        self.assertEqual(self.gate()[0], 0)

    def test_stale_junit_is_not_evidence(self):
        self.run_suite("unit", "head")
        old = time.time() - 600
        os.utime(self.repo / "out/junit.xml", (old, old))
        code, _ = quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                        "--junit", "out/junit.xml", "--", sys.executable, "-c", "pass")
        self.assertEqual(code, 3)   # recorded; it cannot count
        run = json.loads((self.out / "verification.json").read_text())["runs"][-1]
        self.assertNotIn("junit", run)
        self.assertIn("not written by this run", run["junit_problem"])

    def test_observation_needs_expected_merged_first(self):
        self.full_run()
        code, output = self.merge({"criteria": [self.criterion(expected={"visual": "total 1,200"})]})
        self.assertEqual(code, 1)
        self.assertIn("before opening any image", output)
        self.assertEqual(self.merge_criterion()[0], 0)
        code, output = self.merge({"criteria": [{"id": "AC-001", "expected": {"visual": "anything"}}]})
        self.assertEqual(code, 1)
        self.assertIn("cannot change", output)

    def test_merge_warns_about_a_cited_id_nothing_recorded(self):
        code, output = self.merge({"criteria": [self.criterion(
            levels=["unit"], checks=[{"run": "RUN-099", "test": "cart::test_total", "level": "unit"}],
            observations=[])]})
        self.assertEqual(code, 0, output)
        self.assertIn("warning: AC-001 cites RUN-099, which is not a recorded run", output)
        self.assertEqual(quiet(record.main, "init", str(self.tmp / "en"), "--feature", "f", "--repo", str(self.repo),
                               "--head", "HEAD", "--lang", "en")[1].count("no --lang given"), 0)
        self.assertIn("no --lang given", quiet(record.main, "init", str(self.tmp / "ja"), "--feature", "f",
                                               "--repo", str(self.repo), "--head", "HEAD")[1])

    def test_a_record_without_use_cases_or_a_profile_says_what_its_gate_cannot_show(self):
        def said(name, *options):
            return quiet(record.main, "init", str(self.tmp / name), "--feature", "f", "--repo", str(self.repo),
                         "--head", "HEAD", "--base", "HEAD~1", "--lang", "en", *options)[1]
        self.assertIn("requires no recorded use cases", said("bare"))
        for name, options in (("full", ("--require-use-cases",)), ("auto", ("--profile", "auto"))):
            self.assertNotIn("requires no recorded use cases", said(name, *options))

    def test_an_ignored_sigchld_does_not_hide_a_failing_git(self):
        # Inherited through exec, it would make every subprocess report exit 0: a missing ref resolved
        # to an empty pin instead of git's own error.
        import signal
        previous = signal.signal(signal.SIGCHLD, signal.SIG_IGN)
        try:
            code, output = quiet(record.main, "init", str(self.tmp / "missing"), "--feature", "f",
                                 "--repo", str(self.repo), "--head", "no-such-ref", "--lang", "en")
        finally:
            signal.signal(signal.SIGCHLD, previous)
        self.assertEqual(code, 2, output)
        self.assertIn("git rev-parse --verify --end-of-options no-such-ref^{commit} failed", output)

    def test_no_render_tolerates_existing_dashboard(self):
        self.full_run()
        self.merge_criterion()
        quiet(render.main, str(self.out))
        self.merge({"next_steps": ["re-judge"]})
        code, output = quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 0, output)

    def test_fragment_cannot_write_runs_or_pins(self):
        self.assertEqual(self.merge({"runs": []})[0], 1)
        self.assertEqual(self.merge({"meta": {"head": "0" * 40}})[0], 1)

    def test_manual_screenshot_needs_clean_head(self):
        shot = self.scratch / "shot.png"
        shot.write_bytes(PNG)
        self.assertEqual(quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(shot))[0], 0)
        (self.repo / "status.txt").write_text("edited\n")
        self.assertEqual(quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(shot))[0], 1)

    def test_unexpected_output_and_stale_dashboard(self):
        self.full_run()
        self.merge_criterion()
        quiet(render.main, str(self.out))
        self.merge({"next_steps": ["ship"]})
        (self.out / "notes.txt").write_text("x")
        code, output = quiet(contract_check.main, str(self.out))
        self.assertIn("unexpected output notes.txt", output)
        self.assertIn("not rendered from the current verification.json", output)

    def levels(self):
        record_ = json.loads((self.out / "verification.json").read_text())
        return vrecord.evaluate(self.out, record_)[0]["AC-001"]["levels"]

    def test_timed_out_run_does_not_count(self):
        self.full_run()
        self.run_suite("e2e", "head", status="hang", extra=("--timeout", "2"))  # RUN-005
        self.merge_criterion(
            checks=[{"run": "RUN-001", "test": "cart::test_total", "level": "unit", "proof": True},
                    {"run": "RUN-005", "test": "cart::test_total", "level": "e2e"}])
        self.assertEqual(self.levels()["e2e"][0], "weak")
        code, output = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("evidence supports Partial", output)
        self.assertIn("RUN-005 timed out", output)

    def test_tampered_junit_weakens_the_check_and_is_reported_once(self):
        self.full_run()
        self.merge_criterion()
        (self.out / "evidence/junit/ART-002-junit.xml.txt").write_text("<testsuites/>")
        self.assertEqual(self.levels()["unit"][0], "weak")
        code, output = self.gate()
        self.assertEqual(code, 1)
        self.assertEqual(output.count("VIOLATION ART-002"), 1, output)

    def test_untracked_file_makes_the_run_dirty_unless_named_as_overlay(self):
        (self.repo / "suite.verify.config.json").write_text("{}\n")
        self.run_suite("unit", "head")
        self.run_suite("unit", "head", extra=("--overlay", "suite.verify.config.json"),
                       command=("--config", "suite.verify.config.json"))
        runs = json.loads((self.out / "verification.json").read_text())["runs"]
        self.assertTrue(runs[0]["dirty"])
        self.assertFalse(runs[1]["dirty"])
        self.assertEqual(runs[1]["overlay"], [str((self.repo / "suite.verify.config.json").resolve())])

    def test_overlay_cannot_name_a_test_or_source_file(self):
        for name in ("test_new.py", "conftest.py", "shim.py", "cart.config.spec.ts"):
            with self.subTest(name=name):
                (self.repo / name).write_text("# uncommitted\n")
                code, output = self.run_suite("unit", "head", extra=("--overlay", name), command=("--config", name))
                self.assertEqual(code, 1, output)
                self.assertIn("runner config", output)

    def test_not_applicable_cannot_hide_a_failure(self):
        self.full_run()
        self.run_suite("e2e", "head", status="fail")  # RUN-005
        self.merge_criterion(verdict="NotApplicable", rationale="out of scope")
        code, output = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("declares NotApplicable but its evidence shows a failure", output)

    def test_not_applicable_without_evidence_passes(self):
        self.run_suite("unit", "head")
        self.merge({"criteria": [{"id": "AC-001", "statement": "Old export", "levels": ["unit"],
                                  "verdict": "NotApplicable", "rationale": "export was removed"}]})
        code, output = self.gate()
        self.assertEqual(code, 1, output)
        self.assertIn("AC-001 is NotApplicable; name it", output)
        self.merge({"decisions": ["AC-001 is out of scope: the export was removed"]})
        code, output = self.gate()
        self.assertEqual(code, 1, output)
        self.assertNotIn("AC-001", output)
        self.assertIn("no reviewed visual evidence", output)   # even an empty scope shows the feature
        self.assertIn("no reviewed video evidence", output)

    def test_output_always_carries_a_reviewed_video(self):
        self.run_suite("unit", "head")
        self.run_suite("e2e", "head")
        self.run_suite("e2e", "head")
        self.run_suite("unit", "base", cwd=self.base_worktree())
        first = self.merge({"criteria": [{"id": "AC-001", "statement": "The cart shows the total",
                                          "levels": ["unit", "e2e", "visual"],
                                          "expected": {"visual": "total 1,200", "before:visual": "no total"}}]})
        self.assertEqual(first[0], 0, first[1])
        observations = self.criterion()["observations"]
        self.merge({"criteria": [self.criterion(levels=["unit", "e2e", "visual"],
                                                observations=[observations[0], observations[2]])]})
        code, output = self.gate()
        self.assertEqual(code, 1, output)
        self.assertIn("no reviewed video evidence", output)
        self.assertIn("no reviewed before video evidence", output)
        self.assertNotIn("visual evidence", output)
        self.assertEqual(output.count("VIOLATION"), 2, output)

    def test_a_picture_level_needs_its_before_picture(self):
        self.full_run()
        observations = self.criterion()["observations"]
        self.merge_criterion(observations=observations[:2] + observations[3:])  # no before screenshot
        code, output = self.gate()
        self.assertEqual(code, 1, output)
        self.assertIn("visual: no before visual at the pinned base to compare with", output)
        self.assertIn("no reviewed before visual evidence", output)
        self.assertNotIn("no reviewed before video evidence", output)

    def test_a_before_picture_must_come_from_the_pinned_base(self):
        self.full_run()
        observations = self.criterion()["observations"]
        observations[2] = {**observations[2], "artifact": "ART-006"}   # a head screenshot cited as before
        self.merge_criterion(observations=observations)
        code, output = self.gate()
        self.assertEqual(code, 1, output)
        self.assertIn("ART-006 was not captured at the pinned base", output)
        shot = self.scratch / "before.png"
        shot.write_bytes(PNG)
        code, output = quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", "--state", "before",
                             str(shot))
        self.assertEqual(code, 1, output)                               # the checkout is at head, not base
        self.assertIn("not a clean checkout of the pinned base", output)

    def test_a_before_capture_cannot_be_a_mock_the_change_committed(self):
        (self.repo / "mock.png").write_bytes(PNG)
        git(self.repo, "add", "mock.png")
        git(self.repo, "commit", "-q", "-m", "feature mock")
        out = self.tmp / "report-mock"
        self.assertEqual(quiet(record.main, "init", str(out), "--feature", "cart total", "--repo", str(self.repo),
                               "--head", "HEAD", "--base", "HEAD~2")[0], 0)
        tree = self.tmp / "base-mock"
        git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~2")
        copy = self.scratch / "before.png"
        copy.write_bytes(PNG)
        code, output = quiet(artifact_capture.main, str(out), "--kind", "screenshot", "--state", "before",
                             "--repo", str(tree), str(copy))
        self.assertEqual(code, 1, output)
        self.assertIn("the same bytes are committed to the repository", output)

    def test_an_after_capture_cannot_be_a_mock_the_change_deleted(self):
        (self.repo / "mock.png").write_bytes(PNG)
        git(self.repo, "add", "mock.png")
        git(self.repo, "commit", "-q", "-m", "old mock")
        git(self.repo, "rm", "-q", "mock.png")
        git(self.repo, "commit", "-q", "-m", "feature drops the mock")
        out = self.tmp / "report-mock"
        self.assertEqual(quiet(record.main, "init", str(out), "--feature", "cart total", "--repo", str(self.repo),
                               "--head", "HEAD", "--base", "HEAD~1")[0], 0)
        copy = self.scratch / "after.png"
        copy.write_bytes(PNG)
        code, output = quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(copy))
        self.assertEqual(code, 1, output)
        self.assertIn("the same bytes are committed to the repository", output)

    def test_a_before_expectation_is_merged_before_its_observation(self):
        self.full_run()
        first = self.merge({"criteria": [{"id": "AC-001", "statement": "The cart shows the total",
                                          "levels": ["unit", "e2e", "visual", "video"],
                                          "expected": {"visual": "total 1,200", "video": "total updates to 1,200"}}]})
        self.assertEqual(first[0], 0, first[1])
        code, output = self.merge({"criteria": [self.criterion()]})
        self.assertEqual(code, 1, output)
        self.assertIn("merge expected[before:visual] in PLAN", output)

    def test_every_criterion_with_tests_has_a_before_result(self):
        self.assertEqual(self.run_suite("unit", "head")[0], 0)
        self.assertEqual(self.run_suite("e2e", "head")[0], 0)
        self.assertEqual(self.run_suite("e2e", "head")[0], 0)
        tree = self.head_worktree()
        (tree / "status.txt").write_text("fail\n")
        self.assertEqual(self.run_suite("unit", "mutant", cwd=tree)[0], 0)   # falsified, but no base result
        merged = self.merge({"criteria": [{"id": "AC-001", "statement": "The cart shows the total", "levels": ["unit"],
                                           "verdict": "Verified", "checks": [self.criterion()["checks"][0]]}]})
        self.assertEqual(merged[0], 0, merged[1])
        code, output = self.gate()
        self.assertEqual(code, 1, output)
        self.assertIn("AC-001 has no before result", output)
        self.run_suite("unit", "base", cwd=self.base_worktree())
        code, output = self.gate()
        self.assertNotIn("AC-001 has no before result", output)

    def test_unreadable_junit_still_records_the_run(self):
        code, output = self.run_suite("e2e", "head", status="broken")
        self.assertEqual(code, 3, output)   # recorded; it cannot count
        run = json.loads((self.out / "verification.json").read_text())["runs"][-1]
        self.assertEqual(run["exit_code"], 1)
        self.assertNotIn("junit", run)
        self.assertIn("not readable JUnit XML", run["junit_problem"])
        self.assertIn("junit_artifact", run)

    def test_crashed_head_run_keeps_the_check_from_ok(self):
        self.full_run()
        self.run_suite("e2e", "head", status="broken")  # RUN-005: crashed, unreadable JUnit
        self.merge_criterion()
        self.assertEqual(self.levels()["e2e"][0], "weak")
        self.assertIn("RUN-005 ended unsuccessfully", self.levels()["e2e"][1])

    def test_merge_during_a_run_is_kept(self):
        fragment = self.scratch / "during.json"
        fragment.write_text(json.dumps({"limitations": ["merged while the suite ran"]}))
        code, output = quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                             "--junit", "out/junit.xml", "--",
                             sys.executable, str(SCRIPTS / "record.py"), "merge", str(self.out), str(fragment))
        self.assertEqual(code, 3, output)                           # recorded; it wrote no JUnit
        saved = json.loads((self.out / "verification.json").read_text())
        self.assertEqual(saved["limitations"], ["merged while the suite ran"])
        self.assertEqual([r["id"] for r in saved["runs"]], ["RUN-001"])

    def test_expected_and_observation_in_one_merge_call_are_refused(self):
        self.full_run()
        first = self.scratch / "expected.json"
        first.write_text(json.dumps({"criteria": [{"id": "AC-001", "statement": "The cart shows the total",
                                                   "levels": ["unit", "e2e", "visual"],
                                                   "expected": {"visual": "total 1,200"}}]}))
        second = self.scratch / "observed.json"
        second.write_text(json.dumps({"criteria": [self.criterion()]}))
        code, output = quiet(record.main, "merge", str(self.out), str(first), str(second))
        self.assertEqual(code, 1)
        self.assertIn("observations in a later merge", output)

    def test_mutant_run_must_be_at_the_pinned_head(self):
        code, output = self.run_suite("unit", "mutant", cwd=self.base_worktree())
        self.assertEqual(code, 1)
        self.assertIn("not the pinned head", output)

    def test_before_only_mismatches_cannot_be_hidden_by_not_applicable(self):
        self.full_run()
        self.assertEqual(self.merge_criterion()[0], 0)
        self.assertEqual(self.gate()[0], 0)
        # AC-001 supplies the bundle's complete media; a failure in another criterion
        # must still fail even while its after observation has not been recorded.
        for number, level, artifact in ((2, "visual", "ART-012"), (3, "video", "ART-016")):
            with self.subTest(level=level):
                cid = f"AC-{number:03d}"
                expected = EXPECTED[f"before:{level}"]
                self.assertEqual(self.merge({"criteria": [{"id": cid, "statement": "The old view is correct",
                    "levels": [level], "expected": {f"before:{level}": expected}}]})[0], 0)
                obs = {"artifact": artifact, "level": level, "state": "before", "expected": expected,
                       "observed": expected, "matches": True}
                self.assertEqual(self.merge({"criteria": [{"id": cid, "observations": [obs],
                    "verdict": "NotApplicable", "rationale": "Claimed out of scope"}],
                    "decisions": [f"{cid} claimed out of scope"]})[0], 0)
                data = vrecord.load(self.out)
                self.assertEqual(vrecord.evaluate(self.out, data)[0][cid]["levels"][level][0], "missing")
                obs.update(observed="The old view differs from the expectation", matches=False)
                self.assertEqual(self.merge({"criteria": [{"id": cid, "observations": [obs]}]})[0], 0)
                result = vrecord.evaluate(self.out, vrecord.load(self.out))[0][cid]
                self.assertEqual(result["observations"][0][0], "failed")
                self.assertEqual(result["computed"], "Failed")
                self.assertEqual(result["effective"], "Failed")
                code, text = self.gate()
                self.assertEqual(code, 1, text)
                self.assertIn(f"{cid} declares NotApplicable but its evidence shows a failure", text)
                code, text = self.merge({"criteria": [{"id": cid, "observations": []}]})
                self.assertEqual(code, 1, text)
                self.assertIn("shows a failure and stays cited", text)

    def test_a_failing_citation_resent_with_its_defaults_spelled_out_is_the_same_citation(self):
        self.run_suite("unit", "head")
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "statement": "total", "levels": ["unit", "visual"],
                                                   "expected": {"visual": EXPECTED["visual"]}}]})[0], 0)
        obs = {"artifact": "ART-003", "level": "visual", "expected": EXPECTED["visual"],
               "observed": "The total is missing", "matches": False}
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "observations": [obs]}]})[0], 0)
        code, text = self.merge({"criteria": [{"id": "AC-001", "observations": [dict(obs, state="after")]}]})
        self.assertEqual(code, 0, text)
        # Spelling out a default is not an edit; changing what was seen still is.
        code, text = self.merge({"criteria": [{"id": "AC-001", "observations": [dict(obs, observed="ok")]}]})
        self.assertEqual(code, 1, text)
        self.assertIn("ART-003 shows a failure and stays cited", text)
        code, text = self.merge({"criteria": [{"id": "AC-001", "observations": [dict(obs, state="before")]}]})
        self.assertEqual(code, 1, text)

    def test_before_only_mismatch_still_needs_usable_evidence(self):
        self.full_run()
        self.assertEqual(self.merge_criterion()[0], 0)
        for number, artifact, status in ((2, "ART-006", "weak"), (3, "ART-999", "missing")):
            with self.subTest(artifact=artifact):
                cid = f"AC-{number:03d}"
                self.assertEqual(self.merge({"criteria": [{"id": cid, "statement": "The old view is correct",
                    "levels": ["visual"], "expected": {"before:visual": "no total"}}]})[0], 0)
                self.assertEqual(self.merge({"criteria": [{"id": cid, "verdict": "Unverified",
                    "observations": [{"artifact": artifact, "level": "visual", "state": "before",
                        "expected": "no total", "observed": "wrong total", "matches": False}]}]})[0], 0)
                result = vrecord.evaluate(self.out, vrecord.load(self.out))[0][cid]
                self.assertEqual(result["observations"][0][0], status)
                self.assertEqual(result["levels"]["visual"][0], "missing")
                self.assertEqual(result["computed"], "Unverified")

    def test_known_perf_failure_blocks_the_complete_gate_without_a_base_probe(self):
        self.full_run()
        self.assertEqual(self.merge_criterion()[0], 0)
        self.assertEqual(self.gate()[0], 0)
        self.assertEqual(self.merge({"criteria": [{"id": "AC-002", "statement": "The batch stays within its limit",
            "levels": ["perf"], "budget": {"rows": {"max_regression": 0.1, "limit": 50}}}]})[0], 0)
        probe = self.scratch / "probe.py"
        fail = self.scratch / "fail-probe"
        probe.write_text("from pathlib import Path\nimport sys\nPath('out').mkdir(exist_ok=True)\n"
                         "Path('out/metrics.json').write_text('{\"rows\": 100}')\n"
                         "raise SystemExit(int(Path(sys.argv[1]).exists()))\n")
        args = [str(self.out), "--level", "perf", "--label", "head", "--repeat", "1", "--warmup", "0",
                "--metrics", "out/metrics.json", "--", sys.executable, str(probe), str(fail)]
        code, text = quiet(run_capture.main, *args)
        self.assertEqual(code, 0, text)    # RUN-005: one known violation, no base perf run.
        self.assertEqual(self.merge({"criteria": [{"id": "AC-002", "checks": [{"run": "RUN-005", "level": "perf"}],
            "verdict": "NotApplicable", "rationale": "Claimed out of scope"}],
            "decisions": ["AC-002 claimed out of scope"]})[0], 0)
        for broken_repeat in (False, True):
            with self.subTest(broken_repeat=broken_repeat):
                if broken_repeat:
                    fail.write_text("fail the next run")
                    self.assertEqual(quiet(run_capture.main, *args)[0], 3)
                code, text = self.gate()
                self.assertEqual(code, 1, text)
                self.assertIn("AC-002 declares NotApplicable but its evidence shows a failure", text)
                code, text = self.merge({"criteria": [{"id": "AC-002", "checks": []}]})
                self.assertEqual(code, 1, text)
                self.assertIn("RUN-005 shows a failure and stays cited", text)


class Vocabulary(unittest.TestCase):
    def test_levels_labels_and_kinds_are_spelled_only_in_vrecord(self):
        literals = re.compile(r"""\(\s*["'](unit|e2e|visual|video|head|base|mutant|screenshot|trace)["']\s*,"""
                              r"""\s*["'](unit|e2e|visual|video|head|base|mutant|screenshot|video|trace)["']""")
        for script in SCRIPTS.glob("*.py"):
            if script.name != "vrecord.py":
                self.assertIsNone(literals.search(script.read_text()), f"{script.name} spells a vocabulary tuple")


if __name__ == "__main__":
    unittest.main()
