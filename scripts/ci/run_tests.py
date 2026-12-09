#!/usr/bin/env python3
"""Run the offline suite: one line on success, every failure in full, the tested tree named.

    python3 scripts/ci/run_tests.py [unittest ids...]

Exit 0 all passed, 1 a test failed or errored, 2 the host cannot run the suite
(checked before any test starts). The verbose unittest stream goes to a log
file whose path is printed on every outcome.
"""
from pathlib import Path
import hashlib
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[2]
TESTS = REPO / "tests"
SHOWN_FAILURES = 20


def tree_state():
    head = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=REPO,
                          capture_output=True, text=True).stdout.strip() or "no-head"
    status = subprocess.run(["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
                            cwd=REPO, capture_output=True).stdout
    if not status:
        return f"{head} clean"
    diff = subprocess.run(["git", "diff", "HEAD", "--binary"], cwd=REPO, capture_output=True).stdout
    return f"{head}+dirty:{hashlib.sha256(status + diff).hexdigest()[:12]}"


def host_problems():
    state = Path(os.environ.get("FEATURE_VERIFY_STATE_DIR", "/tmp"))
    try:
        tempfile.TemporaryDirectory(prefix="fv-preflight-", dir=state).cleanup()
    except OSError as exc:
        yield (f"state directory {state} is not writable ({exc.strerror}): "
               "set FEATURE_VERIFY_STATE_DIR to a writable absolute directory outside the checkout")
    try:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
    except OSError as exc:
        yield (f"cannot bind a local port on 127.0.0.1 ({exc.strerror}): "
               "the port-lease and capture tests need a host that allows local listening sockets")


def main(ids):
    problems = list(host_problems())
    log = Path(tempfile.gettempdir()) / f"feature-verify-tests-{os.getpid()}.log"
    if problems:
        for problem in problems:
            print(f"HOST {problem}", file=sys.stderr)
        print("tests not run: the host cannot run the suite (exit 2)", file=sys.stderr)
        return 2
    before = tree_state()
    sys.path.insert(0, str(TESTS))
    os.chdir(TESTS)
    loader = unittest.defaultTestLoader
    suite = loader.loadTestsFromNames(ids) if ids else loader.discover(str(TESTS))
    started = time.monotonic()
    with log.open("w", encoding="utf-8") as stream:
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    seconds = time.monotonic() - started
    after = tree_state()
    problems = [("FAIL", test, text) for test, text in result.failures]
    problems += [("ERROR", test, text) for test, text in result.errors]
    problems += [("UNEXPECTED SUCCESS", test, "") for test in result.unexpectedSuccesses]
    for kind, test, text in problems[:SHOWN_FAILURES]:
        print(f"{kind}: {test.id()}\n{text}", file=sys.stderr)
    for kind, test, _ in problems[SHOWN_FAILURES:]:
        print(f"{kind}: {test.id()} (traceback in the log)", file=sys.stderr)
    skipped = {}
    for _, reason in result.skipped:
        skipped[reason] = skipped.get(reason, 0) + 1
    for reason, count in sorted(skipped.items()):
        print(f"skipped {count}: {reason}")
    tree = before if before == after else f"{before}, changed during the run to {after}"
    status = "FAILED" if problems else "OK"
    print(f"tests {status}: {result.testsRun} run, {len(result.failures)} failed, {len(result.errors)} errors, "
          f"{len(result.skipped)} skipped in {seconds:.0f}s; tree {tree}; log {log}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
