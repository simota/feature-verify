#!/usr/bin/env python3
"""Execute frozen cases under a predeclared, blinded, randomized two-subject schedule.

This orchestrator does not change the sealed inputs, expected behavior or grader.
Subject identities are supplied only as opaque A/B checkout paths. Scores are
locked before any condition mapping is requested or accepted.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys
import time

import run_suite

ROOT = Path(__file__).resolve().parent
SEED = 20261206


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_seal():
    seal = json.loads((ROOT / "SEAL.json").read_text())
    if file_hash(ROOT / "ASSETS.sha256") != seal["asset_set_sha256"]:
        raise RuntimeError("the sealed asset manifest changed")
    for line in (ROOT / "ASSETS.sha256").read_text().splitlines():
        expected, name = line.split("  ", 1)
        if file_hash(ROOT / name) != expected:
            raise RuntimeError("a sealed asset changed: " + name)
    return seal


def plan():
    seal = verify_seal()
    cases = json.loads((ROOT / "assets/cases.json").read_text())
    assignments = [{"subject": subject, "case": case["id"], "trial": trial}
                   for subject in ("A", "B") for case in cases for trial in (1, 2, 3)]
    random.Random(SEED).shuffle(assignments)
    for order, job in enumerate(assignments, 1):
        job["order"] = order
    return {"seed": SEED, "subjects": ["A", "B"], "cases_per_subject": len(cases),
            "trials_per_case_subject": 3, "total_case_executions": len(assignments),
            "asset_set_sha256": seal["asset_set_sha256"], "assignments": assignments,
            "blinding": "Condition mapping is not supplied to the custodian before scores are locked",
            "execution": "Sequential execution, no concurrent subjects and no automatic retries"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--subject-a", type=Path)
    parser.add_argument("--subject-b", type=Path)
    parser.add_argument("--label")
    args = parser.parse_args()
    if args.prepare:
        output = ROOT / "BLINDED_SCHEDULE.json"
        if output.exists():
            raise SystemExit("The randomized schedule already exists and must not be overwritten")
        output.write_text(json.dumps(plan(), ensure_ascii=True, indent=2) + "\n")
        digest = file_hash(output)
        (ROOT / "BLINDED_SCHEDULE.sha256").write_text(digest + "  BLINDED_SCHEDULE.json\n")
        print(json.dumps({"seed": SEED, "executions": 636, "schedule_sha256": digest}))
        return 0
    if not args.subject_a or not args.subject_b or not args.label:
        parser.error("execution needs both anonymous subjects and a unique label")
    verify_seal()
    schedule_path = ROOT / "BLINDED_SCHEDULE.json"
    expected_schedule = (ROOT / "BLINDED_SCHEDULE.sha256").read_text().split()[0]
    if file_hash(schedule_path) != expected_schedule:
        raise RuntimeError("the randomized schedule changed")
    schedule = json.loads(schedule_path.read_text())
    if schedule != plan():
        raise RuntimeError("the randomized schedule no longer matches the predeclared plan")
    subjects = {"A": args.subject_a.resolve(), "B": args.subject_b.resolve()}
    scripts = {key: path / "skills/feature-verify/scripts" for key, path in subjects.items()}
    for folder in scripts.values():
        if not (folder / "record.py").is_file():
            raise RuntimeError("an anonymous target is not a feature-verify checkout")
    result_dir = ROOT / "results" / args.label
    if result_dir.exists():
        raise RuntimeError("a result label cannot overwrite earlier attempts")
    result_dir.mkdir(parents=True)
    cases = {case["id"]: case for case in json.loads((ROOT / "assets/cases.json").read_text())}
    fixtures = json.loads((ROOT / "assets/fixtures.json").read_text())
    code_before = {key: run_suite.code_digest(folder) for key, folder in scripts.items()}
    binding = {"subjects": {key: str(path) for key, path in subjects.items()}, "python": sys.version,
               "environment": run_suite.DEFAULT_ENV, "schedule_sha256": expected_schedule,
               "asset_set_sha256": schedule["asset_set_sha256"], "source_before": code_before,
               "condition_mapping_supplied": False}
    (result_dir / "binding.json").write_text(json.dumps(binding, indent=2) + "\n")
    results = []
    started = time.monotonic()
    for job in schedule["assignments"]:
        case = cases[job["case"]]
        directory = result_dir / f"{job['order']:04d}-{job['subject']}-{job['case']}-trial-{job['trial']}"
        directory.mkdir()
        try:
            result = run_suite.run_case(scripts[job["subject"]], case, fixtures, directory)
        except Exception as error:
            result = {"id": case["id"], "kind": case["kind"], "title": case["title"], "passed": False,
                      "harness_error": f"{type(error).__name__}: {error}",
                      "failures": ["test harness error"], "observations": []}
        result.update(subject=job["subject"], trial=job["trial"], order=job["order"])
        (directory / "observations.json").write_text(json.dumps(result, ensure_ascii=True, indent=2) + "\n")
        results.append(result)
        if job["order"] % 20 == 0:
            print(json.dumps({"completed": job["order"], "total": len(schedule["assignments"]),
                              "elapsed_s": round(time.monotonic() - started, 1)}), flush=True)
    verify_seal()
    code_after = {key: run_suite.code_digest(folder) for key, folder in scripts.items()}
    summaries = {}
    for subject in ("A", "B"):
        selected = [r for r in results if r["subject"] == subject]
        summaries[subject] = {
            "executions": len(selected), "passed_executions": sum(r["passed"] for r in selected),
            "all_three_passed_cases": sum(all(r["passed"] for r in selected if r["id"] == cid) for cid in cases),
            "total_cases": len(cases),
            "categories": {kind: {"executions": sum(r["kind"] == kind for r in selected),
                                  "passed_executions": sum(r["passed"] for r in selected if r["kind"] == kind)}
                           for kind in sorted({r["kind"] for r in selected})},
            "trials": {str(trial): {"passed": sum(r["passed"] for r in selected if r["trial"] == trial),
                                    "total": sum(r["trial"] == trial for r in selected)} for trial in (1, 2, 3)},
            "unstable_cases": [cid for cid in cases if len({r["passed"] for r in selected if r["id"] == cid}) != 1],
            "failed_cases": sorted({r["id"] for r in selected if not r["passed"]}),
            "harness_errors": [{"id": r["id"], "trial": r["trial"], "error": r["harness_error"]}
                               for r in selected if "harness_error" in r],
            "source_unchanged": code_before[subject] == code_after[subject]}
    locked = {"subjects": summaries, "elapsed_s": round(time.monotonic() - started, 3),
              "schedule_sha256": expected_schedule, "asset_set_sha256": schedule["asset_set_sha256"],
              "orchestrator_sha256": file_hash(Path(__file__)), "source_after": code_after,
              "condition_mapping_supplied": False, "scope": "deterministic CLI acceptance tests only"}
    lock_path = result_dir / "scores-locked.json"
    lock_path.write_text(json.dumps(locked, ensure_ascii=True, indent=2) + "\n")
    lock_digest = file_hash(lock_path)
    (result_dir / "scores-locked.sha256").write_text(lock_digest + "  scores-locked.json\n")
    print(json.dumps({"completed": len(results), "score_sha256": lock_digest, "subjects": summaries}), flush=True)
    return 0 if all(not summary["harness_errors"] and summary["source_unchanged"] for summary in summaries.values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
