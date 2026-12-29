"""Scenario completeness, correlated data, immutable plans and review-movie gates."""
import copy
import errno
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

import test_pipeline as fixtures
import test_scenario_capture as capture_fixtures

import render
import scenarios
import summary
import validation
import vrecord
from vrecord import (RecordError, evaluate_all, load, register_artifact, safe_artifact_path,
                     save, sha256_file)


class Scenarios(unittest.TestCase):
    setUp_capture = capture_fixtures.ScenarioCapture.setUp
    capture = capture_fixtures.ScenarioCapture.capture

    def setUp(self):
        self.setUp_capture()
        self.fragment_number = 0
        self.merge({"criteria": [{"id": "AC-001", "levels": ["e2e", "video"],
                                    "expected": {"video": "The same pending order is visible in both apps",
                                                 "before:video": "The old applications lack the order"}}]})

    def merge(self, fragment, expected=0):
        self.fragment_number += 1
        path = self.tmp / f"fragment-{self.fragment_number}.json"
        path.write_text(json.dumps(fragment))
        code, message = fixtures.quiet(fixtures.record.main, "merge", str(self.out), str(path))
        self.assertEqual(code, expected, message)
        return message

    def before(self, mode="normal"):
        base = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
        code, message = self.capture(mode, label="base", cwd=base)
        self.assertEqual(code, 0, message)

    def attempts(self, before_mode="normal"):
        for _ in range(2):
            code, message = self.capture()
            self.assertEqual(code, 0, message)
        self.before(before_mode)
        self.merge({"criteria": [{"id": "AC-001", "verdict": "Verified",
                                  "checks": [{"run": "RUN-001", "level": "e2e", "test": "journey::order", "proof": True}]}]})

    def review(self, after=True, before=True, estimated=False, at_s=1):
        record = load(self.out)
        expected = record["criteria"][0]["expected"]
        observations = []
        for run in record["runs"]:
            state = "before" if run["label"] == "base" else "after"
            if (state == "before" and not before) or (state == "after" and (not after or run["id"] != "RUN-002")):
                continue
            for checkpoint in run["scenario"]["manifest"]["checkpoints"]:
                if "video" not in checkpoint:
                    continue
                path = self.tmp / f"frame-{run['id']}-{checkpoint['id']}.png"
                path.write_bytes(fixtures.PNG_BEFORE if state == "before" else fixtures.PNG)
                frame = register_artifact(self.out, record, path, "keyframe", run=run["id"], commit=run["commit"],
                                          derived_from=checkpoint["video"]["artifact"], at_s=at_s,
                                          at_s_estimated=estimated)
                key = "before:video" if state == "before" else "video"
                observations.append({"artifact": frame["id"], "level": "video", "state": state,
                                     "expected": expected[key], "observed": expected[key], "matches": True})
        save(self.out, record)
        self.merge({"criteria": [{"id": "AC-001", "observations": observations}]})

    def movies(self, after="RUN-002", before="RUN-003"):
        record = load(self.out)
        for run_id in (after, before):
            if run_id is None:
                continue
            run = next(r for r in record["runs"] if r["id"] == run_id)
            source = run["scenario"]
            sources = {source["source_artifact"], source["manifest_artifact"]}
            for checkpoint in source["manifest"]["checkpoints"]:
                sources.update(checkpoint.get("evidence", []))
                if checkpoint.get("video"):
                    sources.add(checkpoint["video"]["artifact"])
            path = self.tmp / f"movie-{run_id}.webm"
            path.write_bytes(fixtures.WEBM + run_id.encode())
            register_artifact(self.out, record, path, "review_video", run=run_id, commit=run["commit"],
                              use_case="UC-001", sources=sorted(sources),
                              input_sha256=scenarios.use_case_input_digest(self.out, record, capture_fixtures.plan(), run),
                              chapters=[{"checkpoint": cp["id"], "start_s": index * 2, "end_s": index * 2 + 2}
                                        for index, cp in enumerate(capture_fixtures.plan()["checkpoints"])], video_duration_s=6)
        save(self.out, record)

    def complete(self, before_mode="normal"):
        self.attempts(before_mode)
        self.review()
        self.movies()

    def evaluated(self, require_video=True):
        return scenarios.evaluate_use_cases(self.out, load(self.out), require_video=require_video)["UC-001"]

    def rewrite_json(self, record, aid, value):
        artifact = next(a for a in record["artifacts"] if a["id"] == aid)
        path = safe_artifact_path(self.out, artifact["path"])
        path.write_text(json.dumps(value))
        artifact.update(sha256=sha256_file(path), bytes=path.stat().st_size)

    def change_manifest(self, record, run, change):
        scenario = run["scenario"]
        raw_art = next(a for a in record["artifacts"] if a["id"] == scenario["source_artifact"])
        raw = json.loads(safe_artifact_path(self.out, raw_art["path"]).read_text())
        change(raw)
        change(scenario["manifest"])
        self.rewrite_json(record, scenario["source_artifact"], raw)
        self.rewrite_json(record, scenario["manifest_artifact"], scenario["manifest"])

    def test_complete_same_run_checks_and_reviewed_movies_verify_the_use_case(self):
        self.complete()
        result = self.evaluated()
        self.assertEqual(result["status"], "Verified", result["problems"])
        self.assertEqual(len(result["videos_by_state"]["after"]), 1)
        self.assertEqual(len(result["videos_by_state"]["before"]), 1)
        self.assertEqual(evaluate_all(self.out, load(self.out))[0]["AC-001"]["effective"], "Verified")

    def test_reordered_head_checkpoints_cannot_verify_a_planned_flow(self):
        self.attempts()
        self.review()
        record = load(self.out)
        for run in record["runs"][:2]:
            self.change_manifest(record, run, lambda manifest: manifest["checkpoints"].reverse())
        save(self.out, record)
        self.movies()  # Current movies cannot turn the reversed evidence into the planned flow.
        result = self.evaluated()
        self.assertNotEqual(result["status"], "Verified")
        self.assertIn("checkpoint order", " ".join(result["problems"]))
        self.assertTrue(all(not attempt["integrity_ok"] for attempt in result["attempts"][:2]))
        self.assertEqual(evaluate_all(self.out, load(self.out))[0]["AC-001"]["effective"], "Partial")

    def test_partial_base_checkpoints_must_keep_their_planned_order(self):
        self.attempts(before_mode="missing-db")
        self.review()
        record = load(self.out)
        self.change_manifest(record, record["runs"][-1], lambda manifest: manifest["checkpoints"].reverse())
        save(self.out, record)
        self.movies()
        result = self.evaluated()
        self.assertNotEqual(result["status"], "Verified")
        self.assertIn("checkpoint order", " ".join(result["problems"]))
        self.assertFalse(result["attempts"][-1]["integrity_ok"])
        self.assertEqual(result["videos_by_state"]["before"], [])

    def test_surrogate_paths_plan_text_and_results_survive_capture(self):
        # POSIX paths use surrogateescape; JSON also permits an escaped lone surrogate.
        # Both are preserved by record.py, so digesting and normalizing must preserve them too.
        unusual = chr(0xdcff)
        moved = self.tmp / ("app-" + unusual)
        try:
            self.repo.rename(moved)
            self.repo = moved
        except OSError as error:  # APFS refuses such a path; the plan text and results still apply
            if error.errno != errno.EILSEQ:
                raise
        suite = self.repo / "scenario_suite.py"
        suite.write_text(suite.read_text().replace('correlation = "order-"',
                         'actual["escaped"] = chr(0xdcff)\ncorrelation = "order-"'))
        fixtures.git(self.repo, "commit", "-q", "-am", "exercise escaped JSON values")
        self.out = self.tmp / "escaped-report"
        code, message = fixtures.quiet(fixtures.record.main, "init", str(self.out), "--repo", str(self.repo),
                                       "--head", "HEAD", "--base", "HEAD~1", "--feature", "escaped plan",
                                       "--require-use-cases")
        self.assertEqual(code, 0, message)
        plan = capture_fixtures.plan()
        plan["title"] += unusual
        for checkpoint in plan["checkpoints"]:
            checkpoint["expected"]["after"]["escaped"] = unusual
        self.merge({"criteria": [{"id": "AC-001", "statement": "Values survive capture", "levels": ["e2e"]}],
                    "use_cases": [plan]})
        code, message = self.capture()
        self.assertEqual(code, 0, message)
        record = load(self.out)
        self.assertEqual(len(record["runs"]), 1)
        run = record["runs"][0]
        self.assertEqual(record["use_cases"][0]["title"], plan["title"])
        self.assertEqual(run["cwd"], str(self.repo.resolve()))
        self.assertEqual(run["scenario"]["manifest"]["checkpoints"][0]["actual"]["escaped"], unusual)
        result = self.evaluated(False)
        self.assertEqual(result["attempts"][0]["status"], "ok", result["problems"])

    def test_digest_preserves_utf8_and_distinguishes_literal_surrogate_escapes(self):
        value = {"text": "注文 🛒"}
        previous = hashlib.sha256(scenarios.canonical(value).encode("utf-8")).hexdigest()
        self.assertEqual(scenarios.digest(value), previous)
        self.assertNotEqual(scenarios.digest({"text": chr(0xdcff)}),
                            scenarios.digest({"text": "\\udcff"}))

    def test_explicit_null_scenario_is_rejected_before_evaluation(self):
        self.assertEqual(self.capture()[0], 0)
        record = load(self.out)
        record["runs"][0]["scenario"] = None
        with self.assertRaisesRegex(RecordError, "scenario"):
            save(self.out, record)
        # A malformed external record receives a controlled error from every reader.
        (self.out / vrecord.RECORD).write_text(json.dumps(record))
        with self.assertRaisesRegex(RecordError, "scenario"):
            load(self.out)
        for command in (fixtures.render.main, fixtures.contract_check.main):
            with self.subTest(command=command.__module__):
                code, message = fixtures.quiet(command, str(self.out))
                self.assertEqual(code, 2, message)
                self.assertIn("scenario", message)
        del record["runs"][0]["scenario"]
        validation.validate_record(record)  # An omitted optional field is still well formed.

    def test_digest_agrees_for_raw_capped_and_omitted_evaluation(self):
        self.attempts()
        self.review()
        record = load(self.out)
        raw = evaluate_all(self.out, record, include_use_cases=False)[0]
        capped = evaluate_all(self.out, record)[0]
        run = record["runs"][1]
        digests = [scenarios.use_case_input_digest(self.out, record, capture_fixtures.plan(), run, evaluation)
                   for evaluation in (raw, capped, None)]
        self.assertEqual(len(set(digests)), 1)

    def test_gate_and_dashboard_hash_each_artifact_once(self):
        # Movies, their reviews and every attempt reuse one integrity pass: recordings are large.
        self.complete()
        record = load(self.out)
        hashed = []
        def counted(path):
            hashed.append(Path(path).name)
            return sha256_file(path)
        with mock.patch.object(vrecord, "sha256_file", counted):
            evaluate_all(self.out, record)
            self.assertEqual(len(hashed), len(record["artifacts"]))
            hashed.clear()
            code, message = fixtures.quiet(render.main, str(self.out))
            self.assertEqual(code, 0, message)
            self.assertEqual(len(hashed), len(record["artifacts"]))

    def test_digest_agrees_with_or_without_the_broken_artifacts_passed(self):
        self.complete()
        record = load(self.out)
        evaluation, broken, _ = evaluate_all(self.out, record)
        run = record["runs"][1]
        self.assertEqual(scenarios.use_case_input_digest(self.out, record, capture_fixtures.plan(), run, evaluation),
                         scenarios.use_case_input_digest(self.out, record, capture_fixtures.plan(), run,
                                                         evaluation, broken))

    def test_missing_database_checkpoint_is_a_gap_even_if_the_test_passes(self):
        self.assertEqual(self.capture("missing-db")[0], 3)
        result = self.evaluated(False)
        self.assertNotEqual(result["status"], "Verified")
        self.assertIn("CP-002: checkpoint was not captured", " ".join(result["problems"]))

    def test_complementary_incomplete_attempts_cannot_be_combined(self):
        self.attempts()
        record = load(self.out)
        self.change_manifest(record, record["runs"][0], lambda m: m["checkpoints"].pop(0))
        self.change_manifest(record, record["runs"][1], lambda m: m["checkpoints"].pop(1))
        save(self.out, record)
        result = self.evaluated(False)
        self.assertIn("0 complete passing head attempts", " ".join(result["problems"]))

    def test_foreign_entity_cannot_prove_a_database_checkpoint(self):
        self.assertEqual(self.capture("foreign-correlation")[0], 3)
        result = self.evaluated(False)
        self.assertIn("another correlation_id", " ".join(result["problems"]))
        self.assertEqual(result["attempts"][0]["status"], "weak")

    def test_actual_mismatch_fails_despite_green_junit_and_cannot_be_descoped(self):
        self.attempts()
        record = load(self.out)
        run = record["runs"][0]
        def mismatch(manifest):
            manifest["checkpoints"][1]["actual"]["state"] = "lost"
        self.change_manifest(record, run, mismatch)
        checkpoint = run["scenario"]["manifest"]["checkpoints"][1]
        self.rewrite_json(record, checkpoint["evidence"][0], {"correlation_id": checkpoint["correlation_id"],
                                                               "actual": checkpoint["actual"]})
        save(self.out, record)
        self.assertEqual(self.evaluated(False)["status"], "Failed")
        self.merge({"criteria": [{"id": "AC-001", "verdict": "NotApplicable", "rationale": "attempt to hide failure"}]})
        self.assertEqual(evaluate_all(self.out, load(self.out))[0]["AC-001"]["computed"], "Failed")
        # The client summary names the failure as one, not as unfinished use-case work.
        self.assertEqual(fixtures.quiet(render.main, str(self.out))[0], 0)
        page = (self.out / "summary.html").read_text()
        self.assertIn('<li class="pend Failed">', page)
        self.assertIn(f'<p class="why">Video not done; {summary.TEXT["en"]["use_case_failed"]}</p>', page)
        self.assertNotIn(summary.TEXT["en"]["use_case_open"], page)

    def test_attachment_cannot_be_borrowed_from_another_attempt(self):
        self.attempts()
        record = load(self.out)
        first, second = record["runs"][:2]
        first["scenario"]["manifest"]["checkpoints"][1]["evidence"] = second["scenario"]["manifest"]["checkpoints"][1]["evidence"]
        self.rewrite_json(record, first["scenario"]["manifest_artifact"], first["scenario"]["manifest"])
        save(self.out, record)
        self.assertIn("belongs to another run", " ".join(self.evaluated(False)["problems"]))

    def test_raw_database_values_must_agree_with_the_manifest(self):
        self.attempts()
        record = load(self.out)
        checkpoint = record["runs"][0]["scenario"]["manifest"]["checkpoints"][1]
        self.rewrite_json(record, checkpoint["evidence"][0], {"correlation_id": checkpoint["correlation_id"], "actual": 999})
        save(self.out, record)
        self.assertIn("evidence JSON disagrees", " ".join(self.evaluated(False)["problems"]))

    def test_cached_manifest_cannot_diverge_from_hashed_results(self):
        self.attempts()
        record = load(self.out)
        record["runs"][0]["scenario"]["manifest"]["checkpoints"][0]["actual"] = "forged"
        save(self.out, record)
        self.assertIn("disagrees with its captured JSON", " ".join(self.evaluated(False)["problems"]))

    def test_wrong_system_revision_and_replayed_token_do_not_count(self):
        self.attempts()
        record = load(self.out)
        run = record["runs"][0]
        self.change_manifest(record, run, lambda m: m["systems"].update(shop="another-build"))
        save(self.out, record)
        self.assertIn("system revisions", " ".join(self.evaluated(False)["problems"]))
        run["scenario"]["run_token"] = record["runs"][1]["scenario"]["run_token"]
        save(self.out, record)
        self.assertIn("reuse a run token", " ".join(self.evaluated(False)["problems"]))

    def test_base_can_stop_at_a_missing_feature_without_failing_complete_head(self):
        self.complete(before_mode="missing-db")
        result = self.evaluated()
        self.assertEqual(result["status"], "Verified", result["problems"])
        self.assertIn("CP-002: checkpoint was not captured", " ".join(result["before_gaps"]))

    def test_missing_before_movie_cannot_be_replaced_by_an_after_movie(self):
        self.attempts()
        self.review()
        self.movies(before=None)
        self.assertIn("before review video", " ".join(self.evaluated()["problems"]))

    def test_unreviewed_raw_video_does_not_satisfy_selected_movie_gate(self):
        self.attempts()
        self.movies()
        self.assertIn("no reviewed after raw-video keyframe", " ".join(self.evaluated()["problems"]))

    def test_estimated_or_out_of_segment_review_frames_do_not_count(self):
        self.attempts()
        self.review(estimated=True)
        self.movies()
        self.assertIn("no reviewed after raw-video keyframe", " ".join(self.evaluated()["problems"]))
        for timestamp in (2, 7):
            with self.subTest(timestamp=timestamp):
                record = load(self.out)
                for artifact in record["artifacts"]:
                    if artifact["kind"] == "keyframe":
                        artifact["at_s_estimated"], artifact["at_s"] = False, timestamp
                save(self.out, record)
                self.movies()
                self.assertIn("no reviewed after raw-video keyframe", " ".join(self.evaluated()["problems"]))

    def test_saved_movie_names_as_reviewed_only_frames_the_gate_counts(self):
        import test_use_case_video as movie_tests
        import use_case_video
        self.attempts()
        self.review(estimated=True)
        segments = []
        def encode(binary, scratch, parts, sources, timeout, labels):
            segments.extend(parts)
            return movie_tests.ReviewVideos.fake_encode(binary, scratch, parts, sources, timeout, labels)
        with mock.patch.object(use_case_video.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(use_case_video, "encode", side_effect=encode):
            code, message = fixtures.quiet(use_case_video.main, str(self.out), "UC-001", "--run", "RUN-002")
        self.assertEqual(code, 0, message)
        self.assertIn("No reviewed frame of this screen", movie_tests.shown(segments))
        self.assertNotIn("The same pending order is visible in both apps", movie_tests.shown(segments))

    def test_movie_requires_all_checkpoint_chapters_and_original_sources(self):
        self.complete()
        record = load(self.out)
        movie = next(a for a in record["artifacts"] if a["kind"] == "review_video")
        movie["chapters"].pop(1)
        save(self.out, record)
        self.assertIn("chapters do not cover every", " ".join(self.evaluated()["problems"]))
        movie["chapters"] = [{"checkpoint": cp["id"], "start_s": i * 2, "end_s": i * 2 + 2}
                             for i, cp in enumerate(capture_fixtures.plan()["checkpoints"])]
        movie["sources"] = movie["sources"][:1]
        save(self.out, record)
        self.assertIn("omits original checkpoint evidence", " ".join(self.evaluated()["problems"]))

    def test_chapter_overlap_and_nonfinite_times_are_invalid_records(self):
        self.complete()
        record = load(self.out)
        movie = next(a for a in record["artifacts"] if a["kind"] == "review_video")
        for value in (-1, float("nan"), 100):
            with self.subTest(value=value):
                movie["chapters"][1]["start_s"] = value
                with self.assertRaises(RecordError):
                    validation.validate_record(record)

    def test_new_uncited_failure_and_changed_artifact_stale_existing_summary(self):
        self.attempts()
        self.review()
        # Unit checks and their uncited repetitions are dependencies of a UC summary too.
        def unit(fail=False):
            body = "<failure/>" if fail else ""
            command = ("from pathlib import Path; import sys; "
                       "Path('out/unit.xml').write_text(\"<testsuite><testcase classname='journey' name='unit'>"
                       + body + "</testcase></testsuite>\"); sys.exit(" + str(int(fail)) + ")")
            return fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                                  "--junit", "out/unit.xml", "--", sys.executable, "-c", command)
        self.assertEqual(unit()[0], 0)
        self.merge({"criteria": [{"id": "AC-001", "levels": ["unit", "e2e", "video"],
                                  "checks": [{"run": "RUN-001", "level": "e2e", "test": "journey::order", "proof": True},
                                             {"run": "RUN-004", "level": "unit", "test": "journey::unit"}]}]})
        self.movies()
        record = load(self.out)
        run = record["runs"][1]
        old = scenarios.use_case_input_digest(self.out, record, capture_fixtures.plan(), run)
        self.assertEqual(unit(True)[0], 0)
        record = load(self.out)
        changed = scenarios.use_case_input_digest(self.out, record, capture_fixtures.plan(), run)
        self.assertNotEqual(old, changed)
        self.assertEqual(self.evaluated()["status"], "Failed")
        junit = next(a for a in record["artifacts"] if a["id"] == record["runs"][-1]["junit_artifact"])
        safe_artifact_path(self.out, junit["path"]).write_text("<invalid")
        self.assertNotEqual(changed, scenarios.use_case_input_digest(self.out, record, capture_fixtures.plan(), run))

    def test_plan_and_required_mode_cannot_be_rewritten_after_capture(self):
        changed = capture_fixtures.plan()
        changed["checkpoints"][1]["expected"]["after"] = {"anything": True}
        self.assertIn("cannot change", self.merge({"use_cases": [changed]}, expected=1))
        self.assertIn("pinned", self.merge({"meta": {"require_use_cases": False}}, expected=1))
        self.assertEqual(self.capture()[0], 0)
        extra = capture_fixtures.plan()
        extra["id"] = "UC-002"
        self.assertIn("before the first scenario run", self.merge({"use_cases": [extra]}, expected=1))

    def test_new_unmapped_criterion_cannot_claim_verified_coverage(self):
        self.complete()
        self.merge({"criteria": [{"id": "AC-002", "statement": "Another scenario", "levels": ["e2e"],
                                  "checks": [{"run": "RUN-001", "level": "e2e", "test": "journey::order"}],
                                  "verdict": "Verified"}]})
        record = load(self.out)
        evaluation, broken, _ = evaluate_all(self.out, record)
        self.assertEqual(evaluation["AC-002"]["computed"], "Partial")
        violations = list(fixtures.contract_check.record_violations(record, evaluation, broken))
        self.assertTrue(any("AC-002 is not covered" in message for message in violations))


class ScenarioShapes(unittest.TestCase):
    def test_exact_json_comparison_does_not_confuse_booleans_with_numbers(self):
        self.assertFalse(scenarios.exact_equal({"enabled": True}, {"enabled": 1}))
        self.assertFalse(scenarios.exact_equal([False], [0]))
        self.assertTrue(scenarios.exact_equal({"a": 1, "b": None}, {"b": None, "a": 1}))

    def test_malformed_nested_plan_values_raise_record_error(self):
        for field, value in (("system", []), ("criterion", {}), ("expected", []), ("test", None)):
            with self.subTest(field=field):
                proposed = capture_fixtures.plan()
                proposed["checkpoints"][0][field] = value
                with self.assertRaises(RecordError):
                    scenarios.validate_use_case(proposed)

    def test_manifest_rejects_unknown_claimed_passes_bad_paths_and_bad_time_types(self):
        base = {"use_case": "UC-001", "run_token": "token", "correlation_id": "entity",
                "systems": {}, "checkpoints": [{"id": "CP-001", "correlation_id": "entity", "actual": None}]}
        scenarios.validate_manifest(base)
        for update in ({"passed": True}, {"evidence": ["../secret.json"]},
                       {"video": {"path": "clip.webm", "start_s": True, "end_s": 2}},
                       {"video": {"path": "clip.webm", "start_s": 3, "end_s": 2}}):
            with self.subTest(update=update):
                proposed = copy.deepcopy(base)
                proposed["checkpoints"][0].update(update)
                with self.assertRaises(RecordError):
                    scenarios.validate_manifest(proposed)
        base["checkpoints"][0]["evidence"] = [{}]
        with self.assertRaises(RecordError):
            scenarios.validate_manifest(base, normalized=True)


if __name__ == "__main__":
    unittest.main()
