#!/usr/bin/env python3
"""Build a complete feature-verify output from a throwaway app, then gate it: `make demo`.

    python3 scripts/demo.py [--lang ja|en]

The app is the test fixture's (tests/test_pipeline.py): a Git repository whose
"test suite" is a small script writing JUnit XML and a screenshot, with the
feature one commit after its base. The recorder runs it at head and at base,
registers a manual video and its keyframes, merges one criterion with its
observations, renders dashboard.html and summary.html, and runs the gate, the
same scripts an agent runs on a real feature. Nothing is written into this
repository; the throwaway app and the output stay in a new temporary directory,
printed at the end, with the commands to check the output yourself.

Exit codes: 0 when the gate passes, 1 when it does not.
"""
import argparse
import hashlib
from pathlib import Path
import sys

TESTS = Path(__file__).resolve().parents[1] / "tests"
sys.path.insert(0, str(TESTS))
import test_pipeline as fixtures  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lang", choices=("ja", "en"), default="ja")
    args = parser.parse_args(argv)
    demo = fixtures.Pipeline()
    demo.setUp()                      # its cleanups are never run: the output is left for the reader
    if args.lang != "ja":
        meta_fragment = {"meta": {"lang": args.lang}}
        code, output = demo.merge(meta_fragment)
        if code:
            print(output, file=sys.stderr)
            return 1
    demo.full_run()
    code, output = demo.merge_criterion()
    if code:
        print(output, file=sys.stderr)
        return 1
    out = demo.out
    code, output = fixtures.quiet(fixtures.render.main, str(out))
    print(output, end="")
    code, output = fixtures.quiet(fixtures.contract_check.main, str(out))
    print(output, end="")
    digest = hashlib.sha256((out / "verification.json").read_bytes()).hexdigest()
    print(f"\nGate: {'contract ok' if code == 0 else 'FAILED'}")
    print(f"dashboard:      {out / 'dashboard.html'}")
    print(f"client summary: {out / 'summary.html'}")
    print(f"verification.json SHA-256: {digest}")
    print("check it yourself, in that directory:")
    print("  shasum -a 256 verification.json")
    print(f"  python3 {fixtures.SCRIPTS / 'contract_check.py'} .")
    print(f"the throwaway app and its worktrees: {demo.tmp} (remove it when done)")
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
