"""scripts/ci/run_tests.py finds, runs and reports what `unittest discover` does, only in several processes."""
import importlib.util
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "ci" / "run_tests.py"
spec = importlib.util.spec_from_file_location("run_tests", RUNNER)
run_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_tests)

MIXED = """
    import unittest
    class Mixed(unittest.TestCase):
        def test_passes(self): pass
        def test_fails(self): self.assertEqual(1, 2)
        def test_errors(self): raise OSError("broken fixture")
        @unittest.skip("not here")
        def test_skipped(self): pass
        @unittest.expectedFailure
        def test_known(self): self.fail()
        @unittest.expectedFailure
        def test_surprise(self): pass
        def test_parts(self):
            for part in range(4):
                with self.subTest(part=part):
                    self.assertNotIn(part, (1, 2))
    class Shared(unittest.TestCase):
        @classmethod
        def setUpClass(cls): cls.seen = []
        def test_a(self): self.seen.append(1)
        def test_b(self): self.assertEqual(self.seen, [1])
    class Unprepared(unittest.TestCase):
        @classmethod
        def setUpClass(cls): raise OSError("no server")
        def test_never(self): pass
"""


class RunTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tests = Path(directory.name)

    def module(self, name, source):
        (self.tests / f"{name}.py").write_text(textwrap.dedent(source))

    def run_with(self, *command):
        result = subprocess.run([sys.executable, *command], cwd=self.tests, capture_output=True, text=True, timeout=60,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        return result.returncode, result.stderr

    def runner(self, *options):
        return self.run_with(str(RUNNER), "--tests", str(self.tests), "--jobs", "2", *options)

    def test_outcomes_match_unittest_for_every_kind_of_result(self):
        self.module("test_mixed", MIXED)
        self.module("test_unreadable", "import no_such_module\n")

        def told(text):
            return (sorted(re.findall(r"^(?:ERROR|FAIL): .*", text, re.MULTILINE)),
                    re.search(r"^Ran \d+ tests", text, re.MULTILINE).group(), text.splitlines()[-1])
        code, text = self.runner()
        expected_code, expected = self.run_with("-m", "unittest", "discover", "-s", str(self.tests), "-v")
        self.assertEqual((code, expected_code), (1, 1), text)
        self.assertEqual(told(text), told(expected))
        self.assertIn("AssertionError: 1 != 2", text)
        self.assertIn("No module named 'no_such_module'", text)

    def test_passing_tests_exit_zero_in_any_order_and_names_narrow_the_run(self):
        self.module("test_fine", "import unittest\nclass A(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n")
        for options, count in (((), 2), (("--shuffle", "3"), 2), (("test_fine.A.test_b",), 1)):
            with self.subTest(options=options):
                code, text = self.runner(*options)
                self.assertEqual(code, 0, text)
                self.assertIn(f"Ran {count} tests", text)

    def test_a_run_without_tests_or_with_an_unknown_name_fails(self):
        self.assertEqual(self.runner()[0], 1)
        self.assertEqual(self.runner("test_absent")[0], 1)

    def test_a_worker_that_dies_fails_its_test_and_the_rest_still_run(self):
        self.module("test_deadly", """
            import os, unittest
            class Deadly(unittest.TestCase):
                def test_a(self): print("last words", flush=True); os._exit(0)
                def test_b(self): pass
                def test_c(self): pass
        """)
        code, text = self.runner("--jobs", "1")
        self.assertEqual(code, 1, text)
        self.assertRegex(text, r"ERROR: test_deadly\.Deadly\.test_a\n-+\nthe test worker exited with 0\n\nOutput:\nlast words")
        self.assertIn("Ran 3 tests", text)
        self.assertEqual(text.count("... ok"), 2, text)

    def test_what_a_failing_test_prints_is_shown_with_it(self):
        self.module("test_loud", """
            import subprocess, sys, unittest
            class Loud(unittest.TestCase):
                def test_loud(self):
                    subprocess.run([sys.executable, "-c", "print('from a child')"])
                    self.assertEqual(sys.stdin.read(), "")
                    self.fail("why")
        """)
        code, text = self.runner()
        self.assertEqual(code, 1)
        self.assertRegex(text, r"(?s)FAIL: test_loud .*why\n\nOutput:\nfrom a child\n")

    def test_git_variables_do_not_reach_the_tests(self):
        self.module("test_environment", """
            import os, unittest
            class Environment(unittest.TestCase):
                def test_git(self): self.assertEqual([key for key in os.environ if key.startswith("GIT_")], [])
        """)
        with mock.patch.dict(os.environ, {"GIT_DIR": str(self.tests), "GIT_INDEX_FILE": "elsewhere"}):
            code, text = self.runner()
        self.assertEqual(code, 0, text)

    def test_a_terminated_run_ends_its_workers_and_their_tests(self):
        pipe = self.tests / "alive"
        os.mkfifo(pipe)
        self.module("test_slow", f"""
            import time, unittest
            class Slow(unittest.TestCase):
                def test_slow(self):
                    with open({str(pipe)!r}, "w") as alive:
                        print("started", file=alive, flush=True)
                        time.sleep(60)
        """)
        process = subprocess.Popen([sys.executable, str(RUNNER), "--tests", str(self.tests), "--jobs", "1"],
                                   stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        with pipe.open() as alive:
            self.assertEqual(alive.readline(), "started\n")
            process.terminate()
            self.assertEqual(process.wait(timeout=30), 128 + signal.SIGTERM)
            self.assertEqual(alive.read(), "")          # end of file: the worker is gone

    def test_kept_bytecode_never_hides_an_edit(self):
        source = self.tests / "edited.py"
        source.write_text("VALUE = 1\n")
        run_tests.compile_sources([self.tests])
        self.assertTrue(Path(importlib.util.cache_from_source(str(source))).is_file())
        stamp = source.stat()
        source.write_text("VALUE = 2\n")                 # the same size, and the same time stamp
        os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        result = subprocess.run([sys.executable, "-c", "import edited; print(edited.VALUE)"], cwd=self.tests,
                                capture_output=True, text=True)
        self.assertEqual(result.stdout, "2\n", result.stderr)

    def test_the_tests_started_first_exist(self):
        for name in run_tests.LONGEST:
            module, _, kind = name.partition(".")
            self.assertIn(f"class {kind}(", (ROOT / "tests" / f"{module}.py").read_text())


if __name__ == "__main__":
    unittest.main()
