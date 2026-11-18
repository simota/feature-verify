#!/usr/bin/env python3
"""Measure complete data-flow SVG strings using the real scripts from a revision.

Use the same benchmark file, parameters and machine with each --scripts directory.
Compare harness, input and output digests before interpreting timings. Fixtures,
output checks and allocation probes are outside the wall/CPU timers. The largest
fixture has 200 recorded steps, within the manifest limit. Empty and single-edge
controls cover ordinary reports; 1,000-character labels keep wrapping work in the
measurement. These are helper timings, not full-report, browser or video timings.

--batch can reduce noise for very small controls. Times and quantiles then describe
a batch, not an individual render. Tracemalloc measures newly allocated Python
memory in separate invocations; it is not process RSS. No dependencies are added.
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


WORKLOADS = {f"edges_{edges}_{kind}": (edges, length)
             for edges in (0, 1, 5, 50, 199)
             for kind, length in (("short", 8), ("long", 1000))
             if edges >= 5 or kind == "short"}
LABELS = {"title": "Flow <全体> & overview", "added": "Added", "removed": "Removed"}


def fingerprint(value):
    content = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(content.encode("ascii")).hexdigest()


def source_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def label(index, length):
    pattern = "save the customer order and return to the previous screen "
    return (str(index).zfill(4) + ":" + pattern * (length // len(pattern) + 2))[:length]


def fixture(flow, edges, length):
    count = min(10, edges + 1, max(2, edges // 10 + 2))
    systems = [{"id": "s" + str(i), "name": label(i, length), "kind": "api"} for i in range(count)]
    visits = list(range(count)) + list(range(count - 2, 0, -1))
    steps = [{"system": "s" + str(visits[i % len(visits)]),
              "screen": "view" + str(i // len(visits) % 3), "title": label(i, length),
              "action": {"kind": "api", "label": label(i, length)},
              "checkpoint": "CP-" + str(i + 1).zfill(3)} for i in range(edges + 1)]
    diagram = flow.dataflow(steps)
    for i, item in enumerate(diagram["nodes"] + diagram["edges"]):
        item["change"] = (None, "same", "added", "removed")[i % 4]
    if len(diagram["edges"]) != edges or len(steps) > 200:
        raise RuntimeError("The fixture did not retain its requested legal transition count")
    return {"steps": steps, "systems": systems, "diagram": diagram}


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def measure(action, samples, batch, edge_count, node_count):
    initial = action()
    pages = initial if isinstance(initial, list) else [initial]
    if len(pages) != batch:
        raise RuntimeError("The renderer omitted a synthetic SVG")
    for page in pages:
        if (page.count('class="flow-edge') != edge_count
                or page.count('class="flow-node') != node_count):
            raise RuntimeError("The renderer omitted a synthetic node or transition")
    expected = fingerprint(initial)
    del initial, pages, page
    for _ in range(2):
        if fingerprint(action()) != expected:
            raise RuntimeError("The warmup changed its SVG output")
    wall, cpu = [], []
    for _ in range(samples):
        cpu0 = time.process_time()
        start = time.perf_counter()
        result = action()
        elapsed = time.perf_counter() - start
        cpu.append(time.process_time() - cpu0)
        wall.append(elapsed)
        if fingerprint(result) != expected:
            raise RuntimeError("The benchmark changed its SVG output between samples")
        del result
    peaks = []
    for _ in range(3):
        gc.collect()
        tracemalloc.start()
        try:
            result = action()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        if fingerprint(result) != expected:
            raise RuntimeError("The allocation probe changed its SVG output")
        peaks.append(peak)
        del result
    return {"result_digest": expected, "samples_s": wall, "cpu_samples_s": cpu,
            "mean_s": statistics.mean(wall), "median_s": statistics.median(wall),
            "p50_s": percentile(wall, 0.50), "p95_s": percentile(wall, 0.95),
            "p99_s": percentile(wall, 0.99), "cpu_mean_s": statistics.mean(cpu),
            "renders_per_s": samples * batch / sum(wall), "tracemalloc_peak_bytes": peaks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--samples", type=positive, default=7)
    parser.add_argument("--batch", type=positive, default=1,
                        help="complete SVG renders per timing sample; the same batch is used for heap probes")
    parser.add_argument("--workloads", choices=tuple(WORKLOADS), nargs="+", default=list(WORKLOADS))
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.scripts.resolve()))
    import flow

    script_path, harness_path = Path(flow.__file__).resolve(), Path(__file__).resolve()
    script_hash, harness_hash = source_digest(script_path), source_digest(harness_path)
    results = {}
    for name in args.workloads:
        edges, length = WORKLOADS[name]
        inputs = fixture(flow, edges, length)
        original = fingerprint(inputs)
        diagram, systems = inputs["diagram"], inputs["systems"]

        def draw():
            if args.batch == 1:
                return flow.dataflow_svg(diagram, systems, LABELS, "data-diagram")
            return [flow.dataflow_svg(diagram, systems, LABELS, "data-diagram")
                    for _ in range(args.batch)]

        measurement = measure(draw, args.samples, args.batch, edges, len(diagram["nodes"]))
        if fingerprint(inputs) != original:
            raise RuntimeError("Rendering changed the synthetic inputs")
        results[name] = {"edges": edges, "recorded_steps": len(inputs["steps"]),
                         "systems": len(systems), "label_characters": length,
                         "svg_calls_per_sample": args.batch, "input_digest": original, **measurement}
    if source_digest(script_path) != script_hash or source_digest(harness_path) != harness_hash:
        raise RuntimeError("A measured source or benchmark file changed while measuring")
    print(json.dumps({
        "synthetic": True, "helper": "flow.dataflow_svg", "python": platform.python_version(),
        "platform": platform.platform(), "scripts": str(args.scripts.resolve()),
        "source_sha256": script_hash, "harness_sha256": harness_hash,
        "samples": args.samples, "warmups": 3, "allocation_probes": 3,
        "timing_scope": "complete SVG strings; fixture construction and output checks excluded",
        "quantile_scope": "nearest-rank finite-sample batch quantiles; not production tail estimates",
        "memory_scope": "tracemalloc new Python allocation peaks; not process RSS",
        "workloads": results,
    }, indent=2))


if __name__ == "__main__":
    main()
