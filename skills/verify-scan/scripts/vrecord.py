"""Shared model for verification.json: storage, hashing, git pins and the
verdict computation that contract_check.py and render.py both use.

The computed verdict is the only verdict the report trusts. A criterion's
declared `verdict` may be more cautious than the computed one, never stronger.
"""
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

RECORD = "verification.json"
LOCK = ".verification.lock"
AUTOMATED_LEVELS = ("unit", "e2e")    # cited as checks of a test run
OBSERVED_LEVELS = ("visual", "video")  # cited as observations of an image
LEVELS = AUTOMATED_LEVELS + OBSERVED_LEVELS
VERDICTS = ("Verified", "Partial", "Unverified", "Failed", "NotApplicable")
RANK = {"Unverified": 0, "Partial": 1, "Verified": 2}
CRITERION_ID = re.compile(r"AC-\d{3}")
RUN_LABELS = ("head", "base", "mutant")
MEDIA_KINDS = ("screenshot", "video", "trace")
ARTIFACT_KINDS = MEDIA_KINDS + ("keyframe", "log", "junit", "other")
MIN_E2E_REPEATS = 2
FAILING = ("failed", "error")


class RecordError(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load(out):
    path = Path(out) / RECORD
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecordError(f"{path}: unreadable ({exc}); create it with `record.py init`", code=2)
    if record.get("schema_version") != 1:
        raise RecordError(f"{path}: schema_version must be 1", code=2)
    return record


def save(out, record):
    """Write atomically so a failed write never leaves a truncated record."""
    out = Path(out)
    fd, tmp = tempfile.mkstemp(dir=out, prefix=".verification.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(record, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, out / RECORD)


@contextlib.contextmanager
def locked(out):
    """Hold OUT's exclusive lock. Every writer loads, changes and saves the record inside it,
    so a capture and a merge running at the same time never overwrite each other."""
    with open(Path(out) / LOCK, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RecordError(f"git {' '.join(args)} failed in {repo}: {result.stderr.strip()}", code=2)
    return result.stdout.strip()


def git_commit(repo, ref="HEAD"):
    return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")


def git_dirty(repo, allow=()):
    """True when tracked files differ from the commit, or when a file that is neither tracked
    nor ignored exists: a new test or source file that is not committed yet. ALLOW lists
    untracked files a run uses on purpose (an e2e overlay config); ignored test output never counts."""
    if git(repo, "status", "--porcelain", "--untracked-files=no"):
        return True
    top = Path(git(repo, "rev-parse", "--show-toplevel"))
    allowed = {Path(p).resolve() for p in allow}
    untracked = git(repo, "ls-files", "-z", "--others", "--exclude-standard", "--full-name", "--", ":/")
    return any((top / name).resolve() not in allowed for name in untracked.split("\0") if name)


def next_id(prefix, items):
    taken = [int(i["id"].split("-")[1]) for i in items if i.get("id", "").startswith(prefix + "-")]
    return f"{prefix}-{max(taken, default=0) + 1:03d}"


def register_artifact(out, record, src, kind, **fields):
    """Copy SRC into OUT/evidence/<kind>/ and append its hashed artifact record."""
    if kind not in ARTIFACT_KINDS:
        raise RecordError(f"artifact kind {kind!r} is not one of {ARTIFACT_KINDS}")
    src = Path(src)
    if not src.is_file() or src.is_symlink():
        raise RecordError(f"{src}: not a regular file")
    art_id = next_id("ART", record["artifacts"])
    rel = Path("evidence") / kind / f"{art_id}-{src.name}"
    dest = Path(out) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    entry = {"id": art_id, "kind": kind, "path": rel.as_posix(), "sha256": sha256_file(dest),
             "bytes": dest.stat().st_size, "source": str(src), "captured": utc_now()}
    entry.update({k: v for k, v in fields.items() if v is not None})
    record["artifacts"].append(entry)
    return entry


# ---------------------------------------------------------------- evaluation

def case_matches(test, case):
    name, cls = case.get("name", ""), case.get("classname", "")
    return test in (name, f"{cls}::{name}", f"{cls}.{name}", f"{case.get('file', '')}::{name}")


def find_case(run, test):
    for case in (run.get("junit") or {}).get("cases", []):
        if case_matches(test, case):
            return case
    return None


def artifact_problems(out, record):
    """Every artifact must still be the bytes that were captured."""
    problems = {}
    root = Path(out).resolve()
    for art in record.get("artifacts", []):
        path = (root / art.get("path", "")).resolve()
        if root not in path.parents:
            problems[art["id"]] = f"{art['id']}: path {art.get('path')!r} leaves the output directory"
        elif not path.is_file():
            problems[art["id"]] = f"{art['id']}: {art['path']} is missing"
        elif sha256_file(path) != art.get("sha256"):
            problems[art["id"]] = f"{art['id']}: {art['path']} no longer matches its captured SHA-256"
    return problems


def run_problem(run, broken):
    """Why a clean head run's results cannot count, or None."""
    if run.get("timed_out"):
        return f"{run['id']} timed out; its results are incomplete"
    for key in ("log", "junit_artifact"):
        if run.get(key) in broken:
            return broken[run[key]]
    junit = run.get("junit")
    if junit and (run.get("exit_code") == 0) != (junit["failures"] + junit["errors"] == 0):
        return (f"{run['id']} exit code {run.get('exit_code')} disagrees with its JUnit; "
                "the results file may not belong to this command")
    return None


def _check_status(check, record, runs, broken):
    """Return (status, note) for one unit/e2e check."""
    meta = record["meta"]
    run = runs.get(check["run"])
    if run is None:
        return "missing", f"cites unknown run {check['run']}"
    if run.get("label") != "head" or run.get("commit") != meta["head"] or run.get("dirty"):
        return "weak", f"{run['id']} is not a clean run at the pinned head"
    if run.get("level") != check["level"]:
        return "weak", f"{run['id']} is a {run.get('level')} run, cited as {check['level']}"
    problem = run_problem(run, broken)
    if problem:
        return "weak", problem
    case = find_case(run, check["test"])
    if case is None:
        return "missing", f"{check['test']} is not in {run['id']}'s results"
    if case["status"] in FAILING:
        return "failed", f"{check['test']} {case['status']} in {run['id']}"
    if case["status"] != "passed":
        return "weak", f"{check['test']} was {case['status']} in {run['id']}; skipped is not a pass"
    head_runs = [r for r in runs.values() if r.get("label") == "head" and r.get("level") == check["level"]
                 and r.get("commit") == meta["head"] and not r.get("dirty")]
    statuses = [(r["id"], c["status"]) for r in head_runs for c in [find_case(r, check["test"])] if c]
    flaky = [rid for rid, status in statuses if status != "passed"]
    if flaky:
        return "failed", f"{check['test']} is flaky: not passed in {', '.join(flaky)}"
    unreadable = [r["id"] for r in head_runs if "junit" not in r and r.get("exit_code") != 0]
    if unreadable:
        return "weak", (f"{', '.join(unreadable)} ended unsuccessfully without readable JUnit; "
                        f"whether {check['test']} passed there is unknown")
    if check["level"] == "e2e" and len(statuses) < MIN_E2E_REPEATS:
        return "weak", f"{check['test']} passed in {len(statuses)} e2e run(s); {MIN_E2E_REPEATS} are required"
    if check.get("proof"):
        counter = [r for r in runs.values()
                   if (r.get("label") == "base" and r.get("commit") == meta.get("base"))
                   or (r.get("label") == "mutant" and r.get("commit") == meta["head"])]
        red = [r["id"] for r in counter for c in [find_case(r, check["test"])] if c and c["status"] in FAILING]
        if not red:
            return "weak", f"{check['test']} was never shown to fail without the feature (no failing base/mutant run)"
        return "ok", f"passed at head, failed in {', '.join(red)}"
    return "ok", f"passed in {', '.join(rid for rid, _ in statuses)}"


def _observation_status(obs, record, arts, broken):
    art = arts.get(obs["artifact"])
    if art is None:
        return "missing", f"cites unknown artifact {obs['artifact']}"
    if art["id"] in broken:
        return "weak", broken[art["id"]]
    if art.get("commit") != record["meta"]["head"]:
        return "weak", f"{art['id']} was not captured at the pinned head"
    if obs["level"] == "visual" and art["kind"] != "screenshot":
        return "weak", f"{art['id']} is a {art['kind']}; visual evidence is a screenshot"
    if obs["level"] == "video":
        source = arts.get(art.get("derived_from", ""))
        if art["kind"] != "keyframe" or not source or source["kind"] != "video":
            return "weak", f"{art['id']} is not a keyframe extracted from a captured video"
        if source["id"] in broken:
            return "weak", broken[source["id"]]
    if not obs["matches"]:
        return "failed", f"{art['id']}: observed {obs['observed']!r}, expected {obs['expected']!r}"
    return "ok", f"{art['id']} reviewed{' by ' + obs['reviewer'] if obs.get('reviewer') else ''}"


def evaluate(out, record):
    """Compute each criterion's level statuses and verdict from the evidence alone."""
    runs = {r["id"]: r for r in record.get("runs", [])}
    arts = {a["id"]: a for a in record.get("artifacts", [])}
    broken = artifact_problems(out, record)
    result = {}
    for c in record.get("criteria", []):
        levels = {}
        for level in c.get("levels", []):
            if level in AUTOMATED_LEVELS:
                items = [_check_status(ch, record, runs, broken) for ch in c.get("checks", []) if ch["level"] == level]
            else:
                items = [_observation_status(o, record, arts, broken)
                         for o in c.get("observations", []) if o["level"] == level]
            if not items:
                levels[level] = ("missing", "no evidence cited")
            elif any(s == "failed" for s, _ in items):
                levels[level] = next(i for i in items if i[0] == "failed")
            elif any(s == "ok" for s, _ in items):
                levels[level] = next(i for i in items if i[0] == "ok")
            else:
                levels[level] = items[0]
        # A declared NotApplicable stands for missing evidence, never for evidence of a failure.
        if any(s == "failed" for s, _ in levels.values()):
            computed = "Failed"
        elif c.get("verdict") == "NotApplicable":
            computed = "NotApplicable"
        elif levels and all(s == "ok" for s, _ in levels.values()):
            computed = "Verified"
        elif any(s == "ok" for s, _ in levels.values()):
            computed = "Partial"
        else:
            computed = "Unverified"
        result[c["id"]] = {"levels": levels, "computed": computed}
    return result, broken
