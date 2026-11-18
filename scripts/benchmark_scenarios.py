#!/usr/bin/env python3
"""Measure scenario evaluation and complete report rendering on synthetic offline evidence.

These synthetic timings are not application or production measurements. Capture,
fixture construction, and output digest checks are outside the measured sections.
Use the same absolute --fixture directory with each revision's --scripts to compare
identical captured evidence, evaluation results, gate messages and complete HTML.
The fixture intentionally lacks reviewed videos and therefore remains Partial.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import tempfile
import time

from benchmark import git, invoke, positive


SUITE = '''import json, os, sys
from pathlib import Path

case_count, checkpoint_count = map(int, sys.argv[1:])
before = Path("status.txt").read_text().strip() == "fail"
out = Path("out")
out.mkdir(exist_ok=True)
failure = "<failure message='feature is absent'/>" if before else ""
cases = "".join(
    f"<testcase classname='suite' name='test_{i:05d}' file='tests/suite.py'>{failure}</testcase>"
    for i in range(case_count))
(out / "junit.xml").write_text("<testsuites><testsuite name='suite'>" + cases
                               + "</testsuite></testsuites>", encoding="utf-8")
token = os.environ["FEATURE_VERIFY_RUN_TOKEN"]
correlation = "entity-" + token
checkpoints = []
for i in range(checkpoint_count):
    actual = {"index": i, "ready": not before}
    path = out / f"checkpoint-{i:05d}.json"
    path.write_text(json.dumps({"correlation_id": correlation, "actual": actual}), encoding="utf-8")
    checkpoints.append({"id": f"CP-{i + 1:03d}", "correlation_id": correlation,
                        "actual": actual, "evidence": [path.as_posix()]})
manifest = {"use_case": os.environ["FEATURE_VERIFY_USE_CASE"], "run_token": token,
            "correlation_id": correlation, "systems": {"api": "v0" if before else "v1"},
            "checkpoints": checkpoints,
            "steps": [{"system": "api", "screen": "checks", "title": "Check the API",
                       "action": {"kind": "api", "label": "Run checkpoints"}}]}
(out / "scenario.json").write_text(json.dumps(manifest), encoding="utf-8")
sys.exit(1 if before else 0)
'''

SCHEMA_PROBE = '''from pathlib import Path

Path("out").mkdir(exist_ok=True)
Path("out/schema.json").write_bytes(Path("schema-input.json").read_bytes())
'''


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode("ascii")).hexdigest()


def schema_fixture(count):
    names = [f"c{i:02d}" for i in range(20)]
    return {"format": "feature-verify-schema/1", "system": "bench_db", "tables": [
        {"name": f"t{i:03d}", "columns": [{"name": name, "type": "integer"} for name in names],
         "foreign_keys": [{"columns": [name],
                           "references": {"table": f"t{(i + 1) % count:03d}", "columns": [name]}}
                          for name in names]} for i in range(count)]}


def scenario_plan(count):
    return {"id": "UC-001", "title": "Verify the synthetic API", "criteria": ["AC-001"],
            "systems": [{"id": "api", "name": "API", "kind": "api",
                         "revisions": {"before": "v0", "after": "v1"}}],
            "checkpoints": [{"id": f"CP-{i + 1:03d}", "system": "api", "criterion": "AC-001",
                             "description": f"Check response {i}", "test": f"suite::test_{i:05d}",
                             "expected": {"before": {"index": i, "ready": False},
                                          "after": {"index": i, "ready": True}}} for i in range(count)]}


def capture_fixture(directory, settings, schema, plan):
    import record
    import run_capture
    import vrecord

    repo, base, out = directory / "app", directory / "base", directory / "report"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / ".gitignore").write_text("out/\n", encoding="utf-8")
    for name, content in (("suite.py", SUITE), ("schema_probe.py", SCHEMA_PROBE),
                          ("schema-input.json", json.dumps(schema)), ("status.txt", "fail\n")):
        (repo / name).write_text(content, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Record the base fixture")
    (repo / "status.txt").write_text("pass\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "Enable the fixture feature")
    git(repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
    invoke(record.main, "init", out, "--feature", "Synthetic API benchmark", "--repo", repo,
           "--head", "HEAD", "--base", "HEAD~1", "--lang", "en", "--require-use-cases")
    fragment = directory / "plan.json"
    fragment.write_text(json.dumps({
        "criteria": [{"id": "AC-001", "statement": "The API returns the planned values", "levels": ["e2e"]}],
        "use_cases": [plan]}), encoding="utf-8")
    invoke(record.main, "merge", out, fragment)
    for label, cwd in (("head", repo), ("head", repo), ("base", base)):
        invoke(run_capture.main, out, "--level", "e2e", "--label", label, "--cwd", cwd,
               "--junit", "out/junit.xml", "--collect", "out", "--use-case", "UC-001",
               "--scenario-results", "out/scenario.json", "--", sys.executable, "suite.py",
               settings["cases"], settings["checkpoints"])
    for label, cwd in (("head", repo), ("base", base)):
        invoke(run_capture.main, out, "--level", "output", "--label", label, "--cwd", cwd,
               "--output", "out/schema.json", "--", sys.executable, "schema_probe.py")
    first = vrecord.load(out)["runs"][0]["id"]
    fragment = directory / "checks.json"
    fragment.write_text(json.dumps({
        "criteria": [{"id": "AC-001", "verdict": "Partial", "checks": [
            {"run": first, "test": f"suite::test_{i:05d}", "level": "e2e", "proof": True}
            for i in range(settings["checkpoints"])]}],
        "limitations": ["AC-001: This synthetic benchmark omits reviewed videos."]}), encoding="utf-8")
    invoke(record.main, "merge", out, fragment)
    return out


def measure(action, samples, observe=fingerprint):
    """Time only the action; inspect its result after stopping each sample's timer."""
    expected = observe(action())
    durations = []
    for _ in range(samples):
        start = time.perf_counter()
        result = action()
        durations.append(time.perf_counter() - start)
        if observe(result) != expected:
            raise RuntimeError("The benchmark changed its result between samples")
    return {"median_s": statistics.median(durations), "samples_s": durations}, expected


def benchmark(directory, args):
    import contract_check
    import erd
    import render
    import vrecord

    schema, plan = schema_fixture(args.tables), scenario_plan(args.checkpoints)
    settings = {"version": 1, "cases": args.cases, "checkpoints": args.checkpoints, "tables": args.tables,
                "columns_per_table": 20, "foreign_keys_per_table": 20,
                "generator_digest": fingerprint([SUITE, SCHEMA_PROBE, schema, plan])}
    marker = directory / "benchmark.json"
    if marker.exists():
        saved = json.loads(marker.read_text(encoding="utf-8"))
        if saved["settings"] != settings:
            raise ValueError("--fixture settings differ; use the original parameters or a new directory")
        out = directory / "report"
        if vrecord.sha256_file(out / vrecord.RECORD) != saved["record_digest"]:
            raise ValueError("--fixture verification.json changed; use a new directory")
    else:
        if any(path.name != "state" for path in directory.iterdir()):
            raise ValueError("--fixture must be empty or contain a completed benchmark fixture")
        out = capture_fixture(directory, settings, schema, plan)
        marker.write_text(json.dumps({"settings": settings,
                                     "record_digest": vrecord.sha256_file(out / vrecord.RECORD)}, indent=2),
                          encoding="utf-8")
    original_record = (out / vrecord.RECORD).read_bytes()

    def evaluate():
        return vrecord.evaluate_all(out, vrecord.load(out))

    evaluation, broken, invalid = evaluate()
    item = evaluation["AC-001"]
    scenario = item["use_cases"]["UC-001"]
    attempts = scenario["attempts"]
    if (broken or invalid or item["effective"] != "Partial" or scenario["status"] != "Partial"
            or len(attempts) != 3
            or sum(a["run"]["label"] == "head" and a["status"] == "ok" for a in attempts) != 2
            or not all(a["integrity_ok"] for a in attempts)
            or len([a for a in attempts if a["run"]["label"] == "base"]) != 1):
        raise RuntimeError("The synthetic evidence did not produce clean head/base attempts with video gaps")
    schema_pairs, schema_problems = erd.snapshots(out, vrecord.load(out), broken)
    if schema_problems or set(schema_pairs.get("bench_db", {})) != {"before", "after"}:
        raise RuntimeError("The synthetic schema evidence did not produce a valid before/after pair")

    def draw():
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            render.render(out)

    def rendered(_):
        if (out / vrecord.RECORD).read_bytes() != original_record:
            raise RuntimeError("Rendering changed the captured verification.json")
        return {name: vrecord.sha256_file(out / (name + ".html")) for name in ("dashboard", "summary")}

    evaluation_time, evaluation_digest = measure(evaluate, args.samples)
    render_time, pages = measure(draw, args.samples, rendered)
    schema_time, schema_digest = measure(lambda: erd.validate(schema), args.samples)
    gate = list(contract_check.violations(out, [], True))
    if (out / vrecord.RECORD).read_bytes() != original_record:
        raise RuntimeError("Evaluation changed the captured verification.json")
    print(json.dumps({
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "fixture": str(directory), "settings": settings,
        "runs": 5, "evaluation_includes_record_load": True,
        "record_digest": hashlib.sha256(original_record).hexdigest(),
        "evaluation_digest": evaluation_digest, "dashboard_digest": pages["dashboard"],
        "summary_digest": pages["summary"], "gate_digest": fingerprint(gate), "gate_problems": len(gate),
        "schema_digest": schema_digest, "evaluation": evaluation_time, "render": render_time,
        "schema_validation": schema_time,
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts", help="skill scripts from the revision to measure")
    parser.add_argument("--fixture", type=Path, help="absolute directory to create once and reuse across revisions")
    parser.add_argument("--cases", type=positive, default=1000)
    parser.add_argument("--checkpoints", type=positive, default=50)
    parser.add_argument("--tables", type=positive, default=100)
    parser.add_argument("--samples", type=positive, default=5)
    args = parser.parse_args()
    if args.checkpoints > args.cases:
        parser.error("--checkpoints must not exceed --cases")
    if args.tables > 500:
        parser.error("--tables must not exceed the schema limit of 500")
    if args.fixture is not None and not args.fixture.is_absolute():
        parser.error("--fixture must be an absolute path")
    sys.path.insert(0, str(args.scripts.resolve()))
    context = (contextlib.nullcontext(str(args.fixture)) if args.fixture is not None else
               tempfile.TemporaryDirectory(prefix="feature-verify-scenarios-"))
    with context as directory:
        directory = Path(directory).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        state = directory / "state"
        state.mkdir(mode=0o700, exist_ok=True)
        previous_state = os.environ.get("FEATURE_VERIFY_STATE_DIR")
        os.environ["FEATURE_VERIFY_STATE_DIR"] = str(state)
        try:
            benchmark(directory, args)
        finally:
            if previous_state is None:
                os.environ.pop("FEATURE_VERIFY_STATE_DIR", None)
            else:
                os.environ["FEATURE_VERIFY_STATE_DIR"] = previous_state


if __name__ == "__main__":
    main()
