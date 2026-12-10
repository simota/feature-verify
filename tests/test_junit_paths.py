"""JUnit identities are captured facts, independent of later checkout/symlink changes."""
import copy
import json
import os
import shutil
import sys
import textwrap
import unittest
from unittest import mock

import test_pipeline as fixtures
import test_hardening as hardening


SUITE_WITH_FILES = fixtures.SUITE.replace(
    '"<testcase classname=\'cart\' name=\'test_total\'>"',
    '"<testcase classname=\'cart\' name=\'test_total\' file=\'" '
    '+ os.environ.get("JUNIT_FILE", "suite.py") + "\'>"')


class CapturedJUnitPaths(unittest.TestCase):
    setUp_pipeline = fixtures.Pipeline.setUp
    run_suite = fixtures.Pipeline.run_suite
    base_worktree = fixtures.Pipeline.base_worktree
    merge = fixtures.Pipeline.merge
    merge_criterion = fixtures.Pipeline.merge_criterion
    full_run = fixtures.Pipeline.full_run
    capture_video = fixtures.Pipeline.capture_video
    gate = fixtures.Pipeline.gate

    def setUp(self):
        with mock.patch.object(fixtures, "SUITE", SUITE_WITH_FILES):
            self.setUp_pipeline()

    def criterion(self, **overrides):
        # This fixture reports source files, so each capture also saves a path
        # snapshot. Select the same media by provenance instead of borrowing the
        # no-file fixture's artifact numbers.
        criterion = fixtures.Pipeline.criterion(self)
        data = fixtures.vrecord.load(self.out)
        for observation in criterion["observations"]:
            before = observation.get("state") == "before"
            kind = "keyframe" if observation["level"] == "video" else "screenshot"
            commit = data["meta"]["base" if before else "head"]
            observation["artifact"] = next(art["id"] for art in data["artifacts"]
                                           if art["kind"] == kind and art.get("commit") == commit
                                           and (kind == "keyframe" or art.get("run") ==
                                                ("RUN-004" if before else "RUN-002")))
        criterion.update(overrides)
        return criterion

    def complete(self):
        self.full_run()
        code, text = self.merge_criterion()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.gate()[0], 0)

    def alias_run(self, alias, *, level="unit", label="head", failed=False):
        cwd = self.base_worktree() if label == "base" else self.repo
        with mock.patch.dict(os.environ, {"JUNIT_FILE": str(alias / "suite.py")}):
            code, text = self.run_suite(level, label, cwd=cwd,
                                        status="fail" if failed else "pass")
        self.assertEqual(code, 0, text)
        return fixtures.vrecord.load(self.out)["runs"][-1]

    def result(self, out=None):
        out = out or self.out
        return fixtures.vrecord.evaluate(out, fixtures.vrecord.load(out))[0]["AC-001"]

    def failing_alias(self):
        self.complete()
        alias = self.scratch / "alias"
        alias.symlink_to(self.repo, target_is_directory=True)
        run = self.alias_run(alias, failed=True)
        self.assertEqual(self.result()["computed"], "Failed")
        return alias, run

    def subdirectory_run(self, status):
        cwd = self.repo / "out" / "nested"
        cwd.mkdir(parents=True, exist_ok=True)
        (cwd / "reported.py").write_text("the test source reported from this directory\n")
        with mock.patch.dict(os.environ, {"JUNIT_FILE": "reported.py", "SUITE_STATUS": status}):
            code, text = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "unit",
                                        "--label", "head", "--cwd", str(cwd), "--junit", "out/junit.xml",
                                        "--", sys.executable, str(self.repo / "suite.py"), fixtures.PNG.hex())
        self.assertEqual(code, 0, text)
        return fixtures.vrecord.load(self.out)["runs"][-1]

    def make_legacy(self, run):
        # Reproduce the old recorder's metadata. The captured XML and log stay
        # byte-for-byte intact; the now-unused snapshot remains intact as well.
        data = fixtures.vrecord.load(self.out)
        saved = next(item for item in data["runs"] if item["id"] == run["id"])
        saved.pop("junit_paths_version", None)
        saved.pop("junit_paths_artifact", None)
        fixtures.vrecord.save(self.out, data)

    def test_mixed_legacy_failure_cannot_turn_into_a_verified_subdirectory_pass(self):
        legacy = self.subdirectory_run("fail")
        self.make_legacy(legacy)
        old_check = {"run": legacy["id"], "test": "cart::test_total", "level": "unit"}
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "statement": "total is correct",
                                                   "levels": ["unit"], "checks": [old_check]}]})[0], 0)
        self.assertEqual(self.result()["computed"], "Failed")
        current = self.subdirectory_run("pass")
        new_check = {**old_check, "run": current["id"]}
        data = fixtures.vrecord.load(self.out)
        unbound = {}
        evaluation, broken, invalid = fixtures.vrecord.evaluate_all(self.out, data, unbound)
        self.assertEqual(broken, {})
        self.assertNotIn(legacy["id"], invalid)
        self.assertIn(legacy["id"], unbound)
        self.assertIn("legacy JUnit file identities", unbound[legacy["id"]])
        self.assertEqual(evaluation["AC-001"]["computed"], "Failed")
        # Even citing only the new pass cannot turn the old, incompletely bound
        # failure into evidence for a different test and produce Verified.
        data["criteria"][0]["checks"] = [new_check]
        self.assertEqual(fixtures.vrecord.evaluate(self.out, data)[0]["AC-001"]["computed"], "Unverified")
        before = (self.out / "verification.json").read_bytes()
        code, text = self.merge({"criteria": [{"id": "AC-001", "checks": [new_check]}]})
        self.assertNotEqual(code, 0, text)
        self.assertIn("shows a failure and stays cited", text)
        self.assertEqual((self.out / "verification.json").read_bytes(), before)
        self.assertEqual(fixtures.vrecord.load(self.out)["runs"][0]["junit"]["failures"], 1)

    def assert_legacy_failure_survives_mixed_capture(self, repeated=False):
        captures = ([("head", "pass"), ("head", "fail"), ("base", "fail")] if repeated
                    else [("head", "fail"), ("base", "fail")])
        for label, status in captures:
            cwd = self.repo if label == "head" else self.base_worktree()
            code, text = self.run_suite("unit", label, cwd=cwd, status=status)
            self.assertEqual(code, 0, text)
            self.make_legacy(fixtures.vrecord.load(self.out)["runs"][-1])
        old_check = {"run": "RUN-001", "test": "cart::test_total", "level": "unit"}
        criterion = {"id": "AC-001", "statement": "total is correct", "levels": ["unit"],
                     "checks": [old_check], "verdict": "Failed"}
        # Reviewed manual media supplies the other gate requirements without
        # depending on these legacy runs remaining usable as positive evidence.
        self.data = fixtures.vrecord.load(self.out)
        hardening.EvidenceGate.add_media(self, criterion)
        fixtures.vrecord.save(self.out, self.data)
        plan = {key: criterion[key] for key in ("id", "statement", "levels", "expected")}
        code, text = self.merge({"criteria": [plan]})
        self.assertEqual(code, 0, text)
        code, text = self.merge({"criteria": [criterion],
                                "limitations": ["AC-001: the captured total failed"]})
        self.assertEqual(code, 0, text)
        self.assertEqual(self.result()["computed"], "Failed")
        code, text = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 0, text)

        # This new capture reports another file. Merely adding v2 evidence must
        # not let a declaration turn the recorded head failure into an exclusion.
        with mock.patch.dict(os.environ, {"JUNIT_FILE": "other.py"}):
            code, text = self.run_suite("unit", "head")
        self.assertEqual(code, 0, text)
        new_run = fixtures.vrecord.load(self.out)["runs"][-1]["id"]
        for verdict in ("NotApplicable", "Verified", "Partial", "Unverified", "Failed"):
            with self.subTest(verdict=verdict):
                code, text = self.merge({"criteria": [{"id": "AC-001", "verdict": verdict,
                                                       "rationale": "Review after the new run"}],
                                        "decisions": ["AC-001: review after the new run"]})
                self.assertEqual(code, 0, text)
                result = self.result()
                self.assertEqual(result["computed"], "Failed", result)
                self.assertEqual(result["effective"], "Failed", result)
                self.assertEqual(result["checks"][0][0], "failed", result)
                self.assertEqual(fixtures.vrecord.load(self.out)["criteria"][0]["checks"], [old_check])
                if verdict != "Failed":
                    code, text = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
                    self.assertEqual(code, 1, text)
                    self.assertIn(f"AC-001 declares {verdict} but its evidence shows a failure", text)

        # Failure citations remain protected as failures, not only as incomplete
        # paths. Neither deleting the check nor citing the unrelated pass helps.
        for checks in ([], [{**old_check, "run": new_run}]):
            with self.subTest(checks=checks):
                before = (self.out / "verification.json").read_bytes()
                code, text = self.merge({"criteria": [{"id": "AC-001", "checks": checks,
                                                       "verdict": "NotApplicable"}]})
                self.assertNotEqual(code, 0, text)
                self.assertIn("shows a failure and stays cited", text)
                self.assertEqual((self.out / "verification.json").read_bytes(), before)

    def test_mixed_legacy_failure_cannot_be_hidden_by_a_verdict_change(self):
        self.assert_legacy_failure_survives_mixed_capture()

    def test_mixed_legacy_repeat_failure_cannot_be_hidden_by_a_verdict_change(self):
        self.assert_legacy_failure_survives_mixed_capture(repeated=True)

    def test_legacy_subdirectory_pass_still_verifies_without_v2_file_runs(self):
        legacy = self.subdirectory_run("pass")
        self.make_legacy(legacy)
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "statement": "total is correct",
                                                   "levels": ["unit"], "checks": [{"run": legacy["id"],
                                                   "test": "cart::test_total", "level": "unit"}]}]})[0], 0)
        unbound = {}
        evaluation, broken, invalid = fixtures.vrecord.evaluate_all(
            self.out, fixtures.vrecord.load(self.out), unbound)
        self.assertEqual((broken, invalid, unbound), ({}, {}, {}))
        self.assertEqual(evaluation["AC-001"]["computed"], "Verified")

    def test_legacy_base_does_not_falsify_a_v2_file_check(self):
        self.assertEqual(self.run_suite("unit", "head")[0], 0)
        self.assertEqual(self.run_suite("unit", "base", cwd=self.base_worktree(), status="fail")[0], 0)
        data = fixtures.vrecord.load(self.out)
        self.make_legacy(data["runs"][-1])
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "statement": "total is correct",
                                                   "levels": ["unit"], "checks": [{"run": "RUN-001",
                                                   "test": "cart::test_total", "level": "unit",
                                                   "proof": True}]}]})[0], 0)
        result = self.result()
        self.assertEqual(result["computed"], "Unverified")
        self.assertEqual(result["falsified"], [False])
        self.assertEqual(result["before"], [[]])

    def test_legacy_run_without_file_attributes_does_not_block_v2_file_run(self):
        with mock.patch.dict(os.environ, {"JUNIT_FILE": ""}):
            self.assertEqual(self.run_suite("unit", "head")[0], 0)
        self.make_legacy(fixtures.vrecord.load(self.out)["runs"][-1])
        self.assertEqual(self.run_suite("unit", "head")[0], 0)
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "statement": "total is correct",
                                                   "levels": ["unit"], "checks": [{"run": "RUN-002",
                                                   "test": "cart::test_total", "level": "unit"}]}]})[0], 0)
        self.assertEqual(self.result()["computed"], "Verified")

    def test_a_relative_file_from_another_place_in_the_repository_is_another_test(self):
        with mock.patch.dict(os.environ, {"JUNIT_FILE": "tests/test_cart.py"}):
            self.assertEqual(self.run_suite("unit", "head")[0], 0)
            self.assertEqual(self.run_suite("unit", "base", cwd=self.base_worktree(), status="fail")[0], 0)
        self.merge({"criteria": [{"id": "AC-001", "statement": "total", "levels": ["unit"], "verdict": "Partial",
                                  "checks": [{"run": "RUN-001", "test": "cart::test_total", "level": "unit",
                                              "proof": True}]}]})
        record = fixtures.vrecord.load(self.out)
        result = fixtures.vrecord.evaluate(self.out, record)[0]["AC-001"]
        self.assertEqual(result["checks"][0][0], "ok", result["checks"][0])
        self.assertEqual(result["before"], [[("RUN-002", "failed")]])
        # The same relative name, reported by a run in another package, is that package's test.
        base = record["runs"][1]
        base.update(cwd=os.path.join(base["cwd"], "other"), cwd_in_repo="other")
        result = fixtures.vrecord.evaluate(self.out, record)[0]["AC-001"]
        self.assertEqual(result["checks"][0][0], "weak", result["checks"][0])
        self.assertIn("never shown to fail without the feature", result["checks"][0][1])
        self.assertEqual(result["before"], [[]])

    def test_a_relative_and_an_absolute_file_from_the_same_place_are_one_test(self):
        self.assertEqual(self.run_suite("unit", "head")[0], 0)              # file="suite.py"
        tree = self.base_worktree()
        with mock.patch.dict(os.environ, {"JUNIT_FILE": str(tree / "suite.py")}):
            self.assertEqual(self.run_suite("unit", "base", cwd=tree, status="fail")[0], 0)
        self.merge({"criteria": [{"id": "AC-001", "statement": "total", "levels": ["unit"], "verdict": "Partial",
                                  "checks": [{"run": "RUN-001", "test": "cart::test_total", "level": "unit",
                                              "proof": True}]}]})
        result = self.result()
        self.assertEqual(result["checks"][0][0], "ok", result["checks"][0])
        self.assertEqual(result["before"], [[("RUN-002", "failed")]])

    def test_deleting_an_alias_does_not_erase_a_captured_head_failure(self):
        alias, _ = self.failing_alias()
        before = fixtures.vrecord.sha256_file(self.out / "verification.json")
        alias.unlink()
        self.assertEqual(self.result()["computed"], "Failed")
        code, text = self.gate()
        self.assertEqual(code, 1, text)
        self.assertIn("evidence shows a failure", text)
        self.assertEqual(before, fixtures.vrecord.sha256_file(self.out / "verification.json"))
        self.assertEqual(fixtures.vrecord.artifact_problems(self.out, fixtures.vrecord.load(self.out)), {})
        # The unique-selector fallback uses the same frozen identities, including an unknown citation.
        record = fixtures.vrecord.load(self.out)
        record["criteria"][0]["checks"][0]["run"] = "RUN-999"
        record["criteria"][0]["verdict"] = "NotApplicable"
        self.assertEqual(fixtures.vrecord.evaluate(self.out, record)[0]["AC-001"]["computed"], "Failed")

    def test_retargeting_an_alias_does_not_change_a_captured_failure(self):
        alias, _ = self.failing_alias()
        other = self.repo / "out" / "other"
        other.mkdir()
        elsewhere = self.scratch / "elsewhere"
        elsewhere.mkdir()
        for target in (other, elsewhere):
            with self.subTest(target=target):
                alias.unlink()
                alias.symlink_to(target, target_is_directory=True)
                self.assertEqual(self.result()["computed"], "Failed")

    def test_archived_alias_runs_keep_e2e_repetition_and_base_proof(self):
        aliases = []
        for label in ("head", "head", "base"):
            alias = self.scratch / f"alias-{len(aliases)}"
            alias.symlink_to(self.base_worktree() if label == "base" else self.repo,
                             target_is_directory=True)
            aliases.append(alias)
            self.alias_run(alias, level="e2e", label=label, failed=label == "base")
        code, text = self.merge({"criteria": [{"id": "AC-001", "statement": "total is correct",
                                               "levels": ["e2e"], "verdict": "Verified", "checks": [
                                                   {"run": "RUN-001", "test": "cart::test_total",
                                                    "level": "e2e", "proof": True}]}]})
        self.assertEqual(code, 0, text)
        self.assertEqual(self.result()["computed"], "Verified")
        archived = self.tmp / "archived"
        shutil.copytree(self.out, archived)
        for alias in aliases:
            alias.unlink()
        shutil.rmtree(self.repo)
        shutil.rmtree(self.tmp / "base")
        result = self.result(archived)
        self.assertEqual(result["computed"], "Verified", result)
        self.assertEqual(result["falsified"], [True])
        self.assertEqual(result["before"], [[("RUN-003", "failed")]])

    def test_a_different_test_does_not_become_the_cited_test_after_retargeting(self):
        self.complete()
        other = self.repo / "out" / "other"
        other.mkdir()
        (other / "suite.py").write_text("another test file\n")
        alias = self.scratch / "different"
        alias.symlink_to(other, target_is_directory=True)
        self.alias_run(alias, failed=True)
        self.assertEqual(self.result()["computed"], "Verified")
        alias.unlink()
        alias.symlink_to(self.repo, target_is_directory=True)
        self.assertEqual(self.result()["computed"], "Verified")

    def test_missing_or_changed_snapshot_cannot_release_existing_citations(self):
        _, run = self.failing_alias()
        original = fixtures.vrecord.load(self.out)
        self.assertIn("junit_paths_artifact", run)
        art = next(a for a in original["artifacts"] if a["id"] == run["junit_paths_artifact"])
        path = self.out / art["path"]
        captured = path.read_bytes()
        checks = original["criteria"][0]["checks"]
        for damage in ("missing", "changed", "reference removed"):
            with self.subTest(damage=damage):
                if damage == "missing":
                    path.unlink()
                elif damage == "changed":
                    path.write_bytes(b"{}")
                else:
                    changed = copy.deepcopy(original)
                    del changed["runs"][-1]["junit_paths_artifact"]
                    fixtures.vrecord.save(self.out, changed)
                self.assertNotEqual(self.result()["computed"], "Verified")
                code, text = self.merge({"criteria": [{"id": "AC-001", "checks": checks[1:]}]})
                self.assertNotEqual(code, 0, text)
                self.assertIn("cannot be removed or edited", text)
                self.assertEqual(fixtures.vrecord.load(self.out)["criteria"][0]["checks"], checks)
                path.write_bytes(captured)
                fixtures.vrecord.save(self.out, original)
                self.assertEqual(self.result()["computed"], "Failed")

    def test_legacy_external_absolute_paths_are_unusable_without_live_resolution(self):
        alias, _ = self.failing_alias()
        record = fixtures.vrecord.load(self.out)
        record["runs"][-1].pop("junit_paths_artifact", None)
        record["runs"][-1].pop("junit_paths_version", None)
        fixtures.vrecord.save(self.out, record)
        realpath = os.path.realpath

        def no_source_resolution(path, *args, **kwargs):
            self.assertFalse(str(path).startswith(str(alias)), "evaluation read the source checkout")
            return realpath(path, *args, **kwargs)

        with mock.patch.object(fixtures.vrecord.os.path, "realpath", side_effect=no_source_resolution):
            result = self.result()
        self.assertEqual(result["levels"]["unit"][0], "weak", result)
        self.assertIn("capture", result["levels"]["unit"][1])

    def test_snapshot_metadata_and_ownership_are_checked_before_using_its_paths(self):
        _, run = self.failing_alias()
        original = fixtures.vrecord.load(self.out)
        aid = run["junit_paths_artifact"]
        for change in ("unknown reference", "another artifact", "another run", "another commit", "wrong kind"):
            with self.subTest(change=change):
                record = copy.deepcopy(original)
                changed = record["runs"][-1]
                art = next(a for a in record["artifacts"] if a["id"] == aid)
                if change == "unknown reference":
                    changed["junit_paths_artifact"] = "ART-999"
                elif change == "another artifact":
                    changed["junit_paths_artifact"] = record["runs"][0]["log"]
                elif change == "another run":
                    art["run"] = "RUN-001"
                elif change == "another commit":
                    art["commit"] = record["meta"]["base"]
                else:
                    art["kind"] = "log"
                evaluation, _, invalid = fixtures.vrecord.evaluate_all(self.out, record)
                self.assertIn(run["id"], invalid)
                self.assertEqual(evaluation["AC-001"]["levels"]["unit"][0], "weak")

    def test_snapshot_contents_are_bound_to_the_xml_root_and_complete_path_set(self):
        _, run = self.failing_alias()
        original = fixtures.vrecord.load(self.out)
        aid = run["junit_paths_artifact"]
        art = next(a for a in original["artifacts"] if a["id"] == aid)
        path = self.out / art["path"]
        original_bytes = path.read_bytes()
        original_snapshot = json.loads(original_bytes)
        for change in ("xml", "root", "missing path", "extra path", "absolute", "parent", "nonstring", "unknown"):
            with self.subTest(change=change):
                snapshot = copy.deepcopy(original_snapshot)
                key = next(iter(snapshot["paths"]))
                if change == "xml":
                    snapshot["junit_sha256"] = "0" * 64
                elif change == "root":
                    snapshot["root"] = str(self.scratch)
                elif change == "missing path":
                    del snapshot["paths"][key]
                elif change == "extra path":
                    snapshot["paths"]["/another/test.py"] = "suite.py"
                else:
                    snapshot["paths"][key] = {"absolute": "/suite.py", "parent": "../suite.py",
                                               "nonstring": 3, "unknown": None}[change]
                path.write_text(json.dumps(snapshot))
                record = copy.deepcopy(original)
                changed = next(a for a in record["artifacts"] if a["id"] == aid)
                # Even self-consistent bytes/hashes cannot borrow a mapping from another XML/root
                # or turn an incomplete/malformed mapping into a trusted case identity.
                changed.update(sha256=fixtures.vrecord.sha256_file(path), bytes=path.stat().st_size)
                evaluation, broken, invalid = fixtures.vrecord.evaluate_all(self.out, record)
                self.assertEqual(broken, {})
                self.assertIn(run["id"], invalid)
                self.assertEqual(evaluation["AC-001"]["levels"]["unit"][0], "weak")
        path.write_bytes(original_bytes)

    def test_an_unresolvable_external_file_keeps_the_run_but_cannot_count(self):
        self.complete()
        outside = self.scratch / "external-test.py"
        outside.write_text("a test outside the pinned checkout\n")
        with mock.patch.dict(os.environ, {"JUNIT_FILE": str(outside)}):
            code, text = self.run_suite("unit", "head")
        self.assertEqual(code, 3, text)
        self.assertIn("identity could not be bound", text)
        record = fixtures.vrecord.load(self.out)
        run = record["runs"][-1]
        self.assertIn("junit_paths_artifact", run)
        self.assertIn("junit", run)
        self.assertIn("log", run)
        self.assertEqual(run["exit_code"], 0)
        self.assertTrue(run["capture_problems"])
        self.assertEqual(self.result()["levels"]["unit"][0], "weak")

    def test_frozen_aliases_preserve_project_distinctions(self):
        reporter = self.scratch / "reporter.py"
        reporter.write_text(textwrap.dedent("""\
            import os
            from pathlib import Path
            from xml.etree import ElementTree as ET
            status = Path('status.txt').read_text().strip()
            root = ET.Element('testsuites')
            for project in ('chromium', 'firefox'):
                suite = ET.SubElement(root, 'testsuite', hostname=project)
                case = ET.SubElement(suite, 'testcase', classname='cart', name='total', file=os.environ['JUNIT_FILE'])
                if (project == 'chromium') != (status == 'pass'):
                    ET.SubElement(case, 'failure')
            Path('out').mkdir(exist_ok=True)
            ET.ElementTree(root).write('out/junit.xml')
            raise SystemExit(1)
        """))
        aliases = []
        for label in ("head", "head", "base"):
            cwd = self.base_worktree() if label == "base" else self.repo
            alias = self.scratch / f"project-{len(aliases)}"
            alias.symlink_to(cwd, target_is_directory=True)
            aliases.append(alias)
            with mock.patch.dict(os.environ, {"JUNIT_FILE": str(alias / "suite.py")}):
                code, text = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "e2e",
                                            "--label", label, "--cwd", str(cwd), "--junit", "out/junit.xml",
                                            "--", sys.executable, str(reporter))
            self.assertEqual(code, 0, text)
        code, text = self.merge({"criteria": [{"id": "AC-001", "statement": "chromium total is correct",
                                               "levels": ["e2e"], "verdict": "Verified", "checks": [
                                                   {"run": "RUN-001", "test": "chromium::cart::total",
                                                    "level": "e2e", "proof": True}]}]})
        self.assertEqual(code, 0, text)
        for alias in aliases:
            alias.unlink()
        self.assertEqual(self.result()["computed"], "Verified")
        record = fixtures.vrecord.load(self.out)
        record["criteria"][0]["checks"][0]["test"] = "firefox::cart::total"
        self.assertEqual(fixtures.vrecord.evaluate(self.out, record)[0]["AC-001"]["computed"], "Failed")


if __name__ == "__main__":
    unittest.main()
