#!/usr/bin/env python3
"""Compare real unit-proof revisions in one process with alternating AB/BA pairs.

The production source is loaded unchanged under two module aliases. Both share
the after revision's other production modules. The timed operation is a complete
evaluate_all call over the same captured unit-test fixture. Complete outputs
must agree before, during and after measurement.

Timing and separate tracemalloc probes are delegated to the unchanged repository
benchmark_pairs.measure_pair helper. These are module comparisons with shared
dependencies, not isolated whole-revision CLI, cold-start or production tests.
"""
import argparse
import gc
import hashlib
import importlib
import json
import os
from pathlib import Path
import platform
import sys


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def source_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def production_path(path, name):
    path = path.resolve()
    target = path / name if path.is_dir() else path
    if not target.is_file():
        raise ValueError("production module does not exist: " + str(target))
    if target.name != name:
        raise ValueError("expected {} or its scripts directory, got {}".format(name, target))
    return target


def directory_sources(directory):
    return {path.name: source_digest(path) for path in sorted(directory.glob("*.py"))}


def compare_outputs(fingerprint, left, right, what):
    first, second = fingerprint(left), fingerprint(right)
    if first != second:
        raise AssertionError("before/after {} differ: {} != {}".format(what, first, second))
    return first


def common_imports(directory, names):
    """Identify loaded canonical production modules, including late imports."""
    result = {}
    for name in sorted(names):
        module = sys.modules.get(name)
        if module is None or not getattr(module, "__file__", None):
            continue
        path = Path(module.__file__).resolve()
        if path.parent != directory or path.name != name + ".py":
            raise RuntimeError("shared dependency {} came from {}, not {}".format(name, path, directory))
        result[name] = {"path": str(path), "sha256": source_digest(path)}
    return result


def unit_workloads(args, helper, before, after, common, fingerprint, measure_pair):
    if args.fixture is None or not args.fixture.is_absolute():
        raise ValueError("unit mode requires an absolute, previously prepared --fixture")
    directory = args.fixture.resolve()
    marker = directory / "benchmark.json"
    saved = json.loads(marker.read_text(encoding="utf-8"))
    settings, _ = helper.fixture_settings(args)
    if saved["settings"] != settings:
        raise ValueError("unit fixture settings differ from the requested parameters")
    out = directory / "report"
    record_path = out / common.RECORD
    if source_digest(record_path) != saved["record_digest"]:
        raise ValueError("captured verification.json changed since fixture preparation")
    original = common.load(out)
    evidence = common.evidence_pass(out, original)
    if evidence["broken"] or evidence["invalid"]:
        raise RuntimeError("captured unit fixture has unusable evidence")
    counts = {"sparse": min(args.checks, args.cases), "dense": args.cases}
    if args.workloads:
        if any(name not in counts for name in args.workloads):
            raise ValueError("unit --workloads must name sparse and/or dense")
        counts = {name: counts[name] for name in args.workloads}
    elif counts["sparse"] == counts["dense"]:
        del counts["sparse"]
    results = {}
    for density, count in counts.items():
        data = {**original, "criteria": helper.criteria_for(
            args.mode, count, args.proof_cases, saved["run_ids"])}
        input_digest = fingerprint(data)

        def old():
            return before.evaluate_all(out, data)

        def new():
            return after.evaluate_all(out, data)

        # Validate both complete outputs and the input before timing. Per-sample
        # output fingerprints are handled outside timers by measure_pair.
        old_result = old()
        helper.expected_result("evaluation", old_result)
        if fingerprint(data) != input_digest:
            raise AssertionError("baseline evaluation mutated its input")
        new_result = new()
        helper.expected_result("evaluation", new_result)
        if fingerprint(data) != input_digest:
            raise AssertionError("candidate evaluation mutated its input")
        expected = compare_outputs(fingerprint, old_result, new_result, "complete unit evaluations")
        del old_result, new_result
        measured = measure_pair(old, new, samples=args.samples, batch=args.batch,
                                memory_samples=args.memory_samples)
        if measured["result_digest"] != expected or fingerprint(data) != input_digest:
            raise AssertionError("paired unit evaluation changed output or input")
        results[density] = {"scope": "complete evaluate_all, including validation, evidence hashes/parsing and proof auditing",
                            "input_digest": input_digest,
                            "checks": sum(len(c["checks"]) for c in data["criteria"]),
                            "criteria": len(data["criteria"]), **measured}
        print("unit {}: wall ratio {:.6f}, CPU ratio {:.6f}".format(
            density, measured["ratios"]["wall_s"]["mean_ratio"],
            measured["ratios"]["cpu_s"]["mean_ratio"]), file=sys.stderr, flush=True)
    if source_digest(record_path) != saved["record_digest"]:
        raise RuntimeError("captured verification.json changed during the paired benchmark")
    return {"fixture": str(directory), "settings": settings, "record_digest": saved["record_digest"],
            "runs": len(original["runs"]),
            "cases_per_run": [len(run["junit"]["cases"]) for run in original["runs"]],
            "premeasurement_evidence_intact": True, "workloads": results}


def main():
    benchmark_directory = Path(__file__).resolve().parent
    runtime_directory = benchmark_directory.parent / "skills" / "feature-verify" / "scripts"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True, help="baseline module or its scripts directory")
    parser.add_argument("--after", type=Path, default=runtime_directory,
                        help="candidate module or its scripts directory; defaults to this checkout's runtime")
    parser.add_argument("--benchmarks", type=Path, default=benchmark_directory,
                        help="directory containing the unchanged benchmark_pairs.py")
    parser.add_argument("--unit-harness", type=Path,
                        default=benchmark_directory / "benchmark_unit_proofs.py",
                        help="captured-fixture harness; defaults to the adjacent benchmark_unit_proofs.py")
    parser.add_argument("--fixture", type=Path, required=True,
                        help="absolute unit fixture directory prepared once before any measurements")
    parser.add_argument("--mode", choices=("ordinary", "mixed", "proof"), default="ordinary")
    parser.add_argument("--cases", type=positive, default=1000)
    parser.add_argument("--checks", type=positive, default=50)
    parser.add_argument("--proof-cases", type=positive, default=8)
    parser.add_argument("--head-runs", type=positive, default=2)
    parser.add_argument("--workloads", nargs="+", choices=("sparse", "dense"),
                        help="citation densities; defaults to both unless their counts are equal")
    parser.add_argument("--samples", type=positive, default=101)
    parser.add_argument("--batch", type=positive, default=1)
    parser.add_argument("--memory-samples", type=positive, default=7,
                        help="positive count required by the unchanged measure_pair distribution helper")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.samples < 2:
        parser.error("at least two paired samples are needed for the bootstrap calculation")
    harness_path = args.unit_harness
    if not harness_path.is_file():
        parser.error("--unit-harness must name the existing fixture harness")
    module_name = "vrecord"
    before_path = production_path(args.before, module_name + ".py")
    after_path = production_path(args.after, module_name + ".py")
    benchmarks = args.benchmarks.resolve()
    pair_path = benchmarks / "benchmark_pairs.py"
    if not pair_path.is_file():
        parser.error("--benchmarks does not contain benchmark_pairs.py")
    harness_path = harness_path.resolve()
    self_path = Path(__file__).resolve()
    before_sources, after_sources = directory_sources(before_path.parent), directory_sources(after_path.parent)
    harness_sources = {str(path): source_digest(path) for path in (self_path, harness_path, pair_path)}
    differences = [{"file": name, "before_sha256": before_sources.get(name),
                    "after_sha256": after_sources.get(name)}
                   for name in sorted(set(before_sources) | set(after_sources))
                   if before_sources.get(name) != after_sources.get(name)]
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(after_path.parent), str(benchmarks)]
    pairs = importlib.import_module("benchmark_pairs")
    if Path(pairs.__file__).resolve() != pair_path:
        raise RuntimeError("benchmark_pairs was imported from a different path")
    # Import the canonical module from after first. This preloads its dependencies
    # before a baseline module's ordinary top-level sys.path adjustment can run.
    common = importlib.import_module(module_name)
    if Path(common.__file__).resolve() != after_path:
        raise RuntimeError("the common production module was imported from another revision")
    before = pairs.load_module(before_path, "paired_before_" + module_name)
    after = pairs.load_module(after_path, "paired_after_" + module_name)
    # Dynamic imports during either measured call must use the same after path.
    # This changes only the normal import search path, never production source.
    sys.path[:0] = [str(after_path.parent), str(benchmarks)]
    helper = pairs.load_module(harness_path, "paired_fixture_unit")
    imported_names = {Path(name).stem for name in after_sources}
    imports_before = common_imports(after_path.parent, imported_names)
    result = unit_workloads(args, helper, before, after, common, pairs.fingerprint, pairs.measure_pair)
    imports_after = common_imports(after_path.parent, imported_names)
    if directory_sources(before_path.parent) != before_sources or directory_sources(after_path.parent) != after_sources:
        raise RuntimeError("a production source changed during measurement")
    if {name: source_digest(Path(name)) for name in harness_sources} != harness_sources:
        raise RuntimeError("the paired harness, fixture harness or measurement helper changed during measurement")
    metadata = {
        "kind": "unit", "synthetic": True,
        "python_version": platform.python_version(), "python_build": sys.version,
        "python_implementation": platform.python_implementation(), "platform": platform.platform(),
        "before_module": {"path": str(before_path), "alias": before.__name__, "sha256": source_digest(before_path)},
        "after_module": {"path": str(after_path), "alias": after.__name__, "sha256": source_digest(after_path)},
        "common_dependency_directory": str(after_path.parent),
        "all_python_sources": {"before": before_sources, "after": after_sources},
        "source_differences": differences,
        "shared_imports_before": imports_before, "shared_imports_after": imports_after,
        "harness_sha256": harness_sources,
        "samples_per_workload": args.samples, "batch": args.batch,
        "memory_samples_per_variant": args.memory_samples,
        "python_hash_seed": os.environ.get("PYTHONHASHSEED"),
        "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        "gc": {"enabled": gc.isenabled(), "thresholds": gc.get_threshold(),
               "policy": "inherit automatic GC; measure_pair collects explicitly before each variant outside timers"},
        "order": "before/after on even pair indices; after/before on odd pair indices",
        "warmup": "one complete correctness call per variant here; measure_pair additionally checks one initial call and performs three warmup calls per variant",
        "scope": "real target module aliases with unchanged after-revision shared dependencies; not two isolated whole-revision processes",
        "timed_result_lifetime": "previous result remains alive during the next call within a batch; final result is fingerprinted outside timing and deleted before the next variant",
        "heap_scope": "separate tracemalloc passes, one call, return value alive; Python traced current/peak bytes, not RSS or total allocations",
        "rss": {"measured": False, "reason": "same-process high-water RSS cannot be assigned independently to before and after; use fresh separate workers"},
        "quantiles": "nearest-rank quantiles of timed batch durations divided by batch; only batch=1 is individual invocation latency; not production request tails",
        "bootstrap": "unchanged measure_pair helper: 5000 paired IID resamples of mean(after)/mean(before), Random(908172); interval does not establish equivalence or remove serial correlation",
        "resource_counters": "RUSAGE_SELF block-operation and page-fault deltas divided by batch; not bytes transferred, child usage, CPU utilization, network or database load",
        "limitations": "imports, cold start, full rendering and real proof checker execution are outside these measurements",
    }
    rendered = json.dumps({"metadata": metadata, **result}, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
