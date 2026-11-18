#!/usr/bin/env python3
"""Measure sparse and dense JUnit citations against real offline captured evidence.

Use the same absolute --fixture directory and parameters with each revision's
--scripts. Capture and input/result digests are outside the timers. index_and_checks
isolates index construction and check evaluation after validation; evaluation runs
the complete evaluate_all path, including hashing and reparsing every captured
JUnit file on every sample. Loading verification.json is outside both timings.
Each scenario groups its citations round-robin into at most 50 criteria, keeping
large dense workloads within the record schema's three-digit criterion IDs.
These synthetic timings are not capture, rendering, or application measurements.
"""
import argparse
import contextlib
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
from unittest import mock

from benchmark import SUITE, evidence, measure, positive
from benchmark_scenarios import fingerprint


def criteria_for(run_id, count):
    """Distribute every citation over at most 50 valid three-digit criterion IDs."""
    criteria = [{"id": f"AC-{i + 1:03d}", "statement": f"Case group {i + 1} passes",
                 "levels": ["e2e"], "checks": []} for i in range(min(count, 50))]
    for i in range(count):
        criteria[i % len(criteria)]["checks"].append({
            "run": run_id, "test": f"suite::test_{i:05d}", "level": "e2e", "proof": True})
    return criteria


def fixture(directory, args):
    import vrecord

    settings = {"version": 2, "cases": args.cases, "suite_digest": fingerprint(SUITE)}
    marker = directory / "benchmark.json"
    if marker.exists():
        saved = json.loads(marker.read_text(encoding="utf-8"))
        if saved["settings"] != settings:
            raise ValueError("--fixture settings differ; use the original parameters or a new directory")
        out = directory / "report"
        if vrecord.sha256_file(out / vrecord.RECORD) != saved["record_digest"]:
            raise ValueError("--fixture verification.json changed; use a new directory")
    else:
        if any(path.name != "state" for path in directory.iterdir()):
            raise ValueError("--fixture must be empty or contain a completed benchmark fixture")
        out, data = evidence(directory, args.cases, min(args.cases, 50))
        data["criteria"] = criteria_for(data["runs"][0]["id"], args.cases)
        # Keep the synthetic criteria alongside the real recorder's run evidence,
        # so both revisions read exactly the same input record and captured files.
        with vrecord.locked(out):
            vrecord.save(out, data)
        marker.write_text(json.dumps({"settings": settings,
                                     "record_digest": vrecord.sha256_file(out / vrecord.RECORD)}, indent=2),
                          encoding="utf-8")
    return out, vrecord.load(out)


def benchmark(directory, args):
    import vrecord

    out, data = fixture(directory, args)
    original_record = (out / vrecord.RECORD).read_bytes()
    run_id = data["runs"][0]["id"]
    runs = {run["id"]: run for run in data["runs"]}
    paths = {}
    broken = vrecord.artifact_problems(out, data)
    invalid = vrecord.run_evidence_problems(out, data, broken, paths)
    if broken or invalid:
        raise RuntimeError("The benchmark fixture has broken evidence or invalid runs")
    mutated = vrecord.mutated_files(out, data, invalid)
    results = {}
    for name, count in (("sparse", args.checks), ("dense", args.cases)):
        data["criteria"] = criteria_for(run_id, count)
        citations = [check for criterion in data["criteria"] for check in criterion["checks"]]
        selectors = {check["test"] for check in citations}
        inputs = fingerprint(data)

        def check():
            index = vrecord._CaseIndex(runs, paths, selectors)
            found = []
            for citation in citations:
                shown = {}
                status = vrecord._check_status(citation, data, runs, invalid, mutated, shown, paths, index)
                found.append({"status": status, "shown": shown})
            return found

        check_time, checked = measure(check, args.samples)
        if any(item["status"][0] != "ok" or not item["shown"].get("falsified") for item in checked):
            raise RuntimeError(f"{name}: the captured checks did not pass with a base counterexample")
        # Count work separately: instrumentation never runs inside a timer.
        with mock.patch.object(vrecord, "case_identity", wraps=vrecord.case_identity) as identities:
            if check() != checked:
                raise RuntimeError(f"{name}: counting identity work changed the check results")
        evaluation_time, evaluated = measure(lambda: vrecord.evaluate_all(out, data), args.samples)
        evaluation, broken, invalid_evaluation = evaluated
        if (broken or invalid_evaluation or len(evaluation) != len(data["criteria"])
                or any(item["effective"] != "Verified" for item in evaluation.values())):
            raise RuntimeError(f"{name}: the captured evidence did not verify")
        if fingerprint(data) != inputs:
            raise RuntimeError(f"{name}: evaluating the fixture changed its inputs")
        results[name] = {
            "checks": count, "criteria": len(data["criteria"]),
            "input_digest": inputs, "check_digest": fingerprint(checked),
            "evaluation_digest": fingerprint(evaluated),
            "case_identity_calls": identities.call_count,
            "index_and_checks": check_time, "evaluation": evaluation_time,
        }
    if (out / vrecord.RECORD).read_bytes() != original_record:
        raise RuntimeError("Evaluating the fixture changed the captured verification.json")
    print(json.dumps({
        "kind": "synthetic_captured_evidence_benchmark",
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "fixture": str(directory),
        "cases_per_run": args.cases, "runs": len(runs), "timing_samples": args.samples,
        "evaluation_includes_record_load": False,
        "record_digest": vrecord.sha256_file(out / vrecord.RECORD), "scenarios": results,
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts",
                        help="skill scripts from the revision to measure")
    parser.add_argument("--fixture", type=Path, help="absolute directory to create once and reuse across revisions")
    parser.add_argument("--cases", type=positive, default=3000, help="JUnit cases in each of three captured runs")
    parser.add_argument("--checks", type=positive, default=50, help="citations in the sparse scenario")
    parser.add_argument("--samples", type=positive, default=5, help="timed invocations per scenario")
    args = parser.parse_args()
    if args.checks > args.cases:
        parser.error("--checks must not exceed --cases")
    if args.fixture is not None and not args.fixture.is_absolute():
        parser.error("--fixture must be an absolute path")
    sys.path.insert(0, str(args.scripts.resolve()))
    context = (contextlib.nullcontext(str(args.fixture)) if args.fixture is not None else
               tempfile.TemporaryDirectory(prefix="feature-verify-case-index-"))
    with context as directory:
        directory = Path(directory).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        state = directory / "state"
        state.mkdir(mode=0o700, exist_ok=True)
        previous_state = os.environ.get("FEATURE_VERIFY_STATE_DIR")
        os.environ["FEATURE_VERIFY_STATE_DIR"] = str(state)
        try:
            benchmark(directory, args)
        finally:
            if previous_state is None:
                os.environ.pop("FEATURE_VERIFY_STATE_DIR", None)
            else:
                os.environ["FEATURE_VERIFY_STATE_DIR"] = previous_state


if __name__ == "__main__":
    main()
