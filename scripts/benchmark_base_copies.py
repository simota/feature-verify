#!/usr/bin/env python3
"""Measure base-test copy verification with many files and real pinned Git trees.

Run this same script with each revision's --scripts and identical parameters.
These are synthetic helper timings, not complete capture or application timings.
Repository construction, copying, checkout snapshots, result digests and tampering
checks are outside the measured sections. Every timing reports its median and all
wall-clock samples; matching input/result digests allow revision comparisons.

The reported-test fixture has one JUnit case naming checker.py by basename. That
conservative selector identifies every support/pkgNNNNN/checker.py candidate, so
the measurement includes checking many copies without a separate all-cases scan.
Both fixtures use distinct, unfiltered blobs and copy every file from head.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

from benchmark import git, positive
from benchmark_scenarios import fingerprint, measure


def git_output(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def capture_fixture(directory, count, reported):
    """Build changed tests at head and copy them unchanged into the base worktree."""
    repo, base = directory / "app", directory / "base"
    repo.mkdir(parents=True)
    names = [(f"support/pkg{i:05d}/checker.py" if reported else f"tests/test_{i:05d}.py")
             for i in range(count)]
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "core.autocrlf", "false")
    for name in names:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("value = 'before'\n", encoding="utf-8")
    (repo / "feature.py").write_text("enabled = False\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Record the base copy fixture")
    for index, name in enumerate(names):
        # Unique content prevents repeated object IDs from hiding per-file work.
        (repo / name).write_text(f"value = 'head-{index:05d}'\n", encoding="utf-8")
    (repo / "feature.py").write_text("enabled = True\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "Update the fixture tests and feature")
    meta = {label: git_output(repo, "rev-parse", ref).decode("ascii").strip()
            for label, ref in (("base", "HEAD~1"), ("head", "HEAD"))}
    trees = {label: git_output(repo, "rev-parse", ref + "^{tree}").decode("ascii").strip()
             for label, ref in meta.items()}
    git(repo, "worktree", "add", "-q", "--detach", str(base), meta["base"])
    git(base, "checkout", meta["head"], "--", "support" if reported else "tests")
    results = {"cases": [{"name": "case", "classname": "Checker", "file": "checker.py",
                           "status": "passed"}]} if reported else None
    command = ["python3", "launcher.py"] if reported else None
    inputs = fingerprint({"trees": trees, "files": names, "results": results,
                          "command": command, "cwd_in_repo": "."})
    return base, meta, names, results, command, inputs


def checkout_state(repo, names):
    """Inspect outside the timer, refreshing stat-cache entries before reading the index."""
    status = git_output(repo, "status", "--porcelain", "-z")
    index = Path(os.fsdecode(git_output(repo, "rev-parse", "--git-path", "index").rstrip(b"\n")))
    if not index.is_absolute():
        index = repo / index
    return {"status": hashlib.sha256(status).hexdigest(),
            "index": hashlib.sha256(index.read_bytes()).hexdigest(),
            "diff": hashlib.sha256(git_output(repo, "diff", "--binary", "HEAD", "--")).hexdigest(),
            "copies": fingerprint([(name, hashlib.sha256((repo / name).read_bytes()).hexdigest())
                                   for name in names])}


def benchmark_fixture(directory, count, samples, reported):
    import run_capture

    base, meta, names, results, command, inputs = capture_fixture(directory, count, reported)

    def check():
        if reported:
            return run_capture.reported_base_test_problem(base, meta, results, command, ".")
        return run_capture.base_changes_problem(base, meta, [], require_head_tests=True)

    if check() is not None:
        raise RuntimeError("The exact head copies were not accepted")
    original = checkout_state(base, names)
    timing, accepted_digest = measure(check, samples)
    if checkout_state(base, names) != original:
        raise RuntimeError("Verifying copies changed the fixture checkout or index")

    # The last file makes the refusal exercise the whole preceding batch. This
    # correctness check is not included in the matching-copy timing above.
    altered = base / names[-1]
    content = altered.read_bytes()
    try:
        altered.write_bytes(content + b"# synthetic tampering\n")
        rejected = check()
        expected = f"{names[-1]} differs from its version at the pinned head"
        if reported:
            expected = "the base run used a different reported test: " + expected
        if rejected != expected:
            raise RuntimeError(f"The altered copy was not rejected as expected: {rejected!r}")
    finally:
        altered.write_bytes(content)
    restored = check()
    if restored is not None:
        raise RuntimeError(f"Restoring the head copy did not restore acceptance: {restored!r}")

    result = {"matching": None, "tampered": rejected, "restored": restored}
    return {"files": count, "reported_cases": len(results["cases"]) if reported else 0,
            "input_digest": inputs, "accepted_digest": accepted_digest,
            "result_digest": fingerprint(result), "tampered_rejection": rejected,
            "checkout_unchanged": True, "matching_copies": timing}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts",
                        help="skill scripts from the revision to measure")
    parser.add_argument("--files", type=positive, default=1000,
                        help="copied files in each of the two fixtures")
    parser.add_argument("--samples", type=positive, default=5)
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.scripts.resolve()))
    with tempfile.TemporaryDirectory(prefix="feature-verify-base-copies-") as temporary:
        directory = Path(temporary).resolve()
        previous_state = os.environ.get("FEATURE_VERIFY_STATE_DIR")
        previous_tempdir = tempfile.tempdir
        state = directory / "state"
        state.mkdir(mode=0o700)
        scratch = directory / "tmp"
        scratch.mkdir(mode=0o700)
        os.environ["FEATURE_VERIFY_STATE_DIR"] = str(state)
        tempfile.tempdir = str(scratch)
        try:
            results = {name: benchmark_fixture(directory / name, args.files, args.samples, reported)
                       for name, reported in (("base_test_copies", False), ("reported_base_test_copies", True))}
        finally:
            tempfile.tempdir = previous_tempdir
            if previous_state is None:
                os.environ.pop("FEATURE_VERIFY_STATE_DIR", None)
            else:
                os.environ["FEATURE_VERIFY_STATE_DIR"] = previous_state
    print(json.dumps({
        "synthetic": True, "python": platform.python_version(), "platform": platform.platform(),
        "git": subprocess.check_output(["git", "--version"], text=True).strip(),
        "scripts": str(args.scripts.resolve()), "files_per_fixture": args.files, "samples": args.samples,
        "scope": "base-test verification helpers; not complete capture or application execution",
        "reported_selector": "one JUnit case names checker.py by basename across all candidate directories",
        "conversion": "distinct unfiltered head blobs; exact copies",
        "fixtures": results,
    }, indent=2))


if __name__ == "__main__":
    main()
