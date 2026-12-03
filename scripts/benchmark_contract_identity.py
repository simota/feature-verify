#!/usr/bin/env python3
"""Measure initialized budget and proof identity helpers on fixed synthetic inputs.

Run this file sequentially with each revision's --scripts and identical options.
Defaults are seven timing samples, 200 helper calls per sample, and 50 metrics
per budget. Imports, fixtures, indexes, assertions and hashes are outside timers.
Timers include the helper call, exception-to-outcome handling, the batch loop and
storing each returned outcome in a preallocated buffer. No capture, evidence I/O,
rendering, application work, or OS cache behavior is measured.

The invalid budget/proof examples intentionally change their result digests when
the correctness fix is present. Their timings compare a mistaken acceptance with
a correct refusal; they are not equivalent successful work or speedup evidence.
Python allocation peak is measured in a separate, untimed tracemalloc batch that
retains only its last result. It is not process RSS or a peak for the full tool.
"""
import argparse
from collections import Counter
from decimal import Decimal
import gc
import hashlib
import importlib
import json
from pathlib import Path
import platform
import statistics
import sys
import time
import tracemalloc


STATEMENT = "∀ (c : Cart), total c = (c.items.map price).sum"


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def fingerprint(value):
    encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def budget_workload(record, vrecord, metrics, kind):
    budget = {f"metric_{i:03d}": {"max_regression": 0.1, "limit": 10000 + i, "direction": "lower"}
              for i in range(metrics)}
    proposed = json.loads(json.dumps(budget))
    if kind == "equal_decimal_different_types":
        for name in budget:
            budget[name]["max_regression"] = 1
            proposed[name]["max_regression"] = 1.0
            proposed[name]["limit"] = float(budget[name]["limit"])
            for field in ("max_regression", "limit"):
                assert Decimal(str(budget[name][field])) == Decimal(str(proposed[name][field]))
    elif kind == "different_decimal_python_collision":
        # Put the change last: every preceding metric must still be compared.
        name = f"metric_{metrics - 1:03d}"
        before, after = 99999999999999991611392, 1e23
        assert before == after
        assert Decimal(str(before)) != Decimal(str(after))
        budget[name]["limit"], proposed[name]["limit"] = before, after
    prior = {"id": "AC-001", "budget": budget}
    candidate = {"id": "AC-001", "budget": proposed}
    runs = []

    def operation():
        try:
            record.check_budget_first(candidate, prior, runs)
        except vrecord.RecordError as exc:
            return "rejected", str(exc)
        return "accepted", ""

    invalid = kind == "different_decimal_python_collision"
    return {
        "helper": "record.check_budget_first", "operation": operation,
        "input": {"candidate": candidate, "prior": prior, "runs": runs},
        "expected": "rejected" if invalid else "accepted", "intentional_change": invalid,
        "metrics_per_call": metrics,
    }


def proof_workload(vrecord, kind):
    declared = STATEMENT
    reported = json.loads(json.dumps(declared))
    if kind == "plain_wrap":
        reported = declared.replace(", ", ",\n    ")
    elif kind == "different_literal":
        declared, reported = '"a  b" = "a b"', '"a b" = "a b"'
        assert "a  b" != "a b"
    check = {"run": "RUN-001", "test": "Proof::theorem", "level": "unit"}
    criterion = {"theorems": {"theorem": declared}}
    data = {"meta": {"head": "a" * 40}}
    run = {"id": "RUN-001", "level": "unit", "label": "head", "commit": "a" * 40,
           "dirty": False, "cwd": "/synthetic/checkout", "junit": {"cases": [
               {"name": "theorem", "classname": "Proof", "status": "passed"}]},
           "proofs": {"checker": "lean4", "theorems": [
               {"name": "theorem", "statement": reported, "axioms": []}]}}
    runs, invalid, passed = {run["id"]: run}, {}, ("ok", "passed")
    index = vrecord._CaseIndex(runs, {}, (check["test"],))

    def operation():
        status, note = vrecord._proof_status(check, criterion, data, runs, invalid, index, passed)
        return ("accepted" if status == "ok" else "rejected"), (status, note)

    changed = kind == "different_literal"
    return {
        "helper": "vrecord._proof_status", "operation": operation,
        "input": {"check": check, "criterion": criterion, "record": data,
                  "runs": runs, "invalid": invalid, "status": passed},
        "expected": "rejected" if changed else "accepted", "intentional_change": changed,
        "metrics_per_call": 0,
    }


def summary(values):
    return {"median": statistics.median(values), "minimum": min(values), "maximum": max(values)}


def measure(workload, samples, batch):
    operation = workload["operation"]
    input_digest = fingerprint(workload["input"])
    # One equally sized, untimed warm-up in both revisions.
    for _ in range(batch):
        operation()
    observed, total, reference_digest, representative = [], Counter(), None, None
    for _ in range(samples):
        outcomes = [None] * batch
        gc.collect()
        wall_start = time.perf_counter_ns()
        cpu_start = time.process_time_ns()
        for index in range(batch):
            outcomes[index] = operation()
        cpu_ns = time.process_time_ns() - cpu_start
        wall_ns = time.perf_counter_ns() - wall_start
        # All classification, serialization and consistency checks are untimed.
        counts = Counter(outcome[0] for outcome in outcomes)
        if set(counts) - {"accepted", "rejected"}:
            raise RuntimeError("unexpected helper outcome")
        for outcome, detail in outcomes:
            if outcome == "rejected":
                if workload["helper"] == "record.check_budget_first":
                    valid_refusal = detail == "AC-001: budget is recorded and cannot change"
                else:
                    valid_refusal = detail[0] == "weak" and "not the declared statement" in detail[1]
                if not valid_refusal:
                    raise RuntimeError(f"refusal was not caused by contract identity: {detail!r}")
        if not workload["intentional_change"] and counts != {workload["expected"]: batch}:
            raise RuntimeError(f"valid control changed: {counts}")
        digest = fingerprint(outcomes)
        if reference_digest is not None and digest != reference_digest:
            raise RuntimeError("helper results changed between timing samples")
        reference_digest, representative = digest, outcomes[0]
        total.update(counts)
        observed.append({"wall_s": wall_ns / 1e9, "cpu_s": cpu_ns / 1e9,
                         "outcome_counts": dict(counts), "result_digest": digest})
    del outcomes
    gc.collect()
    # Start tracing only after initialization and timing buffers are gone. This
    # separate batch intentionally does not retain every rejection message.
    tracemalloc.start()
    try:
        for _ in range(batch):
            last = operation()
        current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    if last != representative:
        raise RuntimeError("allocation run changed the helper outcome")
    if fingerprint(workload["input"]) != input_digest:
        raise RuntimeError("helper mutated its input")
    correct = total.get(workload["expected"], 0) == samples * batch
    return {
        "helper": workload["helper"], "metrics_per_call": workload["metrics_per_call"],
        "input_digest": input_digest, "result_digest": reference_digest,
        "representative_result": representative, "expected_correct_outcome": workload["expected"],
        "correct_outcome_in_every_timed_call": correct,
        "result_change_across_revisions_is_intended": workload["intentional_change"],
        "timed_calls": samples * batch, "outcome_counts": dict(total), "samples": observed,
        "wall_s_per_batch": summary([sample["wall_s"] for sample in observed]),
        "cpu_s_per_batch": summary([sample["cpu_s"] for sample in observed]),
        "allocation_separate_batch": {"calls": batch, "current_bytes": current, "peak_bytes": peak,
                                      "retention": "last result only", "measurement": "tracemalloc, not RSS"},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--samples", type=positive, default=7)
    parser.add_argument("--batch", type=positive, default=200)
    parser.add_argument("--metrics", type=positive, default=50)
    args = parser.parse_args()
    scripts = args.scripts.resolve()
    sys.path.insert(0, str(scripts))
    record, vrecord = (importlib.import_module(name) for name in ("record", "vrecord"))
    if any(Path(module.__file__).resolve().parent != scripts for module in (record, vrecord)):
        raise RuntimeError("target helpers were not imported from --scripts")
    sources = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
               for path in sorted(scripts.glob("*.py"))}
    workloads = {"budget_" + kind: budget_workload(record, vrecord, args.metrics, kind) for kind in (
        "same_types", "equal_decimal_different_types", "different_decimal_python_collision")}
    workloads.update({"proof_" + kind: proof_workload(vrecord, kind)
                      for kind in ("raw_identical", "plain_wrap", "different_literal")})
    results = {name: measure(workload, args.samples, args.batch) for name, workload in workloads.items()}
    if sources != {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in sorted(scripts.glob("*.py"))}:
        raise RuntimeError("target source files changed during the benchmark")
    print(json.dumps({
        "format": "feature-verify-contract-identity-benchmark/1",
        "scope": "initialized synthetic helper calls; no capture, rendering, evidence I/O or OS cache",
        "python": sys.version, "platform": platform.platform(), "scripts": str(scripts),
        "parameters": {"samples": args.samples, "batch": args.batch, "metrics": args.metrics},
        "warmup_batches": 1, "gc_enabled": gc.isenabled(),
        "clock_resolution_s": {"wall": time.get_clock_info("perf_counter").resolution,
                               "cpu": time.get_clock_info("process_time").resolution},
        "benchmark_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "source_sha256": sources,
        "comparison_note": "Invalid cases intentionally change result digests from acceptance to refusal; "
                           "their timings are not equivalent successful work. Controls must retain their digests.",
        "workloads": results,
    }, indent=2, ensure_ascii=True, allow_nan=False))


if __name__ == "__main__":
    main()
