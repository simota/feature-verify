#!/usr/bin/env python3
"""Measure unit evaluation and proof auditing over reusable, actually captured evidence.

Prepare each fixture once with --prepare-only, then run this identical harness
against each revision's --scripts directory. --mode ordinary measures ordinary
unit tests, mixed adds separate theorem runs, and proof measures declared
theorems only. --cases 1 --checks 1 --head-runs 1 covers each tiny control.
Use --cases 50, 1000 and 5000 for small, ordinary and large unit suites.

The complete evaluate_all path hashes and reparses every captured file on every
sample; index_checks_proof isolates the index and check/proof evaluation after
the same evidence validation. Loading the JSON, capture, fixture setup, digest
checks and memory probes are outside the wall/CPU timers. These are offline
synthetic evaluations, not application or production latency measurements.

RSS is the process-lifetime high-water mark captured before tracemalloc starts;
it includes loading inputs and verifying outputs. Run in a fresh process for
each revision. Tracemalloc separately measures new Python allocation peaks.
I/O counters are kernel block transfers, so warm filesystem reads can report
zero; logical bytes and network traffic are not measured by these counters.
"""
import argparse
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import resource
import statistics
import sys
import time
import tracemalloc


SUITE = '''from pathlib import Path
import json, sys

count, kind = int(sys.argv[1]), sys.argv[2]
failed = Path("status.txt").read_text().strip() == "fail"
body = "<failure message='feature is absent'/>" if failed else ""
classname = "Theorems" if kind == "proof" else "suite"
prefix = "theorem" if kind == "proof" else "test"
names = [f"{prefix}_{i:05d}" for i in range(count)]
cases = "".join(f"<testcase classname='{classname}' name='{name}' file='tests/test_suite.py'>{body}</testcase>"
                for name in names)
Path("out").mkdir(exist_ok=True)
Path("out/junit.xml").write_text("<testsuites><testsuite name='suite'>" + cases
                                 + "</testsuite></testsuites>", encoding="utf-8")
if kind == "proof":
    Path("out/proofs.json").write_text(json.dumps({"format": "feature-verify-proofs/1", "checker": "lean4",
        "theorems": [{"name": name, "statement": f"The synthetic proposition {name} holds",
                      "axioms": ["propext"]} for name in names]}), encoding="utf-8")
sys.exit(1 if failed else 0)
'''


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return number


def criteria_for(mode, count, proof_count, run_ids=None):
    """Group dense citations within the schema's three-digit criterion identifiers."""
    run_ids = run_ids or {"ordinary": "RUN-001", "proof": "RUN-001"}
    categories = [("proof" if mode == "proof" else "ordinary", count)]
    if mode == "mixed":
        categories.append(("proof", proof_count))
    result = []
    for kind, length in categories:
        first = len(result)
        groups = min(length, 50)
        result.extend({"id": f"AC-{first + i + 1:03d}", "statement": f"{kind} group {i + 1} passes",
                       "levels": ["unit"], "checks": []} for i in range(groups))
        for index in range(length):
            criterion = result[first + index % groups]
            name = f"{'theorem' if kind == 'proof' else 'test'}_{index:05d}"
            criterion["checks"].append({"run": run_ids[kind], "level": "unit", "proof": True,
                                        "test": f"{'Theorems' if kind == 'proof' else 'suite'}::{name}"})
            if kind == "proof":
                criterion.setdefault("theorems", {})[name] = f"The synthetic proposition {name} holds"
    return result


def fixture_settings(args):
    plan = [{key: value for key, value in c.items() if key != "checks"}
            for c in criteria_for(args.mode, args.cases, args.proof_cases)]
    settings = {"version": 1, "mode": args.mode, "cases": args.cases,
                "proof_cases": args.proof_cases if args.mode == "mixed" else 0,
                "head_runs_per_category": args.head_runs,
                "generator_digest": fingerprint([SUITE, plan])}
    return settings, plan


def prepare_fixture(directory, args, settings, plan):
    from benchmark import git, invoke
    import record
    import run_capture
    import vrecord

    if any(path.name != "state" for path in directory.iterdir()):
        raise ValueError("a new fixture directory must be empty except for its state directory")
    repo, base, out = directory / "app", directory / "base", directory / "report"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / ".gitignore").write_text("out/\n", encoding="utf-8")
    (repo / "suite.py").write_text(SUITE, encoding="utf-8")
    (repo / "status.txt").write_text("fail\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Create the unit evaluation baseline")
    (repo / "status.txt").write_text("pass\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "Enable the synthetic unit feature")
    git(repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
    invoke(record.main, "init", out, "--feature", "Synthetic unit evaluation benchmark", "--repo", repo,
           "--head", "HEAD", "--base", "HEAD~1", "--lang", "en")
    fragment = directory / "plan.json"
    for offset in range(0, len(plan), 5):
        # The normal merge contract limits a fragment to five criteria. Record
        # every planned theorem before capturing any proof-report-bearing run.
        fragment.write_text(json.dumps({"criteria": plan[offset:offset + 5]}), encoding="utf-8")
        invoke(record.main, "merge", out, fragment)
    categories = [("proof" if args.mode == "proof" else "ordinary", args.cases)]
    if args.mode == "mixed":
        categories.append(("proof", args.proof_cases))
    for kind, count in categories:
        for label, cwd in [("head", repo)] * args.head_runs + [("base", base)]:
            arguments = [out, "--level", "unit", "--label", label, "--cwd", cwd,
                         "--junit", "out/junit.xml"]
            if kind == "proof":
                arguments += ["--proof-report", "out/proofs.json"]
            invoke(run_capture.main, *arguments, "--", sys.executable, "suite.py", count, kind)
    data = vrecord.load(out)
    run_ids = {kind: next(run["id"] for run in data["runs"]
                          if run["label"] == "head" and run["command"][-1] == kind)
               for kind, _ in categories}
    data["criteria"] = criteria_for(args.mode, args.cases, args.proof_cases, run_ids)
    with vrecord.locked(out):
        vrecord.save(out, data)
    saved = {"settings": settings, "run_ids": run_ids,
             "record_digest": vrecord.sha256_file(out / vrecord.RECORD)}
    (directory / "benchmark.json").write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
    return saved


def distribution(values):
    ordered = sorted(values)
    def percentile(fraction):
        return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]
    return {"samples": values, "mean": statistics.mean(values), "min": min(values), "max": max(values),
            "p50": percentile(.50), "p95": percentile(.95), "p99": percentile(.99)}


def make_actions(out, data, evidence):
    import vrecord

    runs = {run["id"]: run for run in data["runs"]}
    selectors = {check["test"] for criterion in data["criteria"] for check in criterion["checks"]}

    def indexed():
        index = vrecord._CaseIndex(runs, evidence["paths"], selectors)
        results = []
        for criterion in data["criteria"]:
            checked = []
            for check in criterion["checks"]:
                shown = {}
                status = vrecord._check_status(check, data, runs, evidence["invalid"], evidence["mutated"],
                                               shown, evidence["paths"], index)
                status = vrecord._proof_status(check, criterion, data, runs, evidence["invalid"], index, status)
                checked.append({"status": status, "shown": shown})
            results.append({"id": criterion["id"], "checks": checked})
        return results

    return {"index_checks_proof": indexed, "evaluation": lambda: vrecord.evaluate_all(out, data)}


def expected_result(scope, result):
    if scope == "evaluation":
        evaluated, broken, invalid = result
        if broken or invalid or any(item["effective"] != "Verified" for item in evaluated.values()):
            raise RuntimeError("the recorded unit evidence did not verify")
    elif any(check["status"][0] != "ok" or not check["shown"].get("falsified")
             for criterion in result for check in criterion["checks"]):
        raise RuntimeError("the recorded checks did not pass with a base counterexample")


def timed(action, scope, data, samples, warmups):
    input_digest = fingerprint(data)
    first = action()
    expected_result(scope, first)
    expected = fingerprint(first)
    del first
    for _ in range(warmups - 1):
        if fingerprint(action()) != expected:
            raise RuntimeError("warmup changed the evaluated output")
    walls, cpus, reads, writes, collections = [], [], [], [], []
    for _ in range(samples):
        gc.collect()
        gc_before = sum(generation["collections"] for generation in gc.get_stats())
        before = resource.getrusage(resource.RUSAGE_SELF)
        cpu_start, start = time.process_time(), time.perf_counter()
        result = action()
        wall, cpu = time.perf_counter() - start, time.process_time() - cpu_start
        after = resource.getrusage(resource.RUSAGE_SELF)
        walls.append(wall)
        cpus.append(cpu)
        reads.append(after.ru_inblock - before.ru_inblock)
        writes.append(after.ru_oublock - before.ru_oublock)
        collections.append(sum(generation["collections"] for generation in gc.get_stats()) - gc_before)
        if fingerprint(result) != expected or fingerprint(data) != input_digest:
            raise RuntimeError("evaluation changed its output or mutated its input")
        del result
    return {"input_digest": input_digest, "result_digest": expected,
            "wall_s": distribution(walls), "cpu_self_s": distribution(cpus),
            "evaluations_per_s": samples / sum(walls), "read_blocks": reads, "write_blocks": writes,
            "gc_collections": collections}


def allocation_peaks(action, data, expected, input_digest, samples):
    peaks = []
    for _ in range(samples):
        gc.collect()
        tracemalloc.start()
        try:
            result = action()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        if fingerprint(result) != expected or fingerprint(data) != input_digest:
            raise RuntimeError("the allocation probe changed its output or input")
        peaks.append(peak)
        del result
    return peaks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--benchmarks", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--mode", choices=("ordinary", "mixed", "proof"), default="ordinary")
    parser.add_argument("--cases", type=positive, default=1000)
    parser.add_argument("--checks", type=positive, default=50, help="sparse citations, capped at --cases")
    parser.add_argument("--proof-cases", type=positive, default=8, help="separate theorem cases in mixed mode")
    parser.add_argument("--head-runs", type=positive, default=2)
    parser.add_argument("--samples", type=positive, default=21)
    parser.add_argument("--warmups", type=positive, default=3)
    parser.add_argument("--memory-samples", type=nonnegative, default=3)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.fixture.is_absolute():
        parser.error("--fixture must be absolute and reused unchanged between revisions")
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(args.scripts.resolve()), str(args.benchmarks.resolve())]
    import vrecord

    directory = args.fixture
    directory.mkdir(parents=True, exist_ok=True)
    state = directory / "state"
    state.mkdir(mode=0o700, exist_ok=True)
    os.environ["FEATURE_VERIFY_STATE_DIR"] = str(state)
    settings, plan = fixture_settings(args)
    marker = directory / "benchmark.json"
    if marker.exists():
        saved = json.loads(marker.read_text(encoding="utf-8"))
        if saved["settings"] != settings:
            raise ValueError("fixture settings changed; use a different fixture directory")
    elif args.prepare_only:
        saved = prepare_fixture(directory, args, settings, plan)
    else:
        raise ValueError("prepare this fixture in a separate process with --prepare-only before measuring")
    out = directory / "report"
    if vrecord.sha256_file(out / vrecord.RECORD) != saved["record_digest"]:
        raise ValueError("the captured verification.json changed")
    original = vrecord.load(out)
    evidence = vrecord.evidence_pass(out, original)
    if evidence["broken"] or evidence["invalid"]:
        raise RuntimeError("the captured fixture has unusable evidence")
    if args.prepare_only:
        print(json.dumps({"prepared": str(directory), **saved}, indent=2))
        return
    source_path, harness_path = Path(vrecord.__file__).resolve(), Path(__file__).resolve()
    source_digest, harness_digest = file_digest(source_path), file_digest(harness_path)
    counts = {"sparse": min(args.checks, args.cases), "dense": args.cases}
    if counts["sparse"] == counts["dense"]:
        del counts["sparse"]
    results, probes = {}, []
    for density, count in counts.items():
        data = {**original, "criteria": criteria_for(args.mode, count, args.proof_cases, saved["run_ids"])}
        results[density] = {"checks": sum(len(c["checks"]) for c in data["criteria"]), "criteria": len(data["criteria"])}
        for scope, action in make_actions(out, data, evidence).items():
            measured = timed(action, scope, data, args.samples, args.warmups)
            results[density][scope] = measured
            probes.append((action, data, measured))
    rss_before_tracemalloc = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
        1 if sys.platform == "darwin" else 1024)
    for action, data, measured in probes:
        measured["tracemalloc_peak_bytes"] = allocation_peaks(
            action, data, measured["result_digest"], measured["input_digest"], args.memory_samples)
    if (vrecord.sha256_file(out / vrecord.RECORD) != saved["record_digest"]
            or file_digest(source_path) != source_digest or file_digest(harness_path) != harness_digest):
        raise RuntimeError("the record, measured source or harness changed during measurement")
    response = {"kind": "captured_unit_proof_evaluation", "synthetic": True,
                "python": platform.python_version(), "platform": platform.platform(),
                "scripts": str(args.scripts.resolve()), "fixture": str(directory), "settings": settings,
                "source_sha256": source_digest, "harness_sha256": harness_digest,
                "record_digest": saved["record_digest"], "runs": len(original["runs"]),
                "cases_per_run": [len(run["junit"]["cases"]) for run in original["runs"]],
                "samples": args.samples, "warmups": args.warmups, "memory_samples": args.memory_samples,
                "whole_harness_untraced_peak_rss_bytes": rss_before_tracemalloc,
                "rss_scope": "process lifetime, including input load and result checks, before tracemalloc",
                "allocation_scope": "new Python allocations during the named action; separate from timing",
                "io_scope": "kernel block I/O; filesystem cache is warmed, logical I/O is not measured",
                "quantile_scope": "nearest-rank sample quantiles; not production latency tails",
                "evaluation_includes_record_load": False, "workloads": results}
    rendered = json.dumps(response, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
