import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import test_pipeline as fixtures

run_capture = fixtures.run_capture


class BoundedWait(unittest.TestCase):
    """execute's wait for the test command: exit codes, the timeout bound, and the fallback."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.log = (self.dir / "process.log").open("wb")
        self.addCleanup(self.log.close)

    def execute(self, code, timeout):
        return run_capture.execute([sys.executable, "-c", code], self.dir, self.log, timeout)

    def test_exit_codes_are_returned_as_the_command_left_them(self):
        for code, expected in (("pass", 0), ("raise SystemExit(3)", 3),
                               ("import os, signal; os.kill(os.getpid(), signal.SIGTERM)", -15)):
            with self.subTest(code=code):
                self.assertEqual(self.execute(code, 10), (expected, False))

    def test_the_end_of_a_short_command_is_noticed_at_once(self):
        # Popen.wait(timeout) would notice a 0.1 s command after its 0.05 s polling sleeps.
        began = time.monotonic()
        self.assertEqual(run_capture.execute(["sleep", "0.1"], self.dir, self.log, 10), (0, False))
        self.assertLess(time.monotonic() - began, 5)

    def test_a_command_that_outlasts_its_timeout_times_out(self):
        began = time.monotonic()
        self.assertEqual(self.execute("import time; time.sleep(30)", 0.2), (None, True))
        elapsed = time.monotonic() - began
        self.assertGreaterEqual(elapsed, 0.2)
        self.assertLess(elapsed, 10)

    @unittest.skipUnless(hasattr(os, "waitid"), "os.waitid is not available here")
    def test_a_zero_timeout_still_returns_a_finished_command(self):
        process = subprocess.Popen([sys.executable, "-c", "pass"])
        self.addCleanup(process.wait)
        os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)   # exited, not yet reaped
        self.assertEqual(run_capture.wait_bounded(process, 0), (0, False))

    def test_without_a_pidfd_the_wait_is_popen_wait(self):
        for failure in (OSError(38, "Function not implemented"), PermissionError(1, "seccomp")):
            with self.subTest(failure=failure), mock.patch.object(
                    run_capture.os, "pidfd_open", side_effect=failure, create=True):
                self.assertEqual(self.execute("raise SystemExit(2)", 10), (2, False))
                self.assertEqual(self.execute("import time; time.sleep(30)", 0.2), (None, True))

    def test_timeouts_poll_cannot_take_fall_back_to_popen_wait(self):
        unused = mock.patch.object(run_capture.os, "pidfd_open", side_effect=AssertionError("pidfd used"),
                                   create=True)
        for timeout in (float("inf"), float("nan"), run_capture.POLL_LIMIT_S * 2, None):
            with self.subTest(timeout=timeout), unused:
                self.assertEqual(self.execute("pass", timeout), (0, False))
        # A negative timeout is spent already: Popen.wait looks once and gives up.
        with unused:
            self.assertEqual(self.execute("import time; time.sleep(30)", -1), (None, True))


if __name__ == "__main__":
    unittest.main()
