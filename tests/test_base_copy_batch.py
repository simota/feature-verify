"""Base test copies keep byte identity when raw Git blobs are read in one batch."""
import contextlib
import errno
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_pipeline as fixtures

import run_capture
import vrecord


@contextlib.contextmanager
def git_readers():
    """Observe actual Git children without replacing their pipes or results."""
    real_popen = subprocess.Popen
    readers = []

    def popen(command, *args, **kwargs):
        process = real_popen(command, *args, **kwargs)
        if "cat-file" in command:
            readers.append((command, process))
        return process

    with mock.patch.object(subprocess, "Popen", side_effect=popen):
        yield readers


class BaseCopyBatch(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()  # macOS: /var is a symlink, and capture compares real paths
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "app"
        self.repo.mkdir()
        fixtures.git(self.repo, "init", "-q", "-b", "main")

    def prepare(self, payloads, attributes=None):
        if attributes is not None:
            (self.repo / ".gitattributes").write_text(attributes)
        for name in payloads:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"# old test\n")
        fixtures.git(self.repo, "add", ".")
        fixtures.git(self.repo, "commit", "-q", "-m", "base tests")
        base = vrecord.git_commit(self.repo)
        for name, content in payloads.items():
            (self.repo / name).write_bytes(content)
        fixtures.git(self.repo, "commit", "-q", "-am", "head tests")
        self.meta = {"base": base, "head": vrecord.git_commit(self.repo)}
        self.base = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(self.base), base)
        for name, content in payloads.items():
            (self.base / name).write_bytes(content)

    def check(self, **kwargs):
        return run_capture.base_changes_problem(
            self.base, self.meta, [], require_head_tests=True, **kwargs)

    def assert_readers_finished(self, readers):
        self.assertTrue(readers)
        for command, process in readers:
            self.assertIsNotNone(process.poll(), command)
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    self.assertTrue(stream.closed, command)

    def test_binary_empty_duplicate_and_unusual_names_keep_exact_bytes(self):
        payloads = {
            "tests/test_empty.py": b"",
            "tests/test_binary.py": b"a\x00b\n\xff\r\n",
            "tests/test_unterminated.py": b"assert True",
            "tests/test_space and\ttab.py": b"same content\n",
            "tests/test_line\nbreak.py": b"same content\n",
            # More than a pipe buffer, with bytes that resemble batch delimiters.
            "tests/test_large.py": bytes(range(256)) * 2048 + b"\nblob 0\n",
        }
        non_utf8 = os.fsdecode(b"test_\xff.py")
        try:
            (self.tmp / non_utf8).touch()
            payloads["tests/" + non_utf8] = b"non UTF-8 name\n"
        except OSError as error:  # APFS refuses names that are not valid UTF-8
            if error.errno != errno.EILSEQ:
                raise
        self.prepare(payloads)
        found = []
        with git_readers() as readers:
            self.assertIsNone(self.check(found=found))
        self.assertEqual(set(found), set(payloads))
        self.assertFalse(any("--filters" in command for command, _ in readers))
        self.assert_readers_finished(readers)
        # A later capture check must read each working copy again, including an empty blob.
        for name, content in payloads.items():
            with self.subTest(name=name):
                (self.base / name).write_bytes(content + b"modified")
                self.assertEqual(self.check(required=found),
                                 f"{name} differs from its version at the pinned head")
                (self.base / name).write_bytes(content)
        self.assertIsNone(self.check(required=found))

    def test_many_copies_use_one_raw_blob_reader(self):
        self.prepare({f"tests/test_{i:03d}.py": f"assert {i} == {i}\n".encode()
                      for i in range(40)})
        with git_readers() as readers:
            self.assertIsNone(self.check())
        self.assertEqual(len(readers), 1)
        self.assert_readers_finished(readers)

    def test_reported_sources_use_one_reader_and_are_rechecked(self):
        payloads = {f"src/pkg{i:03d}/exercise.py": f"assert {i} == {i}\n".encode()
                    for i in range(30)}
        self.prepare(payloads)
        # A basename report can identify multiple changed sources outside test naming rules.
        results = {"cases": [{"file": "exercise.py", "classname": "Suite"}]}

        def check():
            return run_capture.reported_base_test_problem(
                self.base, self.meta, results, ("python", "-c", "pass"), ".")

        with git_readers() as readers:
            self.assertIsNone(check())
        self.assertEqual(len(readers), 1)
        self.assert_readers_finished(readers)
        last = sorted(payloads)[-1]
        (self.base / last).write_bytes(b"assert False\n")
        self.assertEqual(check(), "the base run used a different reported test: "
                         f"{last} differs from its version at the pinned head")

    def test_raw_matches_do_not_execute_a_configured_smudge_filter(self):
        self.prepare({"tests/test_a.py": b"assert True\n",
                      "tests/test_b.py": b"assert 1 == 1\n"},
                     attributes="tests/*.py filter=stop\n")
        # Configure after checkout so a conversion would fail only during verification.
        fixtures.git(self.repo, "config", "filter.stop.clean", "cat")
        fixtures.git(self.repo, "config", "filter.stop.smudge", "false")
        fixtures.git(self.repo, "config", "filter.stop.required", "true")
        with git_readers() as readers:
            self.assertIsNone(self.check())
        self.assertFalse(any("--filters" in command for command, _ in readers))
        self.assert_readers_finished(readers)

    def test_early_rejection_closes_the_reader_and_keeps_error_order(self):
        self.prepare({f"tests/test_{i:03d}.py": f"assert {i} == {i}\n".encode()
                      for i in range(10)})
        (self.base / "tests/test_001.py").write_bytes(b"tampered\n")
        (self.base / "tests/test_009.py").unlink()
        with git_readers() as readers:
            self.assertEqual(self.check(),
                             "tests/test_001.py differs from its version at the pinned head")
        self.assert_readers_finished(readers)

    def test_read_failure_closes_the_reader(self):
        self.prepare({"tests/test_a.py": b"assert True\n",
                      "tests/test_b.py": b"assert 1 == 1\n"})
        real_read = Path.read_bytes

        def read(path):
            if path == self.base / "tests/test_b.py":
                raise OSError("test copy became unreadable")
            return real_read(path)

        with git_readers() as readers, mock.patch.object(Path, "read_bytes", read):
            with self.assertRaisesRegex(OSError, "test copy became unreadable"):
                self.check()
        self.assert_readers_finished(readers)

    def test_missing_and_non_blob_objects_fail_closed(self):
        self.prepare({"tests/test_a.py": b"assert True\n"})
        for oid in ("0" * 40, self.meta["head"]):
            with self.subTest(oid=oid), git_readers() as readers:
                with self.assertRaises(vrecord.RecordError) as caught:
                    with run_capture.git_blob_reader(self.base) as read:
                        read(oid)
                self.assertEqual(caught.exception.code, 2)
            self.assert_readers_finished(readers)

    def test_truncated_response_and_unsuccessful_exit_fail_closed(self):
        real_popen = subprocess.Popen
        prefix = "import sys\noid = sys.stdin.buffer.readline().strip()\n"
        cases = {
            "truncated": ("sys.stdout.buffer.write(oid + b' blob 5\\nab')\n"
                          "sys.stdout.buffer.flush()\nsys.exit(7)\n"),
            "failed exit": ("sys.stdout.buffer.write(oid + b' blob 1\\nx\\n')\n"
                            "sys.stdout.buffer.flush()\nsys.stdin.buffer.read()\nsys.exit(7)\n"),
        }
        for name, body in cases.items():
            readers, errors = [], []

            def popen(command, *args, **kwargs):
                self.assertIn("--batch", command)
                process = real_popen([sys.executable, "-c", prefix + body], *args, **kwargs)
                readers.append((command, process))
                errors.append(kwargs["stderr"])
                return process

            with self.subTest(name=name), mock.patch.object(subprocess, "Popen", side_effect=popen):
                with self.assertRaises(vrecord.RecordError) as caught:
                    with run_capture.git_blob_reader(self.repo) as read:
                        # The second case returns complete bytes but still must fail on exit.
                        self.assertEqual(read("1" * 40), b"x")
                self.assertEqual(caught.exception.code, 2)
            self.assert_readers_finished(readers)
            self.assertTrue(all(stream.closed for stream in errors))

    def test_blob_reader_keeps_git_isolation(self):
        self.prepare({"tests/test_a.py": b"original\n", "tests/test_b.py": b"replacement\n"})
        original = vrecord.git(self.repo, "rev-parse", "HEAD:tests/test_a.py")
        replacement = vrecord.git(self.repo, "rev-parse", "HEAD:tests/test_b.py")
        fixtures.git(self.repo, "replace", original, replacement)
        with mock.patch.dict(os.environ, {"GIT_DIR": str(self.tmp / "absent.git"),
                                          "GIT_CONFIG_COUNT": "1",
                                          "GIT_CONFIG_KEY_0": "core.repositoryformatversion",
                                          "GIT_CONFIG_VALUE_0": "invalid"}):
            before = dict(os.environ)
            with run_capture.git_blob_reader(self.base) as read:
                self.assertEqual(read(original), b"original\n")
            self.assertEqual(dict(os.environ), before)


if __name__ == "__main__":
    unittest.main()
