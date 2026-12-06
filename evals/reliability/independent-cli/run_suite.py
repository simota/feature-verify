#!/usr/bin/env python3
"""Run the sealed CLI suite in independent directories, three trials by default."""
import argparse
import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import grading

ROOT = Path(__file__).resolve().parent
DEFAULT_ENV = {"TMPDIR": "/workspace/scratch/74ef6df24410/evidence/tmp",
               "FEATURE_VERIFY_STATE_DIR": "/workspace/scratch/74ef6df24410/evidence/runtime-state",
               "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8:backslashreplace"}


def snapshot(out, evidence_only=False):
    result = {}
    candidates = list((out / "evidence").rglob("*")) if (out / "evidence").exists() else []
    if (out / "evidence").exists() or (out / "evidence").is_symlink():
        candidates.append(out / "evidence")
    if not evidence_only:
        candidates.append(out / "verification.json")
    for path in sorted(candidates):
        rel = str(path.relative_to(out))
        if path.is_symlink():
            result[rel] = ["symlink", os.readlink(path)]
        elif path.is_file():
            result[rel] = ["file", hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mode & 0o777]
        elif path.is_dir():
            result[rel] = ["directory"]
        else:
            result[rel] = ["missing"]
    return result


def prepare(fixture, out):
    out.mkdir(parents=True)
    (out / "evidence").mkdir()
    (out / "verification.json").write_text(json.dumps(fixture["record"], ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    for relative, encoded in fixture["files"].items():
        path = out / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(encoded))


def install_marker(out, case):
    live = out / ".progress"
    if case.get("marker_file"):
        if live.is_dir():
            shutil.rmtree(live)
        live.write_text("diagnostic directory could not be used\n")
        return
    live.mkdir(exist_ok=True)
    def instantiate(value):
        if value == "$RUNNER_PID":
            return os.getpid()
        if value == "$NOW":
            return time.time() - 0.1
        if isinstance(value, list):
            return [instantiate(v) for v in value]
        if isinstance(value, dict):
            return {k: instantiate(v) for k, v in value.items()}
        return value
    (live / "independent-marker.json").write_text(json.dumps(instantiate(case.get("marker"))), encoding="utf-8")


def setup_capture_repository(directory):
    repo = directory / "source"
    repo.mkdir()
    env = {**os.environ, **DEFAULT_ENV, "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00",
           "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00"}
    def git(*args):
        result = subprocess.run(["git", "-c", "user.name=Holdout Fixture", "-c", "user.email=holdout@example.invalid",
                                 "-c", "commit.gpgsign=false", *args], cwd=repo, env=env, capture_output=True, timeout=20)
        if result.returncode:
            raise RuntimeError("isolated git fixture setup failed: " + result.stderr.decode("utf-8", "replace"))
        return result.stdout.decode().strip()
    git("init", "-q")
    (repo / ".gitignore").write_text(".results/\n")
    (repo / "pricing.py").write_text("AMOUNT = 9\n")
    git("add", ".gitignore", "pricing.py")
    git("commit", "-qm", "fixture base")
    base = git("rev-parse", "HEAD")
    (repo / "pricing.py").write_text("AMOUNT = 10\n")
    git("add", "pricing.py")
    git("commit", "-qm", "fixture head")
    return repo, base


def capture_args(out, marker, status="passed"):
    failure = '<failure message="retained failure"/>' if status == "failed" else ""
    xml = '<testsuite tests="1"><testcase classname="pricing" name="total">' + failure + '</testcase></testsuite>'
    program = ("from pathlib import Path; import sys; "
               "Path('.results').mkdir(exist_ok=True); "
               "Path('.results/junit.xml').write_text(" + repr(xml) + "); "
               "Path(" + repr(str(marker)) + ").write_text('executed'); "
               "print('recorded independent test output'); "
               "sys.exit(" + ("1" if status == "failed" else "0") + ")")
    return [out, "--level", "unit", "--label", "head", "--junit", ".results/junit.xml", "--timeout", "5",
            "--", sys.executable, "-c", program]


def captured_integrity(out):
    errors = []
    try:
        rec = json.loads((out / "verification.json").read_text())
        for art in rec["artifacts"]:
            path = out / art["path"]
            if not path.is_file() or path.is_symlink():
                errors.append("captured record refers to missing or linked evidence")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != art["sha256"] or path.stat().st_size != art["bytes"]:
                errors.append("captured record does not retain the evidence it names")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append("captured record could not be checked: " + type(exc).__name__)
    return errors


def call(scripts, script, args, out, directory):
    before, eb = snapshot(out), snapshot(out, True)
    started = time.monotonic()
    command = [sys.executable, str(scripts / script), *map(str, args)]
    env = {**os.environ, **DEFAULT_ENV}
    try:
        result = subprocess.run(command, cwd=directory, env=env, capture_output=True, timeout=20)
        obs = {"returncode": result.returncode, "stdout": result.stdout.decode("utf-8", "replace"),
               "stderr": result.stderr.decode("utf-8", "replace"), "timed_out": False}
    except subprocess.TimeoutExpired as error:
        obs = {"returncode": -999, "stdout": (error.stdout or b"").decode("utf-8", "replace"),
               "stderr": (error.stderr or b"").decode("utf-8", "replace"), "timed_out": True}
    obs.update(command=command, elapsed_s=round(time.monotonic() - started, 4),
               before=before, after=snapshot(out), evidence_before=eb, evidence_after=snapshot(out, True))
    try:
        obs["record"] = json.loads((out / "verification.json").read_bytes())
    except (OSError, ValueError):
        obs["record"] = None
    return obs


def run_case(scripts, case, fixtures, directory):
    out = directory / "output"
    if case["kind"] not in ("capture_preflight", "capture_progress"):
        prepare(fixtures[case["fixture"]], out)
    observations, failures = [], []

    def note(stage, observed, errs):
        observations.append({"stage": stage, **observed, "errors": errs})
        failures.extend(f"{stage}: {err}" for err in errs)

    if case["kind"] in ("capture_preflight", "capture_progress"):
        repo, base = setup_capture_repository(directory)
        obs = call(scripts, "record.py", ["init", out, "--feature", "The price is adjusted", "--repo", repo,
                    "--head", "HEAD", "--base", base, "--lang", "en", "--profile", "auto"], out, directory)
        note("initialize-capture", obs, grading.acceptance({**obs, "evidence_before": None, "evidence_after": None}))
        if obs["returncode"] != 0:
            return {"id": case["id"], "kind": case["kind"], "title": case["title"], "passed": False,
                    "failures": failures, "observations": observations}
        if case["kind"] == "capture_preflight":
            evidence = out / "evidence"
            obstacle = case["obstacle"]
            if obstacle == "evidence-root-symlink":
                external = directory / "evidence-destination"
                evidence.rename(external)
                evidence.symlink_to(external, target_is_directory=True)
                obstructed = evidence
            elif obstacle == "log-directory-symlink":
                external = directory / "log-destination"
                external.mkdir()
                obstructed = evidence / "log"
                obstructed.symlink_to(external, target_is_directory=True)
            else:
                obstructed = evidence / ("log" if obstacle == "log-directory-file" else "junit")
                obstructed.write_bytes(b"existing obstruction must remain intact\n")
            marker = directory / "should-not-execute.txt"
            obs = call(scripts, "run_capture.py", capture_args(out, marker), out, directory)
            errors = grading.capture_rejection(obs, marker.exists())
            note("refuse-before-test-side-effect", obs, errors)
            obstructed.unlink()
            if obstacle == "evidence-root-symlink":
                external.rename(evidence)
            marker = directory / "recovery-executed.txt"
            obs = call(scripts, "run_capture.py", capture_args(out, marker), out, directory)
            errors = grading.acceptance({**obs, "evidence_before": None, "evidence_after": None}) + captured_integrity(out)
            rec = obs.get("record") or {}
            if not marker.exists() or len(rec.get("runs", [])) != 1:
                errors.append("valid capture did not recover in the same output directory")
            note("capture-after-obstruction-repair", obs, errors)
        else:
            criteria = {"criteria": [{"id": "AC-001", "statement": "The adjusted total is correct", "levels": ["unit"],
                                      "checks": [{"run": "RUN-001", "level": "unit", "test": "pricing::total"}],
                                      "verdict": "Failed", "rationale": "The recorded failure is retained"}],
                        "limitations": ["AC-001: the recorded failure is retained"]}
            fragment = directory / "criteria.json"
            fragment.write_text(json.dumps(criteria))
            obs = call(scripts, "record.py", ["merge", out, fragment], out, directory)
            note("plan-capture", obs, grading.acceptance(obs))
            marker = directory / "initial-failure-executed.txt"
            obs = call(scripts, "run_capture.py", capture_args(out, marker, "failed"), out, directory)
            errors = grading.acceptance({**obs, "evidence_before": None, "evidence_after": None}) + captured_integrity(out)
            initial_record = copy.deepcopy(obs.get("record"))
            if not marker.exists() or len((initial_record or {}).get("runs", [])) != 1:
                errors.append("control capture did not preserve the initial failure")
            note("capture-known-failure", obs, errors)
            old_evidence = snapshot(out, True)
            install_marker(out, case)
            marker = directory / "later-success-executed.txt"
            obs = call(scripts, "run_capture.py", capture_args(out, marker, "passed"), out, directory)
            errors = grading.acceptance({**obs, "evidence_before": None, "evidence_after": None}) + captured_integrity(out)
            rec = obs.get("record") or {}
            if not marker.exists() or len(rec.get("runs", [])) != 2:
                errors.append("optional progress data prevented a valid capture from completing")
            if initial_record is None or rec.get("runs", [])[:1] != initial_record.get("runs", []):
                errors.append("existing failed run was rewritten or lost")
            after_evidence = snapshot(out, True)
            if any(after_evidence.get(name) != value for name, value in old_evidence.items()):
                errors.append("existing failure evidence was rewritten or lost")
            note("capture-through-damaged-progress", obs, errors)
            obs = call(scripts, "contract_check.py", [out, "--json", "--no-render"], out, directory)
            note("retained-failure-verdict", obs, grading.gate(obs, {"AC-001": ["Failed", "Failed", {"unit": "failed"}]}, False,
                                                            (out / "verification.json").read_bytes()))
    elif case["kind"] == "progress_isolation":
        install_marker(out, case)
        fragment_value = {"next_steps": ["Keep the evidence verdict independent of diagnostic metadata"]}
        fragment = directory / "progress-isolation.json"
        fragment.write_text(json.dumps(fragment_value), encoding="utf-8")
        expected = copy.deepcopy(fixtures[case["fixture"]]["record"])
        expected["next_steps"].extend(fragment_value["next_steps"])
        obs = call(scripts, "record.py", ["merge", out, fragment], out, directory)
        note("save-through-diagnostic-damage", obs, grading.acceptance(obs, expected_record=expected))
        raw = (out / "verification.json").read_bytes()
        obs = call(scripts, "contract_check.py", [out, "--json", "--no-render"], out, directory)
        note("gate-through-diagnostic-damage", obs, grading.gate(obs, case["expected"], True, raw))
        obs = call(scripts, "render.py", [out], out, directory)
        pages = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in out.glob("*.html")}
        note("render-through-diagnostic-damage", obs, grading.rendering(obs, pages, hashlib.sha256(raw).hexdigest()))

    elif case["kind"] in ("invalid_merge", "positive_merge"):
        fragments = []
        values = [x.encode("utf-8") for x in case.get("fragments", [])]
        if "fragments_b64" in case:
            values = [base64.b64decode(x) for x in case["fragments_b64"]]
        for index, raw in enumerate(values):
            path = directory / f"fragment-{index}.json"
            path.write_bytes(raw)
            fragments.append(path)
        for dry in (True, False):
            args = ["merge", out, *fragments, *(["--dry-run"] if dry else [])]
            obs = call(scripts, "record.py", args, out, directory)
            if case["kind"] == "invalid_merge":
                errors = grading.rejection(obs, case["hint"])
            else:
                errors = grading.acceptance(obs, unchanged=dry,
                                            expected_record=fixtures[case["fixture"]]["record"] if dry else case["expected_record"])
            note("merge-preview" if dry else "merge-commit", obs, errors)
        if case["kind"] == "invalid_merge":
            recovery = {"next_steps": [f"Recovery completed for {case['id']}"]}
            recovery_path = directory / "recovery.json"
            recovery_path.write_text(json.dumps(recovery), encoding="utf-8")
            expected = copy.deepcopy(fixtures[case["fixture"]]["record"])
            expected["next_steps"].extend(recovery["next_steps"])
            obs = call(scripts, "record.py", ["merge", out, recovery_path], out, directory)
            note("recover-same-output", obs, grading.acceptance(obs, expected_record=expected))
            rendered = call(scripts, "render.py", [out], out, directory)
            pages = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in out.glob("*.html")}
            note("render-after-recovery", rendered, grading.rendering(rendered, pages, hashlib.sha256((out / "verification.json").read_bytes()).hexdigest()))
    elif case["kind"] == "invalid_record":
        (out / "verification.json").write_text(case["raw"], encoding="utf-8")
        for stage, script, args in (("gate-text", "contract_check.py", [out, "--no-render"]),
                                    ("gate-json", "contract_check.py", [out, "--no-render", "--json"]),
                                    ("render-invalid", "render.py", [out])):
            obs = call(scripts, script, args, out, directory)
            note(stage, obs, grading.rejection(obs, case["hint"]))
        empty_fragment = directory / "empty.json"
        empty_fragment.write_text("{}\n")
        for dry in (True, False):
            obs = call(scripts, "record.py", ["merge", out, empty_fragment, *(["--dry-run"] if dry else [])], out, directory)
            note("read-invalid-before-merge-preview" if dry else "read-invalid-before-merge", obs, grading.rejection(obs, case["hint"]))
    elif case["kind"] == "compatible_record":
        raw = (out / "verification.json").read_bytes()
        obs = call(scripts, "contract_check.py", [out, "--json", "--no-render"], out, directory)
        note("gate-valid-evidence", obs, grading.gate(obs, case["expected"], case["gate_ok"], raw))
        obs = call(scripts, "render.py", [out], out, directory)
        pages = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in out.glob("*.html")}
        note("render-valid-evidence", obs, grading.rendering(obs, pages, hashlib.sha256(raw).hexdigest()))
        obs = call(scripts, "contract_check.py", [out, "--json"], out, directory)
        note("gate-after-render", obs, grading.gate(obs, case["expected"], case["gate_ok"], raw))
    else:
        raise AssertionError(f"Unknown case kind: {case['kind']}")
    return {"id": case["id"], "kind": case["kind"], "title": case["title"], "passed": not failures,
            "failures": failures, "observations": observations}


def code_digest(scripts):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(scripts.glob("*.py"))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--label", required=True)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    scripts = args.target.resolve() / "skills/feature-verify/scripts"
    if not (scripts / "record.py").is_file():
        parser.error("target is not a feature-verify repository")
    if args.trials < 1:
        parser.error("trials must be positive")
    cases = json.loads((ROOT / "assets/cases.json").read_text())
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted or c["kind"] in wanted]
    fixtures = json.loads((ROOT / "assets/fixtures.json").read_text())
    location = ROOT / "results" / args.label
    if location.exists():
        parser.error("result label already exists; previous attempts must not be overwritten")
    location.mkdir(parents=True)
    source_before = code_digest(scripts)
    reports = []
    for trial in range(1, args.trials + 1):
        results = []
        trial_dir = location / f"trial-{trial}"
        trial_dir.mkdir()
        started = time.monotonic()
        for case in cases:
            directory = trial_dir / case["id"]
            directory.mkdir()
            try:
                result = run_case(scripts, case, fixtures, directory)
            except Exception as error:
                result = {"id": case["id"], "kind": case["kind"], "title": case["title"], "passed": False,
                          "harness_error": f"{type(error).__name__}: {error}", "failures": ["test harness error"], "observations": []}
            results.append(result)
            (directory / "observations.json").write_text(json.dumps(result, ensure_ascii=True, indent=2) + "\n")
        by_kind = {kind: {"passed": sum(c["passed"] for c in results if c["kind"] == kind),
                          "total": sum(c["kind"] == kind for c in results)} for kind in sorted({c["kind"] for c in results})}
        summary = {"trial": trial, "passed": sum(c["passed"] for c in results), "total": len(results),
                   "categories": by_kind, "failed_ids": [c["id"] for c in results if not c["passed"]],
                   "harness_errors": [c["id"] for c in results if "harness_error" in c],
                   "elapsed_s": round(time.monotonic() - started, 3)}
        reports.append(summary)
        print(json.dumps(summary), flush=True)
        (trial_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    report = {"label": args.label, "target": str(args.target.resolve()), "environment": DEFAULT_ENV,
              "asset_set_sha256": json.loads((ROOT / "SEAL.json").read_text())["asset_set_sha256"],
              "python": sys.version, "source_before": source_before, "source_after": code_digest(scripts), "trials": reports}
    report["production_unchanged"] = report["source_before"] == report["source_after"]
    (location / "report.json").write_text(json.dumps(report, ensure_ascii=True, indent=2) + "\n")
    return 0 if all(t["passed"] == t["total"] for t in reports) and report["production_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
