#!/usr/bin/env python3
"""Independent, CLI-only public-contract acceptance workflows.

Subject modules are never imported or inspected. Only documented CLI entry points
are executed. All mutation is confined to a fresh workflow fixture.
"""
from __future__ import annotations

import argparse
import copy
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback

ASSETS = Path(__file__).resolve().parent
ROOT = ASSETS.parent
PYTHON = sys.executable
COMMAND_TIMEOUT = 15
CASE_TIMEOUT = 90
TOTAL_TIMEOUT = 2400
SEED = 20261207
CASES = json.loads((ASSETS / "cases.json").read_text(encoding="utf-8"))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode("utf-8") + b"\n")


def strict_json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result
    def constant(value):
        raise ValueError("nonfinite number")
    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)


def tree_state(path: Path):
    found = {}
    if not path.exists() and not path.is_symlink():
        return {"entries": found, "sha256": sha(canonical(found))}
    def visit(p, rel):
        if p.is_symlink():
            found[rel] = {"type": "symlink", "target": os.readlink(p)}
        elif p.is_file():
            data = p.read_bytes()
            found[rel] = {"type": "file", "bytes": len(data), "sha256": sha(data)}
        elif p.is_dir():
            found[rel] = {"type": "directory"}
            for child in sorted(p.iterdir()):
                visit(child, f"{rel}/{child.name}" if rel else child.name)
        else:
            found[rel] = {"type": "other"}
    visit(path, "")
    return {"entries": found, "sha256": sha(canonical(found))}


def core_state(out):
    record = out / "verification.json"
    return {"record_sha256": sha(record.read_bytes()) if record.is_file() else None,
            "evidence": tree_state(out / "evidence")}


def controlled_result(event, accepted=(1, 2, 3)):
    text = event.get("stdout", "") + event.get("stderr", "")
    return (not event.get("timed_out", False)
            and event.get("returncode") in accepted
            and bool(text.strip()) and "Traceback (most recent call last)" not in text)


def successful_result(event):
    return (not event.get("timed_out", False) and event.get("returncode") == 0
            and "Traceback (most recent call last)" not in event.get("stdout", "") + event.get("stderr", ""))


def artifact_integrity(out, record):
    problems = []
    ids = []
    for artifact in record.get("artifacts", []):
        ids.append(artifact.get("id"))
        file = out / artifact.get("path", "missing")
        if not file.is_file() or file.is_symlink():
            problems.append(f"missing or nonregular {artifact.get('id')}")
            continue
        data = file.read_bytes()
        if sha(data) != artifact.get("sha256") or len(data) != artifact.get("bytes"):
            problems.append(f"digest or byte count {artifact.get('id')}")
    if len(set(ids)) != len(ids):
        problems.append("duplicate artifact ids")
    return not problems, problems


def capture_fact(out, previous, current, level="unit", expected_exit=0):
    errors = []
    old_runs = previous.get("runs", [])
    runs = current.get("runs", [])
    if len(runs) != len(old_runs) + 1:
        errors.append("one new run required")
    old_by_id = {r["id"]: r for r in old_runs}
    now_by_id = {r["id"]: r for r in runs}
    if any(now_by_id.get(k) != v for k, v in old_by_id.items()):
        errors.append("prior run changed")
    old_artifacts = {a["id"]: a for a in previous.get("artifacts", [])}
    now_artifacts = {a["id"]: a for a in current.get("artifacts", [])}
    if any(now_artifacts.get(k) != v for k, v in old_artifacts.items()):
        errors.append("prior artifact registration changed")
    if runs:
        last = runs[-1]
        if last.get("level") != level or last.get("exit_code") != expected_exit or last.get("timed_out") is not False:
            errors.append("recorded execution outcome")
        if last.get("log") not in now_artifacts:
            errors.append("recorded log missing")
        elif now_artifacts[last["log"]].get("run") != last.get("id"):
            errors.append("log run ownership")
    intact, more = artifact_integrity(out, current)
    errors += more
    return not errors and intact, errors


def gate_fact(event, record_bytes, expected=None, ok=None):
    errors = []
    try:
        report = strict_json(event["stdout"])
    except (ValueError, TypeError, KeyError) as exc:
        return False, [f"invalid gate JSON: {exc}"]
    if event.get("timed_out") or event.get("returncode") not in (0, 1):
        errors.append("controlled evaluable gate status")
    if not isinstance(report, dict) or report.get("format") != "feature-verify-gate/1":
        return False, errors + ["gate format"]
    if type(report.get("ok")) is not bool or (event["returncode"] == 0) != report.get("ok"):
        errors.append("exit and ok consistency")
    if report.get("record_sha256") != sha(record_bytes):
        errors.append("record digest binding")
    if ok is not None and report.get("ok") is not ok:
        errors.append("unexpected contract result")
    if expected is not None:
        by_id = {c.get("id"): c for c in report.get("criteria", []) if isinstance(c, dict)}
        for cid, verdict in expected.items():
            if by_id.get(cid, {}).get("effective") != verdict:
                errors.append(f"effective verdict {cid}")
    if "Traceback (most recent call last)" in event.get("stderr", ""):
        errors.append("reader traceback")
    return not errors, errors


def grade(checks):
    return 100 if checks and all(c.get("ok") is True for c in checks) else 0


class RequirementFailed(Exception):
    pass


class Workflow:
    def __init__(self, subject, fixture, case):
        self.subject = Path(subject).resolve()
        self.fixture = Path(fixture).resolve()
        self.case = case
        self.scripts = self.subject / "skills" / "feature-verify" / "scripts"
        self.repo = self.fixture / "checkout"
        self.out = self.fixture / ("保存 レポート" if case == "W02" else "report")
        self.marker = self.fixture / "child-starts.jsonl"
        self.logs = self.fixture / "logs"
        self.checks = []
        self.events = []
        self.target_started = False
        self.counter = 0
        self.env = dict(os.environ)
        self.env.update({"PYTHONDONTWRITEBYTECODE": "1", "FEATURE_VERIFY_STATE_DIR": str(ROOT / "runtime/state"),
                         "TMPDIR": str(ROOT / "runtime/tmp"), "LC_ALL": "C.UTF-8",
                         "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00"})

    def check(self, name, ok, detail=None, fatal=False):
        entry = {"name": name, "ok": bool(ok)}
        if detail is not None:
            entry["detail"] = detail
        self.checks.append(entry)
        if fatal and not ok:
            raise RequirementFailed(name)
        return bool(ok)

    def fixture_command(self, args):
        result = subprocess.run(args, cwd=self.fixture, env=self.env, capture_output=True, timeout=COMMAND_TIMEOUT)
        self.counter += 1
        prefix = f"{self.counter:03d}-fixture"
        (self.logs / f"{prefix}.stdout").write_bytes(result.stdout)
        (self.logs / f"{prefix}.stderr").write_bytes(result.stderr)
        self.events.append({"step": prefix, "type": "fixture", "argv": list(map(str,args)), "returncode": result.returncode,
                            "stdout_file": f"logs/{prefix}.stdout", "stderr_file": f"logs/{prefix}.stderr"})
        if result.returncode:
            raise RuntimeError(f"fixture command failed: {args[0]}")
        return result.stdout.decode("utf-8").strip()

    def setup(self):
        self.fixture.mkdir(parents=True, exist_ok=False)
        self.logs.mkdir()
        self.repo.mkdir()
        (self.repo / "app").mkdir()
        (self.repo / ".gitignore").write_text("out/\n", encoding="utf-8")
        shutil.copyfile(ASSETS / "probe.py", self.repo / "probe.py")
        (self.repo / "app/value.py").write_text("VALUE = 0\n", encoding="utf-8")
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "fixture base")
        self.base = self.git("rev-parse", "HEAD")
        (self.repo / "app/value.py").write_text("VALUE = 1\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "fixture feature")
        self.head = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return self.fixture_command(["git", "-C", str(self.repo), "-c", "user.name=Acceptance fixture",
                                     "-c", "user.email=fixture@example.invalid", *args])

    def command(self, script, args, name=None):
        self.counter += 1
        prefix = f"{self.counter:03d}-{name or script.removesuffix('.py')}"
        argv = [PYTHON, str(self.scripts / script), *map(str, args)]
        before = tree_state(self.out)
        started = time.monotonic()
        self.target_started = True
        proc = subprocess.Popen(argv, cwd=self.subject, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        timed_out = False
        try:
            stdout, stderr = proc.communicate(timeout=COMMAND_TIMEOUT)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(proc.pid, signal.SIGKILL)
            stdout, stderr = proc.communicate()
        elapsed = time.monotonic() - started
        (self.logs / f"{prefix}.stdout").write_bytes(stdout)
        (self.logs / f"{prefix}.stderr").write_bytes(stderr)
        event = {"step": prefix, "type": "subject", "argv": argv, "returncode": proc.returncode,
                 "timed_out": timed_out, "elapsed_s": elapsed,
                 "stdout": stdout.decode("utf-8", "replace"), "stderr": stderr.decode("utf-8", "replace"),
                 "stdout_file": f"logs/{prefix}.stdout", "stderr_file": f"logs/{prefix}.stderr",
                 "before": before, "after": tree_state(self.out)}
        self.events.append(event)
        write_json(self.logs / f"{prefix}.event.json", event)
        return event

    def init(self, lang="en", previous=None, out=None):
        if out is not None:
            self.out = out
        feature = "値の保存" if lang == "ja" else "Stored value"
        args = ["init", self.out, "--feature", feature, "--repo", self.repo, "--head", self.head,
                "--base", self.base, "--profile", "auto", "--lang", lang, "--assessor", "fixture reviewer"]
        if previous:
            args += ["--previous", previous]
        result = self.command("record.py", args)
        self.check("initialization succeeds", successful_result(result), result["returncode"], fatal=True)
        self.read_record()

    def read_record(self):
        try:
            record = strict_json((self.out / "verification.json").read_text(encoding="utf-8"))
        except Exception as exc:
            self.check("fixture record remains readable", False, str(exc), fatal=True)
        return record

    def write_record(self, record, allow_nan=False):
        (self.out / "verification.json").write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=allow_nan) + "\n", encoding="utf-8")

    def merge(self, value, dry=False):
        path = self.fixture / "fragments" / f"fragment-{self.counter:03d}.json"
        write_json(path, value)
        args = ["merge", self.out, path]
        if dry:
            args.append("--dry-run")
        return self.command("record.py", args, "merge-preview" if dry else "merge")

    def accept_merge(self, value):
        result = self.merge(value)
        self.check("valid fragment saves", successful_result(result), result["returncode"], fatal=True)
        return result

    def plan(self, lang="en", levels=None, expected=None):
        cid = {"id": "AC-001", "statement": "保存値を利用できる" if lang == "ja" else "The stored value is available",
               "source": "Acceptance fixture request", "levels": levels or ["unit"], "verdict": "Unverified",
               "rationale": "必要な証拠を確認中" if lang == "ja" else "Evidence is still being collected"}
        if expected is not None:
            cid["expected"] = expected
        self.accept_merge({"criteria": [cid], "limitations": ["AC-001: Evidence is still being collected"],
                           "decisions": ["The fixture requester asks for a lighter check scoped to the logic change."]})

    def marker_count(self):
        return len(self.marker.read_text(encoding="utf-8").splitlines()) if self.marker.exists() else 0

    def capture(self, mode="pass", level="unit", collect=False, outputs=None, cwd=None, label="head", extra=()):
        args = [self.out, "--level", level, "--label", label, "--timeout", "5"]
        if level in ("unit", "e2e"):
            args += ["--junit", "out/junit.xml"]
        for output in outputs or []:
            args += ["--output", output]
        if collect:
            args += ["--collect", "out/media"]
        if cwd:
            args += ["--cwd", cwd]
        args += list(extra)
        args += ["--", PYTHON, "probe.py", mode, self.marker]
        return self.command("run_capture.py", args, f"capture-{level}-{mode}")

    def good_capture(self, **kwargs):
        before = self.read_record()
        start_count = self.marker_count()
        result = self.capture(**kwargs)
        self.check("valid capture exits successfully", successful_result(result), result["returncode"], fatal=True)
        self.check("command starts once", self.marker_count() == start_count + 1)
        after = self.read_record()
        ok, problems = capture_fact(self.out, before, after, level=kwargs.get("level", "unit"), expected_exit=0)
        self.check("successful execution and all evidence saved", ok, problems, fatal=True)
        return after["runs"][-1]

    def snapshot_history(self):
        record = self.read_record()
        return {"runs": copy.deepcopy(record["runs"]), "artifacts": copy.deepcopy(record["artifacts"]),
                "hashes": {a["path"]: sha((self.out / a["path"]).read_bytes()) for a in record["artifacts"]}}

    def preserve(self, history):
        record = self.read_record()
        runs = {r["id"]: r for r in record["runs"]}
        artifacts = {a["id"]: a for a in record["artifacts"]}
        self.check("existing runs retain all fields", all(runs.get(r["id"]) == r for r in history["runs"]))
        self.check("existing artifact registrations retained", all(artifacts.get(a["id"]) == a for a in history["artifacts"]))
        self.check("original evidence bytes preserved", all((self.out / p).is_file() and sha((self.out / p).read_bytes()) == digest
                                                          for p, digest in history["hashes"].items()))

    def render(self, lang=None):
        result = self.command("render.py", [self.out])
        self.check("render succeeds", successful_result(result), result["returncode"], fatal=True)
        for name in ("dashboard.html", "summary.html", "test-specification.html", "test-report.html"):
            self.check(f"{name} generated", (self.out / name).is_file())
        if lang:
            text = (self.out / "summary.html").read_text(encoding="utf-8")
            self.check("report uses selected language", f'lang="{lang}"' in text or f"lang='{lang}'" in text)
        return result

    def gate(self, expected=None, ok=None):
        result = self.command("contract_check.py", [self.out, "--json"])
        valid, detail = gate_fact(result, (self.out / "verification.json").read_bytes(), expected, ok)
        self.check("gate result is a consistent bound contract judgment", valid, detail, fatal=True)
        return strict_json(result["stdout"])

    def invalid_readers(self, include_progress=False):
        before = core_state(self.out)
        specs = [("render.py", [self.out], (2,)), ("contract_check.py", [self.out, "--json"], (2,))]
        if include_progress:
            specs.append(("progress.py", [self.out], (1, 2)))
        for script, args, codes in specs:
            result = self.command(script, args)
            self.check(f"{script} rejects malformed record cleanly", controlled_result(result, codes), result["returncode"])
            self.check(f"{script} preserves malformed input and evidence", core_state(self.out) == before)

    def refuse_fragment(self, value, dry=False):
        before = core_state(self.out)
        result = self.merge(value, dry=dry)
        self.check("malformed or forbidden fragment is controlled refusal", controlled_result(result, (1, 2)), result["returncode"])
        self.check("refusal preserves record and evidence", core_state(self.out) == before)

    def block(self, path):
        backup = self.fixture / "storage-backups" / f"backup-{self.counter:03d}-{path.name}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() or path.is_symlink():
            shutil.move(str(path), str(backup))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("preexisting storage obstacle; retain until repaired\n", encoding="utf-8")
        return backup if backup.exists() else None

    def unblock(self, path, backup):
        path.unlink()
        if backup:
            shutil.move(str(backup), str(path))
        else:
            path.mkdir()

    def preflight_refusal(self, **kwargs):
        before = core_state(self.out)
        start_count = self.marker_count()
        result = self.capture(**kwargs)
        self.check("known storage failure is a controlled refusal", controlled_result(result), result["returncode"])
        self.check("blocked command never starts", self.marker_count() == start_count)
        self.check("preflight refusal leaves original record and evidence intact", core_state(self.out) == before)

    def case_W01(self):
        self.init("en"); self.plan()
        self.good_capture()
        record = self.read_record()
        record["runs"][0].pop("environment", None)
        self.write_record(record)
        old = self.snapshot_history()
        self.accept_merge({"decisions": ["Archived evidence retained; a reader added this decision."]})
        self.preserve(old); self.render("en"); self.gate({"AC-001": "Unverified"}, ok=True)

    def case_W02(self):
        self.init("ja"); self.plan("ja")
        self.good_capture(collect=True)
        record = self.read_record()
        record["runs"][0].pop("environment", None)
        record["artifacts"][0]["use_case"] = "UC-002"
        self.write_record(record)
        old = self.snapshot_history()
        self.accept_merge({"next_steps": ["確認内容を利用者と相談する"], "decisions": ["既存の実行結果を保存する"]})
        self.preserve(old); self.render("ja"); self.gate({"AC-001": "Unverified"}, ok=True)
        self.check("Japanese append survives serialization", "既存の実行結果を保存する" in self.read_record()["decisions"])

    def case_W03(self):
        self.init(); self.plan()
        before = self.read_record(); failed = self.capture(mode="fail")
        self.check("failed command is recorded without traceback", controlled_result(failed, (0, 1, 3)), failed["returncode"])
        ok, detail = capture_fact(self.out, before, self.read_record(), expected_exit=1)
        self.check("old failure is recorded", ok, detail, fatal=True)
        rid = self.read_record()["runs"][-1]["id"]
        self.accept_merge({"criteria": [{"id": "AC-001", "checks": [{"run": rid, "test": "fixture_suite::assert_saved_payload", "level": "unit"}],
                                          "verdict": "Failed", "rationale": "The saved attempt failed"}],
                           "limitations": ["AC-001: The old attempt failed and is retained"]})
        old_out = self.out; old_state = tree_state(old_out); old_bytes = (old_out / "verification.json").read_bytes()
        self.init(previous=old_out, out=self.fixture / "replacement")
        new = self.read_record(); previous = new.get("meta", {}).get("previous", {})
        self.check("previous digest pinned", previous.get("sha256") == sha(old_bytes))
        self.check("previous failure verdict pinned", previous.get("verdicts", {}).get("AC-001") == "Failed")
        self.check("new record owns no old evidence", new.get("runs") == [] and new.get("artifacts") == [])
        self.plan(); self.render(); self.gate({"AC-001": "Unverified"}, ok=True)
        self.check("old report and evidence unchanged", tree_state(old_out) == old_state)

    def case_W04(self):
        self.init(); self.plan(); self.good_capture(); old = self.snapshot_history()
        fragment = {"criteria": [{"id": "AC-002", "statement": "The saved value is readable", "source": "Acceptance fixture request",
                                   "levels": ["unit"], "verdict": "Unverified", "rationale": "A separate check is pending"}],
                    "limitations": ["AC-002: A separate check is pending"], "decisions": ["A second requirement was reviewed"],
                    "next_steps": ["Collect the second check"]}
        before = tree_state(self.out)
        result = self.merge(fragment, dry=True)
        self.check("valid preview succeeds", successful_result(result), fatal=True)
        self.check("preview writes no output", tree_state(self.out) == before)
        self.accept_merge(fragment); self.accept_merge(fragment)
        record = self.read_record()
        self.check("append is distinct and idempotent", record["decisions"].count("A second requirement was reviewed") == 1
                   and record["next_steps"].count("Collect the second check") == 1 and len(record["criteria"]) == 2)
        self.preserve(old); self.render(); self.gate({"AC-001": "Unverified", "AC-002": "Unverified"}, ok=True)

    def case_W05(self):
        self.init(); self.plan(); self.good_capture(); old = self.snapshot_history()
        bad = {"decisions": ["This valid field must not be partially applied"],
               "criteria": [{"id": "AC-001", "checks": {"run": "RUN-001"}}]}
        self.refuse_fragment(bad, dry=True); self.refuse_fragment(bad)
        self.check("valid sibling field was not applied", bad["decisions"][0] not in self.read_record()["decisions"])
        self.accept_merge({"decisions": bad["decisions"], "criteria": [{"id": "AC-001", "checks": []}]})
        self.preserve(old); self.render(); self.gate()

    def case_W06(self):
        self.init(); self.plan(); self.good_capture()
        original = (self.out / "verification.json").read_bytes(); old = self.snapshot_history()
        text = re.sub(r'("schema_version"\s*:\s*1)', r'\1, "schema_version": 1', original.decode("utf-8"), count=1)
        self.check("fixture introduces duplicate keys", text != original.decode("utf-8"), fatal=True)
        (self.out / "verification.json").write_text(text, encoding="utf-8")
        self.invalid_readers(include_progress=True)
        self.refuse_fragment({"decisions": ["Should wait until the input is fixed"]})
        self.preflight_refusal()
        (self.out / "verification.json").write_bytes(original)
        self.good_capture(); self.preserve(old); self.render(); self.gate()

    def case_W07(self):
        self.init(); self.plan(); self.good_capture(); original = self.read_record(); old = self.snapshot_history()
        for value in (float("inf"), 10 ** 400):
            bad = copy.deepcopy(original); bad["runs"][0]["duration_s"] = value
            self.write_record(bad, allow_nan=True); self.invalid_readers()
        self.write_record(original)
        self.accept_merge({"decisions": ["The exact historical duration was restored"]})
        self.preserve(old); self.render(); self.gate()

    def case_W08(self):
        self.init(); self.plan(); self.good_capture(); original = self.read_record(); old = self.snapshot_history()
        bad = copy.deepcopy(original); bad["runs"][0]["environment"] = {"ports": []}
        self.write_record(bad); self.invalid_readers(include_progress=True)
        self.refuse_fragment({"next_steps": ["Preserve the archive while fixing metadata"]})
        self.write_record(original)
        self.check("runtime paths already removed", all(not Path(original["runs"][0]["environment"][k]).exists()
                                                        for k in ("runtime_dir", "browser_profile_dir")))
        self.accept_merge({"decisions": ["Temporary runtime paths need not exist in an archive"]})
        self.preserve(old); self.render(); self.gate()

    def case_W09(self):
        self.init(); self.plan(); self.good_capture(collect=True); original = self.read_record(); old = self.snapshot_history()
        bad = copy.deepcopy(original)
        image = next(a for a in bad["artifacts"] if a["kind"] == "screenshot")
        self.check("fixture screenshot has paired dimensions", "width" in image and "height" in image, fatal=True)
        image["use_case"] = []; image.pop("height")
        self.write_record(bad); self.invalid_readers()
        image["use_case"] = "UC-001"
        self.write_record(bad); self.invalid_readers()
        self.write_record(original)
        self.accept_merge({"decisions": ["All related metadata was restored before reading"]})
        self.preserve(old); self.render(); self.gate()

    def case_W10(self):
        self.init(); self.plan(levels=["unit", "output"], expected={"output": "The value is present", "before:output": "The value is absent"})
        bad = {"criteria": [{"id": "AC-001", "observations": [{"artifact": "ART-999", "level": "output",
                "expected": "The value is present", "observed": "The value is present", "matches": "true", "reviewer": "reader"}]}],
               "decisions": ["An absent citation stays explicitly missing"]}
        self.refuse_fragment(bad, dry=True); self.refuse_fragment(bad)
        bad["criteria"][0]["observations"][0]["matches"] = True
        self.accept_merge(bad); self.render(); report = self.gate({"AC-001": "Unverified"})
        self.check("unknown citation never becomes verified", report["criteria"][0]["effective"] != "Verified")

    def case_W11(self):
        self.init(); self.plan()
        bad = {"runs": [{"id": "RUN-999", "level": "unit", "label": "head", "exit_code": 0}],
               "decisions": ["This review note is accepted only without a forged run"]}
        self.refuse_fragment(bad)
        self.accept_merge({"decisions": bad["decisions"]})
        self.good_capture(); self.render(); self.gate()
        self.check("only captured run registered", len(self.read_record()["runs"]) == 1 and self.read_record()["runs"][0]["id"] != "RUN-999")

    def case_W12(self):
        expected = {"output": "The value is present", "before:output": "The value is absent"}
        self.init(); self.plan(levels=["unit", "output"], expected=expected)
        self.refuse_fragment({"criteria": [{"id": "AC-001", "levels": ["output"], "expected": {"output": "A different target"}}],
                              "next_steps": ["This instruction must not be partially saved"]})
        self.accept_merge({"criteria": [{"id": "AC-001", "levels": ["unit", "output", "visual"],
                           "expected": {**expected, "visual": "A value is shown", "before:visual": "No value is shown"}}],
                           "next_steps": ["Collect an additional image comparison"]})
        record = self.read_record(); criterion = record["criteria"][0]
        self.check("planned expectations retained and levels grow", criterion["expected"]["output"] == expected["output"]
                   and set(criterion["levels"]) == {"unit", "output", "visual"})
        self.render(); self.gate()

    def case_W13(self):
        self.init(); self.plan(); path = self.out / "evidence/log"; backup = self.block(path)
        self.preflight_refusal(); self.unblock(path, backup)
        self.good_capture(); self.render(); self.gate()

    def case_W14(self):
        self.init(); self.plan(); before = self.read_record(); result = self.capture(mode="fail")
        self.check("failing test capture is controlled", controlled_result(result, (0, 1, 3)))
        ok, detail = capture_fact(self.out, before, self.read_record(), expected_exit=1)
        self.check("failure and evidence are recorded", ok, detail, fatal=True)
        old = self.snapshot_history(); path = self.out / "evidence/junit"; backup = self.block(path)
        self.preflight_refusal(); self.unblock(path, backup)
        passing = self.good_capture(); self.preserve(old)
        self.accept_merge({"criteria": [{"id": "AC-001", "checks": [{"run": passing["id"], "test": "fixture_suite::assert_saved_payload", "level": "unit"}],
                           "verdict": "Failed", "rationale": "A previous head attempt failed"}],
                           "limitations": ["AC-001: A previous head attempt failed"]})
        self.render(); report = self.gate({"AC-001": "Failed"})
        self.check("uncited earlier failure remains computed", report["criteria"][0]["computed"] == "Failed")

    def case_W15(self):
        self.init(); self.plan(); self.good_capture(); old = self.snapshot_history()
        path = self.out / "evidence/output"; backup = self.block(path)
        options = {"level": "output", "outputs": ["out/value.json", "out/second.json"]}
        self.preflight_refusal(**options); self.unblock(path, backup)
        run = self.good_capture(**options); self.preserve(old)
        selected = [a for a in self.read_record()["artifacts"] if a.get("run") == run["id"] and a.get("kind") == "output"]
        self.check("both requested outputs captured", len(selected) == 2)
        self.render(); self.gate()

    def case_W16(self):
        self.init(); self.plan()
        output = self.out / "evidence/output"; output_backup = self.block(output)
        video = self.out / "evidence/video"; video_backup = self.block(video)
        video_bytes = video.read_bytes()
        self.good_capture(); old = self.snapshot_history()
        self.check("unused obstacles left intact", video.read_bytes() == video_bytes and output.is_file())
        self.preflight_refusal(level="output", outputs=["out/value.json"])
        self.unblock(output, output_backup)
        self.good_capture(level="output", outputs=["out/value.json"])
        self.check("still-unused video destination remains untouched", video.is_file() and video.read_bytes() == video_bytes)
        self.preserve(old)
        self.unblock(video, video_backup)
        self.render(); self.gate()

    def case_W17(self):
        self.init(); self.plan()
        # Existing ignored source files make both selected media kinds knowable before launch.
        media = self.repo / "out/media"; media.mkdir(parents=True)
        (media / "screen.png").write_bytes(bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6390abb0f90f00035c01d2752aab940000000049454e44ae426082"))
        (media / "recording.webm").write_bytes(b"\x1a\x45\xdf\xa3fixture-video")
        image = self.out / "evidence/screenshot"; image_backup = self.block(image)
        video = self.out / "evidence/video"; video_backup = self.block(video)
        self.preflight_refusal(collect=True)
        self.unblock(image, image_backup); self.preflight_refusal(collect=True)
        self.unblock(video, video_backup); run = self.good_capture(collect=True)
        kinds = {a["kind"] for a in self.read_record()["artifacts"] if a.get("run") == run["id"]}
        self.check("both media routes registered after repair", {"screenshot", "video"} <= kinds)
        self.render(); self.gate()

    def case_W18(self):
        self.init(); self.plan()
        orphan = self.out / "evidence/log/ART-001-capture.log.txt"; orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_bytes(b"prior interrupted capture, never overwrite\n"); original = orphan.read_bytes()
        self.good_capture(); first = self.snapshot_history(); self.good_capture()
        self.preserve(first)
        self.check("orphan evidence remains byte exact", orphan.read_bytes() == original)
        self.check("new registrations avoid orphan id", "ART-001" not in {a["id"] for a in self.read_record()["artifacts"]})
        self.render(); self.gate()

    def case_W19(self):
        self.init(); self.plan(); before = self.read_record(); result = self.capture(mode="missing")
        self.check("missing JUnit capture is controlled unusable", controlled_result(result, (3,)), result["returncode"])
        ok, detail = capture_fact(self.out, before, self.read_record(), expected_exit=0)
        self.check("unusable execution and its log saved", ok, detail, fatal=True)
        old = self.snapshot_history(); passing = self.good_capture(); self.preserve(old)
        self.accept_merge({"criteria": [{"id": "AC-001", "checks": [{"run": passing["id"], "test": "fixture_suite::assert_saved_payload", "level": "unit"}],
                           "verdict": "Unverified", "rationale": "An earlier attempt has incomplete results"}],
                           "limitations": ["AC-001: An earlier attempt has incomplete results"]})
        self.render(); report = self.gate({"AC-001": "Unverified"})
        self.check("later success does not erase unusable head attempt", report["criteria"][0]["computed"] != "Verified"
                   and report["criteria"][0]["levels"]["unit"]["status"] != "ok")

    def case_W20(self):
        self.init(); self.plan(); path = self.out / ".progress"; backup = self.block(path)
        self.good_capture(); history = self.snapshot_history()
        self.accept_merge({"decisions": ["The optional progress location is unavailable"]})
        self.render(); self.gate({"AC-001": "Unverified"}, ok=True); self.preserve(history)
        self.unblock(path, backup)
        self.good_capture(); self.render(); self.gate({"AC-001": "Unverified"}, ok=True)

    def case_W21(self):
        self.init(); self.plan(); path = self.out / "progress.html"
        if path.exists():
            path.unlink()
        path.mkdir(); (path / "retained.txt").write_text("preexisting obstruction", encoding="utf-8")
        self.accept_merge({"next_steps": ["Regenerate the optional progress view when storage is available"]})
        self.good_capture(); self.render(); self.gate({"AC-001": "Unverified"}, ok=True)
        self.check("progress obstruction does not hide committed run", len(self.read_record()["runs"]) == 1)
        shutil.rmtree(path)
        result = self.command("progress.py", [self.out]); self.check("progress recovers independently", successful_result(result))
        self.check("recovered progress page exists", path.is_file())

    def case_W22(self):
        self.init(); self.plan(); self.good_capture(); old = self.snapshot_history()
        diagnostic = self.out / ".progress"; diagnostic.mkdir(exist_ok=True)
        (diagnostic / "abandoned.json").write_text('{"run": [', encoding="utf-8")
        (diagnostic / "scalar.json").write_text('42', encoding="utf-8")
        (diagnostic / "wrong-shape.json").write_text('{"started": [], "duration_s": {"bad":true}}', encoding="utf-8")
        result = self.command("progress.py", [self.out]); self.check("corrupt optional diagnostics are tolerated", successful_result(result))
        self.render(); self.gate({"AC-001": "Unverified"}, ok=True)
        self.good_capture(); self.preserve(old); self.render(); self.gate({"AC-001": "Unverified"}, ok=True)

    def case_W23(self):
        self.init(); self.plan(); self.good_capture(); old = self.snapshot_history()
        fragments = []
        for number in (1, 2):
            path = self.fixture / f"competing-{number}.json"
            write_json(path, {"decisions": [f"Concurrent reader {number} decision"], "next_steps": [f"Concurrent reader {number} follow-up"]})
            fragments.append(path)
        before = tree_state(self.out); active = []
        with (self.out / ".verification.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for number, path in enumerate(fragments, 1):
                self.counter += 1; prefix = f"{self.counter:03d}-competing-merge-{number}"
                argv = [PYTHON, str(self.scripts / "record.py"), "merge", str(self.out), str(path)]
                proc = subprocess.Popen(argv, cwd=self.subject, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
                active.append((proc, prefix, argv, time.monotonic()))
            time.sleep(0.05)
            fcntl.flock(lock, fcntl.LOCK_UN)
        for proc, prefix, argv, started in active:
            timed_out = False
            try:
                stdout, stderr = proc.communicate(timeout=COMMAND_TIMEOUT)
            except subprocess.TimeoutExpired:
                timed_out = True; os.killpg(proc.pid, signal.SIGKILL); stdout, stderr = proc.communicate()
            (self.logs / f"{prefix}.stdout").write_bytes(stdout); (self.logs / f"{prefix}.stderr").write_bytes(stderr)
            event = {"step": prefix, "type": "subject", "argv": argv, "returncode": proc.returncode,
                     "timed_out": timed_out, "elapsed_s": time.monotonic() - started,
                     "stdout": stdout.decode("utf-8", "replace"), "stderr": stderr.decode("utf-8", "replace"),
                     "stdout_file": f"logs/{prefix}.stdout", "stderr_file": f"logs/{prefix}.stderr",
                     "before": before, "after": tree_state(self.out)}
            self.events.append(event); write_json(self.logs / f"{prefix}.event.json", event)
            self.check("competing append succeeds", successful_result(event), event["returncode"])
        record = self.read_record()
        self.check("both transactions retain all unique append entries", all(f"Concurrent reader {i} decision" in record["decisions"]
                   and f"Concurrent reader {i} follow-up" in record["next_steps"] for i in (1, 2)))
        self.preserve(old); self.render(); self.gate({"AC-001": "Unverified"}, ok=True)

    def case_W24(self):
        self.init(); self.plan(); self.render(); first = self.gate({"AC-001": "Unverified"}, ok=True)
        self.check("contract ok is not a verified feature", first["ok"] is True and first["verdicts"].get("Verified", 0) == 0)
        head_run = self.good_capture(mode="auto")
        base_tree = self.fixture / "base-worktree"; self.git("worktree", "add", "-q", "--detach", str(base_tree), self.base)
        before = self.read_record(); result = self.capture(mode="auto", label="base", cwd=base_tree)
        self.check("base counterexample capture is controlled", controlled_result(result, (0, 1, 3)))
        ok, detail = capture_fact(self.out, before, self.read_record(), expected_exit=1)
        self.check("base result saved", ok, detail, fatal=True)
        self.render(); self.gate({"AC-001": "Unverified"}, ok=True)
        self.accept_merge({"criteria": [{"id": "AC-001", "checks": [{"run": head_run["id"], "test": "fixture_suite::assert_saved_payload", "level": "unit", "proof": True}],
                           "verdict": "Verified", "rationale": "The planned check passed and failed at base"}]})
        self.render(); final = self.gate({"AC-001": "Verified"}, ok=True)
        self.check("declared evidence yields computed Verified", final["criteria"][0]["computed"] == "Verified")

    def execute(self):
        start = time.monotonic(); error = None; harness_start_error = False
        try:
            self.setup()
            getattr(self, f"case_{self.case}")()
        except RequirementFailed as exc:
            error = str(exc)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            harness_start_error = not self.target_started
            self.check("workflow completes all required operations", False, error)
            self.fixture.mkdir(parents=True, exist_ok=True)
            (self.fixture / "harness-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        result = {"case": self.case, "score": grade(self.checks), "checks": self.checks, "events": self.events,
                  "elapsed_s": time.monotonic() - start, "error": error, "harness_start_error": harness_start_error,
                  "target_started": self.target_started, "final_state": tree_state(self.out),
                  "child_start_count": self.marker_count()}
        write_json(self.fixture / "result.json", result)
        return result


def calibrate():
    destination = ROOT / "calibration"
    destination.mkdir(exist_ok=True)
    samples = []
    def record(name, result, expected):
        samples.append({"name": name, "observed": bool(result), "expected": bool(expected), "ok": bool(result) is bool(expected)})
    ok_result = {"returncode": 0, "stdout": "saved\n", "stderr": "", "timed_out": False}
    refuse = {"returncode": 2, "stdout": "", "stderr": "unreadable record: invalid type\n", "timed_out": False}
    record("successful CLI accepted", successful_result(ok_result), True)
    record("structured refusal accepted", controlled_result(refuse), True)
    record("successful exit cannot count as refusal", controlled_result(ok_result), False)
    record("traceback refusal rejected", controlled_result({**refuse, "stderr": "Traceback (most recent call last)\nTypeError"}), False)
    record("timeout never counts as success", successful_result({**ok_result, "timed_out": True}), False)
    fixture = destination / "correct"
    fixture.mkdir(exist_ok=True)
    (fixture / "evidence/log").mkdir(parents=True, exist_ok=True)
    log = fixture / "evidence/log/ART-001.log"; log.write_bytes(b"synthetic preserved failure\n")
    old = {"runs": [{"id": "RUN-001", "level": "unit", "exit_code": 1, "timed_out": False, "log": "ART-001"}],
           "artifacts": [{"id": "ART-001", "kind": "log", "path": "evidence/log/ART-001.log", "sha256": sha(log.read_bytes()),
                          "bytes": log.stat().st_size, "run": "RUN-001"}]}
    current = copy.deepcopy(old)
    current["runs"].append({"id": "RUN-002", "level": "unit", "exit_code": 0, "timed_out": False, "log": "ART-002"})
    newlog = fixture / "evidence/log/ART-002.log"; newlog.write_bytes(b"synthetic later success\n")
    current["artifacts"].append({"id": "ART-002", "kind": "log", "path": "evidence/log/ART-002.log", "sha256": sha(newlog.read_bytes()),
                                  "bytes": newlog.stat().st_size, "run": "RUN-002"})
    write_json(fixture / "verification.json", current)
    record("capture preserves historical failure", capture_fact(fixture, old, current)[0], True)
    wrong = copy.deepcopy(current); wrong["runs"] = wrong["runs"][1:]
    write_json(destination / "incorrect-erased-run.json", wrong)
    record("erased failure rejected", capture_fact(fixture, old, wrong)[0], False)
    wrong = copy.deepcopy(current); wrong["runs"][0]["exit_code"] = 0
    write_json(destination / "incorrect-rewritten-failure.json", wrong)
    record("rewritten failure rejected", capture_fact(fixture, old, wrong)[0], False)
    wrong = copy.deepcopy(current); wrong["artifacts"][1]["run"] = "RUN-001"
    write_json(destination / "incorrect-ownership.json", wrong)
    record("foreign log ownership rejected", capture_fact(fixture, old, wrong)[0], False)
    log.write_bytes(b"tampered historical log\n")
    record("changed evidence rejected", capture_fact(fixture, old, current)[0], False)
    log.write_bytes(b"synthetic preserved failure\n")
    body = (fixture / "verification.json").read_bytes()
    gate = {"format": "feature-verify-gate/1", "ok": True, "record_sha256": sha(body), "violations": [],
            "criteria": [{"id": "AC-001", "effective": "Unverified", "computed": "Unverified", "declared": "Unverified"}],
            "verdicts": {"Unverified": 1}}
    event = {**ok_result, "stdout": json.dumps(gate)}
    write_json(destination / "correct-gate.json", gate)
    record("contract ok with Unverified accepted", gate_fact(event, body, {"AC-001": "Unverified"}, True)[0], True)
    record("contract ok not promoted to Verified", gate_fact(event, body, {"AC-001": "Verified"}, True)[0], False)
    bad_gate = copy.deepcopy(gate); bad_gate["record_sha256"] = "0" * 64
    write_json(destination / "incorrect-gate-digest.json", bad_gate)
    record("wrong gate digest rejected", gate_fact({**event, "stdout": json.dumps(bad_gate)}, body)[0], False)
    record("wrong gate exit status rejected", gate_fact({**event, "returncode": 1}, body)[0], False)
    record("nonfinite JSON rejected", _rejects(' {"x": Infinity}'), True)
    record("duplicate JSON rejected", _rejects('{"x":1,"x":1}'), True)
    for case in CASES:
        good = [{"name": "a", "ok": True}, {"name": "b", "ok": True}]
        record(f"{case['id']} complete checks score 100", grade(good) == 100, True)
        for i in range(2):
            bad = copy.deepcopy(good); bad[i]["ok"] = False
            record(f"{case['id']} missing required check {i} scores 0", grade(bad) == 0, True)
    result = {"format": "workflow-calibration/1", "samples": samples, "all_passed": all(s["ok"] for s in samples),
              "method": "Artificial CLI outputs and saved record/evidence artifacts; no subject executed."}
    write_json(destination / "calibration.json", result)
    return result


def _rejects(text):
    try:
        strict_json(text)
    except ValueError:
        return True
    return False


def freeze():
    calibration = calibrate()
    if not calibration["all_passed"]:
        raise SystemExit("calibration failed")
    order = [{"condition": condition, "repetition": repeat, "case": c["id"]}
             for condition in ("A", "B") for repeat in range(1, 4) for c in CASES]
    random.Random(SEED).shuffle(order)
    write_json(ASSETS / "order.json", {"seed": SEED, "jobs": order})
    budget = {"per_command_timeout_s": COMMAND_TIMEOUT, "per_case_timeout_s": CASE_TIMEOUT,
              "total_budget_s": TOTAL_TIMEOUT, "cases": 24, "conditions": 2, "repetitions": 3, "jobs": len(order),
              "order_seed": SEED, "execution": "sequential independent case subprocesses; only W23 intentionally overlaps two append commands",
              "retry": "Only a pre-subject harness-start error may be retried once; retain original logs. Subject failures/timeouts score zero.",
              "python": "3.12.16", "git": "2.56.1", "environment": {"PYTHONDONTWRITEBYTECODE": "1",
                "FEATURE_VERIFY_STATE_DIR": str(ROOT / "runtime/state"), "TMPDIR": str(ROOT / "runtime/tmp")},
              "scope": "CLI acceptance only; no LLM sessions, model-performance measurement, or context-consumption measurement"}
    write_json(ASSETS / "budget.json", budget)
    files = {}
    for path in sorted(ASSETS.glob("*")):
        if path.is_file():
            files[str(path.relative_to(ROOT))] = sha(path.read_bytes())
    for path in sorted((ROOT / "calibration").rglob("*")):
        if path.is_file():
            files[str(path.relative_to(ROOT))] = sha(path.read_bytes())
    manifest = {"format": "workflow-freeze/1", "files": files, "assets_sha256": sha(canonical(files)),
                "public_spec_sha256": {str(p.relative_to(ROOT.parent / "baseline-snapshot")): sha(p.read_bytes())
                    for p in [ROOT.parent / "baseline-snapshot/README.md", ROOT.parent / "baseline-snapshot/skills/feature-verify/SKILL.md",
                              ROOT.parent / "baseline-snapshot/skills/feature-verify/reference/record-schema.md"]},
                "calibration_passed": True, "comparison_started": False}
    write_json(ROOT / "freeze.json", manifest)
    return manifest


def verify_freeze():
    frozen = strict_json((ROOT / "freeze.json").read_text(encoding="utf-8"))
    actual = {name: sha((ROOT / name).read_bytes()) for name in frozen["files"]}
    if actual != frozen["files"] or sha(canonical(actual)) != frozen["assets_sha256"]:
        raise RuntimeError("frozen evaluation assets changed")
    return frozen


def run_suite(subject_a, subject_b):
    frozen = verify_freeze()
    directory = ROOT / "trials"
    directory.mkdir(exist_ok=False)
    subjects = {"A": str(Path(subject_a).resolve()), "B": str(Path(subject_b).resolve())}
    write_json(ROOT / "routing.json", subjects)
    order = strict_json((ASSETS / "order.json").read_text(encoding="utf-8"))["jobs"]
    started = time.monotonic(); results = []
    for index, job in enumerate(order, 1):
        key = f"{index:03d}-{job['condition']}-r{job['repetition']}-{job['case']}"
        attempts = []
        if time.monotonic() - started >= TOTAL_TIMEOUT:
            results.append({**job, "job": index, "score": 0, "error": "fixed overall budget exhausted", "attempts": []})
            continue
        for attempt in (1, 2):
            fixture = directory / f"{key}-attempt{attempt}"
            command = [PYTHON, str(ASSETS / "harness.py"), "worker", "--subject", subjects[job["condition"]],
                       "--fixture", str(fixture), "--case", job["case"]]
            env = dict(os.environ); env["PYTHONDONTWRITEBYTECODE"] = "1"
            t0 = time.monotonic()
            proc = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
            timed_out = False
            try:
                stdout, stderr = proc.communicate(timeout=CASE_TIMEOUT)
            except subprocess.TimeoutExpired:
                timed_out = True; os.killpg(proc.pid, signal.SIGKILL); stdout, stderr = proc.communicate()
            (directory / f"{key}-attempt{attempt}.stdout").write_bytes(stdout)
            (directory / f"{key}-attempt{attempt}.stderr").write_bytes(stderr)
            if (fixture / "result.json").is_file():
                result = strict_json((fixture / "result.json").read_text(encoding="utf-8"))
            else:
                result = {"score": 0, "error": "worker timeout" if timed_out else "worker produced no result",
                          "harness_start_error": False, "target_started": True}
            attempts.append({"attempt": attempt, "fixture": str(fixture.relative_to(ROOT)), "worker_returncode": proc.returncode,
                             "timed_out": timed_out, "elapsed_s": time.monotonic() - t0, "score": result["score"],
                             "error": result.get("error"), "harness_start_error": result.get("harness_start_error", False)})
            if not result.get("harness_start_error") or attempt == 2:
                break
        results.append({**job, "job": index, "score": result["score"], "error": result.get("error"), "attempts": attempts})
        write_json(ROOT / "running-results.json", {"assets_sha256": frozen["assets_sha256"], "jobs": results})
        print(json.dumps({"completed": index, "total": len(order), "condition": job["condition"],
                          "repetition": job["repetition"], "case": job["case"], "score": result["score"]}), flush=True)
    summary = {"format": "workflow-anonymous-results/1", "assets_sha256": frozen["assets_sha256"], "seed": SEED,
               "jobs": results, "elapsed_s": time.monotonic() - started, "conditions": {}}
    for condition in ("A", "B"):
        entries = [e for e in results if e["condition"] == condition]
        summary["conditions"][condition] = {"trials": len(entries), "mean_score": sum(e["score"] for e in entries) / len(entries),
            "passes": sum(e["score"] == 100 for e in entries), "repetitions": {
                str(r): {"mean_score": sum(e["score"] for e in entries if e["repetition"] == r) / 24,
                         "passes": sum(e["score"] == 100 for e in entries if e["repetition"] == r)} for r in (1, 2, 3)}}
    write_json(ROOT / "anonymous-results.json", summary)
    lock = {"results_sha256": sha((ROOT / "anonymous-results.json").read_bytes()), "assets_sha256": frozen["assets_sha256"],
            "conditions": summary["conditions"], "unblinding_occurred": False}
    write_json(ROOT / "score-lock.json", lock)
    return lock


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("freeze"); sub.add_parser("calibrate")
    worker = sub.add_parser("worker"); worker.add_argument("--subject", required=True); worker.add_argument("--fixture", required=True)
    worker.add_argument("--case", choices=[c["id"] for c in CASES], required=True)
    run = sub.add_parser("run"); run.add_argument("--subject-a", required=True); run.add_argument("--subject-b", required=True)
    args = parser.parse_args()
    if args.action == "freeze":
        result = freeze(); print(json.dumps({"assets_sha256": result["assets_sha256"], "calibration_passed": result["calibration_passed"]}))
    elif args.action == "calibrate":
        result = calibrate(); print(json.dumps({"all_passed": result["all_passed"], "samples": len(result["samples"])}))
    elif args.action == "worker":
        result = Workflow(args.subject, args.fixture, args.case).execute()
        print(json.dumps({"case": result["case"], "score": result["score"], "error": result["error"]}))
    else:
        print(json.dumps(run_suite(args.subject_a, args.subject_b)))


if __name__ == "__main__":
    main()
