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
CRITERION_ID = re.compile(r"AC-[0-9]{3}")
RUN_LABELS = ("head", "base", "mutant")
COMMIT_KEYS = ("head", "base")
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


def json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def json_constant(value):
    raise ValueError(f"non-finite JSON number {value}")


def load(out):
    # Import lazily: validation uses this module's vocabulary and RecordError.
    from validation import validate_record
    path = Path(out) / RECORD
    try:
        if path.is_symlink():
            raise RecordError(f"{path}: the record must not be a symlink")
        record = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=json_object, parse_constant=json_constant)
        validate_record(record)
    except (OSError, ValueError, RecordError, RecursionError) as exc:
        raise RecordError(f"{path}: unreadable ({exc}); create it with `record.py init`", code=2) from exc
    return record


def atomic_write(path, content):
    """Replace a regular output atomically, removing temporary files on failure."""
    path = Path(path)
    if path.is_symlink():
        raise RecordError(f"{path}: output must not be a symlink", code=2)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".verification.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def save(out, record):
    from validation import validate_record
    validate_record(record)
    atomic_write(Path(out) / RECORD, json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


@contextlib.contextmanager
def locked(out):
    """Serialize cooperating readers/writers; missing directories are input errors."""
    path = Path(out) / LOCK
    try:
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            yield
    except OSError as exc:
        raise RecordError(f"{out}: cannot access record ({exc})", code=2) from exc


def git(repo, *args):
    try:
        result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    except OSError as exc:
        raise RecordError(f"cannot run git: {exc}", code=2) from exc
    if result.returncode != 0:
        raise RecordError(f"git {' '.join(args)} failed in {repo}: {result.stderr.strip()}", code=2)
    return result.stdout if "-z" in args else result.stdout.rstrip("\n")


def git_commit(repo, ref="HEAD"):
    return git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")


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


def safe_artifact_path(out, relative):
    """Resolve an evidence path without traversing symlinks below the output root."""
    from validation import artifact_path
    relative = artifact_path(relative)
    root = Path(out).resolve()
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise RecordError(f"{relative}: evidence paths must not contain symlinks")
    if root not in path.resolve().parents:
        raise RecordError(f"{relative}: path leaves the output directory")
    return path


def register_artifact(out, record, src, kind, **fields):
    """Copy a regular source exclusively; never follow or overwrite an evidence destination."""
    if kind not in ARTIFACT_KINDS:
        raise RecordError(f"artifact kind {kind!r} is not one of {ARTIFACT_KINDS}")
    if set(fields) & {"id", "kind", "path", "sha256", "bytes", "source", "captured"}:
        raise RecordError("capture metadata cannot replace artifact identity or integrity fields")
    src = Path(src)
    if not src.is_file() or src.is_symlink():
        raise RecordError(f"{src}: not a regular file")
    art_id = next_id("ART", record["artifacts"])
    rel = Path("evidence") / kind / f"{art_id}-{src.name}"
    dest = safe_artifact_path(out, rel.as_posix())
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with src.open("rb") as source, dest.open("xb") as target:
            shutil.copyfileobj(source, target)
    except OSError as exc:
        raise RecordError(f"{dest}: cannot register artifact ({exc})") from exc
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
    matches = [case for case in (run.get("junit") or {}).get("cases", []) if case_matches(test, case)]
    # A short name or duplicated retry/project result must never select an arbitrary pass.
    return matches[0] if len(matches) == 1 else None


def artifact_problems(out, record):
    """Every artifact must still be a regular file containing the captured bytes."""
    problems = {}
    for art in record.get("artifacts", []):
        try:
            path = safe_artifact_path(out, art["path"])
            if not path.is_file():
                raise RecordError(f"{art['path']} is missing")
            if sha256_file(path) != art["sha256"] or path.stat().st_size != art["bytes"]:
                raise RecordError(f"{art['path']} no longer matches its captured SHA-256 or byte count")
        except (RecordError, OSError, RuntimeError) as exc:
            problems[art["id"]] = f"{art['id']}: {exc}"
    return problems


def run_problem(run, broken):
    """Why any run (including a repeat or counterexample) cannot count."""
    if run.get("checkout_problem"):
        return f"{run['id']}: {run['checkout_problem']}"
    if run.get("timed_out"):
        return f"{run['id']} timed out; its results are incomplete"
    if "junit" not in run or run.get("junit_problem"):
        state = "ended unsuccessfully" if run.get("exit_code") != 0 else "ended"
        return f"{run['id']} {state} without readable JUnit; {run.get('junit_problem', 'no --junit given')}"
    if run.get("exit_code") is None or run["exit_code"] < 0:
        return f"{run['id']} did not finish with a normal exit code"
    for key in ("log", "junit_artifact"):
        if not run.get(key):
            return f"{run['id']} has no captured {key}"
        if run[key] in broken:
            return broken[run[key]]
    junit = run["junit"]
    if junit["tests"] == 0:
        return f"{run['id']} has no test cases"
    if (run["exit_code"] == 0) != (junit["failures"] + junit["errors"] == 0):
        return f"{run['id']} exit code {run['exit_code']} disagrees with its JUnit"
    return None


def run_evidence_problems(out, record, broken):
    """Bind parsed results to the exact hashed XML and artifacts owned by this run."""
    from junit import parse_junit
    arts = {art["id"]: art for art in record["artifacts"]}
    problems = {}
    for run in record["runs"]:
        problem = run_problem(run, broken)
        if problem:
            problems[run["id"]] = problem
            continue
        for key, kind in (("log", "log"), ("junit_artifact", "junit")):
            art = arts.get(run[key])
            if not art or art["kind"] != kind or art.get("run") != run["id"] or art.get("commit") != run["commit"]:
                problems[run["id"]] = f"{run['id']}: {key} does not identify its own captured {kind}"
                break
        if run["id"] in problems:
            continue
        try:
            captured = parse_junit(safe_artifact_path(out, arts[run["junit_artifact"]]["path"]))
            if captured != run["junit"]:
                problems[run["id"]] = f"{run['id']}: parsed results disagree with the captured JUnit XML"
        except (RecordError, OSError) as exc:
            problems[run["id"]] = f"{run['id']}: {exc}"
    return problems


def same_case(left, right):
    return (left.get("classname", ""), left["name"], left.get("file", "")) == (
        right.get("classname", ""), right["name"], right.get("file", ""))


def _check_status(check, record, runs, invalid):
    """Return (status, note) for one unit/e2e check."""
    meta = record["meta"]
    run = runs.get(check["run"])
    if run is None:
        return "missing", f"cites unknown run {check['run']}"
    if run.get("label") != "head" or run.get("commit") != meta["head"] or run.get("dirty"):
        return "weak", f"{run['id']} is not a clean run at the pinned head"
    if run.get("level") != check["level"]:
        return "weak", f"{run['id']} is a {run.get('level')} run, cited as {check['level']}"
    if run["id"] in invalid:
        return "weak", invalid[run["id"]]
    case = find_case(run, check["test"])
    if case is None:
        return "missing", f"{check['test']} is not uniquely identified in {run['id']}'s results"
    if case["status"] in FAILING:
        return "failed", f"{check['test']} {case['status']} in {run['id']}"
    if case["status"] != "passed":
        return "weak", f"{check['test']} was {case['status']} in {run['id']}; skipped is not a pass"
    head_runs = [r for r in runs.values() if r.get("label") == "head" and r.get("level") == check["level"]
                 and r.get("commit") == meta["head"] and not r.get("dirty")]
    ambiguous = [r["id"] for r in head_runs if r["id"] not in invalid
                 and sum(case_matches(check["test"], candidate) for candidate in r["junit"]["cases"]) > 1]
    statuses = [(r["id"], c["status"]) for r in head_runs if r["id"] not in invalid
                for c in [find_case(r, check["test"])] if c and same_case(case, c)]
    flaky = [rid for rid, status in statuses if status != "passed"]
    if flaky:
        return "failed", f"{check['test']} is flaky: not passed in {', '.join(flaky)}"
    if ambiguous:
        return "weak", f"{check['test']} is ambiguous in {', '.join(ambiguous)}; use a unique test identity"
    unusable = [invalid[r["id"]] for r in head_runs if r["id"] in invalid]
    if unusable:
        return "weak", "; ".join(unusable)
    if check["level"] == "e2e" and len(statuses) < MIN_E2E_REPEATS:
        return "weak", f"{check['test']} passed in {len(statuses)} e2e run(s); {MIN_E2E_REPEATS} are required"
    if check.get("proof"):
        counter = [r for r in runs.values()
                   if r.get("level") == check["level"] and r["id"] not in invalid
                   and ((r.get("label") == "base" and r.get("commit") == meta.get("base"))
                   or (r.get("label") == "mutant" and r.get("commit") == meta["head"]))]
        red = [r["id"] for r in counter for c in [find_case(r, check["test"])]
               if c and same_case(case, c) and c["status"] in FAILING]
        if not red:
            return "weak", f"{check['test']} was never shown to fail without the feature (no failing base/mutant run)"
        return "ok", f"passed at head, failed in {', '.join(red)}"
    return "ok", f"passed in {', '.join(rid for rid, _ in statuses)}"


def _observation_status(obs, record, arts, broken, runs, invalid):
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
    origin = source if obs["level"] == "video" else art
    if origin.get("commit") != record["meta"]["head"]:
        return "weak", f"{origin['id']} was not captured at the pinned head"
    if origin.get("run"):
        run = runs.get(origin["run"])
        if not run or run.get("label") != "head" or run.get("dirty") or run.get("commit") != record["meta"]["head"]:
            return "weak", f"{origin['id']} is not from a clean head run"
        if run["id"] in invalid:
            return "weak", invalid[run["id"]]
    elif not origin.get("manual"):
        return "weak", f"{origin['id']} has no captured run or manual provenance"
    if not obs["matches"]:
        return "failed", f"{art['id']}: observed {obs['observed']!r}, expected {obs['expected']!r}"
    return "ok", f"{art['id']} reviewed{' by ' + obs['reviewer'] if obs.get('reviewer') else ''}"


def evaluate(out, record):
    """Compute each criterion's level statuses and verdict from the evidence alone."""
    from validation import validate_record
    validate_record(record)
    runs = {r["id"]: r for r in record.get("runs", [])}
    arts = {a["id"]: a for a in record.get("artifacts", [])}
    broken = artifact_problems(out, record)
    invalid = run_evidence_problems(out, record, broken)
    result = {}
    for c in record.get("criteria", []):
        levels = {}
        for level in c.get("levels", []):
            if level in AUTOMATED_LEVELS:
                items = [_check_status(ch, record, runs, invalid) for ch in c.get("checks", []) if ch["level"] == level]
            else:
                items = [_observation_status(o, record, arts, broken, runs, invalid)
                         for o in c.get("observations", []) if o["level"] == level]
            if not items:
                levels[level] = ("missing", "no evidence cited")
            elif any(s == "failed" for s, _ in items):
                levels[level] = next(i for i in items if i[0] == "failed")
            elif any(s != "ok" for s, _ in items):
                levels[level] = next(i for i in items if i[0] != "ok")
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
