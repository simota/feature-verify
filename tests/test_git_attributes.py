"""Evidence conversions use the pinned tree's attributes, without changing a checkout."""
from pathlib import Path
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import test_pipeline as fixtures

import artifact_capture
import record
import run_capture
import vrecord


RUN_TEST = """from pathlib import Path
import sys
failed = False
try:
    exec(Path('tests/test_case.py').read_text())
except AssertionError:
    failed = True
Path('out').mkdir(exist_ok=True)
Path('out/junit.xml').write_text("<testsuite><testcase name='case' file='tests/test_case.py'>"
    + ("<failure message='assertion failed'/>" if failed else "") + "</testcase></testsuite>")
sys.exit(int(failed))
"""


class PinnedAttributes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "app's %f checkout"
        self.repo.mkdir()
        fixtures.git(self.repo, "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text("out/\n")
        (self.repo / "feature.txt").write_text("before\n")
        (self.repo / "pkg").mkdir()
        (self.repo / "pkg/README").write_text("package\n")
        self.out = self.tmp / "report"

    def commit(self, message):
        fixtures.git(self.repo, "add", ".")
        fixtures.git(self.repo, "commit", "-q", "-m", message)
        return vrecord.git_commit(self.repo)

    def initialize(self, base, package=False):
        self.head = vrecord.git_commit(self.repo)
        self.base = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(self.base), base)
        self.meta = {"base": base, "head": self.head}
        code, text = fixtures.quiet(record.main, "init", str(self.out), "--feature", "f",
                                    "--repo", str(self.repo / "pkg" if package else self.repo),
                                    "--head", self.head, "--base", base)
        self.assertEqual(code, 0, text)

    def before_capture(self, source, package=False):
        return fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot",
                              "--state", "before", "--repo",
                              str(self.base / "pkg" if package else self.base), str(source))

    def checkout_state(self, repo):
        # Refresh before taking the index snapshot: git status may update stat-cache fields.
        status = vrecord.git(repo, "status", "--porcelain")
        index = Path(vrecord.git(repo, "rev-parse", "--absolute-git-dir")) / "index"
        return status, index.read_bytes(), vrecord.git(repo, "diff", "--no-ext-diff", "HEAD", "--")

    def test_before_capture_refuses_a_mock_filtered_only_at_head(self):
        base = self.commit("base")
        (self.repo / ".gitattributes").write_text("*.png text eol=crlf\n")
        image = fixtures.PNG + b"mock\r\n"
        (self.repo / "mock.png").write_bytes(image)
        self.commit("head mock")
        self.initialize(base)
        source = self.tmp / "copied.png"
        source.write_bytes(image)
        before = [self.checkout_state(repo) for repo in (self.repo, self.base)]
        code, text = self.before_capture(source)
        self.assertEqual(code, 1, text)
        self.assertIn("same bytes are committed", text)
        self.assertEqual([self.checkout_state(repo) for repo in (self.repo, self.base)], before)
        self.assertEqual(vrecord.load(self.out)["artifacts"], [])
        source.write_bytes(fixtures.PNG_BEFORE)
        code, text = self.before_capture(source)
        self.assertEqual(code, 0, text)  # A genuine different picture is still accepted.

    def test_nested_path_filter_from_head_works_from_a_package_and_sparse_checkout(self):
        # The filter is a real repository-relative command and needs the original working dir.
        (self.repo / "filter.sh").write_text('cat; printf %s "$1"\n')
        fixtures.git(self.repo, "config", "filter.pathy.clean", "sh ./filter.sh %f")
        fixtures.git(self.repo, "config", "filter.pathy.smudge", "cat")
        base = self.commit("base filter program")
        (self.repo / ".gitattributes").write_text("*.png -filter\n")
        (self.repo / "docs").mkdir()
        (self.repo / "docs/.gitattributes").write_text("*.png filter=pathy\n")
        (self.repo / "a.png").write_bytes(fixtures.PNG + b"a")
        image = fixtures.PNG + b"nested mock"
        (self.repo / "docs/mock.png").write_bytes(image)
        self.commit("head nested attributes")
        fixtures.git(self.repo, "sparse-checkout", "set", "--no-cone", "/*", "!/docs/")
        self.assertFalse((self.repo / "docs/.gitattributes").exists())
        self.initialize(base, package=True)
        source = self.tmp / "copied.png"
        source.write_bytes(image)
        before = [self.checkout_state(repo) for repo in (self.repo, self.base)]
        code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(source))
        self.assertEqual(code, 1, text)
        self.assertIn("same bytes are committed", text)
        code, text = self.before_capture(source, package=True)
        self.assertEqual(code, 1, text)
        self.assertIn("same bytes are committed", text)
        self.assertEqual([self.checkout_state(repo) for repo in (self.repo, self.base)], before)

    def test_base_filter_cannot_change_the_head_test_into_a_counterexample(self):
        (self.repo / "tests").mkdir()
        (self.repo / "tests/test_case.py").write_text("assert True\n")
        (self.repo / "filter.sh").write_text("sed 's/assert True/assert False/'\n")
        fixtures.git(self.repo, "config", "filter.old.clean", "cat")
        fixtures.git(self.repo, "config", "filter.old.smudge", "sh ./filter.sh")
        (self.repo / ".gitattributes").write_text("tests/*.py filter=old\n")
        base = self.commit("base filter")
        (self.repo / ".gitattributes").unlink()
        (self.repo / "tests/test_case.py").write_text("assert True # head test\n")
        self.commit("head test without the old filter")
        self.initialize(base)
        fixtures.git(self.base, "checkout", self.head, "--", "tests/test_case.py")
        self.assertEqual((self.base / "tests/test_case.py").read_text(), "assert False # head test\n")
        before = self.checkout_state(self.base)
        code, text = fixtures.quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "base",
                                    "--cwd", str(self.base), "--junit", "out/junit.xml", "--",
                                    sys.executable, "-c", RUN_TEST)
        self.assertEqual(code, 1, text)
        self.assertIn("differs from its version at the pinned head", text)
        self.assertEqual(vrecord.load(self.out)["runs"], [])
        self.assertFalse((self.base / "out/junit.xml").exists())
        self.assertEqual(self.checkout_state(self.base), before)
        # The unfiltered test is genuinely the same test: it runs and passes at base, so it
        # cannot be offered as a counterexample to this always-true assertion.
        (self.base / "tests/test_case.py").write_bytes((self.repo / "tests/test_case.py").read_bytes())
        code, text = fixtures.quiet(run_capture.main, str(self.out), "--level", "unit", "--label", "base",
                                    "--cwd", str(self.base), "--junit", "out/junit.xml", "--",
                                    sys.executable, "-c", RUN_TEST)
        self.assertEqual(code, 3, text)
        self.assertIn("NO COUNTEREXAMPLE", text)
        self.assertNotIn("checkout_problem", vrecord.load(self.out)["runs"][-1])

    def test_base_copy_allows_the_pinned_heads_smudge_conversion(self):
        (self.repo / "tests").mkdir()
        (self.repo / "tests/test_case.py").write_text("assert True\n")
        (self.repo / "filter.sh").write_text("cat; printf '# head conversion\\n'\n")
        fixtures.git(self.repo, "config", "filter.new.clean", "sed '/# head conversion/d'")
        fixtures.git(self.repo, "config", "filter.new.smudge", "sh ./filter.sh")
        base = self.commit("base")
        (self.repo / ".gitattributes").write_text("tests/*.py filter=new\n")
        (self.repo / "tests/test_case.py").write_text("assert True # head test\n")
        self.commit("head filter")
        self.initialize(base)
        converted = vrecord.git_bytes(self.repo, "cat-file", "--filters", f"{self.head}:tests/test_case.py")
        (self.base / "tests/test_case.py").write_bytes(converted)
        before = self.checkout_state(self.base)
        problem = run_capture.base_changes_problem(self.base, self.meta, [], require_head_tests=True)
        self.assertIsNone(problem)
        self.assertEqual(self.checkout_state(self.base), before)

    def test_symlink_attribute_text_does_not_become_conversion_rules(self):
        base = self.commit("base")
        # The symlink's text looks like a rule but Git does not follow attribute symlinks.
        (self.repo / ".gitattributes").symlink_to("*.png filter=replace")
        (self.repo / "mock.png").write_bytes(fixtures.PNG)
        (self.repo / "replace.sh").write_text("cat >/dev/null; cat mock.png\n")
        fixtures.git(self.repo, "config", "filter.replace.clean", "sh ./replace.sh")
        self.commit("head with an attribute symlink")
        self.initialize(base)
        source = self.tmp / "different.png"
        source.write_bytes(fixtures.PNG_BEFORE)
        before = [self.checkout_state(repo) for repo in (self.repo, self.base)]
        code, text = self.before_capture(source)
        self.assertEqual(code, 0, text)
        self.assertEqual([self.checkout_state(repo) for repo in (self.repo, self.base)], before)

    def test_external_info_attributes_still_refuse_a_capture(self):
        base = self.commit("base")
        (self.repo / "feature.txt").write_text("after\n")
        self.commit("head")
        self.initialize(base)
        info = Path(vrecord.git(self.repo, "rev-parse", "--absolute-git-dir")) / "info/attributes"
        info.write_text("*.png text eol=crlf\n")
        source = self.tmp / "different.png"
        source.write_bytes(fixtures.PNG_BEFORE)
        code, text = self.before_capture(source)
        self.assertEqual(code, 1, text)
        self.assertIn("attributes outside the repository", text)
        self.assertEqual(vrecord.load(self.out)["artifacts"], [])

    def test_a_git_using_filter_does_not_let_a_committed_mock_through(self):
        base = self.commit("base")
        (self.repo / ".gitattributes").write_text("*.png filter=where\n")
        fixtures.git(self.repo, "config", "filter.where.clean", "cat; git rev-parse --show-toplevel")
        (self.repo / "mock.png").write_bytes(fixtures.PNG)
        self.commit("mock tied to its checkout")
        self.initialize(base)
        source = self.tmp / "copied.png"
        source.write_bytes(fixtures.PNG)
        self.assertEqual(vrecord.git(self.repo, "hash-object", "--path=mock.png", "--", str(source)),
                         vrecord.git(self.repo, "rev-parse", "HEAD:mock.png"))
        before = dict(os.environ)
        code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(source))
        self.assertEqual(code, 1, text)
        self.assertIn("same bytes are committed", text)
        self.assertEqual(vrecord.load(self.out)["artifacts"], [])
        self.assertEqual(dict(os.environ), before)

    def test_filter_git_commands_keep_the_source_index_and_configuration(self):
        from git_attributes import pinned_attributes
        (self.repo / ".gitattributes").write_text("*.png filter=where\n")
        # Query actual Git state as well as explicit environment variables: a filter must not
        # see the private index, attribute worktree, or the wrapper injected into its config.
        command = ("cat; git rev-parse --show-toplevel; git ls-files; git config --get filter.where.clean; "
                   "printf '%s\\n' \"${GIT_DIR-unset}\" \"${GIT_INDEX_FILE-unset}\" "
                   "\"${GIT_WORK_TREE-unset}\" \"${GIT_COMMON_DIR-unset}\"")
        fixtures.git(self.repo, "config", "filter.where.clean", command)
        (self.repo / "mock.png").write_bytes(fixtures.PNG)
        base = self.commit("base filter")
        (self.repo / "head-only.txt").write_text("only head's index contains this path\n")
        self.commit("head with another index entry")
        self.initialize(base)
        source = self.tmp / "capture.png"
        source.write_bytes(fixtures.PNG_BEFORE)
        for repo, pin, explicit_worktree in ((self.repo, base, False), (self.base, self.head, False),
                                             (self.repo, base, True)):
            with self.subTest(repo=repo, explicit_worktree=explicit_worktree):
                if explicit_worktree:
                    fixtures.git(repo, "config", "core.worktree", str(repo))
                expected = vrecord.git(repo, "hash-object", "--path=mock.png", "--", str(source))
                before = self.checkout_state(repo), dict(os.environ)
                with pinned_attributes(repo, pin) as attributes:
                    actual = attributes.git("hash-object", "--path=mock.png", "--", str(source))
                self.assertEqual(actual, expected)
                self.assertEqual((self.checkout_state(repo), dict(os.environ)), before)

    def untracked_aware_mock(self):
        (self.repo / "mock.png").write_bytes(fixtures.PNG)
        base = self.commit("base without a filter")
        (self.repo / ".gitattributes").write_text("*.png filter=where\n")
        fixtures.git(self.repo, "config", "filter.where.clean",
                     "cat; printf stored; git ls-files --others --exclude-standard")
        fixtures.git(self.repo, "add", ".gitattributes")
        fixtures.git(self.repo, "add", "--renormalize", "mock.png")
        self.commit("mock normalized by the checkout-aware filter")
        self.initialize(base)
        source = self.tmp / "copied.png"
        source.write_bytes(fixtures.PNG)
        self.assertEqual(vrecord.git(self.repo, "hash-object", "--path=mock.png", "--", str(source)),
                         vrecord.git(self.repo, "rev-parse", "HEAD:mock.png"))
        self.assertEqual(vrecord.git(self.repo, "status", "--porcelain"), "")
        return source

    def test_a_tempdir_inside_the_checkout_does_not_change_a_filters_inputs(self):
        source = self.untracked_aware_mock()
        alias = self.tmp / "temp-link"
        alias.symlink_to(self.repo, target_is_directory=True)
        for directory in (self.repo, alias):
            with self.subTest(directory=directory):
                before = self.checkout_state(self.repo), dict(os.environ)
                with mock.patch.object(tempfile, "tempdir", str(directory)):
                    code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot",
                                                str(source))
                self.assertEqual(code, 1, text)
                self.assertIn("same bytes are committed", text)
                self.assertEqual(vrecord.load(self.out)["artifacts"], [])
                self.assertEqual((self.checkout_state(self.repo), dict(os.environ)), before)

    def test_unavailable_external_snapshot_space_is_a_controlled_refusal(self):
        source = self.untracked_aware_mock()
        before = self.checkout_state(self.repo), dict(os.environ)
        with mock.patch.object(tempfile, "tempdir", str(self.repo)), \
                mock.patch.object(tempfile, "TemporaryDirectory", side_effect=PermissionError("not writable")):
            code, text = fixtures.quiet(artifact_capture.main, str(self.out), "--kind", "screenshot", str(source))
        self.assertEqual(code, 2, text)
        self.assertIn("outside the checkout", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(vrecord.load(self.out)["artifacts"], [])
        self.assertEqual((self.checkout_state(self.repo), dict(os.environ)), before)


if __name__ == "__main__":
    unittest.main()
