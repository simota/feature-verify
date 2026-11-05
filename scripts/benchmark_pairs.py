"""Offline paired helpers. Setup, fingerprints and heap probes are not timed.

Timing samples alternate before/after and after/before. Each timing sample is a
batch, and its elapsed duration is divided by the batch size. During a batch,
the previous result remains alive while the next call evaluates. Heap probes
instead measure one call, separately from timing, with its return value alive.
"""
import gc
import hashlib
import importlib.util
import json
import math
import random
import resource
import statistics
import time
import tracemalloc


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=False,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def distribution(values):
    ordered = sorted(values)
    return {"samples": values, "mean": statistics.mean(values),
            **{name: ordered[max(0, math.ceil(len(ordered) * p) - 1)]
               for name, p in (("p50", .5), ("p95", .95), ("p99", .99))}}


def paired_ratio(before, after, repetitions=5000):
    rng = random.Random(908172)
    n = len(before)
    ratios = []
    for _ in range(repetitions):
        ids = rng.choices(range(n), k=n)
        ratios.append(sum(after[i] for i in ids) / sum(before[i] for i in ids))
    ratios.sort()
    return {"mean_ratio": statistics.mean(after) / statistics.mean(before),
            "bootstrap_95": [ratios[int(repetitions * .025)], ratios[int(repetitions * .975)]]}


def measure_pair(before, after, samples=101, batch=1, memory_samples=7):
    actions = {"before": before, "after": after}
    expected = fingerprint(before())
    if fingerprint(after()) != expected:
        raise AssertionError("Initial outputs differ")
    for _ in range(3):
        for action in actions.values():
            if fingerprint(action()) != expected:
                raise AssertionError("Warmup output changed")
    measurements = {name: {key: [] for key in ("wall_s", "cpu_s", "read_blocks", "write_blocks",
                                              "minor_faults", "major_faults", "heap_peak_bytes",
                                              "heap_current_bytes")} for name in actions}
    for index in range(samples):
        for name in (("before", "after") if index % 2 == 0 else ("after", "before")):
            action = actions[name]
            gc.collect()
            usage0 = resource.getrusage(resource.RUSAGE_SELF)
            cpu0 = time.process_time()
            start = time.perf_counter()
            for _ in range(batch):
                result = action()
            wall = time.perf_counter() - start
            cpu = time.process_time() - cpu0
            usage1 = resource.getrusage(resource.RUSAGE_SELF)
            m = measurements[name]
            m["wall_s"].append(wall / batch)
            m["cpu_s"].append(cpu / batch)
            for key, field in (("read_blocks", "ru_inblock"), ("write_blocks", "ru_oublock"),
                               ("minor_faults", "ru_minflt"), ("major_faults", "ru_majflt")):
                m[key].append((getattr(usage1, field) - getattr(usage0, field)) / batch)
            if fingerprint(result) != expected:
                raise AssertionError("Timed output changed")
            del result
    for index in range(memory_samples):
        for name in (("before", "after") if index % 2 == 0 else ("after", "before")):
            gc.collect()
            tracemalloc.start()
            try:
                result = actions[name]()
                current, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            if fingerprint(result) != expected:
                raise AssertionError("Heap probe output changed")
            measurements[name]["heap_peak_bytes"].append(peak)
            measurements[name]["heap_current_bytes"].append(current)
            del result
    return {"samples": samples, "batch": batch, "result_digest": expected,
            "quantile_scope": "nearest-rank batch durations divided by batch; not individual request tail",
            "before": {key: distribution(value) for key, value in measurements["before"].items()},
            "after": {key: distribution(value) for key, value in measurements["after"].items()},
            "ratios": {key: paired_ratio(measurements["before"][key], measurements["after"][key])
                       for key in ("wall_s", "cpu_s")}}
