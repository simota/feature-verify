#!/usr/bin/env python3
"""Measure report citation lookup and base-test provenance checks on synthetic inputs.

Run this same script with each revision's --scripts, using identical parameters.
These are isolated helper timings, not complete capture/render or application
execution times. Use benchmark_scenarios.py for complete report measurements.
Fixture construction, checkout changes and output digests are not timed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

from benchmark import git, positive
from benchmark_scenarios import fingerprint, measure


def report_fixture(case_count, citation_count, artifact_count):
    cases = [{"name": f"test_{i:05d}", "classname": "suite", "suite": "checks",
              "file": "support/checker.py", "status": "passed"} for i in range(case_count)]
    run = {"id": "RUN-001", "label": "head", "junit": {"cases": cases},
           "command": ["python3", "suite.py"], "cwd": "/synthetic/app"}
    cited_tests = {}
    for i in reversed(range(citation_count)):
        owners = [f"AC-{i + 1:03d}", "AC-SHARED"]
        for selector in (f"suite::test_{i:05d}", f"checks::test_{i:05d}"):
            cited_tests[(run["id"], selector)] = owners
    artifacts, cited_artifacts = [], {}
    for i in range(artifact_count):
        ident = f"ART-{i + 1:05d}"
        kind = "keyframe" if i % 10 else "video"
        artifact = {"id": ident, "kind": kind, "path": f"evidence/{kind}/{ident}.dat",
                    "sha256": hashlib.sha256(ident.encode()).hexdigest(), "bytes": 1024,
                    "captured": "2026-01-01T00:00:00Z", "run": run["id"]}
        if i % 10:
            artifact.update(derived_from=f"ART-{i - i % 10 + 1:05d}", at_s=i % 10,
                            width=1280, height=720)
        if i % 3:
            cited_artifacts[ident] = [f"AC-{i % citation_count + 1:03d}", "AC-SHARED"]
        artifacts.append(artifact)
    return run, cited_tests, artifacts, cited_artifacts


def capture_fixture(directory):
    """Two real pinned commits with a changed source outside test filename conventions."""
    repo, base = directory / "app", directory / "base"
    (repo / "support").mkdir(parents=True)
    (repo / "support/checker.py").write_text("value = 'base'\n", encoding="utf-8")
    (repo / "feature.py").write_text("enabled = False\n", encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Record the provenance fixture")
    (repo / "support/checker.py").write_text("value = 'head'\n", encoding="utf-8")
    (repo / "feature.py").write_text("enabled = True\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "Update the source and feature")
    git(repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
    def revision(ref):
        return subprocess.check_output(["git", "-C", str(repo), "rev-parse", ref], text=True).strip()
    return repo, base, {"head": revision("HEAD"), "base": revision("HEAD~1")}


def text_digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def benchmark(args):
    sys.path.insert(0, str(args.scripts.resolve()))
    import render
    import run_capture

    run, cited_tests, artifacts, cited_artifacts = report_fixture(args.cases, args.citations, args.artifacts)
    arts = {a["id"]: a for a in artifacts}
    broken = {artifacts[-1]["id"]: "synthetic altered evidence"}
    inputs = fingerprint([run, list(cited_tests.items()), artifacts, cited_artifacts, broken])
    details_time, details_digest = measure(
        lambda: render.run_details(run, {}, {}, cited_tests, render.TEXT["en"]),
        args.samples, text_digest)
    evidence_time, evidence_digest = measure(
        lambda: render.evidence_index({"artifacts": artifacts}, arts, broken, cited_artifacts, render.TEXT["en"]),
        args.samples, text_digest)

    with tempfile.TemporaryDirectory(prefix="feature-verify-report-indexes-") as temporary:
        repo, base, meta = capture_fixture(Path(temporary))
        # Several classes share one source, as in a parameterized test suite.
        results = {"cases": [{**case, "classname": f"Suite{i % 8}"}
                             for i, case in enumerate(run["junit"]["cases"])]}
        command = ["python3", "launcher.py"]  # Only JUnit names the changed checker.
        provenance_inputs = fingerprint([
            results, command, ".",
            [{name: (checkout / name).read_text(encoding="utf-8")
              for name in ("support/checker.py", "feature.py")} for checkout in (base, repo)]])
        def check():
            return run_capture.reported_base_test_problem(base, meta, results, command, ".")
        rejected = check()
        if not rejected or "the base run used a different reported test" not in rejected:
            raise RuntimeError("The base source was not rejected")
        mismatch_time, mismatch_digest = measure(check, args.samples)
        (base / "support/checker.py").write_bytes((repo / "support/checker.py").read_bytes())
        if check() is not None:
            raise RuntimeError("The exact head source was not accepted")
        matching_time, matching_digest = measure(check, args.samples)

    print(json.dumps({
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "cases": args.cases,
        "citations": args.citations, "selectors_per_citation": 2, "artifacts": args.artifacts,
        "provenance_source_files": 1, "provenance_classnames": min(8, args.cases),
        "report_input_digest": inputs, "provenance_input_digest": provenance_inputs,
        "run_details_digest": details_digest,
        "evidence_index_digest": evidence_digest, "base_source_mismatch_digest": mismatch_digest,
        "base_source_matching_digest": matching_digest,
        "run_details": details_time, "evidence_index": evidence_time,
        "base_source_mismatch": mismatch_time, "base_source_matching": matching_time,
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--cases", type=positive, default=3000)
    parser.add_argument("--citations", type=positive, default=150)
    parser.add_argument("--artifacts", type=positive, default=3000)
    parser.add_argument("--samples", type=positive, default=7)
    args = parser.parse_args()
    if args.citations > args.cases:
        parser.error("--citations must not exceed --cases")
    benchmark(args)


if __name__ == "__main__":
    main()
