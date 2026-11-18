#!/usr/bin/env python3
"""Measure happy-path demo captions without encoding video or running an application.

Run this same script with each revision's --scripts and identical parameters.
The six default workloads cover 4, 128 and 2048 checkpoints, with both increasing
and simultaneous starts. Check input and output digests before comparing timings.
Fixture creation, imports, output verification and digests are outside the timer.
Python allocation peaks are measured separately, with tracemalloc disabled for
all timing samples. These are synthetic helper measurements, not ffmpeg, complete
report or production timings. Percentiles use the nearest-rank sample method;
small samples do not establish reliable production tail latencies.
"""
import argparse
import gc
import hashlib
import json
import math
from pathlib import Path
import platform
import statistics
import sys
import time
import tracemalloc

from benchmark import positive


SIZES = {"small": (1, 4), "normal": (8, 16), "large": (64, 32)}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode()).hexdigest()


def fixture(size, simultaneous):
    case_count, checkpoints = SIZES[size]
    if simultaneous:
        case_count, checkpoints = 1, case_count * checkpoints
    record = {"meta": {"feature": "Order lifecycle / 注文の確認", "lang": "en"}, "use_cases": []}
    manifest = {"use_cases": []}
    for case_index in range(case_count):
        uid = "UC-%03d" % (case_index + 1)
        plan = {"id": uid, "title": "Place and inspect order %d" % (case_index + 1),
                "systems": [{"id": "shop", "kind": "ui", "name": "Shop"},
                            {"id": "db", "kind": "database", "name": "Database"}],
                "checkpoints": []}
        beginning = 2.0 + case_index * (checkpoints * 3.0 + 1.0)
        case = {"use_case": uid, "start_s": beginning,
                "end_s": beginning + checkpoints * 3.0, "checkpoints": []}
        for checkpoint_index in range(checkpoints):
            cid = "CP-%03d" % (checkpoint_index + 1)
            plan["checkpoints"].append({"id": cid, "system": "shop" if checkpoint_index % 2 == 0 else "db",
                                         "description": "Check the recorded order status %d" % (checkpoint_index + 1)})
            start = beginning + checkpoint_index * 3.0 + .2
            case["checkpoints"].append({"id": cid, "start_s": 2.2 if simultaneous else start,
                                         "end_s": 2.9 if simultaneous else start + .7,
                                         "actual": {"state": "ready", "same_order": True, "count": 1}})
        record["use_cases"].append(plan)
        manifest["use_cases"].append(case)
    return record, manifest, manifest["use_cases"][-1]["end_s"] + 2.0, "en"


def distribution(samples):
    ordered = sorted(samples)

    def percentile(fraction):
        return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]

    return {"samples": samples, "count": len(samples), "mean": statistics.mean(samples),
            "p50": percentile(.5), "p95": percentile(.95), "p99": percentile(.99),
            "minimum": ordered[0], "maximum": ordered[-1],
            "stdev": statistics.stdev(samples) if len(samples) > 1 else 0.0}


def signature(module, cues):
    ass = module.ass_file(cues).encode("utf-8", "backslashreplace")
    vtt = module.vtt_file(cues).encode("utf-8", "backslashreplace")
    return {"cues_sha256": fingerprint(cues), "cues": len(cues),
            "ass_sha256": hashlib.sha256(ass).hexdigest(), "ass_bytes": len(ass),
            "vtt_sha256": hashlib.sha256(vtt).hexdigest(), "vtt_bytes": len(vtt)}


def measure(module, data, args):
    input_digest = fingerprint(data)
    case_count = len(data[1]["use_cases"])
    checkpoints = sum(len(case["checkpoints"]) for case in data[1]["use_cases"])
    expected = None

    def verify(value):
        # These short fixture captions require exactly one page per checkpoint,
        # plus the opening, each case's title, and the closing title.
        if (len(value) != checkpoints + case_count + 2
                or sum(cue["track"] == "caption" for cue in value) != checkpoints):
            raise RuntimeError("The synthetic captions no longer cover every checkpoint and title")
        observed = signature(module, value)
        if expected is not None and observed != expected:
            raise RuntimeError("Caption output changed between samples")
        if fingerprint(data) != input_digest:
            raise RuntimeError("Caption generation mutated its input")
        return observed

    gc.collect()
    for _ in range(args.warmups):
        value = module.cues(*data)
        expected = verify(value)
        del value
    wall, cpu = [], []
    for _ in range(args.samples):
        started_cpu = time.process_time_ns()
        started = time.perf_counter_ns()
        value = module.cues(*data)
        wall.append((time.perf_counter_ns() - started) / 1e6)
        cpu.append((time.process_time_ns() - started_cpu) / 1e6)
        verify(value)
        del value
    peaks, retained = [], []
    for _ in range(args.memory_samples):
        gc.collect()
        tracemalloc.start()
        try:
            value = module.cues(*data)
            current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        verify(value)
        del value
        peaks.append(peak)
        retained.append(current)
    return {"input_sha256": input_digest, "output": expected,
            "cases": case_count, "checkpoints": checkpoints,
            "wall_ms": distribution(wall), "cpu_ms": distribution(cpu),
            "calls_per_second": distribution([1000 / sample for sample in wall]),
            "python_peak_bytes": distribution(peaks), "python_retained_bytes": distribution(retained)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts",
                        help="skill scripts from the revision to measure")
    parser.add_argument("--sizes", nargs="+", choices=tuple(SIZES), default=list(SIZES))
    parser.add_argument("--samples", type=positive, default=31)
    parser.add_argument("--warmups", type=positive, default=7)
    parser.add_argument("--memory-samples", type=positive, default=3)
    args = parser.parse_args()
    target = args.scripts.resolve() / "demo_video.py"
    source_hash = hashlib.sha256(target.read_bytes()).hexdigest()
    harness_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    sys.path.insert(0, str(args.scripts.resolve()))
    import demo_video

    if Path(demo_video.__file__).resolve() != target:
        raise RuntimeError("demo_video was imported from another scripts directory")
    results = {}
    for simultaneous in (False, True):
        for size in args.sizes:
            name = "demo/" + size + ("-simultaneous" if simultaneous else "")
            results[name] = measure(demo_video, fixture(size, simultaneous), args)
    if hashlib.sha256(target.read_bytes()).hexdigest() != source_hash:
        raise RuntimeError("The measured source changed while the benchmark was running")
    print(json.dumps({
        "synthetic": True, "fixture_version": 1,
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "source_sha256": source_hash, "harness_sha256": harness_hash,
        "samples": args.samples, "warmups": args.warmups, "memory_samples": args.memory_samples,
        "scope": "demo_video.cues only; fixture creation and output digests are outside each timing sample",
        "measurement": "one revision per process; separate untimed tracemalloc measurements; no RSS estimate",
        "workloads": results,
    }, indent=2))


if __name__ == "__main__":
    main()
