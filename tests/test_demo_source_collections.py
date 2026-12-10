"""Demo source IDs are arrays before any length or iteration assumptions."""
import copy
import hashlib
import json
import os
import subprocess
import sys
import unittest

import test_demo_video as demo_fixtures
import test_hardening as hardening
import test_pipeline as fixtures

import scenarios
import validation
import vrecord


NON_LISTS = (None, False, True, 0, 1, 0.5, "", "ART-001", {}, {"ART-001": None},
             {"ART-001": "ignored", "ART-002": {"also": "ignored"}})
INVALID_IDS = (None, False, True, 0, 1.5, "", " ", "ART-1", "RUN-001", [], {},
               ["ART-001"], {"id": "ART-001"})


def record_shape():
    return {"schema_version": 1,
            "meta": {"head": "a" * 40, "repo": "/recorded/repo", "feature": "A result"},
            "criteria": [], "artifacts": [], "limitations": [], "decisions": [], "next_steps": [],
            "runs": [{"id": "RUN-001", "level": "e2e", "label": "head", "commit": "a" * 40,
                      "cwd": "/recorded/repo", "command": ["runner"], "dirty": False,
                      "timed_out": False, "exit_code": 0}]}


def demo_sources(run, count=1):
    run["demo"] = {"run_token": "captured-token", "plans_sha256": "b" * 64}
    run["demo_spec"] = [f"/recorded/demo-{index}.spec.py" for index in range(count)]
    run["demo_spec_sha256"] = {path: "c" * 64 for path in run["demo_spec"]}
    run["demo_spec_artifacts"] = [f"ART-{index + 1:03d}" for index in range(count)]


class DemoSourceShapes(unittest.TestCase):
    def test_json_containers_are_typed_even_without_a_demo_spec(self):
        for context in ("ordinary", "demo", "demo-with-spec"):
            for value in NON_LISTS:
                record = record_shape()
                run = record["runs"][0]
                if context != "ordinary":
                    demo_sources(run)
                    if context == "demo":
                        run.pop("demo_spec")
                        run.pop("demo_spec_sha256")
                run["demo_spec_artifacts"] = copy.deepcopy(value)
                with self.subTest(context=context, value=value):
                    with self.assertRaisesRegex(vrecord.RecordError, "RUN-001.demo_spec_artifacts"):
                        validation.validate_record(record)

    def test_every_array_element_is_an_artifact_identifier(self):
        for with_spec in (False, True):
            for value in INVALID_IDS:
                record = record_shape()
                run = record["runs"][0]
                if with_spec:
                    demo_sources(run)
                run["demo_spec_artifacts"] = [copy.deepcopy(value)]
                with self.subTest(with_spec=with_spec, value=value):
                    with self.assertRaisesRegex(vrecord.RecordError, "RUN-001.demo_spec_artifacts"):
                        validation.validate_record(record)

    def test_legacy_omissions_and_valid_optional_arrays_remain_readable(self):
        for demo in (False, True):
            for sources in (None, [], ["ART-001"], ["ART-1000", "ART-002"]):
                record = record_shape()
                run = record["runs"][0]
                if demo:
                    run["demo"] = {"run_token": "captured-token", "plans_sha256": "b" * 64}
                if sources is not None:
                    run["demo_spec_artifacts"] = list(sources)
                before = copy.deepcopy(record)
                with self.subTest(demo=demo, sources=sources):
                    validation.validate_record(record)
                    self.assertEqual(record, before, "validation must not normalize source IDs")

    def test_single_and_multiple_sources_keep_their_declared_order(self):
        for count in (1, 3):
            record = record_shape()
            demo_sources(record["runs"][0], count)
            before = copy.deepcopy(record)
            with self.subTest(count=count):
                validation.validate_record(record)
                self.assertEqual(record, before)
                # Missing evidence is an evaluator concern, not a JSON shape error.
                self.assertEqual(record["artifacts"], [])

    def test_demo_membership_nonempty_specs_and_matching_counts_still_apply(self):
        for change in ("no-demo", "empty-specs", "missing-copies", "short", "long"):
            record = record_shape()
            run = record["runs"][0]
            demo_sources(run, 2)
            if change == "no-demo":
                run.pop("demo")
            elif change == "empty-specs":
                run["demo_spec"], run["demo_spec_artifacts"] = [], []
            elif change == "missing-copies":
                run.pop("demo_spec_artifacts")
            elif change == "short":
                run["demo_spec_artifacts"] = ["ART-001"]
            else:
                run["demo_spec_artifacts"].append("ART-003")
            with self.subTest(change=change):
                with self.assertRaisesRegex(vrecord.RecordError, "each with its captured copy"):
                    validation.validate_record(record)


class DemoSourceCLI(unittest.TestCase):
    add_run = hardening.EvidenceGate.add_run

    def setUp(self):
        hardening.EvidenceGate.setUp(self)
        self.add_run(level="e2e")
        vrecord.save(self.out, self.data)
        self.fragment = self.out / "retry-fragment.json"
        self.fragment.write_text(json.dumps({"decisions": ["The corrected record can be merged"]}))

    def state(self):
        evidence = {}
        for path in (self.out / "evidence").rglob("*"):
            name = path.relative_to(self.out).as_posix()
            evidence[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "directory"
        return (self.out / vrecord.RECORD).read_bytes(), evidence

    def cli(self, script, *args):
        return subprocess.run([sys.executable, str(fixtures.SCRIPTS / script), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", timeout=30,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
                                   "PYTHONIOENCODING": "utf-8:strict"})

    def test_invalid_sources_are_refused_atomically_and_a_valid_retry_works(self):
        for with_spec in (False, True):
            for value in (None, {"ART-001": "mapping values must not be ignored"}):
                with self.subTest(with_spec=with_spec, value=value):
                    vrecord.save(self.out, self.data)
                    malformed = copy.deepcopy(self.data)
                    run = malformed["runs"][0]
                    if with_spec:
                        demo_sources(run)
                    run["demo_spec_artifacts"] = value
                    original = self.state()
                    with self.assertRaisesRegex(vrecord.RecordError, "RUN-001.demo_spec_artifacts"):
                        vrecord.save(self.out, malformed)
                    self.assertEqual(self.state(), original)

                    (self.out / vrecord.RECORD).write_text(json.dumps(malformed), encoding="utf-8")
                    before = self.state()
                    commands = (("contract_check.py", (self.out, "--no-render", "--json")),
                                ("render.py", (self.out,)), ("progress.py", (self.out,)),
                                ("record.py", ("merge", self.out, self.fragment, "--dry-run")),
                                ("record.py", ("merge", self.out, self.fragment)))
                    for script, args in commands:
                        result = self.cli(script, *args)
                        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                        self.assertIn("RUN-001.demo_spec_artifacts", result.stderr)
                        self.assertNotIn("Traceback", result.stderr)
                        self.assertEqual(self.state(), before)
                        if script == "contract_check.py":
                            self.assertEqual(result.stdout, "", "an unreadable record must not produce gate success")

                    vrecord.save(self.out, self.data)
                    result = self.cli("record.py", "merge", self.out, self.fragment)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("The corrected record can be merged", vrecord.load(self.out)["decisions"])


class DemoSourceEvidence(unittest.TestCase):
    def setUp(self):
        self.fixture = demo_fixtures.DemoVideo()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        code, output = self.fixture.spec_run()
        self.assertEqual(code, 0, output)
        self.original = vrecord.load(self.fixture.out)

    def test_reference_owner_and_hash_problems_remain_evaluator_decisions(self):
        for change, expected in (("reference", "unknown artifact"),
                                 ("owner", "belongs to another run or commit"),
                                 ("hash", "is not the demo file the run hashed")):
            data = copy.deepcopy(self.original)
            run = data["runs"][-1]
            aid = run["demo_spec_artifacts"][0]
            artifact = next(art for art in data["artifacts"] if art["id"] == aid)
            if change == "reference":
                run["demo_spec_artifacts"] = ["ART-999"]
            elif change == "owner":
                artifact["run"] = "RUN-999"
            else:
                run["demo_spec_sha256"][run["demo_spec"][0]] = "0" * 64
            with self.subTest(change=change):
                validation.validate_record(data)
                problems = scenarios.demo_run_problems(data, run, {})
                self.assertTrue(any(expected in problem for problem in problems), problems)


if __name__ == "__main__":
    unittest.main()
