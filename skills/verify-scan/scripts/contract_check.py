#!/usr/bin/env python3
"""Gate a verify-scan output directory before the chat summary.

    python3 contract_check.py OUT [--allow NAME ...] [--no-render]

Checks what can be checked mechanically, not whether the feature is good:

- the output set is exactly verification.json, evidence/ and dashboard.html
  (plus each --allow NAME); --no-render, for JUDGE, accepts a missing or
  stale dashboard.html and skips its stamp check
- every artifact is still the bytes that were captured (SHA-256)
- every head run cited as evidence is clean, at the pinned head, finished,
  wrote fresh JUnit, and its exit code agrees with its results
- every criterion names required levels including at least one automated level
  (unit or e2e), carries a declared verdict, and that verdict is never stronger
  than the one computed from the evidence (vrecord.evaluate); a computed
  Failed must be declared Failed; NotApplicable needs a rationale
- a non-Verified criterion is named in `limitations` or `decisions`
- dashboard.html carries the SHA-256 stamp of the current verification.json

Exit codes: 0 ok, 1 lists each violation, 2 unreadable input.
"""
import argparse
import hashlib
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import RANK, RECORD, RecordError, evaluate, load  # noqa: E402

STAMP = re.compile(r'<meta name="verify-scan-source" content="sha256:([0-9a-f]{64})">')


def violations(out, allow, render):
    out = Path(out)
    record = load(out)
    expected = {RECORD, "evidence", "dashboard.html"} | set(allow)
    optional = set(allow) | (set() if render else {"dashboard.html"})
    present = {p.name for p in out.iterdir() if not p.name.startswith(".")}
    for name in sorted(present - expected):
        yield f"unexpected output {name}; the output set is fixed (use --allow NAME if it was asked for)"
    for name in sorted(expected - present - optional):
        yield f"missing output {name}"

    evaluation, broken = evaluate(out, record)
    for problem in broken.values():
        yield problem

    runs = {r["id"]: r for r in record["runs"]}
    cited = {ch["run"] for c in record["criteria"] for ch in c.get("checks", [])}
    for run_id in sorted(cited & set(runs)):
        run = runs[run_id]
        if run.get("timed_out"):
            yield f"{run_id} timed out; its results are incomplete"
        if "junit" not in run:
            yield f"{run_id} has no JUnit results: {run.get('junit_problem', 'no --junit given')}"
            continue
        failing = run["junit"]["failures"] + run["junit"]["errors"]
        if run.get("label") == "head" and (run.get("exit_code") == 0) != (failing == 0):
            yield (f"{run_id} exit code {run.get('exit_code')} disagrees with its JUnit "
                   f"({failing} failing); the results file may not belong to this command")

    if not record["criteria"]:
        yield "no acceptance criteria recorded"
    named = " ".join(record.get("limitations", []) + record.get("decisions", []))
    for c in record["criteria"]:
        cid, computed = c["id"], evaluation[c["id"]]["computed"]
        declared = c.get("verdict")
        if declared is None:
            yield f"{cid} has no declared verdict"
            continue
        if declared == "NotApplicable":
            if not c.get("rationale"):
                yield f"{cid} is NotApplicable without a rationale"
            continue
        if not {"unit", "e2e"} & set(c.get("levels", [])):
            yield f"{cid} requires no automated level; every criterion needs unit or e2e evidence"
        if computed == "Failed" and declared != "Failed":
            yield f"{cid} declares {declared} but its evidence shows a failure"
        elif declared in RANK and RANK[declared] > RANK.get(computed, -1):
            reasons = "; ".join(f"{lvl}: {note}" for lvl, (status, note) in evaluation[cid]["levels"].items()
                                if status != "ok")
            yield f"{cid} declares {declared} but the evidence supports {computed} ({reasons})"
        if computed != "Verified" and cid not in named:
            yield f"{cid} is {computed}; name it in limitations or decisions"

    if render and (out / "dashboard.html").is_file():
        digest = hashlib.sha256((out / RECORD).read_bytes()).hexdigest()
        match = STAMP.search((out / "dashboard.html").read_text(encoding="utf-8", errors="replace"))
        if not match or match.group(1) != digest:
            yield "dashboard.html was not rendered from the current verification.json; re-run render.py"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--allow", action="append", default=[])
    parser.add_argument("--no-render", action="store_true")
    args = parser.parse_args(argv)
    try:
        found = list(violations(args.out, args.allow, not args.no_render))
    except RecordError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    for line in found:
        print(f"VIOLATION {line}")
    if found:
        return 1
    print("contract ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
