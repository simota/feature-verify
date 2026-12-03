#!/usr/bin/env python3
"""Measure a complete scenario capture over a shared synthetic Git fixture.

The timed operation includes the test subprocess, Git checks, fresh-file capture,
attachment registration, hashes, locking and record persistence. Fixture creation,
record initialization and verification of the saved evidence are not timed.
Use the same --fixture, parameters and this script with each revision's --scripts.
These are offline synthetic capture timings, not application response times.
"""
import argparse
import contextlib
import gc
import hashlib
import io
import json
import math
import os
from pathlib import Path
import platform
import resource
import statistics
import sys
import tempfile
import time
import tracemalloc


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode("ascii")).hexdigest()


def distribution(values):
    ordered = sorted(values)
    def percentile(p):
        return ordered[max(0, math.ceil(len(ordered) * p) - 1)]
    return {"samples": values, "mean": statistics.mean(values), "p50": percentile(.5),
            "p95": percentile(.95), "p99": percentile(.99)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--benchmarks", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--cases", type=int, default=1000)
    parser.add_argument("--checkpoints", type=int, default=64)
    parser.add_argument("--samples", type=int, default=15)
    parser.add_argument("--memory-samples", type=int, default=3)
    parser.add_argument("--output", type=Path, help="write JSON to this file instead of stdout")
    args = parser.parse_args()
    if (not args.fixture.is_absolute() or not 0 < args.checkpoints <= args.cases
            or args.samples < 1 or args.memory_samples < 0):
        parser.error("an absolute fixture, positive samples and 0 < checkpoints <= cases are required")
    directory = args.fixture
    directory.mkdir(parents=True, exist_ok=True)
    state = directory / "state"
    state.mkdir(mode=0o700, exist_ok=True)
    os.environ["FEATURE_VERIFY_STATE_DIR"] = str(state)
    sys.path[:0] = [str(args.scripts.resolve()), str(args.benchmarks.resolve())]
    from benchmark import git, invoke
    import benchmark_scenarios
    import record
    import run_capture
    import scenarios
    import vrecord
    plan = benchmark_scenarios.scenario_plan(args.checkpoints)
    settings = {"cases": args.cases, "checkpoints": args.checkpoints,
                "input_digest": digest([benchmark_scenarios.SUITE, plan])}
    marker, repo = directory / "capture-benchmark.json", directory / "app"
    if marker.exists():
        if json.loads(marker.read_text()) != settings:
            raise ValueError("fixture parameters changed; use a fresh fixture directory")
    else:
        if any(path.name != "state" for path in directory.iterdir()):
            raise ValueError("fixture must be empty or created by this benchmark")
        repo.mkdir()
        (repo / ".gitignore").write_text("out/\n")
        (repo / "suite.py").write_text(benchmark_scenarios.SUITE)
        (repo / "status.txt").write_text("fail\n")
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "Create the capture benchmark base")
        (repo / "status.txt").write_text("pass\n")
        git(repo, "commit", "-q", "-am", "Enable the capture benchmark feature")
        marker.write_text(json.dumps(settings, indent=2) + "\n")
    if ((repo / "suite.py").read_text() != benchmark_scenarios.SUITE
            or (repo / "status.txt").read_text() != "pass\n"):
        raise ValueError("fixture source changed")
    fragment = directory / "plan.json"
    fragment.write_text(json.dumps({"criteria": [{"id": "AC-001", "statement": "The API returns planned values",
                                                 "levels": ["e2e"]}], "use_cases": [plan]}))
    timings, cpus, children, reads, writes, peaks, output_digests = [], [], [], [], [], [], set()
    verified_result_digests = set()
    for phase, count in (("warmup", 1), ("timing", args.samples), ("memory", args.memory_samples)):
        for _ in range(count):
            with tempfile.TemporaryDirectory(prefix="capture-sample-", dir=directory) as temp:
                out = Path(temp) / "report"
                invoke(record.main, "init", out, "--feature", "Synthetic capture benchmark", "--repo", repo,
                       "--head", "HEAD", "--base", "HEAD~1", "--lang", "en", "--require-use-cases")
                invoke(record.main, "merge", out, fragment)
                command = [str(out), "--level", "e2e", "--label", "head", "--cwd", str(repo),
                           "--junit", "out/junit.xml", "--collect", "out", "--use-case", "UC-001",
                           "--scenario-results", "out/scenario.json", "--", sys.executable, "suite.py",
                           str(args.cases), str(args.checkpoints)]
                gc.collect()
                if phase == "memory":
                    tracemalloc.start()
                usage0, child0 = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
                cpu0, start = time.process_time(), time.perf_counter()
                messages = io.StringIO()
                with contextlib.redirect_stdout(messages), contextlib.redirect_stderr(messages):
                    code = run_capture.main(command)
                elapsed, cpu = time.perf_counter() - start, time.process_time() - cpu0
                usage1, child1 = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
                if phase == "memory":
                    _, peak = tracemalloc.get_traced_memory()
                    tracemalloc.stop()
                    peaks.append(peak)
                if code:
                    raise RuntimeError("capture returned " + str(code) + ": " + messages.getvalue())
                data = vrecord.load(out)
                broken = vrecord.artifact_problems(out, data)
                invalid = vrecord.run_evidence_problems(out, data, broken)
                if broken or invalid:
                    raise RuntimeError("captured evidence is not intact")
                run = data["runs"][0]
                if run["exit_code"] != 0 or run["junit"]["passed"] != args.cases or run["dirty"]:
                    raise RuntimeError("capture did not save the expected clean passing run")
                checkpoints = run["scenario"]["manifest"]["checkpoints"]
                if len(checkpoints) != args.checkpoints:
                    raise RuntimeError("checkpoint capture is incomplete")
                attempt = scenarios.review_context(out, data, "UC-001", run["id"],
                                                   evaluation={}, broken=broken, invalid=invalid)
                if attempt["status"] != "ok" or not attempt["integrity_ok"]:
                    raise RuntimeError("captured scenario does not match its saved manifest and attachments: "
                                       + repr(attempt["problems"]))
                output_digests.add(digest({"junit": run["junit"],
                    "artifacts": [(a["id"], a["kind"], a["path"], a["bytes"], a.get("origin"))
                                  for a in data["artifacts"]], "run_artifacts": run["artifacts"],
                    "checkpoints": [(c["id"], c["actual"], c["evidence"]) for c in checkpoints]}))
                # Added recorder artifacts can renumber attachments without changing
                # the saved test result. Compare the verified work separately from
                # its evidence inventory; neither digest is inside the timers.
                artifacts = {artifact["id"]: artifact for artifact in data["artifacts"]}
                verified_files = {}
                for checkpoint in checkpoints:
                    verified_files[checkpoint["id"]] = []
                    for aid in checkpoint["evidence"]:
                        artifact = artifacts[aid]
                        payload = json.loads((out / artifact["path"]).read_text(encoding="utf-8"))
                        if payload != {"correlation_id": checkpoint["correlation_id"],
                                       "actual": checkpoint["actual"]}:
                            raise RuntimeError("checkpoint output does not retain its same-entity actual value")
                        verified_files[checkpoint["id"]].append(
                            (artifact["kind"], artifact.get("origin"), payload["actual"]))
                verified_result_digests.add(digest({
                    "exit_code": run["exit_code"], "dirty": run["dirty"], "junit": run["junit"],
                    "attempt_status": attempt["status"], "integrity_ok": attempt["integrity_ok"],
                    "checkpoints": [(c["id"], c["actual"], verified_files[c["id"]])
                                    for c in checkpoints]}))
                if phase == "timing":
                    timings.append(elapsed)
                    cpus.append(cpu)
                    children.append(child1.ru_utime + child1.ru_stime - child0.ru_utime - child0.ru_stime)
                    reads.append(usage1.ru_inblock + child1.ru_inblock - usage0.ru_inblock - child0.ru_inblock)
                    writes.append(usage1.ru_oublock + child1.ru_oublock - usage0.ru_oublock - child0.ru_oublock)
    if len(output_digests) != 1 or len(verified_result_digests) != 1:
        raise RuntimeError("capture semantics changed between repetitions")
    # Identify the files actually imported, independently of the requested paths.
    # This metadata is outside the measurement and the semantic output digest.
    imported_sources = {module.__name__: {"path": str(Path(module.__file__).resolve()),
                        "sha256": hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()}
                        for module in (run_capture, scenarios, vrecord, benchmark_scenarios)}
    result = {"kind": "complete_scenario_capture", "scripts": str(args.scripts.resolve()),
              "python": platform.python_version(), "settings": settings, "samples": args.samples,
              "output_digest": next(iter(output_digests)), "wall_s": distribution(timings),
              "verified_result_digest": next(iter(verified_result_digests)),
              "cpu_self_s": distribution(cpus), "cpu_children_s": distribution(children),
              "cpu_total_s": distribution([a + b for a, b in zip(cpus, children)]),
              "throughput_per_s": 1 / statistics.mean(timings), "tracemalloc_peaks_bytes": peaks,
              "whole_harness_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                  * (1 if sys.platform == "darwin" else 1024),
              "rss_includes_tracemalloc": args.memory_samples > 0,
              "rss_scope": "process lifetime including setup and validation; use memory-samples=0 for untraced RSS",
              "harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "imported_sources": imported_sources,
              "read_blocks": reads, "write_blocks": writes}
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
        print(str(args.output), flush=True)
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
