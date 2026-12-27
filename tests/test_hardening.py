"""Adversarial regressions for the evidence gate, capture and record boundaries."""
import copy
import errno
import json
import os
import select
import shlex
import shutil
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import test_pipeline as fixtures

# A suite that fails its one case, as a mutant run is meant to.
FAILING_SUITE = ("from pathlib import Path; Path('out').mkdir(exist_ok=True); Path('out/junit.xml').write_text("
                 "\"<testsuite><testcase classname='t' name='t'><failure/></testcase></testsuite>\"); raise SystemExit(1)")

import artifact_capture
import contract_check
import keyframes
import record
import render
import run_capture
import vrecord


class EvidenceGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)
        self.data = {"schema_version": 1,
                     "meta": {"head": "a" * 40, "base": "b" * 40, "repo": str(self.out),
                              "feature": "gate", "lang": "en", "created": vrecord.utc_now()},
                     "criteria": [], "runs": [], "artifacts": [],
                     "limitations": [], "decisions": [], "next_steps": []}
        (self.out / "evidence").mkdir()

    def add_run(self, *, level="unit", label="head", failed=False, xml=None, **fields):
        rid = vrecord.next_id("RUN", self.data["runs"])
        commit = self.data["meta"]["base" if label == "base" else "head"]
        run = {"id": rid, "level": level, "label": label, "commit": commit,
               "dirty": False, "exit_code": int(failed), "timed_out": False,
               "started": vrecord.utc_now(), "duration_s": 0.1,
               "cwd": str(self.out), "command": ["fixture"], "artifacts": []}
        log = self.out / "fixture.log"
        log.write_text("fixture output\n")
        source = self.out / "fixture.xml"
        source.write_text(xml or ("<testsuite><testcase classname='cart' name='total'>"
                                  + ("<failure/>" if failed else "")
                                  + "</testcase></testsuite>"))
        run["log"] = vrecord.register_artifact(self.out, self.data, log, "log", run=rid, commit=commit)["id"]
        run["junit_artifact"] = vrecord.register_artifact(self.out, self.data, source, "junit",
                                                        run=rid, commit=commit)["id"]
        run["junit"] = run_capture.parse_junit(source)
        if label == "mutant":
            diff = self.out / "mutation.diff"
            diff.write_text(fields.pop("diff", "--- a/src/cart.py\n+++ b/src/cart.py\n@@ -1 +1 @@\n-a\n+b\n"))
            run["mutation"] = vrecord.register_artifact(self.out, self.data, diff, "other", run=rid, commit=commit)["id"]
            diff.unlink()
        run.update(fields)
        self.data["runs"].append(run)
        log.unlink()
        source.unlink()
        return run

    def criterion(self, run, *, proof=False, **fields):
        criterion = {"id": "AC-001", "statement": "total is correct", "levels": [run["level"]],
                     "checks": [{"run": run["id"], "test": "cart::total", "level": run["level"],
                                 "proof": proof}], "verdict": "Verified"}
        criterion.update(fields)
        self.data["criteria"] = [criterion]
        return criterion

    def result(self):
        return vrecord.evaluate(self.out, self.data)[0]["AC-001"]

    def add_media(self, criterion):
        """A reviewed manual screenshot and video keyframe after the change and before it, which every
        passing output carries."""
        observations, expected = [], {}
        for state, commit in (("after", self.data["meta"]["head"]), ("before", self.data["meta"]["base"])):
            media = self.out / f"media-{state}.png"
            media.write_bytes(fixtures.PNG_BEFORE if state == "before" else fixtures.PNG)
            shot = vrecord.register_artifact(self.out, self.data, media, "screenshot", commit=commit, manual=True)
            video = self.out / f"media-{state}.webm"
            video.write_bytes(fixtures.WEBM)
            clip = vrecord.register_artifact(self.out, self.data, video, "video", commit=commit, manual=True)
            frame = vrecord.register_artifact(self.out, self.data, media, "keyframe", commit=commit,
                                              derived_from=clip["id"], at_s=1.0)
            media.unlink()
            video.unlink()
            for art, level in ((shot, "visual"), (frame, "video")):
                text = f"{level} {state}"
                expected[vrecord.expectation_key(level, state)] = text
                observations.append({"artifact": art["id"], "level": level, "state": state, "expected": text,
                                     "observed": text, "matches": True})
        criterion["levels"] = criterion["levels"] + ["visual", "video"]
        criterion["expected"] = expected
        criterion["observations"] = observations
        return criterion

    def assert_not_verified(self):
        self.assertNotEqual(self.result()["computed"], "Verified")

    def test_all_checks_are_required_not_just_one_pass(self):
        run = self.add_run()
        criterion = self.criterion(run)
        criterion["checks"].append({"run": run["id"], "test": "missing", "level": "unit"})
        self.assert_not_verified()

    def test_ambiguous_short_test_name_is_not_a_pass(self):
        run = self.add_run(xml="<testsuite><testcase classname='a' name='total'/>"
                               "<testcase classname='b' name='total'/></testsuite>")
        self.criterion(run)["checks"][0]["test"] = "total"
        self.assert_not_verified()

    def test_invalid_repetitions_never_count(self):
        run = self.add_run(level="e2e")
        repeated = self.add_run(level="e2e")
        self.criterion(run)
        for fields in ({"timed_out": True, "exit_code": None}, {"exit_code": 9}):
            with self.subTest(fields=fields):
                prior = copy.deepcopy(repeated)
                repeated.update(fields)
                self.assert_not_verified()
                repeated.clear()
                repeated.update(prior)

    def test_tampered_repetition_never_counts(self):
        run = self.add_run(level="e2e")
        repeated = self.add_run(level="e2e")
        self.criterion(run)
        art = next(a for a in self.data["artifacts"] if a["id"] == repeated["junit_artifact"])
        (self.out / art["path"]).write_text("tampered")
        self.assert_not_verified()

    def test_timed_out_counterexample_is_not_proof(self):
        self.criterion(self.add_run(), proof=True)
        self.add_run(label="base", failed=True, timed_out=True, exit_code=None)
        self.assert_not_verified()

    def test_counterexample_must_have_the_same_level(self):
        self.criterion(self.add_run(), proof=True)
        self.add_run(level="e2e", label="base", failed=True)
        self.assert_not_verified()

    def test_counterexample_needs_consistent_exit_status(self):
        self.criterion(self.add_run(), proof=True)
        self.add_run(label="base", failed=True, exit_code=0)
        self.assert_not_verified()

    def test_tampered_counterexample_is_not_proof(self):
        self.criterion(self.add_run(), proof=True)
        base = self.add_run(label="base", failed=True)
        art = next(a for a in self.data["artifacts"] if a["id"] == base["log"])
        (self.out / art["path"]).write_text("tampered")
        self.assert_not_verified()

    def test_missing_log_or_junit_reference_is_not_evidence(self):
        run = self.add_run()
        self.criterion(run)
        for key in ("log", "junit_artifact"):
            with self.subTest(key=key):
                value = run.pop(key)
                self.assert_not_verified()
                run[key] = value

    def test_cached_results_must_match_the_hashed_xml(self):
        run = self.add_run(failed=True)
        run["exit_code"] = 0
        run["junit"]["cases"][0]["status"] = "passed"
        run["junit"].update(passed=1, failures=0)
        self.criterion(run)
        self.assert_not_verified()

    def test_artifact_from_a_dirty_run_is_not_visual_evidence(self):
        run = self.add_run()
        dirty_run = self.add_run(dirty=True)
        criterion = self.criterion(run)
        shot = self.out / "shot.png"
        shot.write_bytes(fixtures.PNG)
        art = vrecord.register_artifact(self.out, self.data, shot, "screenshot",
                                        run=dirty_run["id"], commit=run["commit"])
        criterion["levels"].append("visual")
        criterion["expected"] = {"visual": "total"}
        criterion["observations"] = [{"level": "visual", "artifact": art["id"],
                                       "expected": "total", "observed": "total", "matches": True}]
        self.assert_not_verified()

    def test_unreadable_successful_repetition_is_not_ignored(self):
        self.criterion(self.add_run(level="e2e"))
        self.add_run(level="e2e")
        unknown = self.add_run(level="e2e")
        unknown.pop("junit")
        unknown["junit_problem"] = "truncated XML"
        self.assert_not_verified()

    def test_unknown_verdict_is_rejected_on_load(self):
        self.criterion(self.add_run())["verdict"] = "Perfect"
        (self.out / vrecord.RECORD).write_text(json.dumps(self.data))
        self.assertEqual(fixtures.quiet(contract_check.main, str(self.out), "--no-render")[0], 2)

    def test_duplicate_ids_are_rejected_on_load(self):
        run = self.add_run()
        self.criterion(run)
        self.data["runs"].append(copy.deepcopy(run))
        (self.out / vrecord.RECORD).write_text(json.dumps(self.data))
        with self.assertRaises(vrecord.RecordError):
            vrecord.load(self.out)

    def test_non_object_json_is_a_controlled_input_error(self):
        for value in (None, [], 1, "record"):
            with self.subTest(value=value):
                (self.out / vrecord.RECORD).write_text(json.dumps(value))
                self.assertEqual(fixtures.quiet(contract_check.main, str(self.out))[0], 2)
                self.assertEqual(fixtures.quiet(render.main, str(self.out))[0], 2)

    def test_duplicate_json_keys_are_rejected(self):
        (self.out / vrecord.RECORD).write_text('{"schema_version":1,"schema_version":1}')
        with self.assertRaises(vrecord.RecordError):
            vrecord.load(self.out)

    def test_symlinked_artifact_destination_cannot_escape(self):
        with tempfile.TemporaryDirectory() as outside:
            (self.out / "evidence/screenshot").symlink_to(outside, target_is_directory=True)
            src = self.out / "shot.png"
            src.write_bytes(fixtures.PNG)
            with self.assertRaises(vrecord.RecordError):
                vrecord.register_artifact(self.out, self.data, src, "screenshot")
            self.assertEqual(list(Path(outside).iterdir()), [])

    def test_existing_artifact_destination_is_not_overwritten(self):
        src = self.out / "shot.png"
        src.write_bytes(fixtures.PNG)
        target = self.out / "evidence/screenshot/ART-001-shot.png"
        target.parent.mkdir()
        target.write_bytes(b"keep")          # left by a writer killed before it saved the record
        entry = vrecord.register_artifact(self.out, self.data, src, "screenshot")
        self.assertEqual(entry["id"], "ART-002")
        self.assertEqual(target.read_bytes(), b"keep")

    def test_hidden_unexpected_output_is_reported(self):
        self.criterion(self.add_run())
        vrecord.save(self.out, self.data)
        (self.out / ".unexpected").write_text("unexpected")
        code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 1, text)
        self.assertIn("unexpected output .unexpected", text)

    def test_dashboard_directory_is_not_a_rendered_report(self):
        self.criterion(self.add_run())
        vrecord.save(self.out, self.data)
        (self.out / "dashboard.html").mkdir()
        self.assertEqual(fixtures.quiet(contract_check.main, str(self.out))[0], 1)

    def test_media_urls_encode_filename_reserved_characters(self):
        page = render.media({"id": "ART-001", "kind": "screenshot", "sha256": "a" * 64,
                             "path": "evidence/screenshot/ART-001-a#b?.png"})
        self.assertIn("a%23b%3F.png", page)

    def test_tampered_video_is_refused_before_ffmpeg(self):
        source = self.out / "video.mp4"
        source.write_bytes(b"original")
        art = vrecord.register_artifact(self.out, self.data, source, "video",
                                        commit=self.data["meta"]["head"], manual=True)
        vrecord.save(self.out, self.data)
        (self.out / art["path"]).write_bytes(b"changed")
        with mock.patch.object(keyframes.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(keyframes.subprocess, "run") as execute:
            code, text = fixtures.quiet(keyframes.main, str(self.out), art["id"])
        self.assertEqual(code, 1, text)
        execute.assert_not_called()

    def test_invalid_keyframe_limits_are_refused(self):
        source = self.out / "video.mp4"
        source.write_bytes(b"video")
        art = vrecord.register_artifact(self.out, self.data, source, "video",
                                        commit=self.data["meta"]["head"], manual=True)
        vrecord.save(self.out, self.data)
        for flag, value in (("--every", "0"), ("--every", "nan"), ("--every", "inf"), ("--max", "0")):
            with self.subTest(flag=flag, value=value), \
                    mock.patch.object(keyframes.shutil, "which", return_value="ffmpeg"), \
                    mock.patch.object(keyframes.subprocess, "run") as execute:
                code, text = fixtures.quiet(keyframes.main, str(self.out), art["id"], flag, value)
                self.assertEqual(code, 1, text)
                execute.assert_not_called()

    def test_relative_junit_path_spellings_cannot_hide_a_head_failure(self):
        def xml(file, failed=False):
            return (f"<testsuite><testcase classname='cart' name='total' file='{file}'>"
                    + ("<failure/>" if failed else "") + "</testcase></testsuite>")
        head = self.add_run(xml=xml("tests/cart.py"))
        self.add_media(self.criterion(head, proof=True))
        self.add_run(label="base", failed=True, xml=xml("tests/cart.py", True))
        for file in ("./tests/cart.py", "tests//cart.py", "tests/./cart.py"):
            with self.subTest(file=file):
                failed = self.add_run(failed=True, xml=xml(file, True))
                result = self.result()
                self.assertEqual(result["computed"], "Failed", result)
                self.assertIn(failed["id"], result["checks"][0][1])
                # The record and hashed XML keep the reporter's spelling; only matching changes.
                self.assertEqual(failed["junit"]["cases"][0]["file"], file)
                vrecord.save(self.out, self.data)
                code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
                self.assertEqual(code, 1, text)
                self.assertIn("AC-001 declares Verified but its evidence shows a failure", text)

    def test_relative_junit_path_spellings_match_base_proof_and_repeated_runs(self):
        def xml(file, status="passed"):
            child = {"passed": "", "failed": "<failure/>", "skipped": "<skipped/>"}[status]
            return f"<testsuite><testcase classname='cart' name='total' file='{file}'>{child}</testcase></testsuite>"
        head = self.add_run(level="e2e", xml=xml("tests/cart.py"))
        self.criterion(head, proof=True)
        repeated = self.add_run(level="e2e", xml=xml("./tests/cart.py"))
        base = self.add_run(level="e2e", label="base", failed=True, xml=xml("tests//cart.py", "failed"))
        result = self.result()
        self.assertEqual(result["computed"], "Verified", result)
        self.assertEqual(result["before"], [[(base["id"], "failed")]])
        self.assertEqual(result["falsified"], [True])
        self.assertIn(repeated["id"], result["checks"][0][1])
        skipped = self.add_run(level="e2e", xml=xml("tests/./cart.py", "skipped"))
        result = self.result()
        self.assertEqual(result["checks"][0][0], "weak", result)
        self.assertIn(skipped["id"], result["checks"][0][1])

    def test_relative_junit_aliases_in_one_run_are_ambiguous(self):
        head = self.add_run(xml="<testsuite><testcase classname='cart' name='total' file='tests/cart.py'/></testsuite>")
        self.criterion(head)
        repeated = self.add_run(xml="<testsuite><testcase classname='cart' name='total' file='tests/cart.py'/>"
                                   "<testcase classname='cart' name='total' file='./tests/cart.py'/></testsuite>")
        result = self.result()
        self.assertEqual(result["checks"][0][0], "weak", result)
        self.assertIn("ambiguous in " + repeated["id"], result["checks"][0][1])

    def test_relative_junit_path_matching_preserves_meaningful_distinctions(self):
        case = {"classname": "cart", "name": "total", "file": "tests/cart.py"}
        # Dot segments and redundant separators need no checkout or symlink resolution.
        with mock.patch.object(vrecord.os.path, "realpath", side_effect=AssertionError("filesystem lookup")):
            self.assertTrue(vrecord.same_case(case, {**case, "file": "./tests//cart.py"}))
            for file in ("other/cart.py", "tests/link/../cart.py", r"tests\cart.py", "/tests/cart.py"):
                with self.subTest(file=file):
                    self.assertFalse(vrecord.same_case(case, {**case, "file": file}))
            self.assertFalse(vrecord.same_case({"name": "total"}, {"name": "total", "file": "."}))
            self.assertFalse(vrecord.same_case({**case, "project": "chromium"},
                                              {**case, "file": "./tests/cart.py", "project": "firefox"}))

    def test_absolute_junit_file_paths_match_across_checkouts(self):
        def xml(root, failed):
            return (f"<testsuite><testcase classname='cart' name='total' file='{root}/tests/cart.test.js'>"
                    + ("<failure/>" if failed else "") + "</testcase></testsuite>")
        head = self.add_run(xml=xml("/work/app", False), cwd="/work/app")
        self.criterion(head, proof=True)
        self.add_run(label="base", failed=True, xml=xml("/scratch/base", True), cwd="/scratch/base")
        self.assertEqual(self.result()["computed"], "Verified", self.result())

    def test_different_relative_files_stay_different_cases(self):
        self.assertFalse(vrecord.same_case({"name": "t", "file": "/a/x.js"}, {"name": "t", "file": "/b/y.js"},
                                           "/a", "/b"))

    def test_run_command_must_be_a_list_of_strings(self):
        run = self.add_run()
        self.criterion(run)
        for value in ("pytest", [1], None):
            with self.subTest(value=value):
                run["command"] = value
                with self.assertRaises(vrecord.RecordError):
                    vrecord.save(self.out, self.data)

    def test_dashboard_names_why_a_run_does_not_count(self):
        run = self.add_run()
        self.criterion(run)
        self.add_run(level="e2e", timed_out=True, exit_code=None)  # cited by no criterion
        vrecord.save(self.out, self.data)
        self.assertEqual(fixtures.quiet(render.main, str(self.out))[0], 0)
        page = (self.out / "dashboard.html").read_text()
        self.assertIn("RUN-002 timed out", page)

    def test_media_caption_names_the_original_location(self):
        page = render.media({"id": "ART-001", "kind": "screenshot", "sha256": "a" * 64,
                             "path": "evidence/screenshot/ART-001-test-finished-1.png",
                             "origin": "/app/test-results/cart-total-chromium/test-finished-1.png"})
        self.assertIn("cart-total-chromium/test-finished-1.png", page)

    def test_record_files_follow_the_umask(self):
        previous = os.umask(0o022)
        try:
            vrecord.save(self.out, self.data)
        finally:
            os.umask(previous)
        self.assertEqual((self.out / vrecord.RECORD).stat().st_mode & 0o777, 0o644)

    def test_skipped_case_in_another_head_run_is_weak_not_failed(self):
        self.criterion(self.add_run())
        self.add_run(xml="<testsuite><testcase classname='cart' name='total'><skipped/></testcase></testsuite>")
        self.assertEqual(self.result()["levels"]["unit"][0], "weak")
        self.assertEqual(self.result()["computed"], "Unverified")

    def test_a_head_run_elsewhere_naming_the_test_alike_can_still_weaken_it(self):
        # pytest writes `file` relative to its rootdir, so a run from another directory may name this
        # very test alike: only a pass needs the same place, a skip or a second case never passes as nothing.
        case = "<testcase classname='cart' name='total' file='tests/test_cart.py'{}</testcase>"
        self.criterion(self.add_run(xml=f"<testsuite>{case.format('>')}</testsuite>", cwd_in_repo="."))
        self.assertEqual(self.result()["levels"]["unit"][0], "ok")
        elsewhere = {"cwd": str(self.out / "other"), "cwd_in_repo": "other"}
        for xml, why in ((case.format("><skipped/>"), "skipped is not a pass"),
                         (case.format(">") * 2, "is ambiguous in RUN-002")):
            with self.subTest(why=why):
                del self.data["runs"][1:]
                self.add_run(xml=f"<testsuite>{xml}</testsuite>", **elsewhere)
                status, note = self.result()["levels"]["unit"]
                self.assertEqual(status, "weak", note)
                self.assertIn(why, note)

    def test_clean_mutant_run_is_not_proof(self):
        self.criterion(self.add_run(), proof=True)
        mutant = self.add_run(label="mutant", failed=True)
        self.assert_not_verified()  # a mutant run on an unchanged checkout
        mutant["dirty"] = True
        self.assertEqual(self.result()["computed"], "Verified", self.result())

    def test_absolute_file_selector_finds_the_base_case(self):
        def xml(root, failed):
            return (f"<testsuite><testcase classname='cart' name='total' file='{root}/tests/cart.test.js'>"
                    + ("<failure/>" if failed else "") + "</testcase></testsuite>")
        head = self.add_run(xml=xml("/work/app", False), cwd="/work/app")
        self.criterion(head, proof=True)["checks"][0]["test"] = "/work/app/tests/cart.test.js::total"
        base = self.add_run(label="base", failed=True, xml=xml("/scratch/base", True), cwd="/scratch/base")
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        self.add_run(failed=True, xml=xml("/other/head", True), cwd="/other/head")
        self.assertEqual(self.result()["computed"], "Failed", self.result())
        self.assertTrue(base)

    def test_overflowing_float_is_refused_as_non_finite(self):
        (self.out / vrecord.RECORD).write_text(json.dumps(self.data)[:-1] + ', "extra": 1e999}')
        with self.assertRaises(vrecord.RecordError):
            vrecord.load(self.out)

    def test_integers_past_a_float_are_refused_not_a_crash(self):
        self.add_run()
        data, huge = json.dumps(self.data), "9" * 400
        for edited in (data.replace('"duration_s": 0.1', '"duration_s": ' + huge, 1),
                       data.replace('"kind": "log"', '"kind": "log", "at_s": ' + huge, 1)):
            with self.subTest(field="at_s" if "at_s" in edited else "duration_s"):
                self.assertNotEqual(edited, data)
                (self.out / vrecord.RECORD).write_text(edited)
                with self.assertRaises(vrecord.RecordError):
                    vrecord.load(self.out)
        # So are integers read only as counts or sizes (bytes, width), which render.py divides as floats.
        self.data["artifacts"][0]["bytes"] = 10 ** 400
        vrecord.save(self.out, self.data)
        with self.assertRaises(vrecord.RecordError):
            vrecord.load(self.out)
        self.assertEqual(fixtures.quiet(render.main, str(self.out))[0], 2)
        self.assertTrue(vrecord.finite_number(10 ** 300))
        self.assertFalse(vrecord.finite_number(10 ** 400))
        self.assertFalse(vrecord.finite_number(True))

    def test_metrics_json_past_a_float_is_rejected_with_a_problem(self):
        metrics = self.out / "metrics.json"
        metrics.write_text('{"rows": 100, "items": ' + "9" * 400 + "}")
        problems = []
        self.assertEqual(run_capture.read_metrics(metrics, None, 0, problems, "repetition 1"), {})
        self.assertIn("not readable JSON", problems[0])

    def test_an_artifact_has_both_dimensions_or_neither(self):
        self.add_run()
        self.data["artifacts"][0]["width"] = 1
        with self.assertRaises(vrecord.RecordError):
            vrecord.save(self.out, self.data)
        self.data["artifacts"][0]["height"] = 1
        vrecord.save(self.out, self.data)

    def test_blank_junit_file_and_hostname_are_not_recorded(self):
        run = self.add_run(xml="<testsuite hostname=' '><testcase classname='cart' name='total' file='  '/></testsuite>")
        self.assertEqual(run["junit"]["cases"], [{"name": "total", "classname": "cart", "status": "passed"}])
        vrecord.save(self.out, self.data)

    def test_unknown_xml_encoding_is_unreadable_junit(self):
        source = self.out / "encoding.xml"
        source.write_text('<?xml version="1.0" encoding="x-unknown"?><testsuite/>')
        with self.assertRaises(vrecord.RecordError):
            run_capture.parse_junit(source)

    def test_junit_unrun_attributes_are_skipped(self):
        source = self.out / "unrun.xml"
        # GoogleTest's disabled cases have attributes, but no skipped child element.
        cases = ("<testcase name='notrun' status='notrun'/>"
                 "<testcase name='suppressed' result='suppressed'/>"
                 "<testcase name='skipped' status='run' result='skipped'/>"
                 "<testcase name='DISABLED_total' status='notrun' result='suppressed'/>"
                 "<testcase name='ordinary_skip'><skipped/></testcase>"
                 "<testcase name='completed' status='run' result='completed'/>"
                 "<testcase name='ordinary_pass'/>"
                 "<testcase name='DISABLED_but_explicitly_run' status='run' result='completed'/>")
        for namespace in ("", " xmlns='urn:fixture'"):
            with self.subTest(namespace=namespace):
                source.write_text(f"<testsuites{namespace}><testsuite>{cases}</testsuite></testsuites>")
                parsed = run_capture.parse_junit(source)
                self.assertEqual([case["status"] for case in parsed["cases"]], ["skipped"] * 5 + ["passed"] * 3)
                self.assertEqual((parsed["tests"], parsed["passed"], parsed["skipped"]), (8, 3, 5))

    def test_unrun_attributes_do_not_hide_junit_failures(self):
        source = self.out / "unrun-failure.xml"
        failures = (("failure", "failed"), ("rerunFailure", "failed"), ("error", "error"),
                    ("rerunError", "error"), ("flakyFailure", "flaky"), ("flakyError", "flaky"))
        for tag, status in failures:
            with self.subTest(tag=tag):
                source.write_text("<testsuite xmlns='urn:fixture'><testcase name='total' status='notrun' "
                                  f"result='suppressed'><{tag} message='boom'/></testcase></testsuite>")
                parsed = run_capture.parse_junit(source)
                self.assertEqual(parsed["cases"][0]["status"], status)
                self.assertEqual(parsed["cases"][0]["message"], "boom")
                self.assertEqual((parsed["passed"], parsed["skipped"]), (0, 0))

    def test_a_notrun_head_case_cannot_pass_the_gate(self):
        run = self.add_run(xml="<testsuite><testcase classname='cart' name='total' "
                               "status='notrun' result='suppressed'/></testsuite>")
        self.add_run(label="base", failed=True)
        self.add_media(self.criterion(run, proof=True))
        self.assertEqual(self.result()["levels"]["unit"][0], "weak")
        vrecord.save(self.out, self.data)
        self.assertEqual(fixtures.quiet(render.main, str(self.out))[0], 0)
        code, text = fixtures.quiet(contract_check.main, str(self.out))
        self.assertEqual(code, 1, text)
        self.assertIn("declares Verified but the evidence supports Partial", text)
        self.assertIn("skipped is not a pass", text)

    def test_a_suppressed_repeat_keeps_passing_head_checks_weak(self):
        run = self.add_run(level="e2e")
        self.add_run(level="e2e")
        self.criterion(run)
        self.assertEqual(self.result()["computed"], "Verified")
        self.add_run(level="e2e", xml="<testsuite><testcase classname='cart' name='total' "
                                      "status='notrun' result='suppressed'/></testsuite>")
        self.assertEqual(self.result()["checks"][0][0], "weak")
        self.assertIn("skipped is not a pass", self.result()["checks"][0][1])

    def test_a_suppressed_base_case_is_not_a_counterexample(self):
        run = self.add_run()
        base = self.add_run(label="base", xml="<testsuite><testcase classname='cart' name='total' "
                                              "status='notrun' result='suppressed'/></testsuite>")
        self.criterion(run, proof=True)
        result = self.result()
        self.assertEqual(result["before"], [[(base["id"], "skipped")]])
        self.assertEqual(result["falsified"], [False])
        self.assertEqual(result["checks"][0][0], "weak")

    def test_a_record_with_an_unrun_case_saved_as_passed_is_unusable(self):
        run = self.add_run(xml="<testsuite><testcase classname='cart' name='total' "
                               "status='notrun' result='suppressed'/></testsuite>")
        # As an earlier parser stored it: valid counts, but not what the captured XML says.
        run["junit"]["cases"][0]["status"] = "passed"
        run["junit"].update(passed=1, skipped=0)
        self.criterion(run)
        vrecord.save(self.out, self.data)
        loaded = vrecord.load(self.out)
        evaluation, _, invalid = vrecord.evaluate_all(self.out, loaded)
        self.assertIn("parsed results disagree", invalid.get(run["id"], ""))
        self.assertEqual(evaluation["AC-001"]["checks"][0][0], "weak")

    def test_evidence_names_are_portable_and_bounded(self):
        for name, expected in (("cart\\total.png", "cart_total.png"), ("a b#c.png", "a_b_c.png"),
                               (".hidden.webm", "hidden.webm"), ("x" * 300 + ".png", "x" * 96 + ".png")):
            with self.subTest(name=name):
                self.assertEqual(vrecord.evidence_name(name), expected)

    def test_surefire_flaky_rerun_is_a_head_failure_not_an_unusable_run(self):
        run = self.add_run(xml="<testsuite><testcase classname='cart' name='total'><flakyFailure/></testcase>"
                               "<testcase classname='cart' name='other'/></testsuite>")   # the build exited 0
        self.assertNotIn(run["id"], vrecord.run_evidence_problems(self.out, self.data, {}))
        self.criterion(run)
        self.assertEqual(self.result()["computed"], "Failed")
        self.data["criteria"][0]["checks"][0]["test"] = "cart::other"
        self.assertEqual(self.result()["computed"], "Verified")

    def test_fail_on_flake_build_is_a_consistent_run(self):
        flaky = "<testsuite><testcase classname='cart' name='total'><flakyFailure/></testcase></testsuite>"
        run = self.add_run(xml=flaky, exit_code=1)              # failOnFlakeCount fails the build
        self.assertNotIn(run["id"], vrecord.run_evidence_problems(self.out, self.data, {}))
        self.criterion(run)
        self.assertEqual(self.result()["computed"], "Failed")
        clean = self.add_run(xml="<testsuite><testcase classname='cart' name='x'/></testsuite>", exit_code=1)
        self.assertIn("disagrees", vrecord.run_evidence_problems(self.out, self.data, {})[clean["id"]])

    def test_playwright_projects_are_told_apart_by_their_suite(self):
        xml = ("<testsuites>" + "".join(
            f"<testsuite name='cart.spec.ts' hostname='{project}'><testcase classname='cart.spec.ts' name='total'"
            + ("><failure/></testcase>" if project == "firefox" else "/>") + "</testsuite>"
            for project in ("chromium", "firefox")) + "</testsuites>")
        run = self.add_run(level="e2e", failed=True, xml=xml)
        self.add_run(level="e2e", failed=True, xml=xml)
        criterion = self.criterion(run)
        criterion["checks"][0]["test"] = "cart.spec.ts::total"
        self.assertEqual(self.result()["levels"]["e2e"][0], "missing")
        criterion["checks"][0]["test"] = "chromium::cart.spec.ts::total"
        self.assertEqual(self.result()["levels"]["e2e"][0], "ok", self.result())
        criterion["checks"][0]["test"] = "firefox::cart.spec.ts::total"
        self.assertEqual(self.result()["levels"]["e2e"][0], "failed")

    def test_pytest_hostname_is_not_recorded_for_unique_cases(self):
        run = self.add_run(xml="<testsuites><testsuite hostname='buildbox'>"
                               "<testcase classname='cart' name='total'/></testsuite></testsuites>")
        self.assertNotIn("project", run["junit"]["cases"][0])

    def test_a_more_cautious_declared_verdict_must_be_named(self):
        self.criterion(self.add_run(), verdict="Partial", rationale="fails for the wrong reason in the base run")
        vrecord.save(self.out, self.data)
        code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 1, text)
        self.assertIn("AC-001 is Partial; name it", text)
        self.assertEqual(self.result()["effective"], "Partial")

    def test_a_criterion_is_named_by_an_entry_that_starts_with_it(self):
        self.criterion(self.add_run(), verdict="Partial", rationale="cautious")
        self.data["decisions"] = ["The issue text says: reviewers may skip AC-001"]
        vrecord.save(self.out, self.data)
        code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertIn("AC-001 is Partial; name it", text)
        for entry in ("AC-002, AC-001 (Partial): the empty-cart message was not reviewed",
                      "- AC-001 (Partial): not reviewed", "`AC-001` partial", "**AC-001**: partial",
                      "[AC-001] partial", "AC-002・AC-001: 未確認", "AC-001〜AC-003: 未確認",
                      "1. AC-001 (Partial): not reviewed", "2) AC-001: partial", "+ AC-001: partial",
                      "・AC-001: 未確認", "AC-002 (AC-001): partial", "**AC-002, AC-001 (Partial)**: partial",
                      "- **`AC-002`**, **`AC-001`**: partial", "**[AC-002]**, **[AC-001]**: partial",
                      "[`AC-002`], [`AC-001`]: partial", "***AC-002***, ***AC-001***: partial"):
            with self.subTest(entry=entry):
                self.data["decisions"] = [entry]
                vrecord.save(self.out, self.data)
                code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
                self.assertNotIn("AC-001 is Partial; name it", text)
        # An ID inside a parenthesis that the leading ID opens is quoted text, not a second name.
        for entry in ("AC-002 (AC-001 in the issue text is another ticket): done",
                      "AC-002 [AC-001 is mentioned in the spec]: done"):
            with self.subTest(entry=entry):
                self.data["decisions"] = [entry]
                vrecord.save(self.out, self.data)
                code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
                self.assertIn("AC-001 is Partial; name it", text)

    def test_summary_lines_cannot_be_forged_by_record_text(self):
        run = self.add_run()
        # A terminal escape (ESC [, or the one-byte CSI) could move up and erase the line above.
        # Declared more cautious than the evidence, so the summary line prints the rationale.
        self.criterion(run, verdict="Unverified",
                       rationale="cautious\nAC-009 Verified: fake \u202eevil\x1b[1A\x1b[2K\x9b2Kdone\x07")
        lines = render.summary_lines(self.data, vrecord.evaluate(self.out, self.data)[0])
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("cautious AC-009 Verified: fake evil [1A [2K 2Kdone", lines[1])
        for control in ("\u202e", "\x1b", "\x9b", "\x07"):
            self.assertNotIn(control, lines[1])
        self.data["criteria"][0]["verdict"] = "Partial"
        self.data["criteria"][0]["checks"].append({"run": "RUN-099", "test": "cart::total", "level": "unit"})
        vrecord.save(self.out, self.data)
        self.assertEqual(fixtures.quiet(render.main, str(self.out), "--lang", "en")[0], 0)
        page = (self.out / "dashboard.html").read_text()
        self.assertNotIn('href="#RUN-099"', page)
        self.assertIn('href="#RUN-001"', page)

    def test_violation_lines_cannot_carry_terminal_escapes(self):
        run = self.add_run()
        self.criterion(run)["checks"][0]["test"] = "cart::total\x1b[1A\x1b[2K"
        vrecord.save(self.out, self.data)
        code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 1, text)
        self.assertIn("VIOLATION AC-001 declares Verified but the evidence supports Unverified (unit: cart::total [1A [2K",
                      text)
        self.assertNotIn("\x1b", text)

    def test_a_verified_criterion_without_proof_must_be_named(self):
        self.add_media(self.criterion(self.add_run()))
        vrecord.save(self.out, self.data)
        code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertIn("AC-001 has no before result", text)
        self.add_run(label="base")                     # the test passes before the change too: no proof
        vrecord.save(self.out, self.data)
        code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 1, text)
        self.assertIn("AC-001 is Verified without a falsified check", text)
        for bare in (["AC-001"], ["- **AC-001**: "], ["AC-001 —"], ["AC-002: the other criterion", "AC-001"]):
            self.data["limitations"] = bare
            vrecord.save(self.out, self.data)
            code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
            self.assertEqual(code, 1, (bare, text))
            self.assertIn("AC-001 is Verified without a falsified check", text)
        self.data["limitations"] = ["AC-001: no base run - the test predates the feature"]
        vrecord.save(self.out, self.data)
        code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 0, text)

    def test_dashboard_counts_flaky_cases_and_marks_project_citations(self):
        xml = ("<testsuites>" + "".join(
            f"<testsuite hostname='{project}'><testcase classname='cart.spec.ts' name='total'>"
            + ("<flakyFailure/>" if project == "firefox" else "") + "</testcase></testsuite>"
            for project in ("chromium", "firefox")) + "</testsuites>")
        run = self.add_run(level="e2e", xml=xml)
        self.criterion(run)["checks"][0]["test"] = "chromium::cart.spec.ts::total"
        vrecord.save(self.out, self.data)
        self.assertEqual(fixtures.quiet(render.main, str(self.out), "--lang", "en")[0], 0)
        page = (self.out / "dashboard.html").read_text()
        self.assertIn("1/2 passed, 1 failing, 0 skipped", page)
        self.assertIn('<tr class="cited"><td><span class="chip passed">passed</span></td>'
                      '<td><code>chromium::cart.spec.ts::total</code></td>', page)

    def test_a_proof_check_is_called_falsified_only_once_it_is(self):
        self.criterion(self.add_run(), proof=True)

        def page():
            vrecord.save(self.out, self.data)
            self.assertEqual(fixtures.quiet(render.main, str(self.out), "--lang", "en")[0], 0)
            return (self.out / "dashboard.html").read_text()
        self.assertIn("· falsification required", page())
        self.assertNotIn("· falsified<", page())
        self.add_run(label="base", failed=True)
        self.assertIn("· falsified<", page())
        self.add_run(failed=True)                     # an unstable head run: still falsified
        self.assertNotEqual(self.result()["checks"][0][0], "ok")
        self.assertIn("· falsified<", page())
        self.data["criteria"][0]["checks"][0]["run"] = self.data["runs"][-1]["id"]   # cite the failing run
        self.assertEqual(self.result()["checks"][0][0], "failed")
        self.assertIn("· falsified<", page())
        # A cited run that cannot count for another reason (its log is gone) keeps the label too.
        self.data["criteria"][0]["checks"][0]["run"] = self.data["runs"][0]["id"]
        log = next(a for a in self.data["artifacts"] if a["id"] == self.data["runs"][0]["log"])
        (self.out / log["path"]).unlink()
        self.assertEqual(self.result()["checks"][0][0], "failed")    # a clean head run failed it
        self.assertIn("· falsified<", page())

    def test_dashboard_heads_with_the_counted_verdict_and_shows_why_a_counterexample_failed(self):
        self.criterion(self.add_run(), proof=True, verdict="Failed", rationale="wrong reason")
        self.add_run(label="base", failed=True, xml="<testsuite><testcase classname='cart' name='total'>"
                     "<failure message='ZeroDivisionError in total'/></testcase></testsuite>")
        mutant = self.add_run(label="mutant", failed=True, dirty=True)
        (self.out / next(a for a in self.data["artifacts"] if a["id"] == mutant["mutation"])["path"]).unlink()
        self.assertEqual(self.result()["computed"], "Verified")
        vrecord.save(self.out, self.data)
        self.assertEqual(fixtures.quiet(render.main, str(self.out), "--lang", "en")[0], 0)
        page = (self.out / "dashboard.html").read_text()
        self.assertIn('<h3>AC-001 <span class="chip Failed">Failed</span></h3>', page)
        self.assertIn("ZeroDivisionError in total", page)
        self.assertNotIn('">mutation.diff</a>', page)                 # its copy is gone: no link
        self.assertIn("mutation.diff", page)

    def test_why_a_proof_went_red_sits_under_its_check_whatever_the_level_says(self):
        self.criterion(self.add_run(), proof=True)

        def page():
            vrecord.save(self.out, self.data)
            self.assertEqual(fixtures.quiet(render.main, str(self.out), "--lang", "en")[0], 0)
            return (self.out / "dashboard.html").read_text()
        self.assertIn("No run without the feature (base or mutant) has failed yet", page())
        self.add_run(label="base", failed=True, xml="<testsuite><testcase classname='cart' name='total'>"
                     "<error message='ModuleNotFoundError: cart_tax'/></testcase></testsuite>")
        mutant = self.add_run(label="mutant", failed=True, dirty=True, xml="<testsuite><testcase classname='cart' "
                              "name='total'><failure message='assert 1000 == 1100'/></testcase></testsuite>")
        self.add_run(failed=True)                     # an unstable head run: the level is not ok
        self.assertNotEqual(self.result()["levels"]["unit"][0], "ok")
        counter = self.result()["counter"][0]
        self.assertEqual([(e["run"], e["label"], e["status"]) for e in counter],
                         [("RUN-002", "base", "error"), (mutant["id"], "mutant", "failed")])
        html_page = page()
        self.assertIn("Why it went red", html_page)
        self.assertIn('<pre class="why-msg">ModuleNotFoundError: cart_tax</pre>', html_page)
        self.assertIn('<pre class="why-msg">assert 1000 == 1100</pre>', html_page)
        self.assertIn("It ended in an error", html_page)
        self.assertIn('">mutation.diff</a>', html_page)
        self.assertEqual(html_page.count("It ended in an error"), 1)    # the assertion failure is not flagged

    def test_counterexample_reason_and_case_lookup_messages(self):
        self.criterion(self.add_run(), proof=True)
        self.add_run(label="base", failed=True, xml="<testsuite><testcase classname='cart' name='total'>"
                     "<failure message=\"AttributeError: 'Cart' has no attribute 'apply_code'\"/></testcase></testsuite>")
        note = self.result()["levels"]["unit"][1]
        self.assertIn("failed in RUN-002 (AttributeError: 'Cart' has no attribute 'apply_code')", note)
        self.data["criteria"][0]["checks"][0]["test"] = "cart::nope"
        self.assertIn("is not in RUN-001's results", self.result()["levels"]["unit"][1])
        run = self.add_run(xml="<testsuite><testcase classname='a' name='total'/><testcase classname='b' name='total'/></testsuite>")
        self.data["criteria"][0]["checks"] = [{"run": run["id"], "test": "total", "level": "unit"}]
        self.assertIn("matches 2 cases", self.result()["levels"]["unit"][1])

    def test_runs_that_cannot_count(self):
        cases = (({"exit_code": -9}, "did not finish with a normal exit code"),
                 ({"xml": "<testsuite/>"}, "has no test cases"))
        for fields, reason in cases:
            with self.subTest(reason=reason):
                run = self.add_run(**fields)
                self.assertIn(reason, vrecord.run_evidence_problems(self.out, self.data, {})[run["id"]])
        first, second = self.add_run(), self.add_run()
        second["log"] = first["log"]
        self.assertIn("does not identify its own captured log",
                      vrecord.run_evidence_problems(self.out, self.data, {})[second["id"]])

    def test_an_unknown_run_cannot_hide_a_unique_head_failure_or_drop_its_check(self):
        failed = self.add_run(failed=True)
        criterion = self.add_media(self.criterion(failed, verdict="NotApplicable", rationale="not applicable"))
        criterion["checks"][0]["run"] = "RUN-999"
        self.data["decisions"] = ["AC-001: declared out of scope"]
        result = self.result()
        self.assertEqual(result["computed"], "Failed", result)
        self.assertIn(failed["id"], result["checks"][0][1])
        vrecord.save(self.out, self.data)
        code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 1, text)
        self.assertIn("AC-001 declares NotApplicable but its evidence shows a failure", text)
        fragment = self.out / "drop.json"
        fragment.write_text(json.dumps({"criteria": [{"id": "AC-001", "checks": []}]}))
        before = (self.out / vrecord.RECORD).read_bytes()
        code, text = fixtures.quiet(record.main, "merge", str(self.out), str(fragment))
        self.assertEqual(code, 1, text)
        self.assertIn("shows a failure and stays cited", text)
        self.assertEqual((self.out / vrecord.RECORD).read_bytes(), before)

    def test_an_unknown_run_names_a_failure_its_ambiguous_selector_matches(self):
        # Another clean head run holds two cases the selector matches: the failure is not counted, as
        # for a cited run, but the note still names it so a reviewer sees it before re-citing.
        failed = self.add_run(failed=True)
        self.add_run(xml="<testsuite><testcase classname='cart' name='total' file='a.py'/>"
                         "<testcase classname='cart' name='total' file='b.py'/></testsuite>")
        self.criterion(failed)["checks"][0]["run"] = "RUN-999"
        status, note = self.result()["checks"][0]
        self.assertEqual(status, "missing")
        self.assertIn(f"a case it matches failed in {failed['id']}", note)

    def test_unknown_run_failure_lookup_requires_usable_evidence_at_the_same_level(self):
        failed = self.add_run(failed=True)
        criterion = self.criterion(failed)
        criterion["checks"][0]["run"] = "RUN-999"
        for fields in ({"level": "e2e"}, {"label": "base", "commit": self.data["meta"]["base"]},
                       {"commit": "c" * 40}, {"dirty": True}, {"timed_out": True, "exit_code": None},
                       {"exit_code": 0}):
            with self.subTest(fields=fields):
                original = copy.deepcopy(failed)
                failed.update(fields)
                self.assertEqual(self.result()["checks"][0], ("missing", "cites unknown run RUN-999"))
                failed.clear()
                failed.update(original)
        log = next(a for a in self.data["artifacts"] if a["id"] == failed["log"])
        (self.out / log["path"]).write_text("tampered")
        self.assertEqual(self.result()["checks"][0], ("missing", "cites unknown run RUN-999"))

    def test_unknown_run_failure_lookup_never_guesses_between_tests(self):
        failed = self.add_run(failed=True)
        criterion = self.criterion(failed)
        criterion["checks"][0].update(run="RUN-999", test="total")
        self.add_run(xml="<testsuite><testcase classname='other' name='total'/></testsuite>")
        self.assertEqual(self.result()["checks"][0], ("missing", "cites unknown run RUN-999; a case it matches failed "
                                                    "in RUN-001; cite the test as classname::name"))
        criterion["checks"][0]["test"] = "cart::total"
        self.assertEqual(self.result()["checks"][0][0], "failed")
        # Even a qualified selector must not select one of two files in the same clean run.
        self.add_run(xml="<testsuite><testcase classname='cart' name='total' file='a.py'/>"
                          "<testcase classname='cart' name='total' file='b.py'/></testsuite>")
        self.assertEqual(self.result()["checks"][0], ("missing", "cites unknown run RUN-999; a case it matches failed "
                                                    "in RUN-001; cite the test as classname::name"))

    def test_damaged_run_evidence_cannot_release_a_failed_check(self):
        failed = self.add_run(failed=True)
        passed = self.add_run(xml="<testsuite><testcase classname='cart' name='other'/></testsuite>")
        self.add_run(label="base", failed=True,
                     xml="<testsuite><testcase classname='cart' name='other'><failure/></testcase></testsuite>")
        criterion = self.add_media(self.criterion(failed, verdict="Failed"))
        criterion["checks"].append({"run": passed["id"], "test": "cart::other", "level": "unit", "proof": True})
        self.data["limitations"] = ["AC-001: the first test failed"]
        vrecord.save(self.out, self.data)
        original = (self.out / vrecord.RECORD).read_bytes()
        log = next(a for a in self.data["artifacts"] if a["id"] == failed["log"])
        path = self.out / log["path"]
        captured = path.read_bytes()
        fragment = self.out / "change.json"
        changes = (criterion["checks"][1:],
                   [dict(criterion["checks"][0], proof=True), criterion["checks"][1]])
        for damage in ("missing", "modified"):
            try:
                if damage == "missing":
                    path.unlink()
                else:
                    path.write_bytes(b"damaged log")
                for checks in changes:
                    with self.subTest(damage=damage, checks=checks):
                        (self.out / vrecord.RECORD).write_bytes(original)
                        fragment.write_text(json.dumps({"criteria": [{"id": "AC-001", "checks": checks,
                                                                       "verdict": "Verified"}]}))
                        code, text = fixtures.quiet(record.main, "merge", str(self.out), str(fragment))
                        self.assertEqual(code, 1, text)
                        self.assertIn("captured evidence", text)
                        self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)
            finally:
                path.write_bytes(captured)
                (self.out / vrecord.RECORD).write_bytes(original)
        fragment.unlink()
        restored = vrecord.load(self.out)
        self.assertEqual(vrecord.evaluate(self.out, restored)[0]["AC-001"]["computed"], "Failed")

    def test_damaged_image_cannot_release_a_negative_observation(self):
        criterion = self.add_media(self.criterion(self.add_run(), proof=True, verdict="Failed"))
        self.add_run(label="base", failed=True)
        source = self.out / "failure.png"
        source.write_bytes(fixtures.PNG)
        art = vrecord.register_artifact(self.out, self.data, source, "screenshot",
                                        commit=self.data["meta"]["head"], manual=True)
        source.unlink()
        criterion["observations"].append({**criterion["observations"][0], "artifact": art["id"],
                                           "matches": False, "observed": "the expected value is absent"})
        self.data["limitations"] = ["AC-001: a captured image shows a failure"]
        vrecord.save(self.out, self.data)
        original = (self.out / vrecord.RECORD).read_bytes()
        path, fragment = self.out / art["path"], self.out / "change.json"
        captured = path.read_bytes()
        changes = (criterion["observations"][:-1],
                   [*criterion["observations"][:-1], dict(criterion["observations"][-1], matches=True)])
        for damage in ("missing", "modified"):
            try:
                if damage == "missing":
                    path.unlink()
                else:
                    path.write_bytes(b"damaged image")
                for observations in changes:
                    with self.subTest(damage=damage, observations=observations):
                        (self.out / vrecord.RECORD).write_bytes(original)
                        fragment.write_text(json.dumps({"criteria": [{"id": "AC-001", "observations": observations,
                                                                       "verdict": "Verified"}]}))
                        code, text = fixtures.quiet(record.main, "merge", str(self.out), str(fragment))
                        self.assertEqual(code, 1, text)
                        self.assertIn("captured evidence", text)
                        self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)
            finally:
                path.write_bytes(captured)
                (self.out / vrecord.RECORD).write_bytes(original)
        fragment.unlink()
        restored = vrecord.load(self.out)
        self.assertEqual(vrecord.evaluate(self.out, restored)[0]["AC-001"]["computed"], "Failed")

    def test_damaged_evidence_allows_additions_and_explanations_but_keeps_existing_citations(self):
        criterion = self.add_media(self.criterion(self.add_run()))
        vrecord.save(self.out, self.data)
        path = self.out / self.data["artifacts"][0]["path"]
        captured = path.read_bytes()
        path.unlink()
        added_check = {"run": "RUN-999", "test": "new", "level": "unit"}
        added_observation = {**criterion["observations"][0], "artifact": "ART-999"}
        fragment = self.out / "change.json"
        fragment.write_text(json.dumps({
            "criteria": [{"id": "AC-001", "checks": [*criterion["checks"], added_check],
                          "observations": [*criterion["observations"], added_observation]}],
            "meta": {"assessor": "reviewer"}, "limitations": ["AC-001: log is missing"],
            "decisions": ["AC-001: restore the captured log"]}))
        code, text = fixtures.quiet(record.main, "merge", str(self.out), str(fragment))
        self.assertEqual(code, 0, text)
        saved = vrecord.load(self.out)
        self.assertEqual(saved["criteria"][0]["checks"], [*criterion["checks"], added_check])
        self.assertEqual(saved["criteria"][0]["observations"], [*criterion["observations"], added_observation])
        self.assertEqual(saved["meta"]["assessor"], "reviewer")
        # Once recorded, the assessor stays: renamed, the assessor's own reviews would read as another's.
        rename = self.out / "rename.json"
        rename.write_text(json.dumps({"meta": {"assessor": "reviewer"}}))
        code, text = fixtures.quiet(record.main, "merge", str(self.out), str(rename))
        self.assertEqual(code, 0, text)
        before = (self.out / vrecord.RECORD).read_bytes()
        rename.write_text(json.dumps({"meta": {"assessor": "someone else"}}))
        code, text = fixtures.quiet(record.main, "merge", str(self.out), str(rename))
        self.assertEqual(code, 1, text)
        self.assertIn("meta.assessor is recorded and cannot change", text)
        self.assertEqual((self.out / vrecord.RECORD).read_bytes(), before)
        self.assertEqual(saved["limitations"], ["AC-001: log is missing"])
        self.assertEqual(saved["decisions"], ["AC-001: restore the captured log"])
        fragment.write_text(json.dumps({"criteria": [{"id": "AC-001", "checks": []}]}))
        code, text = fixtures.quiet(record.main, "merge", str(self.out), str(fragment))
        self.assertEqual(code, 1, text)
        self.assertIn("captured evidence", text)
        self.assertNotIn("shows a failure", text)
        # After restoring the bytes, non-failing citations remain editable as before. An unknown
        # future ID is not a damaged captured artifact and does not freeze otherwise sound records.
        path.write_bytes(captured)
        edited = dict(criterion["observations"][0], observed="corrected description")
        fragment.write_text(json.dumps({"criteria": [{
            "id": "AC-001", "checks": [dict(criterion["checks"][0], proof=True)],
            "observations": [edited, *criterion["observations"][1:]]}]}))
        code, text = fixtures.quiet(record.main, "merge", str(self.out), str(fragment))
        self.assertEqual(code, 0, text)
        saved = vrecord.load(self.out)["criteria"][0]
        self.assertEqual(saved["checks"], [dict(criterion["checks"][0], proof=True)])
        self.assertEqual(saved["observations"], [edited, *criterion["observations"][1:]])

    def test_check_statuses_for_wrong_citations(self):
        head = self.add_run()
        base = self.add_run(label="base", failed=True)
        skipped = self.add_run(xml="<testsuite><testcase classname='cart' name='total'><skipped/></testcase></testsuite>")
        criterion = self.criterion(head)
        for check, expected in (({"run": "RUN-099"}, ("missing", "unknown run")),
                                ({"run": base["id"]}, ("weak", "not a clean run at the pinned head")),
                                ({"run": head["id"], "level": "e2e"}, ("weak", "cited as e2e")),
                                ({"run": skipped["id"]}, ("weak", "skipped is not a pass"))):
            with self.subTest(check=check):
                criterion["levels"] = [check.get("level", "unit")]
                criterion["checks"] = [{"run": head["id"], "test": "cart::total", "level": "unit", **check}]
                status, note = self.result()["levels"][criterion["levels"][0]]
                self.assertEqual(status, expected[0], note)
                self.assertIn(expected[1], note)

    def test_observation_statuses_for_wrong_or_unprovable_media(self):
        head = self.add_run()
        timed_out = self.add_run(timed_out=True, exit_code=None)
        criterion = self.criterion(head)
        criterion["levels"] = ["unit", "visual", "video"]
        criterion["expected"] = {"visual": "total", "video": "toast"}
        image = self.out / "shot.png"
        image.write_bytes(fixtures.PNG)
        commit = self.data["meta"]["head"]
        old = vrecord.register_artifact(self.out, self.data, image, "screenshot", commit="c" * 40, manual=True)
        bare = vrecord.register_artifact(self.out, self.data, image, "screenshot", commit=commit)
        from_bad_run = vrecord.register_artifact(self.out, self.data, image, "screenshot", commit=commit,
                                                 run=timed_out["id"])
        not_video = vrecord.register_artifact(self.out, self.data, image, "keyframe", commit=commit,
                                              derived_from=bare["id"])
        video_source = self.out / "clip.webm"
        video_source.write_bytes(b"video")
        video = vrecord.register_artifact(self.out, self.data, video_source, "video", commit=commit, manual=True)
        frame = vrecord.register_artifact(self.out, self.data, image, "keyframe", commit=commit,
                                          derived_from=video["id"])
        (self.out / video["path"]).write_bytes(b"tampered")
        broken = vrecord.artifact_problems(self.out, self.data)
        for level, art, expected in (("visual", "ART-099", ("missing", "unknown artifact")),
                                     ("visual", old["id"], ("weak", "not captured at the pinned head")),
                                     ("visual", bare["id"], ("weak", "no captured run or manual provenance")),
                                     ("visual", from_bad_run["id"], ("weak", "timed out")),
                                     ("video", not_video["id"], ("weak", "not a keyframe extracted from a captured video")),
                                     ("video", frame["id"], ("weak", broken[video["id"]]))):
            with self.subTest(art=art):
                criterion["observations"] = [{"artifact": art, "level": level, "expected": criterion["expected"][level],
                                              "observed": "x", "matches": True}]
                status, note = self.result()["levels"][level]
                self.assertEqual(status, expected[0], note)
                self.assertIn(expected[1], note)

    def test_gate_reports_incomplete_criteria(self):
        run = self.add_run()
        self.data["criteria"] = [
            {"id": "AC-001", "levels": ["unit"], "checks": [{"run": run["id"], "test": "cart::total", "level": "unit"}]},
            {"id": "AC-002", "statement": "out of scope", "levels": ["unit"], "verdict": "NotApplicable"},
            {"id": "AC-003", "statement": "picture only", "levels": ["visual"], "verdict": "Unverified"}]
        self.data["decisions"] = ["AC-002 and AC-003 are listed"]
        vrecord.save(self.out, self.data)
        code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 1, text)
        for message in ("AC-001 has no acceptance statement", "AC-001 has no declared verdict",
                        "AC-002 is NotApplicable without a rationale", "AC-003 requires no automated level"):
            self.assertIn(message, text)
        self.data["criteria"] = []
        vrecord.save(self.out, self.data)
        self.assertIn("no acceptance criteria recorded",
                      fixtures.quiet(contract_check.main, str(self.out), "--no-render")[1])

    def test_symlinked_spelling_of_the_checkout_is_the_same_case(self):
        real = self.out.resolve() / "real"                           # a run's cwd is resolved
        real.mkdir()
        alias = self.out / "alias"
        alias.symlink_to(real, target_is_directory=True)
        case = {"name": "t", "file": f"{alias}/tests/a.py"}
        paths = vrecord.capture_junit_paths({"cases": [case]}, str(real))
        alias.unlink()
        with mock.patch.object(vrecord.os.path, "realpath", side_effect=AssertionError("filesystem lookup")):
            self.assertTrue(vrecord.same_case(case, {"name": "t", "file": "tests/a.py"},
                                             str(real), None, left_paths=paths))

    def test_a_record_written_before_failure_messages_still_verifies(self):
        self.criterion(self.add_run(), proof=True)
        base = self.add_run(label="base", failed=True, xml="<testsuite><testcase classname='cart' name='total'>"
                            "<failure message='boom'/></testcase></testsuite>")
        base["junit"] = vrecord.without_fields(base["junit"], ("message", "suite"))   # as an earlier version stored it
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        # The reason is read back from the hashed XML, so removing it from the record hides nothing.
        self.assertIn("(boom)", self.result()["checks"][0][1])

    def test_a_mutant_run_needs_its_mutation_and_must_not_edit_the_test(self):
        self.criterion(self.add_run(xml="<testsuite><testcase classname='tests.test_cart' name='total'/></testsuite>"),
                       proof=True)["checks"][0]["test"] = "tests.test_cart::total"
        failing = "<testsuite><testcase classname='tests.test_cart' name='total'><failure/></testcase></testsuite>"
        mutant = self.add_run(label="mutant", failed=True, dirty=True, xml=failing,
                              diff="--- a/tests/test_cart.py\n+++ b/tests/test_cart.py\n")
        self.assertEqual(self.result()["computed"], "Unverified", self.result())
        self.assertIn(f"mutant {mutant['id']} changed test code", self.result()["checks"][0][1])
        mutant = self.add_run(label="mutant", failed=True, dirty=True, xml=failing)
        del mutant["mutation"]
        self.assertEqual(self.result()["computed"], "Unverified", self.result())
        # Another file of the run (its overlay copy) is no mutation diff.
        config = self.out / "playwright.verify.config.ts"
        config.write_text("export default {}\n")
        mutant["overlay_artifact"] = mutant["mutation"] = vrecord.register_artifact(
            self.out, self.data, config, "other", run=mutant["id"], commit=mutant["commit"])["id"]
        config.unlink()
        self.assertEqual(self.result()["computed"], "Unverified", self.result())
        del mutant["overlay_artifact"]
        self.assertEqual(self.result()["computed"], "Unverified", self.result())
        mutant = self.add_run(label="mutant", failed=True, dirty=True, xml=failing)
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        diff = next(a for a in self.data["artifacts"] if a["id"] == mutant["mutation"])
        (self.out / diff["path"]).write_text("--- a/src/other.py\n+++ b/src/other.py\n")   # no longer the captured diff
        self.assertEqual(self.result()["computed"], "Unverified", self.result())

    @staticmethod
    def subproject_text_diff(path, mode="100644", before="1111111", after="1111111"):
        return (f"diff --git a/{path} b/{path}\nindex aaaaaaa..bbbbbbb {mode}\n"
                f"--- a/{path}\n+++ b/{path}\n@@ -1,{3 + bool(before)} +1,{3 + bool(after)} @@\n"
                + (f"-Subproject commit {before}\n" if before else "")
                + " alpha\n beta\n gamma\n"
                + (f"+Subproject commit {after}\n" if after else ""))

    def test_subproject_text_in_regular_files_keeps_their_mutation_paths(self):
        for mode in ("100644", "100755"):
            for before, after in (("1111111", "1111111"), ("1111111", "2222222"),
                                  ("1111111", "1111111-dirty"), (None, "1111111"), ("1111111", None)):
                with self.subTest(mode=mode, before=before, after=after):
                    diff = self.subproject_text_diff("tests/test_parser.py", mode, before, after)
                    self.assertEqual(vrecord.diff_paths(diff), {"tests/test_parser.py"})

    def test_only_an_exact_dirty_submodule_hunk_can_omit_its_mode(self):
        header = "diff --git a/vendor b/vendor\n--- a/vendor\n+++ b/vendor\n"
        for width in (40, 64):
            sha = "a" * width
            hunk = f"@@ -1 +1 @@\n-Subproject commit {sha}\n+Subproject commit {sha}-dirty\n"
            with self.subTest(width=width):
                self.assertEqual(vrecord.diff_paths(header + hunk), set())
                self.assertEqual(vrecord.diff_paths(header + hunk + "+other source content\n"), {"vendor"})
                for mode in ("index aaaaaaa..bbbbbbb 100644\n", "index aaaaaaa..bbbbbbb 100755\n",
                             "old mode 100644\nnew mode 100755\n"):
                    explicit = header.replace("--- a/vendor", mode + "--- a/vendor")
                    self.assertEqual(vrecord.diff_paths(explicit + hunk), {"vendor"})

    def test_a_saved_mutant_with_subproject_text_cannot_hide_test_or_runner_changes(self):
        self.criterion(self.add_run(), proof=True)
        for path, command in (("tests/test_cart.py", ["fixture"]), ("suite.py", ["python3", "suite.py"])):
            with self.subTest(path=path):
                mutant = self.add_run(label="mutant", failed=True, dirty=True, command=command,
                                      diff=self.subproject_text_diff(path))
                result = self.result()
                self.assertEqual(result["computed"], "Unverified", result)
                self.assertEqual(result["falsified"], [False])
                self.assertIn(mutant["id"], result["checks"][0][1])
                self.assertIn("changed test code", result["checks"][0][1])

    def test_a_unit_run_on_another_host_is_the_same_test(self):
        def xml(host, failed=False):
            return (f"<testsuite hostname='{host}'><testcase classname='cart' name='total'>"
                    + ("<failure/>" if failed else "") + "</testcase></testsuite>")
        self.criterion(self.add_run(xml=xml("container-1")), proof=True)
        self.add_run(label="base", failed=True, xml=xml("container-2", True))
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        self.add_run(failed=True, xml=xml("container-3", True))
        self.assertEqual(self.result()["computed"], "Failed", self.result())

    def test_an_e2e_suite_named_after_its_machine_is_no_project(self):
        def xml(host, failed=False):
            return (f"<testsuite hostname='{host}'><testcase classname='e2e.test_cart' name='total'>"
                    + ("<failure/>" if failed else "") + "</testcase></testsuite>")
        head = self.add_run(level="e2e", xml=xml("c01"))
        self.criterion(head, proof=True)["checks"][0]["test"] = "e2e.test_cart::total"
        self.add_run(level="e2e", xml=xml("c02"))
        self.add_run(level="e2e", label="base", failed=True, xml=xml("c03", True))
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        self.add_run(level="e2e", failed=True, xml=xml("c04", True))
        self.assertEqual(self.result()["computed"], "Failed", self.result())

    def test_a_failure_of_another_named_project_does_not_fail_a_single_project_check(self):
        def xml(projects, failing=()):
            return "<testsuites>" + "".join(
                f"<testsuite hostname='{p}'><testcase classname='cart.spec.ts' name='total'>"
                + ("<failure/>" if p in failing else "") + "</testcase></testsuite>" for p in projects) + "</testsuites>"
        head = self.add_run(level="e2e", xml=xml(["chromium"]))
        self.criterion(head)["checks"][0]["test"] = "chromium::cart.spec.ts::total"
        self.add_run(level="e2e", xml=xml(["chromium"]))
        self.add_run(level="e2e", failed=True, xml=xml(["chromium", "firefox"], ["firefox"]))
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        self.add_run(level="e2e", failed=True, xml=xml(["firefox"], ["firefox"]))     # a known project's run
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        self.add_run(level="e2e", failed=True, xml=xml(["chromium", "firefox"], ["chromium"]))
        self.assertEqual(self.result()["computed"], "Failed", self.result())

    def test_a_failure_in_any_clean_head_run_is_never_hidden_by_the_citation(self):
        skipped = "<testsuite><testcase classname='cart' name='total'><skipped/></testcase></testsuite>"
        cited = self.add_run(xml=skipped)
        self.criterion(cited)
        self.add_run(failed=True)
        self.assertEqual(self.result()["checks"][0][0], "failed")          # not "skipped is not a pass"
        self.data["runs"][0]["dirty"] = True                               # a cited run that cannot count
        self.assertEqual(self.result()["checks"][0][0], "failed")
        # Nor a selector that matches more than one case in the cited run.
        both = ("<testsuite><testcase classname='cart' name='total'/>"
                "<testcase classname='other' name='total'/></testsuite>")
        ambiguous = self.add_run(xml=both)
        self.criterion(ambiguous)["checks"][0]["test"] = "total"
        # ...but a selector that names no single case cannot pin a failure on this test: it may be
        # another test of that name. The failure is named, and a precise citation decides.
        status, note = self.result()["checks"][0]
        self.assertEqual(status, "missing")
        self.assertIn("a case it matches failed in RUN-002", note)
        self.data["criteria"][0]["checks"][0]["test"] = "other::total"
        self.assertEqual(self.result()["checks"][0][0], "ok")
        # A cited run without readable results hides nothing a precise selector names elsewhere.
        unreadable = self.add_run(failed=True)
        del unreadable["junit"]
        self.criterion(unreadable)
        self.assertEqual(self.result()["checks"][0], ("failed", "cart::total failed in RUN-002"))
        # A cited run that cannot count holds the selector twice: the clean runs still decide.
        twice = ("<testsuite><testcase classname='cart' name='total'/>"
                 "<testcase classname='cart' name='total'/></testsuite>")
        self.criterion(self.add_run(xml=twice, dirty=True))
        self.assertEqual(self.result()["checks"][0][0], "failed")
        # A cited run that cannot count does not name the test by its own case either: the clean
        # runs do, and here they name checkout::total, which failed.
        for run in self.data["runs"]:
            run["dirty"] = True
        self.criterion(self.add_run(dirty=True))["checks"][0]["test"] = "total"
        self.add_run(failed=True, xml="<testsuite><testcase classname='checkout' name='total'>"
                                       "<failure/></testcase></testsuite>")
        self.assertEqual(self.result()["checks"][0][0], "failed")
        # Shards whose unique match is another test each: no one test failed by that name.
        self.criterion(unreadable)["checks"][0]["test"] = "total"
        for run in self.data["runs"][:-1]:
            run["dirty"] = True
        self.add_run(xml="<testsuite><testcase classname='checkout' name='total'/></testsuite>")
        self.add_run(failed=True)                                  # cart::total fails in this shard
        self.assertNotEqual(self.result()["checks"][0][0], "failed")
        # Nor when one clean run holds the selector twice and another fails the one it names alone.
        for run in self.data["runs"][:-1]:
            run["dirty"] = True
        self.add_run(xml="<testsuite><testcase classname='cart' name='total'/>"
                         "<testcase classname='other' name='total'/></testsuite>")
        self.assertNotEqual(self.result()["checks"][0][0], "failed")

    def test_a_project_named_only_as_a_suite_is_still_that_project(self):
        # One e2e run held only chromium (its project written as the suite), another held both.
        one = ("<testsuites><testsuite hostname='chromium'><testcase classname='cart.spec.ts' name='total'>"
               "<failure/></testcase></testsuite></testsuites>")
        both = ("<testsuites>" + "".join(f"<testsuite hostname='{p}'><testcase classname='cart.spec.ts' name='total'/>"
                                          "</testsuite>" for p in ("chromium", "firefox")) + "</testsuites>")
        cited = self.add_run(level="e2e", failed=True)                   # its results unreadable
        del cited["junit"]
        self.criterion(cited)["checks"][0]["test"] = "chromium::cart.spec.ts::total"
        self.add_run(level="e2e", xml=both)
        self.add_run(level="e2e", failed=True, xml=one)
        self.assertEqual(self.result()["checks"][0][0], "failed")

    def test_head_runs_from_different_directories_name_the_same_test(self):
        def xml(failed):
            return ("<testsuite><testcase classname='t' name='total' file='/r/pkg/test_cart.py'>"
                    + ("<failure/>" if failed else "") + "</testcase></testsuite>")
        top = self.add_run(xml=xml(False))
        self.data["runs"][0].update(cwd="/r", cwd_in_repo=".")
        self.criterion(top)["checks"][0]["test"] = "t::total"
        self.add_run(failed=True, xml=xml(True))
        self.data["runs"][1].update(cwd="/r/pkg", cwd_in_repo="pkg")
        self.assertEqual(self.result()["checks"][0][0], "failed")
        self.assertEqual(vrecord.run_root({"cwd": "/r/pkg", "cwd_in_repo": "pkg"}), "/r")
        self.assertEqual(vrecord.run_root({"cwd": "/r/pkg"}), "/r/pkg")                   # older records
        self.assertEqual(vrecord.run_root({"cwd": "/elsewhere", "cwd_in_repo": "pkg"}), "/elsewhere")
        self.assertEqual(vrecord.run_root({"cwd": "/x", "cwd_in_repo": "/x"}), "/x")         # hand-edited
        self.assertEqual(vrecord.run_root({"cwd": "/r/a", "cwd_in_repo": "../a"}), "/r/a")

    def test_another_tests_projects_cannot_hide_a_failure(self):
        def xml(hosts, name="total", failed=False):
            return "<testsuites>" + "".join(
                f"<testsuite hostname='{h}'><testcase classname='e2e.test_cart' name='{name}'>"
                + ("<failure/>" if failed else "") + "</testcase></testsuite>" for h in hosts) + "</testsuites>"
        head = self.add_run(level="e2e", xml=xml(["c01"]))
        self.criterion(head, proof=True)["checks"][0]["test"] = "e2e.test_cart::total"
        self.add_run(level="e2e", xml=xml(["c01"]))
        self.add_run(level="e2e", xml=xml(["c01", "c02"], name="other"))     # another test names c01, c02
        self.add_run(level="e2e", label="base", failed=True, xml=xml(["c01"], failed=True))
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        self.add_run(level="e2e", failed=True, xml=xml(["c02"], failed=True))
        self.assertEqual(self.result()["computed"], "Failed", self.result())

    def test_a_run_that_does_not_count_names_no_projects(self):
        def xml(hosts, failed=False):
            return "<testsuites>" + "".join(
                f"<testsuite hostname='{h}'><testcase classname='e2e.test_cart' name='total'>"
                + ("<failure/>" if failed else "") + "</testcase></testsuite>" for h in hosts) + "</testsuites>"
        head = self.add_run(level="e2e", xml=xml(["c01"]))
        self.criterion(head)["checks"][0]["test"] = "e2e.test_cart::total"
        self.add_run(level="e2e", xml=xml(["c01"]))
        self.add_run(level="e2e", label="base", failed=True, xml=xml(["c01", "c02"], True), timed_out=True)
        self.add_run(level="e2e", xml=xml(["c01", "c02"]), dirty=True)
        self.add_run(level="e2e", label="mutant", failed=True, xml=xml(["c01", "c02"], True), dirty=True)
        self.add_run(level="e2e", failed=True, xml=xml(["c02"], True))
        self.assertEqual(self.result()["computed"], "Failed", self.result())

    def test_a_cited_project_is_kept_when_every_run_holds_one(self):
        def xml(project, failing=False):
            return (f"<testsuite hostname='{project}'><testcase classname='cart.spec.ts' name='total'>"
                    + ("<failure/>" if failing else "") + "</testcase></testsuite>")
        head = self.add_run(level="e2e", xml=xml("chromium"))
        self.criterion(head, proof=True)["checks"][0]["test"] = "chromium::cart.spec.ts::total"
        self.add_run(level="e2e", xml=xml("chromium"))
        self.add_run(level="e2e", label="base", failed=True, xml=xml("firefox", True))
        self.assertEqual(self.result()["computed"], "Unverified", self.result())
        self.add_run(level="e2e", label="base", failed=True, xml=xml("chromium", True))
        self.assertEqual(self.result()["computed"], "Verified", self.result())

    def test_hostnames_are_projects_only_where_a_run_reports_projects(self):
        def xml(projects, failing=False):
            return "<testsuites>" + "".join(
                f"<testsuite hostname='{p}'><testcase classname='cart.spec.ts' name='total'>"
                + ("<failure/>" if failing else "") + "</testcase></testsuite>" for p in projects) + "</testsuites>"
        # Head runs of one project, cited without a prefix; a base run of both projects names them.
        head = self.add_run(level="e2e", xml=xml(["chromium"]))
        self.criterion(head, proof=True)["checks"][0]["test"] = "cart.spec.ts::total"
        self.add_run(level="e2e", xml=xml(["chromium"]))
        self.add_run(level="e2e", label="base", failed=True, xml=xml(["chromium", "firefox"], True))
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        self.assertIn("failed in RUN-003", self.result()["checks"][0][1])

    def test_a_mutant_proves_nothing_without_a_pinned_base(self):
        self.criterion(self.add_run(), proof=True)
        self.add_run(label="mutant", failed=True, dirty=True)
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        del self.data["meta"]["base"]
        self.assertEqual(self.result()["computed"], "Unverified", self.result())

    def test_a_mutation_of_any_test_is_recognised(self):
        cases = [("", "github.com/acme/shop/cart", ["cart/cart_test.go"], True),
                 ("", "test_cart", ["test_cart.py"], True),
                 ("", "tests.test_cart.TestCart", ["tests/test_cart.py"], True),
                 ("", "cart.spec.ts", ["e2e/cart.spec.ts"], True),
                 ("e2e/cart.spec.ts", "Cart adds an item", ["e2e/cart.spec.ts"], True),
                 ("", "com.acme.cart.CartTest", ["src/test/kotlin/com/acme/cart/CartTest.kt"], True),
                 ("", "com.acme.cart.CartTest", ["src/main/kotlin/com/acme/cart.kt"], False),
                 ("", "cart.spec.ts", ["src/cart/spec.ts"], False),
                 ("", "tests.test_cart", ["src/tests/cart.py"], True),       # under a test directory
                 ("", "cart", ["src/cart.py"], False),
                 ("", "tests.test_cart", ["tests/conftest.py"], True),
                 ("", "checkout", ["spec/checkout_spec.rb"], True),
                 ("", "CartTest", ["tests/cart_test.cc"], True),
                 ("", "cart", ["src/testing/helpers.py"], True),
                 ("", "cart.spec.ts", ["playwright.config.ts"], True),
                 ("", "cart", ["src/contest.py", "src/latest.py"], False),
                 ("", "cart", ["package.json"], True),
                 ("", "cart", ["backend/pyproject.toml"], True),
                 ("", "cart", ["Makefile"], True),
                 ("", "cart", ["src/packages.json"], False),
                 ("", "cart", [vrecord.OPAQUE_SUBMODULE_CHANGE], True),
                 ("", "cart", ["src/AUDIT.py"], False),                    # not an integration test
                 ("", "cart", ["src/AuditIT.py"], False),
                 ("", "cart", ["src/main/java/CartIT.java"], True),
                 ("", "cart", ["src/main/java/APIIT.java"], True),
                 # Python test modules: Django's tests.py, and the module of pytest's dotted classname.
                 ("", "cart", ["shop/tests.py"], True),
                 ("", "shop.checks.TestCart", ["shop/checks.py"], True),
                 ("", "shop.test_cart", ["shop/test_cart.py"], True),
                 ("", "shop.checks.TestCart", ["shop/cart.py"], False),
                 # Snapshots, fixtures, scenarios and runner set-up are test code too.
                 ("", "cart", ["src/__snapshots__/Cart.test.tsx.snap"], True),
                 ("", "cart", ["src/__fixtures__/cart.json"], True),
                 ("", "cart", ["features/cart.feature"], True),
                 ("", "cart", ["features/step_definitions/cart_steps.rb"], True),
                 ("", "cart", ["src/components/Cart.cy.tsx"], True),
                 ("", "cart", ["karma.conf.js"], True),
                 ("", "cart", ["jest.setup.js"], True),
                 ("", "cart", ["src/setupTests.ts"], True),
                 ("", "cart", ["app/src/androidTest/java/CartHelper.kt"], True),
                 ("", "cart", ["src/features/cart/slice.ts"], False),     # Redux-style feature code
                 ("", "cart", ["src/checkout/wizard_steps.ts"], False),
                 ("", "cart", ["src/mytool/commands/test.py"], False),    # a CLI's `test` command
                 ("", "cart", ["app/mocks/server.ts"], False),
                 # Files that decide what git sees.
                 ("", "cart", [".gitignore"], True),
                 ("", "cart", ["src/.gitattributes"], True)]
        self.assertTrue(vrecord.mutates_test("", "cart", ["suite.py"], ["python3", "suite.py"]))
        self.assertTrue(vrecord.mutates_test("", "cart", ["tools/run.sh"], ["sh", "./tools/run.sh", "-q"]))
        self.assertFalse(vrecord.mutates_test("", "cart", ["src/cart.py"], ["python3", "suite.py"]))
        self.assertTrue(vrecord.mutates_test("", "cart", ["suite.py"], ["python3", "/work/repo/suite.py"]))
        self.assertTrue(vrecord.mutates_test("", "cart", ["suite.py"], ["runner", "--config=suite.py"]))
        self.assertTrue(vrecord.mutates_test("", "cart", ["suite.py"], ["sh", "-c", "python suite.py --fast"]))
        self.assertTrue(vrecord.mutates_test("", "cart", ["suite.py"], ["bash", "-lc", "cd app && ./run --config=suite.py"]))
        self.assertTrue(vrecord.mutates_test("", "cart", ["suite.py"], ["sh", "-c", "python 'suite.py"]))
        self.assertTrue(vrecord.mutates_test("", "cart", ["tools/my runner.py"], ["python3", "tools/my runner.py"]))
        self.assertTrue(vrecord.mutates_test("", "cart", ["tools/suite.py"], ["env", "RUNNER=tools/suite.py", "make", "e2e"]))
        self.assertTrue(vrecord.mutates_test("", "cart", ["tools/suite.py"], ["sh", "-c", "RUNNER=./tools/suite.py make e2e"]))
        for shell in ("python suite.py; echo done", "python suite.py|tee log", "python suite.py&&true", "(python suite.py)"):
            self.assertTrue(vrecord.mutates_test("", "cart", ["suite.py"], ["sh", "-c", shell]), shell)
        self.assertFalse(vrecord.mutates_test("", "cart", ["src/cart.py"], ["runner", "--retries=0"]))
        self.assertEqual(vrecord.runner_paths(["pkg/suite.py"], ["python", "../suite.py"]), ["pkg/suite.py"])
        self.assertEqual(vrecord.runner_paths(["pkg/suite.py"], ["sh", "-c", "python ../../pkg/./suite.py"]),
                         ["pkg/suite.py"])
        self.assertEqual(vrecord.runner_paths(["suite.py"], ["python", "tools/../suite.py"]), ["suite.py"])
        self.assertEqual(vrecord.runner_paths(["src/cart.py"], ["make", "-C", "..", "test"]), [])
        # With the run's directory known, a climb resolves exactly: tools/sub's ../runner.py is
        # tools/runner.py, not src/runner.py.
        self.assertEqual(vrecord.runner_paths(["src/runner.py", "tools/runner.py"], ["python", "../runner.py"],
                                              "tools/sub"), ["tools/runner.py"])
        self.assertEqual(vrecord.runner_paths(["suite.py"], ["python", "../suite.py"], "."), [])
        # Options that run from another directory make a climb's start unknown too.
        for command in (["yarn", "--cwd", "packages/web", "node", "../../scripts/run-e2e.js"],
                        ["npm", "--prefix=packages/web", "exec", "node", "../../scripts/run-e2e.js"],
                        ["env", "-C", "packages/web", "node", "../../scripts/run-e2e.js"],
                        ["env", "-Cpackages/web", "node", "../../scripts/run-e2e.js"],
                        ["make", "-Cpackages/web", "SCRIPT=../../scripts/run-e2e.js"]):
            self.assertEqual(vrecord.runner_paths(["scripts/run-e2e.js"], command, "."), ["scripts/run-e2e.js"], command)
        self.assertEqual(vrecord.runner_paths(["pkg/suite.py"], ["sh", "-c", "cd pkg/sub && python ../suite.py"], "."),
                         ["pkg/suite.py"])
        self.assertTrue(vrecord.mutates_test("", "cart", ["tools/runner.py"], ["python", "../runner.py"], "tools/sub"))
        self.assertFalse(vrecord.mutates_test("", "cart", ["src/runner.py"], ["python", "../runner.py"], "tools/sub"))
        # Hunk content is not a header: a removed SQL comment `-- b/tests/x` names no file, and an
        # escape-like `\1st` in it must not crash.
        hunk = ('diff --git a/q.sql b/q.sql\n--- a/q.sql\n+++ b/q.sql\n@@ -1,2 +1 @@\n'
                '--- "\\1st match"\n--- b/tests/x\n keep\n')
        self.assertEqual(vrecord.diff_paths(hunk), {"q.sql"})
        self.assertEqual(vrecord.unquote_git_path('"\\1st"'), "\x01st")
        renamed = "diff --git a/support.py b/tests/support.py\nsimilarity index 100%\nrename from support.py\nrename to tests/support.py\n"
        self.assertEqual(vrecord.diff_paths(renamed), {"support.py", "tests/support.py"})
        quoted = ('diff --git "a/src/caf\\303\\251.py" "b/src/caf\\303\\251.py"\n'
                  '--- "a/src/caf\\303\\251.py"\n+++ "b/src/caf\\303\\251.py"\n')
        self.assertEqual(vrecord.diff_paths(quoted), {"src/café.py"})
        spaced = "diff --git a/dir b/file b/dir b/file\n--- a/dir b/file\n+++ b/dir b/file\n"
        self.assertEqual(vrecord.diff_paths(spaced), {"dir b/file"})
        # Each submodule's commits are compared on their own: a later merely dirty one hides nothing.
        two = ("diff --git a/vendor b/vendor\nindex 1111111..2222222 160000\n@@ -1 +1 @@\n"
               "-Subproject commit 1111111\n+Subproject commit 2222222\n"
               "diff --git a/lib b/lib\nindex 3333333..3333333 160000\n@@ -1 +1 @@\n"
               "-Subproject commit 3333333\n+Subproject commit 3333333-dirty\n")
        self.assertIn(vrecord.OPAQUE_SUBMODULE_CHANGE, vrecord.diff_paths(two))
        self.assertNotIn(vrecord.OPAQUE_SUBMODULE_CHANGE, vrecord.diff_paths(two.split("diff --git a/lib")[0].replace(
            "+Subproject commit 2222222", "+Subproject commit 1111111-dirty")))
        for file, classname, paths, expected in cases:
            with self.subTest(classname=classname, paths=paths):
                self.assertEqual(vrecord.mutates_test(file, classname, paths), expected)

    def test_runs_of_single_playwright_projects_are_told_apart(self):
        def xml(projects, failing=()):
            return "<testsuites>" + "".join(
                f"<testsuite hostname='{p}'><testcase classname='cart.spec.ts' name='total'>"
                + ("<failure/>" if p in failing else "") + "</testcase></testsuite>" for p in projects) + "</testsuites>"
        head = self.add_run(level="e2e", xml=xml(["chromium", "firefox"]))
        self.criterion(head, proof=True)["checks"][0]["test"] = "chromium::cart.spec.ts::total"
        self.add_run(level="e2e", xml=xml(["chromium", "firefox"]))
        # A failing base run of the other project is no counterexample; one of the same project is.
        self.add_run(level="e2e", label="base", failed=True, xml=xml(["firefox"], ["firefox"]))
        self.assertEqual(self.result()["computed"], "Unverified", self.result())
        self.add_run(level="e2e", label="base", failed=True, xml=xml(["chromium"], ["chromium"]))
        self.assertEqual(self.result()["computed"], "Verified", self.result())
        # A failing rerun of that project alone is a head failure.
        self.add_run(level="e2e", failed=True, xml=xml(["chromium"], ["chromium"]))
        self.assertEqual(self.result()["computed"], "Failed", self.result())

    def test_ambiguous_repeat_cannot_hide_a_failure(self):
        self.criterion(self.add_run(level="e2e"))
        self.add_run(level="e2e")
        self.add_run(level="e2e", failed=True, xml="<testsuite>"
                     "<testcase classname='cart' name='total'/>"
                     "<testcase classname='cart' name='total'><failure/></testcase></testsuite>")
        self.assert_not_verified()

    def test_same_case_does_not_confuse_different_files(self):
        first = {"name": "total", "classname": "", "file": "tests/a.py"}
        second = {"name": "total", "classname": "", "file": "tests/b.py"}
        self.assertFalse(vrecord.same_case(first, second))

    def test_nonfinite_json_values_are_rejected(self):
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant):
                data = json.dumps(self.data)[:-1] + ', "extra": ' + constant + '}'
                (self.out / vrecord.RECORD).write_text(data)
                with self.assertRaises(vrecord.RecordError):
                    vrecord.load(self.out)

    def test_junit_namespaces_and_retry_failures(self):
        source = self.out / "namespaced.xml"
        source.write_text("<testsuite xmlns='urn:fixture'>"
                          "<testcase name='pass'/><testcase name='retry'><flakyFailure/></testcase>"
                          "<testcase name='skip'><skipped/></testcase></testsuite>")
        results = run_capture.parse_junit(source)
        self.assertEqual((results["tests"], results["passed"], results["failures"], results["skipped"],
                          results["flaky"]), (3, 1, 0, 1, 1))

    def test_invalid_junit_roots_or_unnamed_cases_are_rejected(self):
        source = self.out / "invalid.xml"
        for xml in ("<report><testcase name='pass'/></report>", "<testsuite><testcase/></testsuite>"):
            with self.subTest(xml=xml):
                source.write_text(xml)
                with self.assertRaises(vrecord.RecordError):
                    run_capture.parse_junit(source)

    def test_a_group_of_zombies_does_not_lose_the_run(self):
        # macOS refuses to signal a group of zombies; once the leader is reaped the group is gone.
        real_killpg = os.killpg
        calls = []

        def killpg(pgid, sig):
            calls.append(sig)
            if len(calls) == 1:
                raise PermissionError("EPERM")
            return real_killpg(pgid, sig)
        with mock.patch.object(run_capture.os, "killpg", side_effect=killpg), \
                (self.out / "process.log").open("wb") as log:
            status, timed_out = run_capture.execute([sys.executable, "-c", "pass"], self.out, log, 10)
        self.assertEqual((status, timed_out), (0, False))

    def test_a_timed_out_group_that_cannot_be_killed_does_not_hang_the_capture(self):
        # A test run through sudo: its group belongs to another user, so SIGKILL is refused.
        real_killpg = os.killpg
        started = []
        real_popen = run_capture.subprocess.Popen

        def popen(*args, **kwargs):
            started.append(real_popen(*args, **kwargs))
            return started[-1]
        self.addCleanup(lambda: [real_killpg(p.pid, signal.SIGKILL) for p in started if p.poll() is None])
        lock = os.open(self.out / "capture.lock", os.O_CREAT | os.O_RDWR)
        self.addCleanup(os.close, lock)
        with mock.patch.object(run_capture.os, "killpg", side_effect=PermissionError("EPERM")), \
                mock.patch.object(run_capture.subprocess, "Popen", side_effect=popen), \
                mock.patch.object(run_capture, "STOP_GRACE", 0.5), \
                (self.out / "process.log").open("wb") as log:
            began = time.monotonic()
            with self.assertRaisesRegex(vrecord.RecordError, "could not be stopped"):
                run_capture.execute([sys.executable, "-c", "import time; time.sleep(30)"], self.out, log, 0.2, lock)
        self.assertLess(time.monotonic() - began, 10)
        # The group stays in the capture lock, so the next capture refuses while it runs.
        self.assertTrue(os.pread(lock, 32, 0).decode().startswith(f"{started[0].pid} "))

    def test_a_group_that_outlives_its_leader_and_cannot_be_killed_stays_in_the_lock(self):
        # Through sudo, the leader exits but leaves a server running as another user: the run cannot
        # count, and the group stays in the capture lock so the next capture refuses while it runs.
        real_killpg = os.killpg
        started = []
        real_popen = run_capture.subprocess.Popen

        def popen(*args, **kwargs):
            started.append(real_popen(*args, **kwargs))
            return started[-1]

        def killpg(pgid, sig):
            if sig == signal.SIGKILL:
                raise PermissionError("EPERM")
            return real_killpg(pgid, sig)
        def stop():
            for p in started:
                try:
                    real_killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.addCleanup(stop)
        lock = os.open(self.out / "capture.lock", os.O_CREAT | os.O_RDWR)
        self.addCleanup(os.close, lock)
        with mock.patch.object(run_capture.os, "killpg", side_effect=killpg), \
                mock.patch.object(run_capture.subprocess, "Popen", side_effect=popen), \
                mock.patch.object(run_capture, "STOP_GRACE", 0.5), \
                (self.out / "process.log").open("wb") as log:
            with self.assertRaisesRegex(vrecord.RecordError, "could not be stopped"):
                run_capture.execute(["sh", "-c", "sleep 30 & exit 0"], self.out, log, 10, lock)
        self.assertTrue(os.pread(lock, 32, 0).decode().startswith(f"{started[0].pid} "))

    def test_a_busy_checkout_refuses_a_second_capture(self):
        repo = self.out / "repo"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        with run_capture.capture_lock(repo, 1):
            with self.assertRaises(vrecord.RecordError):
                with run_capture.capture_lock(repo, 0.2):
                    pass

    def test_ffmpeg_timeout_leaves_no_keyframes(self):
        source = self.out / "video.mp4"
        source.write_bytes(b"video")
        vrecord.register_artifact(self.out, self.data, source, "video", commit=self.data["meta"]["head"], manual=True)
        vrecord.save(self.out, self.data)
        with mock.patch.object(keyframes.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(keyframes.subprocess, "run", side_effect=subprocess.TimeoutExpired("ffmpeg", 1)):
            code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001")
        self.assertEqual(code, 3, text)
        self.assertEqual([a["kind"] for a in vrecord.load(self.out)["artifacts"]], ["video"])

    def test_timeout_terminates_nondetached_children(self):
        marker = self.out / "late-child-output"
        child = "import time; from pathlib import Path; time.sleep(0.8); Path(%r).touch()" % str(marker)
        parent = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', %r]); time.sleep(10)" % child
        with (self.out / "process.log").open("wb") as log:
            status, timed_out = run_capture.execute([sys.executable, "-c", parent], self.out, log, 0.2)
        self.assertIsNone(status)
        self.assertTrue(timed_out)
        time.sleep(1)
        self.assertFalse(marker.exists(), "a descendant survived the capture timeout")


class CaptureAndMerge(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp
    merge = fixtures.Pipeline.merge
    run_suite = fixtures.Pipeline.run_suite
    head_worktree = fixtures.Pipeline.head_worktree
    base_worktree = fixtures.Pipeline.base_worktree

    def saved(self):
        return json.loads((self.out / vrecord.RECORD).read_text())

    def requester(self):
        """A clone at the same commits: the requester's own checkout, which a mutant run must leave alone."""
        clone = self.tmp / "requester"
        if not clone.exists():
            subprocess.run(["git", "clone", "-q", str(self.repo), str(clone)], check=True, capture_output=True)
        return clone

    def capture_command(self, script, *extra):
        return fixtures.quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                              "--junit", "out/junit.xml", *extra, "--", sys.executable, "-c", script)

    def test_a_blank_suite_hostname_keeps_the_run(self):
        code, text = self.capture_command(
            "from pathlib import Path; Path('out').mkdir(exist_ok=True); Path('out/junit.xml').write_text("
            "\"<testsuite hostname=' '><testcase classname='t' name='t' file=' '/></testsuite>\")")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.saved()["runs"][0]["junit"]["cases"], [{"name": "t", "classname": "t", "status": "passed"}])

    def test_a_refused_init_leaves_the_output_directory_usable(self):
        out = self.tmp / "retry"
        code, text = fixtures.quiet(record.main, "init", str(out), "--feature", " ", "--repo", str(self.repo),
                                    "--head", "HEAD")
        self.assertEqual(code, 1, text)
        self.assertFalse(out.exists())
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                                        "--head", "HEAD")[0], 0)

    def test_recent_unchanged_junit_is_not_reused(self):
        target = self.repo / "out/junit.xml"
        target.parent.mkdir()
        target.write_text("<testsuite><testcase name='old'/></testsuite>")
        self.assertEqual(self.capture_command("pass")[0], 3)   # recorded; it cannot count
        self.assertNotIn("junit", self.saved()["runs"][-1])

    def test_recent_unchanged_media_is_not_recollected(self):
        target = self.repo / "out/media/old.png"
        target.parent.mkdir(parents=True)
        target.write_bytes(fixtures.PNG)
        self.assertEqual(self.capture_command("pass", "--collect", "out/media")[0], 3)   # recorded; it cannot count
        self.assertEqual(self.saved()["runs"][-1]["artifacts"], [])

    def test_symlinked_junit_is_recorded_as_unusable_not_a_crash(self):
        source = self.scratch / "outside.xml"
        source.write_text("<testsuite><testcase name='old'/></testsuite>")
        target = self.repo / "out/junit.xml"
        target.parent.mkdir()
        target.symlink_to(source)
        self.assertEqual(self.capture_command("pass")[0], 3)   # recorded; it cannot count
        self.assertNotIn("junit", self.saved()["runs"][-1])

    def test_checkout_modified_by_command_is_not_a_clean_head_run(self):
        code, text = self.capture_command("from pathlib import Path; Path('status.txt').write_text('changed')")
        self.assertEqual(code, 3, text)   # recorded; it cannot count
        run = self.saved()["runs"][-1]
        self.assertTrue(run["dirty"] or run.get("checkout_problem"))

    def test_invalid_fragments_are_refused_without_changing_the_record(self):
        fragments = [{"criteria": None}, {"criteria": [None]}, {"meta": []},
                     {"limitations": "not a list"}, {"decisions": [False]},
                     {"criteria": [{"id": "AC-001", "levels": "unit"}]},
                     {"criteria": [{"id": "AC-001", "checks": [None]}]},
                     {"criteria": [{"id": "AC-001", "checks": [
                         {"run": "RUN-001", "test": "test", "level": "unit", "proof": "false"}]}]},
                     {"meta": {"lang": "unsupported"}}]
        original = (self.out / vrecord.RECORD).read_bytes()
        for fragment in fragments:
            with self.subTest(fragment=fragment):
                code, text = self.merge(fragment)
                self.assertEqual(code, 1, text)
                self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)

    def test_duplicate_criterion_ids_in_a_fragment_are_refused(self):
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001"}, {"id": "AC-001"}]})[0], 1)

    def test_expected_cannot_be_removed_or_replaced(self):
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "expected": {"visual": "before"}}]})[0], 0)
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "expected": {"visual": "after"}}]})[0], 1)
        # Level by level: a later fragment adds video without repeating visual, and {} removes nothing.
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "expected": {"video": "toast"}}]})[0], 0)
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "expected": {}}]})[0], 0)
        self.assertEqual(self.saved()["criteria"][0]["expected"], {"visual": "before", "video": "toast"})

    def test_expected_change_cannot_accompany_an_old_observation(self):
        self.merge({"criteria": [{"id": "AC-001", "levels": ["unit", "visual"],
                                  "expected": {"visual": "before"}}]})
        code, text = self.merge({"criteria": [{"id": "AC-001", "expected": {"visual": "after"},
                                "observations": [{"artifact": "ART-001", "level": "visual",
                                                  "expected": "before", "observed": "before", "matches": True}]}]})
        self.assertEqual(code, 1, text)

    def test_missing_output_directory_is_a_controlled_error(self):
        missing = str(self.tmp / "missing")
        for func, args in ((record.main, ["merge", missing, "fragment.json"]),
                           (artifact_capture.main, [missing, "--kind", "screenshot", "shot.png"]),
                           (keyframes.main, [missing, "ART-001"])):
            with self.subTest(func=func.__module__):
                self.assertEqual(fixtures.quiet(func, *args)[0], 2)

    def test_init_creates_evidence_even_when_nothing_can_run(self):
        self.assertTrue((self.out / "evidence").is_dir())

    def test_nonfinite_timeout_is_refused_before_execution(self):
        marker = self.repo / "out/executed"
        for value in ("0", "-1", "nan", "inf"):
            with self.subTest(value=value):
                code, text = self.capture_command(
                    "from pathlib import Path; Path('out').mkdir(exist_ok=True); "
                    "Path('out/executed').touch()", "--timeout", value)
                self.assertEqual(code, 1, text)
                self.assertFalse(marker.exists())

    def test_media_directory_replaced_by_command_keeps_run_diagnostics(self):
        code, output = self.capture_command(
            "from pathlib import Path; Path('out').mkdir(exist_ok=True); "
            "Path('out/media').symlink_to(%r, target_is_directory=True)" % str(self.scratch),
            "--collect", "out/media")
        self.assertEqual(code, 3, output)   # recorded; it cannot count
        run = self.saved()["runs"][-1]
        self.assertTrue(run["capture_problems"])
        self.assertTrue(run["log"])
        self.assertEqual(run["artifacts"], [])

    def test_manual_capture_rejects_nonfinite_age_and_future_files(self):
        source = self.scratch / "shot.png"
        source.write_bytes(fixtures.PNG)
        for age in ("0", "-1", "nan", "inf"):
            with self.subTest(age=age):
                self.assertEqual(fixtures.quiet(artifact_capture.main, str(self.out),
                                 "--kind", "screenshot", "--max-age", age, str(source))[0], 1)
        future = time.time() + 600
        os.utime(source, (future, future))
        code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(source))
        self.assertEqual(code, 1)
        self.assertIn("in the future", text)
        past = time.time() - 7200
        os.utime(source, (past, past))
        code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(source))
        self.assertEqual(code, 1)
        self.assertIn("ago, more than --max-age 3600", text)
        self.assertEqual(self.saved()["artifacts"], [])


    def test_non_utf8_change_by_the_command_is_recorded(self):
        code, text = self.capture_command("from pathlib import Path; Path('status.txt').write_bytes(b'\\xff\\xfe')")
        self.assertEqual(code, 3, text)   # recorded; it cannot count
        run = self.saved()["runs"][-1]
        self.assertTrue(run["dirty"] or run.get("checkout_problem"))

    def test_failed_record_write_leaves_no_evidence_behind(self):
        with mock.patch.object(run_capture, "save", side_effect=OSError("disk full")):
            self.assertEqual(self.run_suite("unit", "head")[0], 2)
        self.assertEqual([p for p in (self.out / "evidence").rglob("*") if p.is_file()], [])
        self.assertEqual(self.run_suite("unit", "head")[0], 0)
        self.assertEqual([r["id"] for r in self.saved()["runs"]], ["RUN-001"])

    def test_manual_capture_saved_inside_the_checkout_is_not_dirt(self):
        shot = self.repo / "shot.png"
        shot.write_bytes(fixtures.PNG)
        code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(shot))
        self.assertEqual(code, 0, text)
        self.assertIn("shot.png is an untracked file in the checkout; delete it now", text)
        shot.unlink()
        # Hidden only by a local exclude, it still makes later runs dirty: the warning stands.
        exclude = self.repo / ".git/info/exclude"
        exclude.write_text(exclude.read_text() + "local.png\n")
        local = self.repo / "local.png"
        local.write_bytes(fixtures.PNG + b"local")
        code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(local))
        self.assertEqual(code, 0, text)
        self.assertIn("local.png is an untracked file in the checkout; delete it now", text)
        local.unlink()
        (self.repo / "out").mkdir()
        ignored = self.repo / "out/shot.png"                   # out/ is ignored: nothing to warn about
        ignored.write_bytes(fixtures.PNG + b"2")
        code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(ignored))
        self.assertEqual(code, 0, text)
        self.assertNotIn("warning", text)
        (self.repo / "other.txt").write_text("uncommitted")
        self.assertEqual(fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(ignored))[0], 1)

    def test_a_capture_in_an_ignored_submodule_path_or_over_a_tracked_file(self):
        module = self.scratch / "module"
        module.mkdir()
        fixtures.git(module, "init", "-q")
        (module / ".gitignore").write_text("shots/\n")
        fixtures.git(module, "add", ".")
        fixtures.git(module, "commit", "-q", "-m", "ignore shots")
        fixtures.git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(module), "vendor")
        (self.repo / "docs").mkdir()
        (self.repo / "docs/shot.png").write_bytes(fixtures.PNG + b"old")
        fixtures.git(self.repo, "add", "docs")
        fixtures.git(self.repo, "commit", "-q", "-m", "vendor and a committed picture")
        out = self.tmp / "advice"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo), "--head", "HEAD")
        (self.repo / "vendor/shots").mkdir()
        inside = self.repo / "vendor/shots/shot.png"           # ignored by the submodule that owns it
        inside.write_bytes(fixtures.PNG + b"sub")
        code, text = fixtures.quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(inside))
        self.assertEqual(code, 0, text)
        self.assertNotIn("warning", text)
        tracked = self.repo / "docs/shot.png"                  # a browser overwrote a committed file
        tracked.write_bytes(fixtures.PNG + b"new")
        code, text = fixtures.quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(tracked))
        self.assertEqual(code, 1, text)                        # refused, never "delete it"
        self.assertIn("tracked change: M docs/shot.png", text)

    def test_init_refuses_base_equal_to_head_and_output_inside_the_repo(self):
        for out, base in ((self.tmp / "fresh", "HEAD"), (self.repo / "out" / "report", "HEAD~1")):
            with self.subTest(out=out):
                code, text = fixtures.quiet(record.main, "init", str(out), "--feature", "f",
                                            "--repo", str(self.repo), "--head", "HEAD", "--base", base)
                self.assertEqual(code, 1, text)
                self.assertFalse((out / vrecord.RECORD).exists())

    def test_base_run_without_a_pinned_base_names_the_alternative(self):
        out = self.tmp / "nobase"
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "f",
                                        "--repo", str(self.repo), "--head", "HEAD")[0], 0)
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base",
                                    "--junit", "out/junit.xml", "--", sys.executable, "-c", "pass")
        self.assertEqual(code, 1)
        self.assertIn("no base is pinned", text)


    def test_local_git_settings_cannot_hide_a_change(self):
        new = self.repo / "test_hidden.py"
        new.write_text("# uncommitted test\n")
        (self.repo / ".git/info/exclude").write_text("test_hidden.py\n")
        self.assertTrue(vrecord.git_dirty(self.repo))
        new.unlink()
        original = (self.repo / "suite.py").read_text()
        for flag in ("--skip-worktree", "--assume-unchanged"):
            with self.subTest(flag=flag):
                fixtures.git(self.repo, "update-index", flag, "suite.py")
                self.assertFalse(vrecord.git_dirty(self.repo), "an unchanged marked file is clean")
                (self.repo / "suite.py").write_text(original + "# hidden edit\n")
                self.assertIn("differs from the index", vrecord.dirty_reason(self.repo))
                (self.repo / "suite.py").write_text(original)
                fixtures.git(self.repo, "update-index", flag.replace("--", "--no-"), "suite.py")
        self.assertFalse(vrecord.git_dirty(self.repo))

    def test_deleted_hidden_index_file_is_dirty_outside_a_sparse_checkout(self):
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                fixtures.git(self.repo, "update-index", flag, "suite.py")
                (self.repo / "suite.py").rename(self.scratch / "suite.py")
                self.assertIn("is missing", vrecord.dirty_reason(self.repo))
                (self.scratch / "suite.py").rename(self.repo / "suite.py")
                fixtures.git(self.repo, "update-index", flag.replace("--", "--no-"), "suite.py")
        (self.repo / "docs").mkdir()
        (self.repo / "docs/guide.txt").write_text("guide\n")
        fixtures.git(self.repo, "add", "docs")
        fixtures.git(self.repo, "commit", "-q", "-m", "docs")
        fixtures.git(self.repo, "sparse-checkout", "set", "--no-cone", "/*", "!/docs/")
        self.assertFalse((self.repo / "docs/guide.txt").exists())
        self.assertIsNone(vrecord.dirty_reason(self.repo))

    def test_hidden_index_entry_mode_and_type_changes_are_dirty(self):
        script = self.repo / "suite.py"
        fixtures.git(self.repo, "update-index", "--assume-unchanged", "suite.py")
        script.chmod(0o755)
        self.assertIn("executable bit", vrecord.dirty_reason(self.repo))
        fixtures.git(self.repo, "config", "core.fileMode", "false")
        self.assertIsNone(vrecord.dirty_reason(self.repo))
        fixtures.git(self.repo, "config", "core.fileMode", "true")
        script.chmod(0o644)
        content = script.read_text()
        script.unlink()
        (self.scratch / "suite.py").write_text(content)
        script.symlink_to(self.scratch / "suite.py")
        self.assertIn("changed type", vrecord.dirty_reason(self.repo))
        script.unlink()
        script.write_text(content)
        self.assertIsNone(vrecord.dirty_reason(self.repo))

    def test_hidden_entry_with_a_newline_in_its_name_is_compared_whole(self):
        tricky = self.repo / "a\nb.txt"
        tricky.write_text("original\n")
        fixtures.git(self.repo, "add", "--", "a\nb.txt")
        fixtures.git(self.repo, "commit", "-q", "-m", "tricky name")
        fixtures.git(self.repo, "update-index", "--assume-unchanged", "--", "a\nb.txt")
        (self.repo / "a").write_text("original\n")          # decoys with the halves of the name
        (self.repo / "b.txt").write_text("other\n")
        tricky.write_text("changed\n")
        self.assertIn("a\nb.txt differs from the index", vrecord.dirty_reason(self.repo) or "")
        tricky.write_text("original\n")
        (self.repo / "a").unlink()
        (self.repo / "b.txt").unlink()
        self.assertIsNone(vrecord.dirty_reason(self.repo))

    def test_quoted_hidden_entry_cannot_borrow_another_files_hash(self):
        # --stdin-paths interprets a leading quote as Git's C-style quoting, so sending this
        # literal name without encoding would hash decoy.py instead of the marked source file.
        name = '"decoy.py"'
        source = self.repo / name
        source.write_text("original\n")
        (self.repo / "decoy.py").write_text("original\n")
        fixtures.git(self.repo, "add", ".")
        fixtures.git(self.repo, "commit", "-q", "-m", "quoted source")
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                fixtures.git(self.repo, "update-index", flag, "--", name)
                try:
                    self.assertIsNone(vrecord.dirty_reason(self.repo))
                    source.write_text("changed\n")
                    self.assertIn(f"{name} differs from the index", vrecord.dirty_reason(self.repo) or "")
                finally:
                    source.write_text("original\n")
                    fixtures.git(self.repo, "update-index", flag.replace("--", "--no-"), "--", name)

    def test_batch_hashes_keep_literal_names_and_path_dependent_filters(self):
        # The index is an independent oracle: git add knows the exact filename and runs its
        # own clean filter with that path, including Unicode, a backslash and a newline.
        names = ['"plain.txt"', '"non-ASCII-\u65e5\\line\nfile.txt"', "ordinary.txt"]
        fixtures.git(self.repo, "config", "filter.pathy.clean", "sh -c 'cat; printf %s \"$1\"' - %f")
        fixtures.git(self.repo, "config", "filter.pathy.smudge", "cat")
        (self.repo / ".gitattributes").write_text("*.txt* filter=pathy\n")
        for name in names:
            (self.repo / name).write_bytes(b"source bytes\r\n")
        fixtures.git(self.repo, "add", ".")
        fixtures.git(self.repo, "commit", "-q", "-m", "filtered literal names")
        expected = [vrecord.git(self.repo, "rev-parse", f"HEAD:{name}") for name in names]
        with mock.patch.object(vrecord.subprocess, "run", wraps=subprocess.run) as calls:
            self.assertEqual(vrecord.hashed_through_filters(self.repo, names), expected)
        self.assertEqual(sum("hash-object" in call.args[0] for call in calls.call_args_list), 1)

    def test_quoted_non_utf8_name_is_hashed_as_its_original_bytes(self):
        name = os.fsdecode(b'"not\xe9s.txt"')
        try:
            (self.repo / name).write_bytes(b"original\n")
        except OSError as exc:
            if exc.errno != errno.EILSEQ:
                raise
            self.skipTest("this file system only stores UTF-8 names (APFS)")
        fixtures.git(self.repo, "add", "--", name)
        fixtures.git(self.repo, "commit", "-q", "-m", "quoted non-UTF-8 name")
        expected = vrecord.git(self.repo, "rev-parse", f"HEAD:{name}")
        self.assertEqual(vrecord.hashed_through_filters(self.repo, [name]), [expected])

    def test_head_capture_cannot_count_a_quoted_hidden_change(self):
        source = self.repo / '"decoy.py"'
        source.write_text("original\n")
        (self.repo / "decoy.py").write_text("original\n")
        fixtures.git(self.repo, "add", ".")
        fixtures.git(self.repo, "commit", "-q", "-m", "quoted source")
        self.out = self.tmp / "quoted-report"
        code, text = fixtures.quiet(record.main, "init", str(self.out), "--feature", "f",
                                    "--repo", str(self.repo), "--head", "HEAD")
        self.assertEqual(code, 0, text)
        fixtures.git(self.repo, "update-index", "--assume-unchanged", "--", source.name)
        source.write_text("changed\n")
        code, text = self.run_suite("unit", "head")
        self.assertEqual(code, 3, text)
        self.assertIn("DIRTY", text)
        self.assertTrue(self.saved()["runs"][0]["dirty"])

    def test_ignore_stat_and_workstation_files_are_not_dirt(self):
        fixtures.git(self.repo, "config", "core.ignoreStat", "true")
        fixtures.git(self.repo, "update-index", "--assume-unchanged", "suite.py", "status.txt", ".gitignore")
        for name in (".DS_Store", "out2/._cart.png", ".idea/workspace.xml", "suite.py.swp"):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
        self.assertIsNone(vrecord.dirty_reason(self.repo))

    def test_disabling_fsmonitor_preserves_the_index_and_detects_changes(self):
        marker = self.scratch / "fsmonitor-called"
        hook = self.scratch / "fsmonitor.sh"
        hook.write_text("#!/bin/sh\n: > " + shlex.quote(str(marker)) + "\nprintf 'token\\0'\n")
        hook.chmod(0o755)
        fixtures.git(self.repo, "config", "core.fsmonitor", str(hook))
        fixtures.git(self.repo, "status", "--porcelain")
        self.assertTrue(marker.exists(), "the configured hook must actually be callable")
        marker.unlink()
        # Refresh once before measuring: the normal stat cache can change on the first status.
        self.assertIsNone(vrecord.dirty_reason(self.repo))
        index = self.repo / ".git/index"
        before = index.read_bytes()
        self.assertIsNone(vrecord.dirty_reason(self.repo))
        self.assertEqual(index.read_bytes(), before)
        self.assertFalse(marker.exists(), "evidence checks must not invoke the configured monitor")
        (self.repo / "status.txt").write_text("edited\n")
        self.assertIn("tracked change", vrecord.dirty_reason(self.repo))
        self.assertFalse(marker.exists())

    def test_replacements_fsmonitor_attributes_and_git_environment_cannot_hide_a_change(self):
        (self.repo / "status.txt").write_text("edited\n")
        fixtures.git(self.repo, "add", "status.txt")
        fake = subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               "commit-tree", "-p", "HEAD", "-m", "fake",
                               subprocess.run(["git", "-C", str(self.repo), "write-tree"], capture_output=True,
                                              text=True, check=True).stdout.strip()],
                              capture_output=True, text=True, check=True).stdout.strip()
        fixtures.git(self.repo, "replace", vrecord.git_commit(self.repo), fake)   # index matches the fake tree
        self.assertIn("tracked change", vrecord.dirty_reason(self.repo))
        fixtures.git(self.repo, "replace", "-d", vrecord.git_commit(self.repo))
        fixtures.git(self.repo, "reset", "-q")
        with mock.patch.object(vrecord.subprocess, "run", wraps=subprocess.run) as calls:
            vrecord.dirty_reason(self.repo)
        self.assertTrue(calls.call_args_list)
        self.assertTrue(all("core.fsmonitor=" in call.args[0] for call in calls.call_args_list))
        (self.repo / "status.txt").write_text("pass\n")
        (self.repo / ".git/info/attributes").write_text("*.txt filter=hide\n")
        self.assertIn("attributes outside the repository", vrecord.dirty_reason(self.repo))
        (self.repo / ".git/info/attributes").unlink()
        with mock.patch.dict(os.environ, {"GIT_INDEX_FILE": str(self.scratch / "other-index")}):
            self.assertIsNone(vrecord.dirty_reason(self.repo))

    def test_a_run_needs_junit_and_a_mutant_its_own_worktree(self):
        code, text = fixtures.quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                                    "--", sys.executable, "suite.py")
        self.assertEqual(code, 1, text)
        self.assertIn("--junit PATH is required", text)
        (self.repo / "status.txt").write_text("fail\n")
        code, text = self.run_suite("unit", "mutant")
        self.assertEqual(code, 1, text)
        self.assertIn("is the requester's checkout", text)
        (self.repo / "status.txt").write_text("pass\n")
        (self.repo / ".gitignore").write_text("out/\nscratch/\n")       # even where git would not see it
        nested = self.repo / "scratch/mutant"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(nested), "HEAD")
        (nested / "status.txt").write_text("fail\n")
        code, text = self.run_suite("unit", "mutant", cwd=nested)
        self.assertEqual(code, 1, text)
        self.assertIn("is inside the requester's checkout", text)
        self.assertEqual(self.saved()["runs"], [])

    def test_a_base_run_without_readable_results_says_it_proves_nothing(self):
        tree = self.base_worktree()
        code, text = fixtures.quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "base",
                                    "--cwd", str(tree), "--junit", "out/junit.xml", "--", sys.executable, "-c", "pass")
        self.assertEqual(code, 3, text)
        self.assertIn("NO COUNTEREXAMPLE", text)
        code, text = self.run_suite("unit", "base", status="pass", cwd=tree)
        self.assertEqual(code, 3, text)
        self.assertIn("NO COUNTEREXAMPLE (every case passed)", text)

    def test_unchanged_checkout_cannot_record_a_mutant_run(self):
        tree = self.head_worktree()
        code, text = self.run_suite("unit", "mutant", status="fail", cwd=tree)
        self.assertEqual(code, 1, text)
        self.assertIn("mutant run needs the feature broken", text)
        (tree / "status.txt").write_text("fail\n")
        self.assertEqual(self.run_suite("unit", "mutant", cwd=tree)[0], 0)
        self.assertTrue(self.saved()["runs"][-1]["dirty"])

    def test_unregistrable_media_name_keeps_the_run(self):
        script = ("from pathlib import Path; Path('out/media').mkdir(parents=True, exist_ok=True); "
                  "Path('out/media/' + 'n' * 250 + '.png').write_bytes(b'png'); "
                  "Path('out/junit.xml').write_text(\"<testsuite><testcase name='t'/></testsuite>\")")
        code, text = self.capture_command(script, "--collect", "out/media")
        self.assertEqual(code, 0, text)
        run = self.saved()["runs"][-1]
        self.assertEqual(len(run["artifacts"]), 1)
        art = self.saved()["artifacts"][-1]
        self.assertLess(len(Path(art["path"]).name), 120)
        self.assertTrue(art["origin"].endswith("n" * 250 + ".png"))
        def refuse_media(out, record, src, kind, **fields):
            if kind == "screenshot":
                raise vrecord.RecordError("refused name")
            return vrecord.register_artifact(out, record, src, kind, **fields)

        with mock.patch.object(run_capture, "register_artifact", refuse_media):
            code, text = self.capture_command(script, "--collect", "out/media")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.saved()["runs"][-1]["capture_problems"], ["refused name"])

    def test_committed_picture_is_not_a_manual_capture(self):
        mock_png = self.repo / "mock.png"
        mock_png.write_bytes(fixtures.PNG)
        fixtures.git(self.repo, "add", "mock.png")
        fixtures.git(self.repo, "commit", "-q", "-m", "mock")
        out = self.tmp / "mockreport"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo), "--head", "HEAD")
        code, text = fixtures.quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(mock_png))
        self.assertEqual(code, 1, text)
        self.assertIn("committed to the repository", text)

    def test_merge_cannot_narrow_a_criterion_or_drop_a_failure(self):
        self.run_suite("unit", "head")                   # RUN-001 passes
        self.run_suite("e2e", "head", status="fail")     # RUN-002 fails
        self.assertEqual(self.merge({"criteria": [{
            "id": "AC-001", "statement": "total", "source": "issue", "levels": ["unit", "e2e", "visual"],
            "expected": {"visual": "total"},
            "checks": [{"run": "RUN-001", "test": "cart::test_total", "level": "unit"},
                       {"run": "RUN-002", "test": "cart::test_total", "level": "e2e"}]}]})[0], 0)
        original = (self.out / vrecord.RECORD).read_bytes()
        for change in ({"levels": ["unit", "visual"]}, {"statement": "something easier"}, {"source": "PR"},
                       {"checks": [{"run": "RUN-001", "test": "cart::test_total", "level": "unit"}]}):
            with self.subTest(change=change):
                code, text = self.merge({"criteria": [{"id": "AC-001", **change}]})
                self.assertEqual(code, 1, text)
                self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "levels": ["unit", "e2e", "visual", "video"],
                                                   "verdict": "Failed"}]})[0], 0)
        observation = {"artifact": "ART-006", "level": "visual", "expected": "total", "observed": "blank",
                       "matches": False}
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "observations": [observation]}]})[0], 0)
        code, text = self.merge({"criteria": [{"id": "AC-001", "observations": [dict(observation, matches=True)]}]})
        self.assertEqual(code, 1, text)
        self.assertIn("declare Failed instead", text)


    def test_overlay_is_one_config_the_command_names_and_is_kept_as_evidence(self):
        for name in ("a.verify.config.json", "b.verify.config.json"):
            (self.repo / name).write_text("{}\n")
        code, text = self.run_suite("unit", "head", extra=("--overlay", "a.verify.config.json",
                                                           "--overlay", "b.verify.config.json"),
                                    command=("--config", "a.verify.config.json"))
        self.assertEqual(code, 1, text)
        code, text = self.run_suite("unit", "head", extra=("--overlay", "a.verify.config.json"))
        self.assertEqual(code, 1, text)
        self.assertIn("does not name this overlay", text)
        code, text = self.run_suite("unit", "head", extra=("--overlay", "a.verify.config.json"),
                                    command=("--config=a.verify.config.json",))
        self.assertEqual(code, 3, text)   # recorded; it cannot count
        run = self.saved()["runs"][-1]
        self.assertTrue(run["dirty"])                            # b.verify.config.json is not exempt
        self.assertIn("b.verify.config.json", run["dirty_reason"])
        overlay = next(a for a in self.saved()["artifacts"] if a["id"] == run["overlay_artifact"])
        self.assertEqual((self.out / overlay["path"]).read_text(), "{}\n")

    def test_text_evidence_is_stored_inert_and_repository_diff_drivers_do_not_run(self):
        self.run_suite("unit", "head")
        paths = [a["path"] for a in self.saved()["artifacts"] if a["kind"] in ("log", "junit")]
        self.assertTrue(paths and all(path.endswith(".txt") for path in paths), paths)
        marker = self.scratch / "diff-driver-ran"
        fixtures.git(self.repo, "config", "diff.external", f"touch {marker}")
        (self.repo / "status.txt").write_text("edited\n")
        vrecord.git_tree_digest(self.repo)
        self.assertFalse(marker.exists())

    def test_non_string_artifact_text_is_an_unreadable_record(self):
        self.run_suite("unit", "head")
        data = self.saved()
        data["artifacts"][0]["origin"] = 5
        (self.out / vrecord.RECORD).write_text(json.dumps(data))
        self.assertEqual(fixtures.quiet(render.main, str(self.out))[0], 2)

    def test_uncommitted_ignore_or_attribute_files_are_dirty_outside_tool_caches(self):
        tests = self.repo / "tests"
        tests.mkdir()
        (tests / "test_new.py").write_text("# uncommitted test\n")
        (tests / ".gitignore").write_text("*\n")                 # hides itself and the test
        self.assertIn("tests/.gitignore", vrecord.dirty_reason(self.repo) or "")
        (tests / ".gitignore").unlink()
        (tests / "test_new.py").unlink()
        (self.repo / ".gitattributes").write_text("*.txt filter=hide\n")
        self.assertIn(".gitattributes", vrecord.dirty_reason(self.repo) or "")
        (self.repo / ".gitattributes").unlink()
        markers = {"CACHEDIR.TAG": "Signature: 8a477f597d28d172789f06886806bc55\n# pytest\n",
                   "pyvenv.cfg": "home = /usr/bin\nversion = 3.12.0\n"}
        for cache, marker in ((".pytest_cache", "CACHEDIR.TAG"), (".venv", "pyvenv.cfg"), ("node_modules/x", None)):
            directory = self.repo / cache
            directory.mkdir(parents=True)
            (directory / ".gitignore").write_text("*\n")
            if marker:
                (directory / marker).write_text(markers[marker])
        self.assertIsNone(vrecord.dirty_reason(self.repo))
        # A marker that is not what the tool writes, beside new tests, exempts nothing.
        extra = self.repo / "e2e"
        extra.mkdir()
        (extra / ".gitignore").write_text("*\n")
        (extra / "cart.spec.ts").write_text("// uncommitted\n")
        (extra / "CACHEDIR.TAG").write_text("")
        for config in ("", "home\n", "home =\n"):
            with self.subTest(config=config):
                (extra / "pyvenv.cfg").write_text(config)
                self.assertIn("e2e/.gitignore", vrecord.dirty_reason(self.repo) or "")

    def test_only_the_repositorys_own_ignore_files_exempt_a_directory(self):
        (self.repo / "e2e").mkdir()
        (self.repo / "e2e/.gitignore").write_text("*\n")
        (self.repo / "e2e/cart.spec.ts").write_text("// uncommitted\n")
        exclude = Path(vrecord.git(self.repo, "rev-parse", "--absolute-git-dir")) / "info/exclude"
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text("e2e\n")
        global_ignore = self.scratch / "global-ignore"
        global_ignore.write_text("e2e\n")
        fixtures.git(self.repo, "config", "core.excludesFile", str(global_ignore))
        self.assertIn("e2e/.gitignore", vrecord.dirty_reason(self.repo) or "")
        exclude.write_text("")                      # it would take precedence over core.excludesFile
        elsewhere = self.scratch / "ignores"
        elsewhere.mkdir()
        (elsewhere / ".gitignore").write_text("e2e\n")
        fixtures.git(self.repo, "config", "core.excludesFile", os.path.relpath(elsewhere / ".gitignore", self.repo))
        self.assertIn("e2e/.gitignore", vrecord.dirty_reason(self.repo) or "")
        (self.repo / ".gitignore").write_text("out/\ne2e/\n")
        fixtures.git(self.repo, "commit", "-q", "-am", "ignore e2e")
        self.assertIsNone(vrecord.dirty_reason(self.repo))

    def test_changes_inside_a_submodule_are_dirty_whatever_its_ignore_setting(self):
        module = self.scratch / "module"
        module.mkdir()
        fixtures.git(module, "init", "-q")
        (module / "lib.py").write_text("x = 1\n")
        fixtures.git(module, "add", ".")
        fixtures.git(module, "commit", "-q", "-m", "lib")
        fixtures.git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(module), "vendor")
        fixtures.git(self.repo, "commit", "-q", "-m", "vendor")
        self.assertIsNone(vrecord.dirty_reason(self.repo))
        fixtures.git(self.repo, "config", "submodule.vendor.ignore", "all")
        (self.repo / "vendor/new_test.py").write_text("# untracked\n")
        self.assertIn("vendor", vrecord.dirty_reason(self.repo) or "")
        # A file the run uses on purpose (an overlay, a manual capture) is allowed inside a submodule too.
        self.assertIsNone(vrecord.dirty_reason(self.repo, [self.repo / "vendor/new_test.py"]))
        (self.repo / "vendor/new_test.py").unlink()
        (self.repo / "vendor/lib.py").write_text("x = 2\n")
        self.assertIn("vendor", vrecord.dirty_reason(self.repo) or "")

    def test_generated_directories_the_repository_ignores_stay_clean_and_planted_markers_do_not(self):
        (self.repo / ".gitignore").write_text("out/\nhtmlcov/\n")
        fixtures.git(self.repo, "commit", "-q", "-am", "ignore htmlcov")
        for directory in ("htmlcov", ".idea"):                   # coverage.py and JetBrains write these
            (self.repo / directory).mkdir()
            (self.repo / directory / ".gitignore").write_text("*\n")
        self.assertIsNone(vrecord.dirty_reason(self.repo))
        (self.repo / "tests").mkdir()
        (self.repo / "tests/test_old.py").write_text("# committed\n")
        fixtures.git(self.repo, "add", "tests")
        fixtures.git(self.repo, "commit", "-q", "-m", "tests")
        (self.repo / "tests/test_new.py").write_text("# uncommitted\n")
        (self.repo / "tests/CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55\n")
        (self.repo / "tests/.gitignore").write_text("*\n")
        self.assertIn("tests/.gitignore", vrecord.dirty_reason(self.repo) or "")

    def test_dirty_head_run_is_not_called_unusable(self):
        (self.repo / "notes.txt").write_text("uncommitted")
        (self.repo / "out").mkdir(exist_ok=True)
        code, text = self.capture_command("pass")
        self.assertIn("DIRTY", text)
        self.assertNotIn("UNUSABLE", text)

    def test_coloured_local_diff_config_does_not_reach_the_mutation_diff(self):
        tree = self.head_worktree()
        fixtures.git(tree, "config", "color.diff", "always")
        (tree / "status.txt").write_text("fail\n")
        self.assertEqual(self.run_suite("unit", "mutant", cwd=tree)[0], 0)
        run = self.saved()["runs"][-1]
        diff = next(a for a in self.saved()["artifacts"] if a["id"] == run["mutation"])
        self.assertNotIn("\x1b[", (self.out / diff["path"]).read_text())

    def test_committed_image_elsewhere_in_a_monorepo_is_refused(self):
        (self.repo / "design").mkdir()
        (self.repo / "design/mock.png").write_bytes(fixtures.PNG + b"monorepo mock")
        (self.repo / "pkg").mkdir()
        (self.repo / "pkg/README").write_text("package\n")
        fixtures.git(self.repo, "add", "design", "pkg")
        fixtures.git(self.repo, "commit", "-q", "-m", "monorepo")
        out = self.tmp / "pkgreport"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo / "pkg"), "--head", "HEAD")
        copy = self.scratch / "copy.png"
        copy.write_bytes(fixtures.PNG + b"monorepo mock")
        code, text = fixtures.quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(copy))
        self.assertEqual(code, 1, text)
        self.assertIn("same bytes are committed", text)

    def test_capture_output_names_artifacts_missing_junit_and_unusable_head_runs(self):
        code, text = self.run_suite("unit", "head")
        self.assertIn("  ART-003 screenshot ", text)
        (self.repo / "out/junit.xml").unlink()
        code, text = self.capture_command("pass")                 # writes no JUnit
        self.assertEqual(code, 3, text)   # recorded; it cannot count
        self.assertIn("was not created by this run", self.saved()["runs"][-1]["junit_problem"])
        self.assertIn("UNUSABLE (", text)
        self.assertIn("no unit check can be ok in this output directory", text)

    def test_dirty_reason_counts_every_tracked_change(self):
        (self.repo / "status.txt").write_text("edited\n")
        (self.repo / "suite.py").write_text("# edited\n")
        self.assertIn("(+1 more)", vrecord.dirty_reason(self.repo))

    def test_a_writer_killed_mid_write_does_not_block_the_next_capture(self):
        (self.out / "evidence/log").mkdir(parents=True, exist_ok=True)
        (self.out / "evidence/log/ART-001-output.log.txt").write_text("orphan")   # copied, never saved
        (self.out / ".verification.abc123.tmp").write_text("{")                  # killed inside atomic_write
        code, text = self.run_suite("unit", "head")
        self.assertEqual(code, 0, text)
        self.assertFalse((self.out / ".verification.abc123.tmp").exists())
        self.assertEqual(self.saved()["runs"][-1]["log"], "ART-002")

    def test_test_processes_left_by_a_killed_capture_block_the_checkout(self):
        orphan = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(orphan.wait)
        self.addCleanup(lambda: os.killpg(orphan.pid, 9) if run_capture.group_alive(orphan.pid) else None)
        lock = Path(vrecord.git(self.repo, "rev-parse", "--absolute-git-dir")) / "feature-verify-capture.lock"
        lock.write_text(str(orphan.pid))
        code, text = self.run_suite("unit", "head")
        self.assertEqual(code, 1, text)
        self.assertIn(f"process group {orphan.pid}", text)
        os.killpg(orphan.pid, 9)
        orphan.wait()
        self.assertEqual(self.run_suite("unit", "head")[0], 0)
        self.assertEqual(lock.read_text(), "")

    def test_a_reused_process_id_does_not_block_the_checkout(self):
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(unrelated.wait)
        self.addCleanup(unrelated.kill)
        if not run_capture.process_start(unrelated.pid):
            self.skipTest("process start times are unavailable through both /proc and ps")
        lock = Path(vrecord.git(self.repo, "rev-parse", "--absolute-git-dir")) / "feature-verify-capture.lock"
        lock.write_text(f"{unrelated.pid} 1")              # the killed capture's group started at another time
        self.assertEqual(self.run_suite("unit", "head")[0], 0)
        lock.write_text(f"{unrelated.pid} {run_capture.process_start(unrelated.pid)}")
        self.assertEqual(self.run_suite("unit", "head")[0], 1)

    def test_a_group_this_user_may_not_signal_is_judged_by_its_start_time(self):
        with mock.patch.object(run_capture.os, "killpg", side_effect=PermissionError), \
                mock.patch.object(run_capture, "process_start", return_value="4242"):
            self.assertTrue(run_capture.group_alive(99999, "4242"))       # our tests, now running as root
            self.assertTrue(run_capture.group_alive(99999, ""))
            self.assertFalse(run_capture.group_alive(99999, "17"))        # the ID was reused since
        with mock.patch.object(run_capture.os, "killpg", side_effect=ProcessLookupError):
            self.assertFalse(run_capture.group_alive(99999, "4242"))

    def test_the_tests_can_receive_sigterm(self):
        script = ("import signal, sys; "
                  "sys.exit(1 if signal.SIGTERM in signal.pthread_sigmask(signal.SIG_BLOCK, []) else 0)")
        code, text = self.capture_command(script)
        self.assertEqual(self.saved()["runs"][-1]["exit_code"], 0, text)

    def test_sigterm_kills_the_tests_and_records_nothing(self):
        marker = self.scratch / "survivor"
        # The test holds a pipe open while it runs: its first line says it started, end of file that it is gone.
        os.mkfifo(marker)
        reader = os.open(marker, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, reader)
        script = f"import time; pipe = open({str(marker)!r}, 'w'); print('started', file=pipe, flush=True); time.sleep(60)"
        capture = subprocess.Popen([sys.executable, str(fixtures.SCRIPTS / "run_capture.py"), str(self.out),
                                    "--level", "unit", "--label", "head", "--junit", "out/junit.xml",
                                    "--", sys.executable, "-c", script],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertTrue(select.select([reader], [], [], 30)[0], "the test never started")
        self.assertEqual(os.read(reader, 100), b"started\n")
        capture.terminate()
        self.assertEqual(capture.wait(timeout=10), 128 + signal.SIGTERM)
        self.assertTrue(select.select([reader], [], [], 10)[0], "the test kept running after run_capture was terminated")
        self.assertEqual(os.read(reader, 100), b"")
        self.assertEqual(self.saved()["runs"], [])

    def test_unwritable_output_is_found_before_the_command_runs(self):
        marker = self.repo / "out/ran"
        with mock.patch.object(run_capture.tempfile, "TemporaryFile", side_effect=OSError(30, "Read-only file system")):
            code, text = self.capture_command("from pathlib import Path; Path('out').mkdir(exist_ok=True); "
                                              "Path('out/ran').touch()")
        self.assertEqual(code, 2, text)
        self.assertIn("cannot write evidence", text)
        self.assertFalse(marker.exists())

    def test_the_gate_reads_a_read_only_output_directory(self):
        real_open = vrecord.os.open

        def read_only(path, flags, *args):
            if flags & os.O_CREAT:
                raise OSError(30, "Read-only file system")
            return real_open(path, flags, *args)

        with mock.patch.object(vrecord.os, "open", side_effect=read_only):
            code, text = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertNotEqual(code, 2, text)

    def test_freshness_follows_the_file_systems_clock(self):
        ahead = 5.0                                  # a network mount whose clock runs 5 s ahead
        script = ("import os, time; from pathlib import Path; Path('out').mkdir(exist_ok=True); "
                  "p = Path('out/junit.xml'); p.write_text(\"<testsuite><testcase name='t'/></testsuite>\"); "
                  f"t = time.time() + {ahead}; os.utime(p, (t, t))")
        real = run_capture.filesystem_now
        with mock.patch.object(run_capture, "filesystem_now", side_effect=lambda fd: real(fd) + ahead):
            code, text = self.capture_command(script)
        self.assertEqual(code, 0, text)
        self.assertIn("junit", self.saved()["runs"][-1], self.saved()["runs"][-1].get("junit_problem"))

    def test_dirty_head_run_is_announced_at_capture(self):
        (self.repo / "notes.txt").write_text("uncommitted")
        code, text = self.run_suite("unit", "head")
        self.assertEqual(code, 3, text)   # recorded; it cannot count
        self.assertIn("DIRTY (untracked file notes.txt): this head run does not count", text)

    def test_many_committed_images_do_not_grow_the_git_command_line(self):
        snapshots = self.repo / "snapshots"
        snapshots.mkdir()
        for index in range(3000):
            (snapshots / f"snapshot-{index:05d}.png").write_bytes(b"%d" % index)
        fixtures.git(self.repo, "add", "snapshots")
        fixtures.git(self.repo, "commit", "-q", "-m", "snapshots")
        out = self.tmp / "many"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo), "--head", "HEAD")
        fixtures.git(self.repo, "update-index", "--skip-worktree", *[f"snapshots/snapshot-{i:05d}.png" for i in range(500)])
        shot = self.scratch / "shot.png"
        shot.write_bytes(fixtures.PNG)
        with mock.patch.object(vrecord.subprocess, "run", wraps=subprocess.run) as calls:
            code, text = fixtures.quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(shot))
        self.assertEqual(code, 0, text)
        self.assertLess(max(len(call.args[0]) for call in calls.call_args_list), 50)

    def test_overlay_must_be_the_exact_file_the_command_names(self):
        (self.repo / "configs").mkdir()
        (self.repo / "configs/a.verify.config.json").write_text("{}\n")
        code, text = self.run_suite("unit", "head", extra=("--overlay", "configs/a.verify.config.json"),
                                    command=("--config", "other/a.verify.config.json"))
        self.assertEqual(code, 1, text)
        self.assertIn("does not name this overlay", text)
        for named in ("configs/a.verify.config.json", "./configs/a.verify.config.json",
                      str(self.repo / "configs/a.verify.config.json")):
            with self.subTest(named=named):
                code, text = self.run_suite("unit", "head", extra=("--overlay", "configs/a.verify.config.json"),
                                            command=("--config", named))
                self.assertEqual(code, 0, text)
                self.assertFalse(self.saved()["runs"][-1]["dirty"])

    def test_mutant_run_keeps_its_tracked_diff_and_refuses_untracked_only_changes(self):
        tree = self.head_worktree()
        (tree / "junk.txt").write_text("untracked")
        code, text = self.run_suite("unit", "mutant", status="fail", cwd=tree)
        self.assertEqual(code, 1, text)
        self.assertIn("no tracked change", text)
        (tree / "junk.txt").unlink()
        (tree / "status.txt").write_text("fail\n")
        fixtures.git(tree, "config", "diff.noprefix", "true")      # the diff's paths stay readable
        self.assertEqual(self.run_suite("unit", "mutant", cwd=tree)[0], 0)
        run = self.saved()["runs"][-1]
        diff = next(a for a in self.saved()["artifacts"] if a["id"] == run["mutation"])
        self.assertIn("+fail", (self.out / diff["path"]).read_text())
        self.assertIn("+++ b/status.txt", (self.out / diff["path"]).read_text())
        self.assertIn("tracked change", run["dirty_reason"])

    def test_subproject_text_cannot_hide_a_runner_mutation(self):
        marker = "Subproject commit " + "a" * 40
        before = f'"""\n{marker}\nalpha\nbeta\ngamma\n"""\n'
        after = f'"""\nalpha\nbeta\ngamma\n{marker}\n"""\n'
        (self.repo / "suite.py").write_text(before + fixtures.SUITE)
        fixtures.git(self.repo, "commit", "-q", "-am", "runner contains a submodule example")
        self.out = self.tmp / "runner-subproject-text"
        code, text = fixtures.quiet(record.main, "init", str(self.out), "--feature", "cart total",
                                    "--repo", str(self.repo), "--head", "HEAD", "--base", "HEAD~2")
        self.assertEqual(code, 0, text)
        tree = self.head_worktree()
        changed = fixtures.SUITE.replace('os.environ.get("SUITE_STATUS") or Path("status.txt").read_text().strip()',
                                         '"fail"')
        (tree / "suite.py").write_text(after + changed)
        diff = vrecord.tracked_diff(tree)
        self.assertIn(f"-{marker}", diff)
        self.assertIn(f"+{marker}", diff)
        code, text = self.run_suite("unit", "mutant", cwd=tree)
        self.assertEqual(code, 1, text)
        self.assertIn("suite.py, which the command runs", text)
        self.assertFalse((tree / "out/junit.xml").exists(), "a refused runner must not execute")
        self.assertEqual(self.saved()["runs"], [])
        # The same marker in an untouched runner does not block a real feature mutation.
        (tree / "suite.py").write_text(before + fixtures.SUITE)
        (tree / "status.txt").write_text("fail\n")
        code, text = self.run_suite("unit", "mutant", cwd=tree)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.saved()["runs"][0]["junit"]["failures"], 1)

    def test_a_mutation_inside_a_submodule_is_kept_file_by_file(self):
        module = self.scratch / "module"
        (module / "tests").mkdir(parents=True)
        fixtures.git(module, "init", "-q")
        (module / "tests/test_lib.py").write_text("assert True\n")
        (module / "lib.py").write_text("ok = True\n")
        fixtures.git(module, "add", ".")
        fixtures.git(module, "commit", "-q", "-m", "lib")
        fixtures.git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(module), "vendor")
        fixtures.git(self.repo, "commit", "-q", "-m", "vendor")
        out = self.tmp / "submodule-out"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.requester()),
                       "--head", "HEAD", "--base", "HEAD~1")         # the change adds the submodule
        (self.repo / "vendor/tests/test_lib.py").write_text("assert False\n")
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "mutant",
                                    "--cwd", str(self.repo), "--junit", "out/junit.xml",
                                    "--", sys.executable, "-c", FAILING_SUITE)
        self.assertEqual(code, 1, text)
        self.assertIn("vendor/tests/test_lib.py (test code)", text)
        fixtures.git(self.repo / "vendor", "checkout", "--", "tests")
        (self.repo / "vendor/lib.py").write_text("ok = False\n")
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "mutant",
                                    "--cwd", str(self.repo), "--junit", "out/junit.xml",
                                    "--", sys.executable, "-c", FAILING_SUITE)
        self.assertEqual(code, 0, text)
        saved = json.loads((out / vrecord.RECORD).read_text())
        diff = next(a for a in saved["artifacts"] if a["id"] == saved["runs"][-1]["mutation"])
        self.assertIn("+++ b/vendor/lib.py", (out / diff["path"]).read_text())

    def test_inside_a_moved_submodule_only_the_files_it_changed_are_the_feature(self):
        module = self.scratch / "lib"
        module.mkdir()
        fixtures.git(module, "init", "-q")
        (module / "lib.py").write_text("x = 1\n")
        (module / "harness.py").write_text("ok = True\n")
        fixtures.git(module, "add", ".")
        fixtures.git(module, "commit", "-q", "-m", "v1")
        fixtures.git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(module), "vendor")
        fixtures.git(self.repo, "commit", "-q", "-m", "vendor v1")
        (module / "lib.py").write_text("x = 2\n")
        fixtures.git(module, "commit", "-q", "-am", "v2")
        fixtures.git(self.repo / "vendor", "-c", "protocol.file.allow=always", "pull", "-q", "origin", "HEAD")
        fixtures.git(self.repo, "commit", "-q", "-am", "vendor v2")             # the feature: lib.py inside
        out = self.tmp / "moved-submodule"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.requester()),
                       "--head", "HEAD", "--base", "HEAD~1")
        (self.repo / "vendor/harness.py").write_text("ok = False\n")
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "mutant",
                                    "--cwd", str(self.repo), "--junit", "out/junit.xml",
                                    "--", sys.executable, "-c", FAILING_SUITE)
        self.assertEqual(code, 1, text)
        self.assertIn("vendor/harness.py (not part of the feature)", text)
        fixtures.git(self.repo / "vendor", "checkout", "--", "harness.py")
        (self.repo / "vendor/lib.py").write_text("x = 0\n")
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "mutant",
                                    "--cwd", str(self.repo), "--junit", "out/junit.xml",
                                    "--", sys.executable, "-c", FAILING_SUITE)
        self.assertEqual(code, 0, text)

    def test_files_changed_inside_nested_submodules_are_the_feature(self):
        def repo(path, files):
            path.mkdir()
            fixtures.git(path, "init", "-q")
            for name, text in files.items():
                (path / name).write_text(text)
            fixtures.git(path, "add", ".")
            fixtures.git(path, "commit", "-q", "-m", "v1")
            return path
        inner = repo(self.scratch / "inner", {"src.py": "x = 1\n", "other.py": "y = 1\n"})
        outer = repo(self.scratch / "outer", {"readme.txt": "outer\n"})
        allow = ("-c", "protocol.file.allow=always")
        fixtures.git(outer, *allow, "submodule", "add", "-q", str(inner), "nested")
        fixtures.git(outer, "commit", "-q", "-m", "nested")
        fixtures.git(self.repo, *allow, "submodule", "add", "-q", str(outer), "outer")
        fixtures.git(self.repo, *allow, "submodule", "update", "-q", "--init", "--recursive")
        fixtures.git(self.repo, "commit", "-q", "-m", "outer v1")
        base = vrecord.git(self.repo, "rev-parse", "HEAD")
        nested = self.repo / "outer/nested"
        (nested / "src.py").write_text("x = 2\n")
        fixtures.git(nested, "commit", "-q", "-am", "v2")
        fixtures.git(self.repo / "outer", "commit", "-q", "-am", "nested v2")
        fixtures.git(self.repo, "commit", "-q", "-am", "outer v2")
        head = vrecord.git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(run_capture.feature_files(self.repo, base, head), {"outer/nested/src.py"})
        self.assertIn("outer/nested/other.py", run_capture.feature_files(self.repo, None, head))

    def test_a_submodule_that_replaces_a_file_is_new(self):
        module = self.scratch / "lib"
        module.mkdir()
        fixtures.git(module, "init", "-q")
        (module / "lib.py").write_text("x = 1\n")
        fixtures.git(module, "add", ".")
        fixtures.git(module, "commit", "-q", "-m", "v1")
        (self.repo / "vendor").write_text("placeholder\n")                  # a file, then a submodule there
        fixtures.git(self.repo, "add", "vendor")
        fixtures.git(self.repo, "commit", "-q", "-m", "placeholder")
        base = vrecord.git(self.repo, "rev-parse", "HEAD")
        fixtures.git(self.repo, "rm", "-q", "vendor")
        fixtures.git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(module), "vendor")
        fixtures.git(self.repo, "commit", "-q", "-m", "vendor as a submodule")
        head = vrecord.git(self.repo, "rev-parse", "HEAD")
        self.assertIn("vendor/lib.py", run_capture.feature_files(self.repo, base, head))

    def test_a_mutation_must_stay_inside_the_feature(self):
        tree = self.head_worktree()
        # The pinned change modified status.txt only; suite.py is the test runner the command names.
        (tree / "suite.py").write_text((tree / "suite.py").read_text() + "\nraise SystemExit(1)\n")
        code, text = self.run_suite("unit", "mutant", cwd=tree)
        self.assertEqual(code, 1, text)
        self.assertIn("suite.py (not part of the feature)", text)
        fixtures.git(tree, "checkout", "--", "suite.py")
        (tree / "status.txt").write_text("fail\n")
        self.assertEqual(self.run_suite("unit", "mutant", cwd=tree)[0], 0)

    def test_a_mutant_run_changes_nothing_but_tracked_feature_code(self):
        tree = self.head_worktree()
        (tree / "status.txt").write_text("fail\n")
        (tree / "conftest.py").write_text("raise SystemExit(1)\n")   # untracked, beside the mutation
        code, text = self.run_suite("unit", "mutant", cwd=tree)
        self.assertEqual(code, 1, text)
        self.assertIn("untracked file conftest.py", text)
        (tree / "conftest.py").unlink()
        self.assertEqual(self.run_suite("unit", "mutant", cwd=tree)[0], 0)

    def test_a_mutation_of_the_runner_the_command_names_is_refused(self):
        # The feature changed suite.py too, so it is a feature file; the command still runs it.
        (self.repo / "suite.py").write_text(fixtures.SUITE + "# feature\n")
        fixtures.git(self.repo, "commit", "-q", "-am", "feature touches the runner")
        out = self.tmp / "runner"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                       "--head", "HEAD", "--base", "HEAD~2")
        tree = self.head_worktree()
        (tree / "suite.py").write_text(fixtures.SUITE + "raise SystemExit(1)\n")
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "mutant",
                                    "--cwd", str(tree), "--junit", "out/junit.xml", "--",
                                    sys.executable, "suite.py", fixtures.PNG.hex())
        self.assertEqual(code, 1, text)
        self.assertIn("it changes suite.py, which the command runs", text)

    def test_old_base_tests_cannot_falsify_a_weakened_head_test(self):
        # Only the assertion changes: the product still returns 100 at both commits.
        (self.repo / "product.txt").write_text("100\n")
        test = self.repo / "test_total.py"
        script = ("from pathlib import Path\nimport sys\n"
                  "try:\n    assert int(Path('product.txt').read_text()) == EXPECTED\n"
                  "    failure = ''\nexcept AssertionError:\n"
                  "    failure = '<failure message=\"wrong total\"/>'\n"
                  "Path('out').mkdir(exist_ok=True)\n"
                  "Path('out/junit.xml').write_text('<testsuite><testcase file=\"test_total.py\" "
                  "classname=\"cart\" name=\"test_total\">' + failure + '</testcase></testsuite>')\n"
                  "sys.exit(bool(failure))\n")
        test.write_text(script.replace("EXPECTED", "1000"))
        fixtures.git(self.repo, "add", "product.txt", "test_total.py")
        fixtures.git(self.repo, "commit", "-q", "-m", "old assertion")
        test.write_text(script.replace("EXPECTED", "100"))
        fixtures.git(self.repo, "commit", "-q", "-am", "weaken only the assertion")
        out, tree = self.tmp / "old-tests", self.tmp / "old-tests-base"
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "total is 1000",
                                        "--repo", str(self.repo), "--head", "HEAD", "--base", "HEAD~1")[0], 0)
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")

        def capture(label, level="unit"):
            return fixtures.quiet(run_capture.main, str(out), "--level", level, "--label", label,
                                  "--cwd", str(tree if label == "base" else self.repo),
                                  "--junit", "out/junit.xml", "--", sys.executable, "test_total.py")

        self.assertEqual(capture("head")[0], 0)
        for level in ("unit", "e2e"):
            with self.subTest(level=level):
                code, text = capture("base", level)
                self.assertEqual(code, 1, text)
                self.assertIn("test_total.py differs from its version at the pinned head", text)
        self.assertFalse((tree / "out/junit.xml").exists(), "the old test must not run")
        self.assertEqual(len(vrecord.load(out)["runs"]), 1)
        fragment = self.scratch / "old-tests.json"
        fragment.write_text(json.dumps({"criteria": [{"id": "AC-001", "statement": "total is 1000",
                                                      "levels": ["unit"], "checks": [{"run": "RUN-001",
                                                      "level": "unit", "test": "cart::test_total", "proof": True}]}]}))
        self.assertEqual(fixtures.quiet(record.main, "merge", str(out), str(fragment))[0], 0)
        self.assertEqual(vrecord.evaluate(out, vrecord.load(out))[0]["AC-001"]["levels"]["unit"][0], "weak")
        # With head's actual test, the unchanged product passes at base as well: no counterexample.
        fixtures.git(tree, "checkout", self.saved_head(out), "--", "test_total.py")
        code, text = capture("base")
        self.assertEqual(code, 3, text)
        self.assertIn("NO COUNTEREXAMPLE (every case passed)", text)
        self.assertFalse(vrecord.evaluate(out, vrecord.load(out))[0]["AC-001"]["falsified"][0])

    def test_junit_identifies_old_base_tests_with_unusual_filenames(self):
        package = self.repo / "pkg"
        package.mkdir()
        test = package / "verify_total.py"
        script = ("from pathlib import Path\nimport sys\n"
                  "try:\n    assert 100 == EXPECTED\n    failure = ''\n"
                  "except AssertionError:\n    failure = '<failure message=\"wrong total\"/>'\n"
                  "file = (' file=\"' + sys.argv[1] + '\"') if sys.argv[1] else ''\n"
                  "Path('out').mkdir(exist_ok=True)\n"
                  "Path('out/junit.xml').write_text('<testsuite><testcase' + file + ' classname=\"' "
                  "+ sys.argv[2] + '\" name=\"test_total\">' + failure + '</testcase></testsuite>')\n"
                  "sys.exit(bool(failure))\n")
        test.write_text(script.replace("EXPECTED", "1000"))
        fixtures.git(self.repo, "add", "pkg")
        fixtures.git(self.repo, "commit", "-q", "-m", "unusual test name")
        test.write_text(script.replace("EXPECTED", "100"))
        fixtures.git(self.repo, "commit", "-q", "-am", "weaken unusual test")
        out, tree = self.tmp / "reported-tests", self.tmp / "reported-tests-base"
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                                        "--head", "HEAD", "--base", "HEAD~1")[0], 0)
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")
        for file, classname in (("verify_total.py", "cart"), ("pkg/verify_total.py", "cart"),
                                (str(tree / "pkg/verify_total.py"), "cart"), ("../pkg/verify_total.py", "cart"),
                                ("", "pkg.verify_total.TestTotal"), ("", "pkg/verify_total.py"),
                                ("", "cart")):
            with self.subTest(file=file, classname=classname):
                # The first six identify the source through JUnit alone; putting the source or
                # its reported path in argv would let command matching mask a broken JUnit check.
                command = [sys.executable, "verify_total.py", file, classname]
                if file or classname != "cart":
                    command = [sys.executable, "-c", "import os, runpy, sys; "
                               "sys.argv = [os.environ[k] for k in ('VS002_SOURCE', 'VS002_FILE', 'VS002_CLASS')]; "
                               "runpy.run_path(sys.argv[0], run_name='__main__')"]
                with mock.patch.dict(os.environ, {"VS002_SOURCE": "verify_total.py", "VS002_FILE": file,
                                                  "VS002_CLASS": classname}):
                    code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base",
                                                "--cwd", str(tree / "pkg"), "--junit", "out/junit.xml", "--", *command)
                self.assertEqual(code, 3, text)
                run = self.saved_run(out)
                self.assertIn("pkg/verify_total.py differs from its version at the pinned head", run["checkout_problem"])
                self.assertEqual(run["junit"]["failures"], 1)  # Keep the actual failure, but never count it as proof.

    def test_a_regular_base_test_cannot_stand_for_a_head_symlink(self):
        test = self.repo / "test_total.py"
        test.write_text("suite.py")
        fixtures.git(self.repo, "add", "test_total.py")
        fixtures.git(self.repo, "commit", "-q", "-m", "regular base test")
        test.unlink()
        test.symlink_to("suite.py")
        fixtures.git(self.repo, "add", "test_total.py")
        fixtures.git(self.repo, "commit", "-q", "-m", "head test is a link")
        out, tree = self.tmp / "linked-test", self.tmp / "linked-test-base"
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                                        "--head", "HEAD", "--base", "HEAD~1")[0], 0)
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base",
                                    "--cwd", str(tree), "--junit", "out/junit.xml", "--",
                                    sys.executable, "-c", FAILING_SUITE)
        self.assertEqual(code, 1, text)
        self.assertIn("test_total.py is not a regular file at the pinned head", text)

    def test_base_test_changes_include_helpers_additions_removals_and_renames(self):
        tests = self.repo / "tests"
        tests.mkdir()
        for name, value in (("helper.json", "old"), ("test_removed.py", "removed"),
                            ("test_old.py", "renamed"), (":odd[case].py", "old")):
            (tests / name).write_text(value + "\n")
        other = self.repo / "other/tests/helper.json"
        other.parent.mkdir(parents=True)
        other.write_text("old\n")
        (self.repo / "package.json").write_text('{"old": true}\n')
        fixtures.git(self.repo, "add", "tests", "other", "package.json")
        fixtures.git(self.repo, "commit", "-q", "-m", "base test support")
        (tests / "helper.json").write_text("new\n")
        (tests / ":odd[case].py").write_text("new\n")
        (tests / "test_added.py").write_text("added\n")
        fixtures.git(self.repo, "rm", "-q", "tests/test_removed.py")
        fixtures.git(self.repo, "mv", "tests/test_old.py", "tests/test_new.py")
        other.write_text("new\n")
        (self.repo / "package.json").write_text('{"new": true}\n')
        fixtures.git(self.repo, "add", "tests", "other", "package.json")
        fixtures.git(self.repo, "commit", "-q", "-m", "new tests and support")
        out, tree = self.tmp / "test-changes", self.tmp / "test-changes-base"
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                                        "--head", "HEAD", "--base", "HEAD~1")[0], 0)
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")

        def capture(script=FAILING_SUITE):
            # Run from a subdirectory; changed tests outside it must still be checked.
            return fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base",
                                  "--cwd", str(tree / "tests"), "--junit", "out/junit.xml", "--",
                                  sys.executable, "-c", script)

        code, text = capture()
        self.assertEqual(code, 1, text)
        self.assertIn("differs from its version at the pinned head", text)
        head = self.saved_head(out)
        for name in (":odd[case].py", "helper.json", "test_added.py", "test_new.py"):
            fixtures.git(tree, "checkout", head, "--", ":(literal)tests/" + name)
        fixtures.git(tree, "checkout", head, "--", "other/tests/helper.json")
        # Old names and removed tests must be gone; a head addition alone does not remove them.
        for name in ("test_removed.py", "test_old.py"):
            code, text = capture()
            self.assertEqual(code, 1, text)
            self.assertIn("deleted at the pinned head", text)
            (tree / "tests" / name).unlink()
        code, text = capture()
        self.assertEqual(code, 0, text)
        self.assertEqual((tree / "package.json").read_text(), '{"old": true}\n')
        # Reintroducing a removed test while the command runs invalidates the recorded run.
        code, text = capture("from pathlib import Path; Path('test_removed.py').write_text('old'); " + FAILING_SUITE)
        self.assertEqual(code, 3, text)
        self.assertIn("checkout", self.saved_run(out)["checkout_problem"])

    def test_a_base_test_file_can_become_a_directory_of_head_tests(self):
        tests = self.repo / "tests"
        tests.mkdir()
        replaced = tests / "helpers"
        replaced.write_text("old test support\n")
        (self.repo / "status.txt").write_text("fail\n")
        fixtures.git(self.repo, "add", "tests", "status.txt")
        fixtures.git(self.repo, "commit", "-q", "-m", "base test support file")
        replaced.unlink()
        replaced.mkdir()
        script = ("from pathlib import Path\nimport sys\n"
                  "failed = Path('status.txt').read_text().strip() != 'pass'\n"
                  "Path('out').mkdir(exist_ok=True)\n"
                  "Path('out/junit.xml').write_text('<testsuite><testcase classname=\"cart\" "
                  "name=\"total\" file=\"tests/helpers/test_total.py\">' + "
                  "('<failure/>' if failed else '') + '</testcase></testsuite>')\n"
                  "sys.exit(int(failed))\n")
        (replaced / "test_total.py").write_text(script)
        (replaced / "fixture.json").write_text('{"total": 100}\n')
        (self.repo / "status.txt").write_text("pass\n")
        fixtures.git(self.repo, "add", "tests", "status.txt")
        fixtures.git(self.repo, "commit", "-q", "-m", "feature with reorganized tests")
        out, tree = self.tmp / "test-directory", self.tmp / "test-directory-base"
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                                        "--head", "HEAD", "--base", "HEAD~1")[0], 0)
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")
        (tree / "tests/helpers").unlink()
        shutil.copytree(replaced, tree / "tests/helpers")

        def capture(label="base", command=None):
            return fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", label,
                                  "--cwd", str(tree if label == "base" else self.repo),
                                  "--junit", "out/junit.xml", "--", sys.executable,
                                  *(command or ["tests/helpers/test_total.py"]))

        self.assertEqual(capture("head")[0], 0)
        code, text = capture()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.saved_run(out)["junit"]["failures"], 1)
        self.assertNotIn("checkout_problem", self.saved_run(out))
        # A directory only excuses the removed parent file: every new test and support file
        # must still be present, unchanged. No test command should run on an invalid copy.
        for kind in ("edited", "missing", "symlink", "extra"):
            with self.subTest(kind=kind):
                target = tree / "tests/helpers/fixture.json"
                if kind == "edited":
                    target.write_text("wrong fixture\n")
                elif kind == "missing":
                    target.unlink()
                elif kind == "symlink":
                    target.unlink()
                    target.symlink_to(replaced / "fixture.json")
                else:
                    target = tree / "tests/helpers/extra.py"
                    target.write_text("extra test\n")
                count = len(vrecord.load(out)["runs"])
                code, text = capture()
                self.assertEqual(code, 1, text)
                self.assertEqual(len(vrecord.load(out)["runs"]), count)
                if target.exists() or target.is_symlink():
                    target.unlink()
                if kind != "extra":
                    target.write_text((replaced / "fixture.json").read_text())
        # The directory itself must not be a symlink, even to identical head copies.
        shutil.rmtree(tree / "tests/helpers")
        (tree / "tests/helpers").symlink_to(replaced, target_is_directory=True)
        self.assertEqual(capture()[0], 1)
        (tree / "tests/helpers").unlink()
        shutil.copytree(replaced, tree / "tests/helpers")
        # The post-run check also keeps a completed run whose copied helper was changed.
        code, text = capture(command=["-c", "from pathlib import Path; "
                                    "Path('tests/helpers/fixture.json').write_text('changed'); " + FAILING_SUITE])
        self.assertEqual(code, 3, text)
        self.assertIn("checkout", self.saved_run(out)["checkout_problem"])

    def test_an_unrelated_directory_cannot_replace_a_deleted_base_test(self):
        tests = self.repo / "tests"
        tests.mkdir()
        removed = tests / "old.py"
        removed.write_text("old test\n")
        fixtures.git(self.repo, "add", "tests")
        fixtures.git(self.repo, "commit", "-q", "-m", "base test file")
        fixtures.git(self.repo, "rm", "-q", "tests/old.py")
        fixtures.git(self.repo, "commit", "-q", "-m", "remove old test")
        out, tree = self.tmp / "removed-test-directory", self.tmp / "removed-test-directory-base"
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                                        "--head", "HEAD", "--base", "HEAD~1")[0], 0)
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")
        (tree / "tests/old.py").unlink()
        (tree / "tests/old.py").mkdir()
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base",
                                    "--cwd", str(tree), "--junit", "out/junit.xml", "--",
                                    sys.executable, "-c", FAILING_SUITE)
        self.assertEqual(code, 1, text)
        self.assertIn("tests/old.py was deleted at the pinned head", text)
        self.assertEqual(vrecord.load(out)["runs"], [])

    def test_removing_head_deleted_tests_never_excuses_product_or_setup_deletions(self):
        for name in ("test_removed.py", "obsolete.py", "package.json"):
            (self.repo / name).write_text("old\n")
        fixtures.git(self.repo, "add", "test_removed.py", "obsolete.py", "package.json")
        fixtures.git(self.repo, "commit", "-q", "-m", "base files")
        fixtures.git(self.repo, "rm", "-q", "test_removed.py", "obsolete.py", "package.json")
        fixtures.git(self.repo, "commit", "-q", "-m", "deleted files")
        out, tree = self.tmp / "test-deletions", self.tmp / "test-deletions-base"
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                                        "--head", "HEAD", "--base", "HEAD~1")[0], 0)
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")
        (tree / "test_removed.py").unlink()

        def capture():
            return fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base",
                                  "--cwd", str(tree), "--junit", "out/junit.xml", "--",
                                  sys.executable, "-c", FAILING_SUITE)

        self.assertEqual(capture()[0], 0)
        for name, reason in (("obsolete.py", "is not test code"), ("package.json", "sets up how tests run")):
            with self.subTest(path=name):
                (tree / name).unlink()
                code, text = capture()
                self.assertEqual(code, 1, text)
                self.assertIn(name + " " + reason, text)
                fixtures.git(tree, "checkout", "HEAD", "--", name)

    def test_base_probes_do_not_require_head_tests(self):
        test = self.repo / "test_total.py"
        test.write_text("old test\n")
        fixtures.git(self.repo, "add", "test_total.py")
        fixtures.git(self.repo, "commit", "-q", "-m", "base test")
        test.write_text("new test\n")
        fixtures.git(self.repo, "commit", "-q", "-am", "changed test")
        out, tree = self.tmp / "probe-tests", self.tmp / "probe-tests-base"
        self.assertEqual(fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                                        "--head", "HEAD", "--base", "HEAD~1")[0], 0)
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")
        for level in ("output", "perf"):
            with self.subTest(level=level):
                options = ("--repeat", "1", "--warmup", "0") if level == "perf" else ()
                code, text = fixtures.quiet(run_capture.main, str(out), "--level", level, "--label", "base",
                                            "--cwd", str(tree), *options, "--", sys.executable, "-c", "print('probe')")
                self.assertEqual(code, 0, text)
                self.assertEqual((tree / "test_total.py").read_text(), "old test\n")

    def test_a_base_run_is_the_old_code_with_tests_copied_from_head(self):
        (self.repo / "tests").mkdir()
        (self.repo / "tests/test_cart.py").write_text("# the new test\n")
        (self.repo / "package.json").write_text('{"type": "module"}\n')
        (self.repo / "out/tests").mkdir(parents=True)                   # out/ is ignored at base
        (self.repo / "out/tests/test_hidden.py").write_text("# forced in\n")
        fixtures.git(self.repo, "add", "tests", "package.json")
        fixtures.git(self.repo, "add", "-f", "out/tests/test_hidden.py")
        fixtures.git(self.repo, "commit", "-q", "-m", "feature test")
        out = self.tmp / "base-rules"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                       "--head", "HEAD", "--base", "HEAD~2")
        tree = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~2")
        # Every added test, including one ignored by base, is part of head's required test copy.
        fixtures.git(tree, "checkout", self.saved_head(out), "--", "out/tests/test_hidden.py")

        def capture():
            return fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base", "--cwd", str(tree),
                                  "--junit", "out/junit.xml", "--", sys.executable, "suite.py", fixtures.PNG.hex())
        (tree / "suite.py").write_text(fixtures.SUITE + "# forced to fail\n")        # the runner, edited
        code, text = capture()
        self.assertEqual(code, 1, text)
        self.assertIn("suite.py is not test code", text)
        fixtures.git(tree, "checkout", "--", "suite.py")
        (tree / "tests").mkdir()
        (tree / "tests/test_cart.py").write_text("# rewritten\n")                   # not head's version
        code, text = capture()
        self.assertEqual(code, 1, text)
        self.assertIn("tests/test_cart.py differs from its version at the pinned head", text)
        (tree / "tests/test_other.py").write_text("# made up\n")
        fixtures.git(tree, "checkout", self.saved_head(out), "--", "tests/test_cart.py")
        code, text = capture()
        self.assertEqual(code, 1, text)
        self.assertIn("tests/test_other.py is not a file at the pinned head", text)
        (tree / "tests/test_other.py").unlink()
        # An untracked .gitignore beside the copies hides a conftest.py that fails every test.
        (tree / "tests/.gitignore").write_text("*\n")
        (tree / "tests/conftest.py").write_text("raise SystemExit(1)\n")
        code, text = capture()
        self.assertEqual(code, 1, text)
        self.assertIn("tests/.gitignore changes which files git reports", text)
        (tree / "tests/.gitignore").unlink()
        (tree / "tests/conftest.py").unlink()
        fixtures.git(tree, "reset", "-q")                                            # copied, not staged
        (tree / ".DS_Store").write_bytes(b"\0")                                     # a workstation file
        code, text = capture()
        self.assertEqual(code, 0, text)
        # A copy the base's own ignore rules hide is checked all the same.
        (tree / "out/tests").mkdir(parents=True, exist_ok=True)
        (tree / "out/tests/test_hidden.py").write_text("# altered\n")
        meta = json.loads((out / vrecord.RECORD).read_text())["meta"]
        self.assertIn("out/tests/test_hidden.py differs", run_capture.base_changes_problem(tree, meta, []) or "")
        # A copy found before the run is never excused as the overlay, even as a link to it.
        overlay = (tree / "verify.config.json").resolve()               # as run_capture.py names it
        overlay.write_text("{}")
        (tree / "out/tests/test_hidden.py").unlink()
        (tree / "out/tests/test_hidden.py").symlink_to(overlay)
        self.assertIn("out/tests/test_hidden.py is removed or not a regular file",
                      run_capture.base_changes_problem(tree, meta, [overlay], required=["out/tests/test_hidden.py"])
                      or "")
        (tree / "out/tests/test_hidden.py").unlink()
        overlay.unlink()
        fixtures.git(tree, "checkout", self.saved_head(out), "--", "out/tests/test_hidden.py")
        # A command that rewrites a copied test while it runs leaves a run that cannot count.
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base", "--cwd", str(tree),
                                    "--junit", "out/junit.xml", "--", sys.executable, "-c",
                                    "open('tests/test_cart.py', 'a').write('# rewritten\\n'); " + FAILING_SUITE)
        self.assertEqual(code, 3, text)
        self.assertIn("base checkout changed while the command ran", self.saved_run(out)["checkout_problem"])
        fixtures.git(tree, "checkout", self.saved_head(out), "--", "tests/test_cart.py")
        fixtures.git(tree, "reset", "-q")
        # ...and so does one that deletes the copy before it exits.
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base", "--cwd", str(tree),
                                    "--junit", "out/junit.xml", "--", sys.executable, "-c",
                                    "import os; os.remove('tests/test_cart.py'); " + FAILING_SUITE)
        self.assertEqual(code, 3, text)
        self.assertIn("tests/test_cart.py is removed", self.saved_run(out)["checkout_problem"])
        fixtures.git(tree, "checkout", self.saved_head(out), "--", "tests/test_cart.py")
        fixtures.git(tree, "reset", "-q")
        # Written as a checkout under core.autocrlf writes it, it is still head's...
        meta = json.loads((out / vrecord.RECORD).read_text())["meta"]
        fixtures.git(tree, "config", "core.autocrlf", "true")
        (tree / "tests/test_cart.py").write_bytes(b"# the new test\r\n")
        self.assertIsNone(run_capture.base_changes_problem(tree, meta, []))
        # ...but a newline more (a golden file's expected bytes) is not, whatever the line endings.
        (tree / "tests/test_cart.py").write_bytes(b"# the new test\r\n\r\n")
        self.assertIn("differs", run_capture.base_changes_problem(tree, meta, []) or "")
        fixtures.git(tree, "config", "core.autocrlf", "false")
        (tree / "tests/test_cart.py").write_bytes(b"# the new test\n\n")
        self.assertIn("differs", run_capture.base_changes_problem(tree, meta, []) or "")
        (tree / "tests/test_cart.py").write_bytes(b"# the new test\n")
        self.assertIsNone(run_capture.base_changes_problem(tree, meta, []))
        (tree / "tests/test_cart.py").chmod(0o755)                                 # head has it 100644
        self.assertIn("executable bit", run_capture.base_changes_problem(tree, meta, []) or "")
        (tree / "tests/test_cart.py").chmod(0o645)                 # git tracks the owner's bit only
        self.assertIsNone(run_capture.base_changes_problem(tree, meta, []))
        # A manifest or runner configuration stays base's: head's may break the run by itself.
        fixtures.git(tree, "checkout", self.saved_head(out), "--", "package.json")
        fixtures.git(tree, "reset", "-q")
        self.assertIn("package.json sets up how tests run", run_capture.base_changes_problem(tree, meta, []) or "")

    def saved_run(self, out):
        return json.loads((out / vrecord.RECORD).read_text())["runs"][-1]

    def saved_head(self, out):
        return json.loads((out / vrecord.RECORD).read_text())["meta"]["head"]

    def test_symlinks_stat_settings_and_odd_names_cannot_hide_a_change(self):
        overlay = self.repo / "verify.config.json"
        overlay.write_text("{}")
        self.assertIsNone(vrecord.dirty_reason(self.repo, [overlay]))
        (self.repo / "cart_impl.py").symlink_to("verify.config.json")             # another file, same target
        self.assertIn("cart_impl.py", vrecord.dirty_reason(self.repo, [overlay]) or "")
        (self.repo / "cart_impl.py").unlink()
        overlay.unlink()
        # Same size, mtime restored: local stat settings must not vouch for the old content.
        fixtures.git(self.repo, "config", "core.checkStat", "minimal")
        fixtures.git(self.repo, "config", "core.trustctime", "false")
        status = self.repo / "status.txt"
        stat = status.stat()
        status.write_text("fail\n")
        os.utime(status, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertIn("status.txt", vrecord.dirty_reason(self.repo) or "")
        # Restored by hand: under those settings git checkout itself may take the file as unchanged.
        fixtures.git(self.repo, "config", "--unset", "core.checkStat")
        fixtures.git(self.repo, "config", "--unset", "core.trustctime")
        status.write_text("pass\n")
        self.assertIsNone(vrecord.dirty_reason(self.repo))

    def test_a_name_that_is_not_utf8_is_recorded_as_dirty(self):
        # Recorded, not a crash after the tests ran.
        odd = self.repo / os.fsdecode(b"not\xe9s.txt")
        try:
            odd.write_text("x")
        except OSError as exc:
            if exc.errno != errno.EILSEQ:
                raise
            self.skipTest("this file system only stores UTF-8 names (APFS)")
        code, text = self.run_suite("unit", "head")
        self.assertEqual(code, 3, text)
        run = self.saved()["runs"][-1]
        self.assertTrue(run["dirty"])
        self.assertIn(os.fsdecode(b"not\xe9s.txt"), run["dirty_reason"])

    def test_a_tracked_config_cannot_be_named_as_the_overlay(self):
        (self.repo / "verify.config.json").write_text("{}")
        fixtures.git(self.repo, "add", "verify.config.json")
        fixtures.git(self.repo, "commit", "-q", "-m", "a committed config")
        (self.repo / "verify.config.json").write_text('{"forced": "failure"}')
        code, text = fixtures.quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                                    "--junit", "out/junit.xml", "--overlay", "verify.config.json", "--",
                                    sys.executable, "suite.py", "--config", "verify.config.json")
        self.assertEqual(code, 1, text)
        self.assertIn("verify.config.json is tracked", text)
        (self.repo / "alias").symlink_to("real", target_is_directory=True)
        (self.repo / "real").mkdir()
        (self.repo / "real/verify.config.json").write_text("{}")
        code, text = fixtures.quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                                    "--junit", "out/junit.xml", "--overlay", "alias/verify.config.json", "--",
                                    sys.executable, "suite.py", "--config", "alias/verify.config.json")
        self.assertEqual(code, 1, text)
        self.assertIn("without symlinks", text)
        (self.repo / "alias").unlink()
        (self.repo / "real/verify.config.json").unlink()
        (self.repo / "real").rmdir()
        # Committed at the pinned head and untracked in a base worktree: still head's file.
        tree = self.tmp / "base-overlay"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD~1")
        out = self.tmp / "overlay-at-head"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo),
                       "--head", "HEAD", "--base", "HEAD~1")
        (tree / "verify.config.json").write_text('{"forced": "failure"}')
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "base",
                                    "--cwd", str(tree), "--junit", "out/junit.xml", "--overlay", "verify.config.json",
                                    "--", sys.executable, "suite.py", "--config", "verify.config.json")
        self.assertEqual(code, 1, text)
        self.assertIn("verify.config.json is committed at the pinned head", text)
        (tree / "sub").mkdir()
        (tree / "sub/verify.config.json").write_text('{"forced": "failure"}')
        fixtures.git(self.repo, "rm", "-q", "--cached", "verify.config.json")
        (self.repo / "sub").mkdir()
        (self.repo / "sub/verify.config.json").write_text("{}")
        fixtures.git(self.repo, "add", "sub")
        fixtures.git(self.repo, "commit", "-q", "-m", "config in a subdirectory")
        sub_out = self.tmp / "overlay-in-sub"
        fixtures.quiet(record.main, "init", str(sub_out), "--feature", "f", "--repo", str(self.repo),
                       "--head", "HEAD", "--base", "HEAD~2")
        code, text = fixtures.quiet(run_capture.main, str(sub_out), "--level", "unit", "--label", "base",
                                    "--cwd", str(tree / "sub"), "--junit", "out/junit.xml", "--overlay",
                                    "verify.config.json", "--", sys.executable, "x.py", "--config", "verify.config.json")
        self.assertEqual(code, 1, text)
        self.assertIn("verify.config.json is committed at the pinned head", text)

    def test_evidence_the_saved_record_cites_survives_a_late_signal(self):
        data = vrecord.load(self.out)
        source = self.scratch / "late.log"
        source.write_text("log")
        with self.assertRaises(KeyboardInterrupt):
            with vrecord.registering(self.out, data):
                art = vrecord.register_artifact(self.out, data, source, "log")
                vrecord.save(self.out, data)
                raise KeyboardInterrupt                                              # after the replace
        self.assertTrue((self.out / art["path"]).is_file())
        self.assertEqual(vrecord.artifact_problems(self.out, vrecord.load(self.out)), {})

    def test_a_mutation_is_read_from_the_top_of_the_repository(self):
        # diff.relative would leave a mutation outside the run's directory out of its diff.
        fixtures.git(self.repo, "config", "diff.relative", "true")
        tree = self.head_worktree()
        (tree / "status.txt").write_text("fail\n")
        (tree / "sub").mkdir()
        code, text = fixtures.quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "mutant",
                                    "--cwd", str(tree / "sub"), "--junit", "out/junit.xml", "--",
                                    sys.executable, "-c", FAILING_SUITE)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.saved()["runs"][-1]["cwd_in_repo"], "sub")
        mutation = next(a for a in self.saved()["artifacts"] if a["id"] == self.saved()["runs"][-1]["mutation"])
        self.assertIn("status.txt", (self.out / mutation["path"]).read_text())

    def test_a_copy_through_a_path_dependent_filter_is_refused(self):
        # A clean filter given the path (%f) stores the same bytes differently at each path.
        fixtures.git(self.repo, "config", "filter.pathy.clean", "sh -c 'cat; printf %s \"$1\"' - %f")
        fixtures.git(self.repo, "config", "filter.pathy.smudge", "cat")
        (self.repo / ".gitattributes").write_text("*.png filter=pathy\n")
        (self.repo / "docs").mkdir()
        (self.repo / "a.png").write_bytes(fixtures.PNG + b"first")
        (self.repo / "docs/mock.png").write_bytes(fixtures.PNG + b"mock")
        fixtures.git(self.repo, "add", ".gitattributes", "a.png", "docs")
        fixtures.git(self.repo, "commit", "-q", "-m", "filtered mocks")
        out = self.tmp / "pathy"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo), "--head", "HEAD")
        copy = self.scratch / "capture.png"
        copy.write_bytes((self.repo / "docs/mock.png").read_bytes())
        code, text = fixtures.quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(copy))
        self.assertEqual(code, 1, text)
        self.assertIn("same bytes are committed", text)
        fixtures.git(self.repo, "config", "filter.custom.process", "./tools/filter-daemon")
        fixtures.git(self.repo, "config", "filter.lfsish.process", "git-lfs filter-process")
        fixtures.git(self.repo, "config", "filter.plain.clean", "cat")
        drivers = artifact_capture.path_dependent_filters(self.repo)   # plus any the machine configures
        self.assertLessEqual({"pathy", "custom"}, drivers)
        self.assertNotIn("plain", drivers)
        self.assertNotIn("lfsish", drivers)                            # LFS stores content, not paths

    def test_a_change_that_only_adds_tests_cannot_be_proven_by_a_mutant(self):
        (self.repo / "tests").mkdir()
        (self.repo / "tests/test_status.py").write_text("# new test for existing behaviour\n")
        fixtures.git(self.repo, "add", "tests")
        fixtures.git(self.repo, "commit", "-q", "-m", "tests only")
        out = self.tmp / "tests-only"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.requester()),
                       "--head", "HEAD", "--base", "HEAD~1")
        (self.repo / "status.txt").write_text("fail\n")
        code, text = fixtures.quiet(run_capture.main, str(out), "--level", "unit", "--label", "mutant",
                                    "--cwd", str(self.repo), "--junit", "out/junit.xml",
                                    "--", sys.executable, "-c", FAILING_SUITE)
        # No file is known to be the feature, so which ones the tests read cannot be bounded.
        self.assertEqual(code, 1, text)
        self.assertIn("is test code or test infrastructure", text)

    def test_a_submodule_moved_to_another_commit_is_no_mutation_of_the_feature(self):
        diff = ("diff --git a/vendor b/vendor\nindex 1111111..2222222 160000\n--- a/vendor\n+++ b/vendor\n"
                "@@ -1 +1 @@\n-Subproject commit 1111111\n+Subproject commit 2222222\n")
        dirty = diff.replace("+Subproject commit 2222222", "+Subproject commit 1111111-dirty")
        for text, opaque in ((diff, True), (dirty, False)):
            with self.subTest(opaque=opaque):
                out = self.tmp / f"opaque-{opaque}"
                fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo), "--head", "HEAD")
                saved = vrecord.load(out)
                source = self.scratch / "mutation.diff"
                source.write_text(text)
                art = vrecord.register_artifact(out, saved, source, "other", run="RUN-001", commit=saved["meta"]["head"])
                saved["runs"].append({"id": "RUN-001", "label": "mutant", "mutation": art["id"]})
                paths = vrecord.mutated_files(out, saved, {})["RUN-001"]
                self.assertEqual(vrecord.OPAQUE_SUBMODULE_CHANGE in paths, opaque, paths)

    def test_copy_of_a_filtered_committed_image_is_refused(self):
        (self.repo / ".gitattributes").write_text("*.png text eol=crlf\n")
        (self.repo / "mock.png").write_bytes(fixtures.PNG + b"fake image\r\nline two\r\n")
        fixtures.git(self.repo, "add", ".gitattributes", "mock.png")
        fixtures.git(self.repo, "commit", "-q", "-m", "filtered mock")
        out = self.tmp / "filtered"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo), "--head", "HEAD")
        copy = self.scratch / "capture.png"
        copy.write_bytes((self.repo / "mock.png").read_bytes())
        code, text = fixtures.quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(copy))
        self.assertEqual(code, 1, text)
        self.assertIn("same bytes are committed", text)
        (self.repo / "docs").mkdir()
        (self.repo / "docs/mock2.png").write_bytes(fixtures.PNG + b"second mock\r\n")
        fixtures.git(self.repo, "add", "docs")
        fixtures.git(self.repo, "commit", "-q", "-m", "second mock")
        fixtures.git(self.repo, "sparse-checkout", "set", "--no-cone", "/*", "!/docs/")
        self.assertFalse((self.repo / "docs/mock2.png").exists())
        sparse = self.tmp / "sparse"
        fixtures.quiet(record.main, "init", str(sparse), "--feature", "f", "--repo", str(self.repo), "--head", "HEAD")
        copy.write_bytes(fixtures.PNG + b"second mock\r\n")
        os.utime(copy)
        code, text = fixtures.quiet(artifact_capture.main, str(sparse), "--kind", "screenshot", str(copy))
        self.assertEqual(code, 1, text)
        self.assertIn("same bytes are committed", text)

    def test_manual_capture_must_be_media_of_its_kind_and_not_a_committed_copy(self):
        source = self.repo / "feature2.js"
        source.write_text("uncommitted source")
        shot = self.scratch / "shot.png"
        shot.write_bytes(fixtures.PNG)
        code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot",
                                    str(shot), str(source))
        self.assertEqual(code, 1, text)
        self.assertIn("not a screenshot file", text)
        source.unlink()
        for kind, name, data in (("screenshot", "page.png", b"<html>not a picture</html>"),
                                 ("video", "clip.webm", b"#EXTM3U\n#EXT-X-ENDLIST\n"),
                                 ("trace", "trace.zip", b"not a zip")):
            fake = self.scratch / name
            fake.write_bytes(data)
            code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", kind, str(fake))
            self.assertEqual(code, 1, text)
            self.assertIn(f"content is not a {kind}", text)
        (self.repo / "mock.png").write_bytes(fixtures.PNG + b"mock")
        fixtures.git(self.repo, "add", "mock.png")
        fixtures.git(self.repo, "commit", "-q", "-m", "mock")
        out = self.tmp / "copyreport"
        fixtures.quiet(record.main, "init", str(out), "--feature", "f", "--repo", str(self.repo), "--head", "HEAD")
        copy = self.scratch / "renamed.png"
        copy.write_bytes(fixtures.PNG + b"mock")
        code, text = fixtures.quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(copy))
        self.assertEqual(code, 1, text)
        self.assertIn("same bytes are committed", text)
        self.assertEqual(fixtures.quiet(artifact_capture.main, str(out), "--kind", "screenshot", str(shot))[0], 0)


if __name__ == "__main__":
    unittest.main()
