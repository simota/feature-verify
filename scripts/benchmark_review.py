#!/usr/bin/env python3
"""Compare two review_text.py files with eight fixed, offline workloads.

Pass --baseline /absolute/path/to/baseline/review_text.py and optionally
--candidate /absolute/path/to/candidate/review_text.py. The candidate defaults
to this checkout's skill module. Both modules share the baseline's dependency
scripts directory, so this benchmark isolates comparison_rows, not changes to
its dependencies. Run with the same Python, PYTHONHASHSEED and host settings.

The JSON output includes all raw samples, source hashes and measurement limits.
These are synthetic helper measurements, not full review-video or report times.
"""
import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import platform
import sys

sys.dont_write_bytecode = True

from benchmark_pairs import fingerprint, load_module, measure_pair


def fixtures():
    yield "scalar", 1, 1, 1000
    yield "empty_containers", {}, [], 1000
    yield "small", {"id": 1, "status": "ok", "active": True}, {"id": 1, "status": "ready", "active": True}, 300
    for name, count, batch in (("normal", 100, 10), ("large", 1000, 1)):
        left = ["行 / row {:04d}".format(i) for i in range(count)]
        right = [value + (" changed" if i % 7 == 0 else "") for i, value in enumerate(left)]
        yield name, left, right, batch
    yield "mixed", {"items": [{"id": i, "empty": [], "active": bool(i % 2)} for i in range(60)]}, {"items": [{"id": i + 1, "empty": {}, "active": bool(i % 2)} for i in range(50)]}, 5
    left = right = {}
    for i in range(50):
        left, right = [left], [right]
    yield "deep_containers", left, right, 5
    yield "missing", {"rows": [None, False, 0, "", {}, []] * 50}, None, 5


def cpu_selection(value):
    if value in ("min", "none"):
        return value
    try:
        cpu = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("CPU must be 'min', 'none', or a nonnegative integer")
    if cpu < 0:
        raise argparse.ArgumentTypeError("CPU must be 'min', 'none', or a nonnegative integer")
    return cpu


def configure_affinity(selection):
    supported = hasattr(os, "sched_getaffinity") and hasattr(os, "sched_setaffinity")
    result = {"requested": selection, "supported": supported, "applied": False,
              "before": None, "effective": None}
    if not supported:
        result["note"] = "OS affinity APIs are unavailable; affinity was not changed"
        return result
    available = os.sched_getaffinity(0)
    result["before"] = sorted(available)
    if selection != "none":
        cpu = min(available) if selection == "min" else selection
        os.sched_setaffinity(0, {cpu})
        result["applied"] = True
    result["effective"] = sorted(os.sched_getaffinity(0))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True,
                        help="baseline review_text.py; its parent supplies shared dependencies")
    parser.add_argument("--candidate", type=Path,
                        default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts" / "review_text.py",
                        help="candidate review_text.py (default: this checkout's skill module)")
    parser.add_argument("--samples", type=int, default=101,
                        help="alternating before/after pairs per workload (default: 101)")
    parser.add_argument("--cpu", type=cpu_selection, default="min", metavar="min|none|CPU",
                        help="pin to the lowest allowed CPU, a CPU ID, or retain affinity; "
                        "unsupported OSes retain their affinity (default: min)")
    parser.add_argument("--output", type=Path, required=True, help="JSON result file")
    args = parser.parse_args()
    if args.samples < 2:
        parser.error("--samples must be at least 2 for a paired confidence interval")
    args.baseline = args.baseline.resolve()
    args.candidate = args.candidate.resolve()
    args.output = args.output.resolve()
    for name, path in (("baseline", args.baseline), ("candidate", args.candidate)):
        if not path.is_file():
            parser.error("--{} must name an existing file: {}".format(name, path))
    try:
        affinity = configure_affinity(args.cpu)
    except (OSError, ValueError) as exc:
        parser.error("cannot configure --cpu {}: {}".format(args.cpu, exc))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.baseline.parent))
    old = load_module(args.baseline, "review_before")
    new = load_module(args.candidate, "review_after")
    results = {}
    metadata = {
        "python_version": platform.python_version(),
        "python_build": sys.version,
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python_hash_seed": os.environ.get("PYTHONHASHSEED"),
        "hash_seed_note": "null means unset; the running process's hash seed cannot be set here",
        "affinity": affinity,
        "source_paths": {"before": str(args.baseline), "after": str(args.candidate)},
        "source_sha256": {
            "before": hashlib.sha256(args.baseline.read_bytes()).hexdigest(),
            "after": hashlib.sha256(args.candidate.read_bytes()).hexdigest(),
        },
        "shared_dependency_scripts": str(args.baseline.parent),
        "harness_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (Path(__file__), Path(__file__).with_name("benchmark_pairs.py"))
        },
        "gc_mode": {
            "automatic_collection_enabled": gc.isenabled(),
            "thresholds": gc.get_threshold(),
            "policy": "inherit automatic GC mode; gc.collect() before each timed variant "
                      "and heap probe, outside timing; no GC disabling or threshold changes",
        },
        "measurement_scope": "comparison_rows only; fixtures, imports, digests, verification, "
                             "explicit GC and JSON output are outside timing",
        "pair_order": "before/after for even pair indices, after/before for odd indices",
        "initial_output_checks_per_variant": 1,
        "warmup_calls_per_variant": 3,
        "samples_per_workload": args.samples,
        "timing_quantiles": "nearest-rank quantiles of elapsed batch durations divided by batch; "
                            "not single-call or production request tail latency",
        "heap_probes": {
            "samples_per_variant": 7,
            "scope": "separate tracemalloc pass, one call per probe, return value alive at "
                     "current/peak measurement; Python traced memory, not RSS or total allocations",
        },
        "timed_result_lifetime": "within each batch, the previous result remains alive while "
                                 "the next call evaluates; assignment then releases it. The final "
                                 "result survives through out-of-timer verification and is deleted "
                                 "before the next variant. Heap probes measure a single fresh call",
        "paired_confidence_interval": {
            "statistic": "mean(after) / mean(before)",
            "method": "paired bootstrap with replacement; 5000 resamples; Random(908172); "
                      "sorted bootstrap ratios at indices int(5000 * .025) and int(5000 * .975)",
            "assumptions": "pairs are treated as exchangeable independent observations. "
                           "The interval does not remove serial correlation, host drift or "
                           "uncontrolled external load, and including 1 does not prove equivalence",
        },
        "resource_counters": "RUSAGE_SELF block-operation and page-fault deltas divided by batch; "
                             "not bytes transferred, child usage, CPU utilization or database load",
    }
    for name, left, right, batch in fixtures():
        inputs = fingerprint((left, right))
        if name == "missing":
            before = lambda: old.comparison_rows(left)
            after = lambda: new.comparison_rows(left)
        else:
            before = lambda: old.comparison_rows(left, right)
            after = lambda: new.comparison_rows(left, right)
        results[name] = {"input_digest": inputs,
                         **measure_pair(before, after, args.samples, batch)}
        if fingerprint((left, right)) != inputs:
            raise AssertionError("Comparison changed its input")
        args.output.write_text(json.dumps({
            "python": platform.python_version(), "metadata": metadata, "workloads": results,
            "sources": {
                "before": hashlib.sha256(args.baseline.read_bytes()).hexdigest(),
                "after": hashlib.sha256(args.candidate.read_bytes()).hexdigest(),
            },
        }, indent=2) + "\n", encoding="utf-8")
        r = results[name]
        print(name, round(r["ratios"]["wall_s"]["mean_ratio"], 4),
              round(r["ratios"]["cpu_s"]["mean_ratio"], 4),
              r["before"]["heap_peak_bytes"]["p50"], r["after"]["heap_peak_bytes"]["p50"],
              flush=True)


if __name__ == "__main__":
    main()
