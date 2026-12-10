"""Known storage failures must not consume an unrecorded test attempt."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

import test_pipeline as fixtures


class CapturePreflight(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.out = self.fixture.out
        self.repo = self.fixture.repo
        self.command = (
            "from pathlib import Path; Path('out').mkdir(exist_ok=True); "
            "Path('out/ran').write_text('executed'); "
            "Path('out/junit.xml').write_text('<testsuite><testcase classname=\"audit\" name=\"case\"/></testsuite>')"
        )

    def cli(self, script, *args):
        return subprocess.run([sys.executable, str(fixtures.SCRIPTS / script), *map(str, args)],
                              capture_output=True, text=True, timeout=30,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})

    def capture(self, *extra, level="unit", command=None):
        options = [str(self.out), "--level", level, "--label", "head"]
        if level in ("unit", "e2e"):
            options += ["--junit", "out/junit.xml"]
        if level == "perf":
            options += ["--repeat", "1", "--warmup", "0"]
        return self.cli("run_capture.py", *options, *extra, "--", sys.executable, "-c",
                        self.command if command is None else command)

    def evidence(self):
        """File bytes, links and directories: refusal must not alter any of them."""
        found = {}
        for path in (self.out / "evidence").rglob("*"):
            name = path.relative_to(self.out).as_posix()
            if path.is_symlink():
                found[name] = ("link", os.readlink(path))
            elif path.is_file():
                found[name] = ("file", hashlib.sha256(path.read_bytes()).hexdigest())
            elif path.is_dir():
                found[name] = ("directory",)
        return found

    def assert_refused_before_execution(self, *extra, level="unit"):
        before = (self.out / "verification.json").read_bytes(), self.evidence()
        result = self.capture(*extra, level=level)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("cannot write evidence", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse((self.repo / "out/ran").exists(), "the command consumed an unrecorded attempt")
        self.assertEqual(((self.out / "verification.json").read_bytes(), self.evidence()), before)

    def test_automated_result_destinations_are_checked_before_execution(self):
        for kind in ("log", "junit", "other"):
            for obstruction in ("file", "symlink", "dangling-symlink"):
                with self.subTest(kind=kind, obstruction=obstruction):
                    path = self.out / "evidence" / kind
                    outside = self.fixture.scratch / (kind + "-" + obstruction)
                    if obstruction == "file":
                        path.write_bytes(b"preserve this existing file")
                    else:
                        if obstruction == "symlink":
                            outside.mkdir()
                            (outside / "sentinel").write_bytes(b"do not write outside evidence")
                        path.symlink_to(outside, target_is_directory=True)
                    try:
                        self.assert_refused_before_execution()
                        if obstruction == "symlink":
                            self.assertEqual(sorted(p.name for p in outside.iterdir()), ["sentinel"])
                        elif obstruction == "dangling-symlink":
                            self.assertFalse(outside.exists())
                    finally:
                        path.unlink()

    def test_the_evidence_root_cannot_be_a_symlink(self):
        evidence = self.out / "evidence"
        outside = self.fixture.scratch / "existing-evidence"
        evidence.rename(outside)
        (outside / "sentinel").write_bytes(b"preserve existing evidence")
        evidence.symlink_to(outside, target_is_directory=True)
        self.assert_refused_before_execution()
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["sentinel"])
        self.assertTrue(evidence.is_symlink())

    def test_output_and_perf_destinations_are_checked_before_execution(self):
        for level, options, kind in (("output", ("--output", "out/result.json"), "output"),
                                     ("perf", ("--metrics", "out/metrics.json"), "other")):
            with self.subTest(level=level):
                path = self.out / "evidence" / kind
                path.write_bytes(b"existing non-directory")
                try:
                    self.assert_refused_before_execution(*options, level=level)
                finally:
                    path.unlink()

    def test_collection_checks_every_media_kind_it_can_discover(self):
        for kind in ("screenshot", "video", "trace"):
            with self.subTest(kind=kind):
                path = self.out / "evidence" / kind
                path.write_bytes(b"existing non-directory")
                try:
                    self.assert_refused_before_execution("--collect", "out/media", level="output")
                finally:
                    path.unlink()

    def test_an_unused_destination_does_not_reject_a_valid_capture(self):
        blocked = self.out / "evidence/video"
        blocked.write_bytes(b"not requested by this unit run")
        result = self.capture()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(blocked.read_bytes(), b"not requested by this unit run")
        saved = fixtures.vrecord.load(self.out)
        self.assertEqual(len(saved["runs"]), 1)
        self.assertEqual(saved["runs"][0]["junit"]["passed"], 1)

    def test_output_without_files_does_not_require_a_junit_destination(self):
        blocked = self.out / "evidence/junit"
        blocked.write_bytes(b"not requested by this output run")
        result = self.capture(level="output")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(blocked.read_bytes(), b"not requested by this output run")
        self.assertEqual(fixtures.vrecord.load(self.out)["runs"][0]["level"], "output")

    def test_storage_refusal_does_not_lose_the_first_failure_on_retry(self):
        flaky = (
            "from pathlib import Path; import sys; Path('out').mkdir(exist_ok=True); "
            "counter = Path('out/attempts'); n = int(counter.read_text()) if counter.exists() else 0; "
            "counter.write_text(str(n + 1)); "
            "detail = '<failure message=\"first attempt failed\"/>' if n == 0 else ''; "
            "Path('out/junit.xml').write_text('<testsuite><testcase classname=\"audit\" name=\"case\">' "
            "+ detail + '</testcase></testsuite>'); print('attempt', n + 1); sys.exit(1 if n == 0 else 0)"
        )
        blocked = self.out / "evidence/junit"
        blocked.write_bytes(b"known storage obstruction")
        before = (self.out / "verification.json").read_bytes(), self.evidence()
        result = self.capture(command=flaky)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse((self.repo / "out/attempts").exists())
        self.assertEqual(((self.out / "verification.json").read_bytes(), self.evidence()), before)
        blocked.unlink()

        result = self.capture(command=flaky)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        first = fixtures.vrecord.load(self.out)
        self.assertEqual([(r["id"], r["exit_code"]) for r in first["runs"]], [("RUN-001", 1)])
        failures = {a["path"]: (self.out / a["path"]).read_bytes() for a in first["artifacts"]}
        self.assertTrue(any(b"first attempt failed" in raw for raw in failures.values()))
        result = self.capture(command=flaky)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(fixtures.vrecord.load(self.out)["runs"][-1]["exit_code"], 0)
        self.assertEqual({path: (self.out / path).read_bytes() for path in failures}, failures)

        fragment = self.fixture.scratch / "criteria.json"
        fragment.write_text(json.dumps({"criteria": [{
            "id": "AC-001", "statement": "The feature remains reliable", "levels": ["unit"],
            "checks": [{"run": "RUN-002", "level": "unit", "test": "audit::case"}], "verdict": "Verified"
        }]}))
        result = self.cli("record.py", "merge", self.out, fragment)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        gate = self.cli("contract_check.py", self.out, "--no-render", "--json")
        self.assertEqual(gate.returncode, 1, gate.stdout + gate.stderr)
        report = json.loads(gate.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["criteria"][0]["computed"], "Failed")
        self.assertIn("failed in RUN-001", report["criteria"][0]["levels"]["unit"]["note"])


if __name__ == "__main__":
    unittest.main()
