#!/usr/bin/env python3
"""Measure how soon run_capture.execute returns after the test command ends.

    python3 scripts/benchmark_wait.py [--scripts DIR] [--samples N]

Run it once with --scripts pointing at each revision's skill scripts, on the
same machine, and compare. Each workload runs one command through the
recorder's `execute` (the unit/e2e path: no usage accounting) SAMPLES times and
reports the wall time of the call, its percentiles, the recorder's own CPU time
and its peak RSS. The command's own run time is part of every sample, so only
the difference between revisions is the recorder's overhead.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import resource
import statistics
import sys
import tempfile
import time

WORKLOADS = {
    "true": ["true"],
    "python": [sys.executable, "-c", "pass"],
    "sleep_0.03": ["sleep", "0.03"],
    "sleep_0.2": ["sleep", "0.2"],
    "shell_tree": ["sh", "-c", "sleep 0.05 & sleep 0.05; wait"],
}


def percentile(values, fraction):
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return ordered[index]


def positive(value):
    result = int(value)
    if result <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--samples", type=positive, default=40)
    args = parser.parse_args()
    sys.path.insert(0, str(args.scripts.resolve()))
    import run_capture

    results = {}
    with tempfile.TemporaryDirectory(prefix="feature-verify-wait-") as temp, \
            open(os.path.join(temp, "log"), "wb") as log:
        for name, command in WORKLOADS.items():
            run_capture.execute(command, temp, log, 30)          # warm-up
            walls, cpus = [], []
            for _ in range(args.samples):
                before = resource.getrusage(resource.RUSAGE_SELF)
                start = time.perf_counter()
                status, timed_out = run_capture.execute(command, temp, log, 30)
                walls.append(time.perf_counter() - start)
                after = resource.getrusage(resource.RUSAGE_SELF)
                cpus.append(after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime)
                if status != 0 or timed_out:
                    raise RuntimeError(f"{name}: exit {status}, timed out {timed_out}")
            results[name] = {
                "mean_ms": round(statistics.mean(walls) * 1000, 3),
                "p50_ms": round(percentile(walls, 0.50) * 1000, 3),
                "p95_ms": round(percentile(walls, 0.95) * 1000, 3),
                "p99_ms": round(percentile(walls, 0.99) * 1000, 3),
                "max_ms": round(max(walls) * 1000, 3),
                "recorder_cpu_mean_ms": round(statistics.mean(cpus) * 1000, 3),
            }
        start = time.perf_counter()
        status, timed_out = run_capture.execute(["sleep", "5"], temp, log, 0.3)
        timeout_wall = time.perf_counter() - start
        if status is not None or not timed_out:
            raise RuntimeError("the timeout was not reported")
    print(json.dumps({
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "samples": args.samples,
        "workloads": results, "timeout_0.3_wall_ms": round(timeout_wall * 1000, 3),
        "peak_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }, indent=2))


if __name__ == "__main__":
    main()
