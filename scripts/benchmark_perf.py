#!/usr/bin/env python3
"""Measure perf-check evaluation on deterministic synthetic samples.

Run this same script with each revision's --scripts and identical parameters.
These are isolated vrecord._perf_status timings, not complete evidence validation,
capture, rendering, or application measurements. The fixture does not run a probe.
Fixture construction, result checks, and SHA-256 digests are outside the timers.
The mixed-host and missing-metric scenarios retain regressions proved by a subset
of the runs, even though the combined samples cannot establish that regression.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import platform
import sys

from benchmark import measure, positive
from benchmark_scenarios import fingerprint


BUDGET = {"wall_s": {"max_regression": 0.1},
          "cpu_s": {"max_regression": 0.1},
          "bytes_per_row": {"max_regression": 0.1, "derive": "bytes / rows"}}


def fixture(runs_per_side, checks, repetitions, scenario):
    """Only the data consumed by _perf_status; no captured evidence is fabricated."""
    meta = {"head": "a" * 40, "base": "b" * 40}
    runs = {}
    for label in ("head", "base"):
        for index in range(runs_per_side):
            ident = f"RUN-{len(runs) + 1:03d}"
            factor = 0.9 if label == "head" else 1.0
            host = "benchmark-host-a"
            if scenario != "same_host":
                # A slow head on the first host and a fast head on the second
                # would average to no regression if the distinction were lost.
                factor = (1.5 if index == 0 else 0.5) if label == "head" else 1.0
                if scenario == "mixed_host_regression" and index == 1:
                    host = "benchmark-host-b"
            samples = []
            for _ in range(repetitions):
                metrics = {"bytes": int(1000 * factor), "rows": 20}
                if scenario == "missing_metric_regression" and index == 1:
                    # This run must not hide the regression in the other run's
                    # derived metric. Built-in measurements remain well-formed.
                    del metrics["bytes"]
                samples.append({"wall_s": factor, "cpu_s": 0.9 * factor,
                                "peak_rss_bytes": 1024 * 1024, "exit_code": 0,
                                "metrics": metrics})
            runs[ident] = {"id": ident, "level": "perf", "label": label,
                           "commit": meta[label], "dirty": False,
                           "command": ["python3", "synthetic_probe.py"], "cwd_in_repo": ".",
                           "host": {"node": host, "system": "Synthetic", "machine": "synthetic"},
                           "samples": samples}
    head_ids = [run["id"] for run in runs.values() if run["label"] == "head"]
    citations = [{"level": "perf", "run": head_ids[index % len(head_ids)]}
                 for index in range(checks)]
    criterion = {"id": "AC-001", "levels": ["perf"], "budget": BUDGET}
    return {"meta": meta}, criterion, runs, citations


def benchmark(args):
    sys.path.insert(0, str(args.scripts.resolve()))
    import vrecord

    if args.repetitions < vrecord.MIN_PERF_SAMPLES:
        raise ValueError(f"--repetitions must be at least {vrecord.MIN_PERF_SAMPLES} "
                         "so each regression guard has enough samples")

    # The normal workload exercises repeated ordinary and derived metrics. The
    # smaller guard workloads exercise both reasons subset comparison is needed.
    settings = (("same_host", args.runs, args.checks, "ok",
                 {name: "ok" for name in BUDGET}),
                ("mixed_host_regression", 2, min(args.checks, 10), "failed",
                 {name: "failed" for name in BUDGET}),
                ("missing_metric_regression", 2, min(args.checks, 10), "failed",
                 {"wall_s": "ok", "cpu_s": "ok", "bytes_per_row": "failed"}))
    results = {}
    for name, runs_per_side, check_count, expected_status, expected_metrics in settings:
        record, criterion, runs, citations = fixture(runs_per_side, check_count, args.repetitions, name)
        inputs = fingerprint([record, criterion, runs, citations])

        def evaluate():
            found = []
            for check in citations:
                details = []
                status, note = vrecord._perf_status(check, criterion, record, runs, {}, details)
                found.append({"status": status, "note": note, "details": details})
            return found

        timing, evaluated = measure(evaluate, args.samples)
        for result in evaluated:
            statuses = {detail["metric"]: detail["status"] for detail in result["details"]}
            if result["status"] != expected_status or statuses != expected_metrics:
                raise RuntimeError(f"{name}: unexpected perf result: {result!r}")
        if fingerprint([record, criterion, runs, citations]) != inputs:
            raise RuntimeError(f"{name}: evaluating the fixture changed its inputs")
        results[name] = {
            "runs": len(runs), "head_runs": runs_per_side, "base_runs": runs_per_side,
            "checks": check_count, "samples_per_run": args.repetitions,
            "metrics": list(BUDGET), "expected_status": expected_status,
            "expected_metric_statuses": expected_metrics,
            "status_counts": dict(Counter(result["status"] for result in evaluated)),
            "input_digest": inputs, "result_digest": fingerprint(evaluated),
            **timing,
        }

    print(json.dumps({
        "kind": "synthetic_helper_benchmark", "helper": "vrecord._perf_status",
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "timing_samples": args.samples,
        "scenarios": results,
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts",
                        help="skill scripts from the revision to measure")
    parser.add_argument("--checks", type=positive, default=50,
                        help="checks per timed same-host evaluation; guard scenarios use at most 10")
    parser.add_argument("--runs", type=positive, default=20,
                        help="runs on each side of same-host comparison (total: 2 x --runs); "
                             "guard scenarios always use two head and two base runs")
    parser.add_argument("--repetitions", type=positive, default=10,
                        help="synthetic probe samples per run (at least 5)")
    parser.add_argument("--samples", type=positive, default=5,
                        help="timed invocations per scenario")
    benchmark(parser.parse_args())


if __name__ == "__main__":
    main()
