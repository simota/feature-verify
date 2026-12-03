#!/usr/bin/env python3
"""Replay contract counterexamples and the same new tests against either revision.

Use this script from the updated checkout for both --scripts targets. The
fixture checker emits proof reports; it does not run Lean. Captured artifacts,
unittest output, source hashes and the bounded campaign's parameters are saved
under --out. A vulnerable baseline is an expected *failure of the properties*,
not a successful verification of the old implementation.
"""
import argparse
import datetime
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
TEST_MODULES = ("test_budget_identity", "test_contract_identity", "test_proof_statement_identity")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def load_target(scripts):
    """Preload every runtime module, before fixtures insert their own source path.

    Assert routing instead of letting a baseline accidentally import fixed code.
    Each invocation runs in a fresh interpreter.
    """
    sys.path.insert(0, str(scripts))
    modules = {}
    for path in sorted(scripts.glob("*.py")):
        module = importlib.import_module(path.stem)
        if Path(module.__file__).resolve() != path.resolve():
            raise RuntimeError("wrong runtime module loaded: " + path.stem)
        modules[path.stem] = module
    sys.path.insert(0, str(ROOT / "tests"))
    for name in TEST_MODULES:
        importlib.import_module(name)
    for name, module in modules.items():
        if Path(module.__file__).resolve().parent != scripts:
            raise RuntimeError("fixture changed runtime routing: " + name)
    return modules


def budget_counterexample(modules, out):
    from test_probes import Probes
    from test_pipeline import quiet
    recorder, vrecord = modules["record"], modules["vrecord"]
    fixture = Probes()
    fixture.setUp()
    try:
        old, new, sample = 1.801439850948199e16, 18014398509481992, 18014398509481991
        fixture.perf_criterion({"cost": {"max_regression": 1, "limit": old}})
        fixture.probe.write_text(
            'import json\nfrom pathlib import Path\nPath("out").mkdir(exist_ok=True)\n'
            'Path("out/metrics.json").write_text(json.dumps({"cost": ' + str(sample) + '}))\n')
        for label in ("base", "head"):
            code, message = fixture.timed(label)
            if code:
                raise RuntimeError(message)
        code, message = fixture.cite("RUN-002")
        if code:
            raise RuntimeError(message)
        before = fixture.evaluate()
        raw = (fixture.out / vrecord.RECORD).read_bytes()
        (out / "budget-before.json").write_bytes(raw)
        fragment = fixture.scratch / "resend.json"
        save_json(fragment, {"criteria": [{"id": "AC-001", "budget": {
            "cost": {"max_regression": 1, "limit": new}}}]})
        preview_code, preview_message = quiet(recorder.main, "merge", str(fixture.out), str(fragment), "--dry-run")
        preview_unchanged = (fixture.out / vrecord.RECORD).read_bytes() == raw
        code, message = quiet(recorder.main, "merge", str(fixture.out), str(fragment))
        after = fixture.evaluate()
        copied = out / "budget-capture"
        shutil.copytree(fixture.out, copied)
        result = {"input": {"old_limit": old, "proposed_limit": new, "sample": sample, "repetitions": 5},
                  "python_equal": old == new, "before": before, "after": after,
                  "preview_code": preview_code, "preview_message": preview_message,
                  "preview_record_unchanged": preview_unchanged,
                  "merge_code": code, "merge_message": message,
                  "record_unchanged": raw == (fixture.out / vrecord.RECORD).read_bytes()}
    finally:
        fixture.doCleanups()
    # Re-evaluate the saved evidence after the producing checkout is gone.
    evaluation, broken, invalid = vrecord.evaluate_all(copied, vrecord.load(copied))
    result.update(archived_evaluation=evaluation["AC-001"], broken=broken, invalid=invalid)
    return result


def proof_counterexample(modules, out):
    from test_proofs import Proofs
    vrecord = modules["vrecord"]
    fixture = Proofs()
    fixture.setUp()
    try:
        declared, reported = '"a  b" = "a b"', '"a b" = "a b"'
        fixture.plan({"total_correct": declared})
        code, message = fixture.prove(env={"PROOF_STATEMENT": reported, "PROOF_AXIOMS": "[]"})
        if code:
            raise RuntimeError(message)
        fixture.falsify()
        fixture.cite()
        copied = out / "proof-capture"
        shutil.copytree(fixture.out, copied)
    finally:
        fixture.doCleanups()
    evaluation, broken, invalid = vrecord.evaluate_all(copied, vrecord.load(copied))
    return {"input": {"declared": declared, "reported": reported},
            "literal_values_differ": "a  b" != "a b",
            "scope": "proof-report audit with a fixture checker; no Lean/kernel execution",
            "evaluation": evaluation["AC-001"], "broken": broken, "invalid": invalid}


def run_tests(out):
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(name) for name in TEST_MODULES)
    log = io.StringIO()
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    raw = log.getvalue().encode("utf-8")
    (out / "unittest.log").write_bytes(raw)
    return {"tests_run": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
            "skipped": len(result.skipped), "successful": result.wasSuccessful(), "log_sha256": digest(raw)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=ROOT / "skills/feature-verify/scripts")
    parser.add_argument("--out", type=Path, required=True, help="new evidence directory, outside the checkout")
    parser.add_argument("--expect", choices=("vulnerable", "protected"), required=True)
    args = parser.parse_args()
    scripts, out = args.scripts.resolve(), args.out.resolve()
    if out.exists():
        parser.error("--out must be new; keep previous results instead of overwriting them")
    out.mkdir(parents=True)
    sys.dont_write_bytecode = True
    modules = load_target(scripts)
    sources = {path.name: digest(path.read_bytes()) for path in sorted(scripts.glob("*.py"))}
    tests = {name + ".py": digest((ROOT / "tests" / (name + ".py")).read_bytes()) for name in TEST_MODULES}
    budget = budget_counterexample(modules, out)
    proof = proof_counterexample(modules, out)
    test_result = run_tests(out)
    from test_budget_identity import generation_metadata
    from test_contract_identity import OPERATIONS, SEQUENCE_LENGTH
    from test_proof_statement_identity import SEED, SENSITIVE_PAIRS, LAYOUT_WORDS
    clean = not (budget["broken"] or budget["invalid"] or proof["broken"] or proof["invalid"])
    if args.expect == "protected":
        expected = (budget["merge_code"] == budget["preview_code"] == 1 and budget["record_unchanged"]
                    and budget["before"]["computed"] == budget["after"]["computed"] == "Failed"
                    and proof["evaluation"]["computed"] == "Unverified" and test_result["successful"])
    else:
        expected = (budget["merge_code"] == budget["preview_code"] == 0 and not budget["record_unchanged"]
                    and budget["before"]["computed"] == "Failed" and budget["after"]["computed"] == "Verified"
                    and proof["evaluation"]["computed"] == "Verified"
                    and not test_result["successful"] and test_result["errors"] == 0)
    stable = sources == {path.name: digest(path.read_bytes()) for path in sorted(scripts.glob("*.py"))}
    report = {"format": "feature-verify-contract-identity/1", "expected_mode": args.expect,
              "expectation_met": bool(expected and clean and stable and budget["preview_record_unchanged"]),
              "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "python": sys.version, "platform": platform.platform(),
              "git": subprocess.check_output(["git", "--version"], text=True).strip(),
              "scripts": str(scripts), "runtime_sha256": sources, "test_sha256": tests,
              "harness_sha256": digest(Path(__file__).read_bytes()),
              "runtime_unchanged_during_run": stable, "tests": test_result,
              "numeric_generation": generation_metadata(),
              "same_type_generation": generation_metadata(boundary_steps=1),
              "bounded_sequences": {"operations": OPERATIONS, "length": SEQUENCE_LENGTH,
                                    "sequences": len(OPERATIONS) ** SEQUENCE_LENGTH,
                                    "transitions": SEQUENCE_LENGTH * len(OPERATIONS) ** SEQUENCE_LENGTH},
              "proof_generation": {"literal_seed": SEED, "literal_pairs": 256,
                                   "plain_seed": SEED + 1, "plain_pairs": 256,
                                   "sensitive_pairs": len(SENSITIVE_PAIRS), "layout_words": len(LAYOUT_WORDS)},
              "budget_counterexample": budget, "proof_counterexample": proof}
    save_json(out / "results.json", report)
    print(json.dumps({"expectation_met": report["expectation_met"], "mode": args.expect,
                      "tests": test_result, "results": str(out / "results.json")}, indent=2))
    return 0 if report["expectation_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
