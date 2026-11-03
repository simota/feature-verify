"""Reported base tests keep their source identity when repeated cases share paths."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import test_pipeline as fixtures

import run_capture
import vrecord


class ReportedBaseTestPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "app"
        self.repo.mkdir()
        fixtures.git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "src").mkdir()
        (self.repo / "pkg").mkdir()
        (self.repo / "src/exercise.py").write_text("assert False\n")
        (self.repo / "src/unrelated.py").write_text("assert True\n")
        (self.repo / "pkg/README").write_text("package\n")
        fixtures.git(self.repo, "add", ".")
        fixtures.git(self.repo, "commit", "-q", "-m", "base")
        base = vrecord.git_commit(self.repo)
        (self.repo / "src/exercise.py").write_text("assert True # head assertion\n")
        fixtures.git(self.repo, "commit", "-q", "-am", "change the assertion")
        self.meta = {"base": base, "head": vrecord.git_commit(self.repo)}
        self.base = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(self.base), base)

    def check(self, cases, cwd=None, command=("python", "-c", "pass"), meta=None):
        cwd = cwd or self.base
        inside = cwd.relative_to(self.base).as_posix()
        return run_capture.reported_base_test_problem(
            cwd, meta or self.meta, {"cases": cases}, command, inside)

    def assert_stale(self, cases, **kwargs):
        self.assertEqual(self.check(cases, **kwargs),
                         "the base run used a different reported test: "
                         "src/exercise.py differs from its version at the pinned head")

    def test_repeated_cases_do_not_repeat_source_matching(self):
        cases = [{"file": "src/exercise.py", "classname": "Suite", "name": f"case_{i}",
                  "status": "passed" if i % 2 else "failed"} for i in range(2000)]
        with mock.patch.object(run_capture, "mutates_test", wraps=run_capture.mutates_test) as match:
            self.assert_stale(cases)
        self.assertEqual(match.call_count, 1)
        # The shared identity still accepts the exact head test, regardless of outcomes.
        (self.base / "src/exercise.py").write_bytes((self.repo / "src/exercise.py").read_bytes())
        self.assertIsNone(self.check(cases))

    def test_one_file_keeps_distinct_classnames(self):
        cases = [{"file": "src/unrelated.py", "classname": "Suite"},
                 {"file": "src/unrelated.py", "classname": "src.exercise.TestCase"}]
        self.assert_stale(cases)
        self.assert_stale(list(reversed(cases)))

    def test_one_classname_keeps_distinct_files(self):
        cases = [{"file": "src/unrelated.py", "classname": "Suite"},
                 {"file": "src/exercise.py", "classname": "Suite"}]
        self.assert_stale(cases)
        self.assert_stale(list(reversed(cases)))

    def test_distinct_classes_share_only_their_resolved_file(self):
        cases = [{"file": "src/unrelated.py", "classname": f"Suite{i}"} for i in range(100)]
        real_resolve = Path.resolve
        paths = []

        def resolve(path, *args, **kwargs):
            paths.append(path)
            return real_resolve(path, *args, **kwargs)

        with mock.patch.object(Path, "resolve", resolve):
            self.assertIsNone(self.check(cases))
        self.assertEqual(paths.count(self.base / "src/unrelated.py"), 1)

    def test_raw_and_command_relative_and_absolute_paths_keep_their_meaning(self):
        for file in ("src/exercise.py", "../src/exercise.py", str(self.base / "src/exercise.py")):
            with self.subTest(file=file):
                self.assert_stale([{"file": file, "classname": "Suite"}] * 3, cwd=self.base / "pkg")
        self.assert_stale([{"classname": "../src/exercise.py"}] * 3, cwd=self.base / "pkg")

    def test_symlink_targets_are_resolved_again_on_the_next_check(self):
        alias = self.base / "pkg/alias.py"
        alias.symlink_to("../src/unrelated.py")
        cases = [{"file": "pkg/alias.py", "classname": "Suite"}] * 3
        self.assertIsNone(self.check(cases))
        alias.unlink()
        alias.symlink_to("../src/exercise.py")
        self.assert_stale(cases)
        (self.base / "src/exercise.py").write_bytes((self.repo / "src/exercise.py").read_bytes())
        self.assertIsNone(self.check(cases))

    def test_failed_resolution_retains_the_raw_reported_path(self):
        path = self.base / "src/exercise.py"
        path.unlink()
        path.symlink_to("exercise.py")
        cases = [{"file": "src/exercise.py", "classname": f"Suite{i}"} for i in range(3)]
        self.assertEqual(self.check(cases),
                         "the base run used a different reported test: "
                         "src/exercise.py is removed or not a regular file")

    def test_empty_change_does_not_resolve_reported_paths(self):
        meta = {"base": self.meta["base"], "head": self.meta["base"]}
        real_resolve = Path.resolve
        paths = []

        def resolve(path, *args, **kwargs):
            paths.append(path)
            return real_resolve(path, *args, **kwargs)

        with mock.patch.object(Path, "resolve", resolve):
            self.assertIsNone(self.check([{"file": "src/exercise.py"}] * 2000, meta=meta))
        self.assertNotIn(self.base / "src/exercise.py", paths)

    def test_a_command_still_names_changed_test_code_without_cases(self):
        self.assert_stale([], cwd=self.base / "pkg", command=("python", "../src/exercise.py"))


if __name__ == "__main__":
    unittest.main()
