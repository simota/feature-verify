#!/usr/bin/env python3
"""Gate a feature-verify output directory before the chat summary.

    python3 contract_check.py OUT [--allow NAME ...] [--no-render] [--json]

Checks what can be checked mechanically, not whether the feature is good:

- the output set is verification.json, evidence/, dashboard.html and summary.html,
  with optional screen-transitions.html, test-specification.html, test-procedure.html,
  test-report.html, test-llm-instructions.md, progress.html and .progress/ (plus each
  --allow NAME); --no-render,
  for JUDGE, accepts missing or stale rendered pages and skips their stamp check
- every artifact is still the bytes that were captured (SHA-256)
- every criterion except a NotApplicable one names required levels including at
  least one automated level (unit, e2e or perf); every criterion carries a declared verdict, and that verdict is never stronger
  than the one computed from the evidence (vrecord.evaluate, where a run that
  is dirty, off the pinned head, timed out, tampered with, or whose exit code
  disagrees with its JUnit does not count); a computed Failed must be declared
  Failed; NotApplicable needs a rationale
- a non-Verified criterion (by its effective verdict), NotApplicable included,
  and a Verified one with unit or e2e checks but no `proof` check, is named in
  `limitations` or `decisions`
- a criterion requiring perf declares a budget; one requiring output cites a
  reviewed output observation after the change and one before it
- some observation reviews a screenshot (visual) and some a video keyframe (video), each from a
  clean head run or a manual capture at the pinned head, and each again before the change, from a
  base run or a manual capture at the pinned base: the output always shows the feature and what changed
- every criterion with unit or e2e tests cites one whose result is also recorded in a base run: the
  result before the change beside the result after it
- once one criterion records a `change`, every applicable one does; its effect does not contradict failing
  evidence, and a picture level cited on one side only needs `change.absent`
- before and after pictures with layouts were taken under the same conditions, unless the criterion is
  named in `limitations` or `decisions`
- all present rendered pages carry the SHA-256 stamp of the current verification.json
- the text summary.html shows a client (feature, statements, changes, picture observations) carries no local
  path, cited test name, run or artifact ID or assessor the record knows

`--json` prints one `feature-verify-gate/1` object instead of the lines, for CI or a reviewer's tooling:
`ok`, the `record_sha256` it judged, the feature and pins, the effective-verdict counts, each
criterion's declared, computed and effective verdict with every level's status and note, and the
`violations` as the lines would print them. The exit code is the same.

Exit codes: 0 ok, 1 lists each violation, 2 unreadable input.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from unicodedata import east_asian_width

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (AUTOMATED_LEVELS, CHECK_LEVELS, LOCK, MEDIA_LEVELS, PERF_LEVEL, RANK, RECORD,  # noqa: E402
                     STATES, RecordError, evaluate, load, locked, one_line, safe_artifact_path, use_case_shortfalls)
import diff_profile  # noqa: E402
from pairing import condition_gaps, one_sided_quotes, read_layout  # noqa: E402

PAGES = ("dashboard.html", "summary.html")   # both rendered by render.py, both stamped
FLOW_PAGE = "screen-transitions.html"       # optional for older output directories; stamped when present
TEST_DOCS = ("test-specification.html", "test-procedure.html", "test-report.html", "test-llm-instructions.md")  # testdocs.py; optional, stamped when present
PROGRESS = ("progress.html", ".progress")   # progress.py's page and its live markers: shown, never evidence
STAMP = re.compile(r'<meta name="feature-verify-source" content="sha256:([0-9a-f]{64})">')


def violations(out, allow, render, seen=None):
    """Every violation, as text. SEEN, when given, receives the `record`, its `evaluation` and the
    `sha256` of verification.json read under the same lock, for a report built beside the violations."""
    with locked(out, write=False):
        yield from violations_locked(Path(out), allow, render, seen)


def violations_locked(out, allow, render, seen=None):
    raw = (out / RECORD).read_bytes() if seen is not None else None
    record = load(out)
    pages = (*PAGES, FLOW_PAGE, *TEST_DOCS)
    expected = {RECORD, "evidence", *pages, *PROGRESS} | set(allow)
    optional = {FLOW_PAGE, *TEST_DOCS, *PROGRESS, *allow} | (set() if render else set(PAGES))
    present = {p.name for p in out.iterdir() if p.name != LOCK}
    for name in sorted(present - expected):
        yield f"unexpected output {name}; the output set is fixed (use --allow NAME if it was asked for)"
    for name in sorted(expected - present - optional):
        yield f"missing output {name}"

    for name in sorted(present & {RECORD, "evidence", *pages}):
        path = out / name
        if path.is_symlink() or not (path.is_dir() if name == "evidence" else path.is_file()):
            yield f"{name} has the wrong file type or is a symlink"

    evaluation, broken = evaluate(out, record)
    if seen is not None:
        seen.update(record=record, evaluation=evaluation, sha256=hashlib.sha256(raw).hexdigest())
    yield from record_violations(record, evaluation, broken, out=out)

    if render:
        digest = hashlib.sha256((out / RECORD).read_bytes()).hexdigest()
        for name in pages:
            if (out / name).is_file() and not (out / name).is_symlink():
                match = STAMP.search((out / name).read_text(encoding="utf-8", errors="replace"))
                if not match or match.group(1) != digest:
                    yield f"{name} was not rendered from the current verification.json; re-run render.py"


def record_violations(record, evaluation, broken, use_case_evaluation=None, out=None, schema_snapshots=None):
    """The violations the record itself carries, apart from the output set and the dashboard stamp;
    render.py shows them on the page it draws. SCHEMA_SNAPSHOTS may reuse the snapshots from
    this same evidence pass; they must not be carried across evaluations."""
    for problem in broken.values():
        yield problem

    profile = record["meta"].get("profile")
    requires = profile["requires"] if profile else diff_profile.requirements({"app"})
    if profile:
        repo = Path(record["meta"]["repo"])
        try:
            yield from diff_profile.problems(profile, *((repo, record["meta"]["base"], record["meta"]["head"])
                                                         if repo.is_dir() else ()))
        except RecordError as exc:
            yield f"the profile's files cannot be compared with git diff of the pinned base and head ({exc})"

    if record.get("use_cases") or record["meta"].get("require_use_cases"):
        plans = record.get("use_cases", [])
        if not plans:
            yield "no use-case plans recorded; plan the complete scenarios before capture"
        covered = {cid for plan in plans for cid in plan["criteria"]}
        for criterion in record["criteria"]:
            if evaluation[criterion["id"]]["computed"] != "NotApplicable" and criterion["id"] not in covered:
                yield f"{criterion['id']} is not covered by a planned use case"
        known = {plan["id"] for plan in plans}
        for run in record["runs"]:
            uid = run.get("scenario", {}).get("use_case")
            if uid and uid not in known:
                yield f"{run['id']} names unknown use case {uid}"
        cases = use_case_evaluation if use_case_evaluation is not None else {}
        if use_case_evaluation is None:
            for item in evaluation.values():
                cases.update(item.get("use_cases", {}))
        for plan in plans:
            uid = plan["id"]
            if uid not in cases:
                yield f"{uid} has no evaluated use-case evidence"
                continue
            for problem in cases[uid]["problems"]:
                yield f"{uid}: {problem}"
            from scenarios import flow_problems
            for problem in flow_problems(cases[uid]):
                yield f"{uid}: {problem}"
        if plans and all(plan["id"] in cases for plan in plans):
            from scenarios import before_after_problems, demo_problems
            yield from before_after_problems(None, record, cases, evaluation, broken)
            # EVALUATION and BROKEN are given, so the digest reads no file: no output directory is needed.
            yield from demo_problems(None, record, {plan["id"]: cases[plan["id"]] for plan in plans},
                                     evaluation, broken)

    if out is not None:
        # Schema snapshots are read from their files: an ER diagram needs both states of each database.
        from erd import snapshots
        found, problems = (snapshots(out, record, broken) if schema_snapshots is None else schema_snapshots)
        yield from problems
        if "schema" in requires and not any(len(states) == 2 for states in found.values()):
            yield ("no schema snapshot pair; the change modifies a database schema, so dump it at head and base "
                   "with an output probe (feature-verify-schema/1, reference/data-model.md)")
        databases = sorted({system["id"] for plan in record.get("use_cases", []) for system in plan["systems"]
                            if system["kind"] == "database"})
        for system in databases:
            if system not in found:
                yield (f"no schema snapshot of database {system}; dump its schema at head and base with an output "
                       "probe (feature-verify-schema/1) for the ER diagrams")

    if not record["criteria"]:
        yield "no acceptance criteria recorded"
    # An entry names the criteria it starts with (`AC-003 (Partial): …`, `AC-002, AC-004: …`): an ID
    # quoted later in an entry, as in issue text, does not tell a reader that criterion has a gap.
    leading, reasoned = set(), set()
    ident = r"AC-[0-9]+(?![0-9])"
    # A later ID may be emphasised like the first (`**[AC-002]**`, `` `AC-002` ``), but a parenthesis or
    # bracket before it must close right after it: in `AC-001 (AC-002 in the issue is another
    # ticket)` it is quoted text.
    later = (rf"[\s,、・/&〜~–-]*(?:and\s+)?[`*]*(?:\[[`*]*{ident}[`*]*\]|\([`*]*{ident}[`*]*\)|{ident})"
             rf"[\]`*)]*")
    for entry in record.get("limitations", []) + record.get("decisions", []):
        # A list bullet (-, *, •, +, ・, 1. or 1)) or emphasis may come first; IDs may be joined as lists or ranges (AC-001〜AC-003
        # names its two ends).
        head = re.match(rf"\s*(?:(?:[-*•+・]|[0-9]+[.)])\s*)?([\[`*(]*{ident}[\]`*)]*(?:{later})*)", entry)
        ids = re.findall(r"AC-[0-9]+", head.group(1)) if head else ()
        leading.update(ids)
        if re.search(r"\w", entry[head.end():] if head else ""):
            reasoned.update(ids)

    def named(cid):
        return cid in leading
    for c in record["criteria"]:
        cid, computed = c["id"], evaluation[c["id"]]["computed"]
        if not c.get("statement", "").strip():
            yield f"{cid} has no acceptance statement"
        declared = c.get("verdict")
        if declared is None:
            yield f"{cid} has no declared verdict"
            continue
        if declared == "NotApplicable" and not c.get("rationale"):
            yield f"{cid} is NotApplicable without a rationale"
        if computed == "NotApplicable":
            # Declaring a criterion out of scope is a decision a human should see, like any gap.
            if not named(cid):
                yield f"{cid} is NotApplicable; name it in limitations or decisions"
            continue
        tests = [check for check in c.get("checks", []) if check["level"] in AUTOMATED_LEVELS]
        if not set(CHECK_LEVELS) & set(c.get("levels", [])):
            yield f"{cid} requires no automated level; every criterion needs unit, e2e or perf evidence"
        elif tests and not any(evaluation[cid]["before"]):
            yield (f"{cid} has no before result; run its tests in a base run, the old code with the new tests "
                   "(reference/falsification.md), so the result before the change sits beside the one after it")
        if computed == "Failed" and declared != "Failed":
            yield f"{cid} declares {declared} but its evidence shows a failure"
        elif declared in RANK and RANK[declared] > RANK[computed]:
            reasons = "; ".join([f"{lvl}: {note}" for lvl, (status, note) in evaluation[cid]["levels"].items()
                                 if status != "ok"] + use_case_shortfalls(cid, evaluation[cid])) or "no required levels"
            yield f"{cid} declares {declared} but the evidence supports {computed} ({reasons})"
        # A test never shown to fail without the feature may pass for the wrong reason; Verified
        # without one is allowed only when a human can see that it was not falsified.
        # A perf level is its own before and after (base against head); it has no test to falsify.
        if (evaluation[cid]["effective"] == "Verified" and set(AUTOMATED_LEVELS) & set(c.get("levels", []))
                and not any(ch.get("proof") for ch in c.get("checks", [])) and cid not in reasoned):
            yield (f"{cid} is Verified without a falsified check; mark its key test proof "
                   "(reference/falsification.md) or name it in limitations with why")
        if PERF_LEVEL in c.get("levels", []) and not c.get("budget"):
            yield (f"{cid} requires perf but declares no budget; a new output directory with the budget merged "
                   "in PLAN (reference/perf.md)")
        if "output" in c.get("levels", []):
            reviewed = {o.get("state", "after") for o, (status, _) in
                        zip(c.get("observations", []), evaluation[cid]["observations"])
                        if o["level"] == "output" and status in ("ok", "failed")}
            for state in STATES:
                if state not in reviewed:
                    yield (f"{cid} has no reviewed {'' if state == 'after' else 'before '}output evidence; cite "
                           f"a file or console output an output run wrote at the pinned {'head' if state == 'after' else 'base'} "
                           "(reference/visual-evidence.md)")
        # A more cautious declared verdict is what the report counts, so it is named like any gap.
        if evaluation[cid]["effective"] != "Verified" and not named(cid):
            yield f"{cid} is {evaluation[cid]['effective']}; name it in limitations or decisions"

    # The bundle always shows the feature, not only reports on it: some observation must review a
    # screenshot and some a video keyframe whose provenance holds (ok, or a mismatch it shows).
    # Each again before the change, so a reader sees what changed, not only the result.
    reviewed = {(o["level"], o.get("state", "after")) for c in record["criteria"]
                for o, (status, _) in zip(c.get("observations", []), evaluation[c["id"]]["observations"])
                if status in ("ok", "failed")}
    # A diff profile (reference/diff-profile.md) waives the screenshot or video its files do not need.
    waived = {"visual": "screenshot", "video": "video"}
    media = [level for level in MEDIA_LEVELS if waived[level] in requires]
    for level in media:
        if (level, "after") not in reviewed:
            yield (f"no reviewed {level} evidence; the output always includes a reviewed screenshot and a video "
                   "keyframe from a clean head run or a manual capture (reference/visual-evidence.md)")
    for level in media:
        if (level, "before") not in reviewed:
            yield (f"no reviewed before {level} evidence; the output always includes a screenshot and a video "
                   "keyframe of the app before the change, from a base run or artifact_capture.py --state before "
                   "at the pinned base (reference/visual-evidence.md)")

    yield from comparison_problems(record, evaluation, broken, out, named)
    yield from summary_leaks(record)


CHANGE_WIDTH = 100       # columns, a Japanese character takes two: longer text pushes the pictures off a phone's first screen


def comparison_problems(record, evaluation, broken, out, named):
    """What would make a reader misread the before/after comparison both reports open with: a change told for
    some criteria only, an effect its own evidence contradicts, one side neither captured nor said to be
    absent, a text said to have stayed that one side lacks, and pictures taken under different conditions. A criterion named in limitations or decisions
    has told the reader about its conditions. Records without `change` or layouts are not affected."""
    arts = {a["id"]: a for a in record["artifacts"]}
    layouts = {a["describes"]: a for a in record["artifacts"] if a.get("describes") and a["id"] not in broken}
    told = [c for c in record["criteria"] if c.get("change")]
    for c in record["criteria"]:
        cid, change, result = c["id"], c.get("change"), evaluation[c["id"]]
        if told and not change and result["computed"] != "NotApplicable":
            yield (f"{cid} has no change while {told[0]['id']} has one; merge its before, after, impact and effect, so the "
                   "report's list of changes is complete (reference/visual-evidence.md)")
        cited = {state: [o for o in c.get("observations", []) if o.get("state", "after") == state] for state in STATES}
        if change:
            for key in ("before", "after", "impact", "kept"):
                size = sum(2 if east_asian_width(x) in "WFA" else 1 for x in change.get(key, ""))
                if size > CHANGE_WIDTH:
                    yield (f"{cid} takes {size} columns to say change.{key}, more than {CHANGE_WIDTH}: keep the one fact a reader needs "
                           "first, the page lists the rest below it")
            wrong = result["effective"] == "Failed" or any(not o["matches"] for o in cited["after"])
            if wrong and change["effect"] in ("improved", "unchanged"):
                yield f"{cid} says its effect is {change['effect']} but its evidence after the change shows a failure; use worsened or mixed"
            for state in STATES:
                levels = {o["level"] for o in cited["before" if state == "after" else "after"]} - {o["level"] for o in cited[state]}
                for level in sorted(levels & set(MEDIA_LEVELS)):
                    if change.get("absent") != state:
                        yield (f"{cid} shows {level} evidence on one side only; capture the {state} side, or merge change.absent: "
                               f"{state} if it did not exist")
        if out is None or named(cid):
            continue
        for level in MEDIA_LEVELS:
            pair = []
            for state in STATES:
                # The pair the reports show: a mismatch first, as render.py's representative chooses.
                shown = min((o for o in cited[state] if o["level"] == level), key=lambda o: (o["matches"], o["artifact"] in broken), default=None)
                described = layouts.get(shown["artifact"]) if shown and shown["artifact"] in arts else None
                pair.append(read_layout(safe_artifact_path(Path(out), described["path"])) if described else None)
            if all(pair) and level == "visual" and change and "video" not in c["levels"]:      # a use case has more screens than this one
                for quote, state in one_sided_quotes(change.get("kept", ""), *pair):
                    yield f"{cid} says “{quote}” stayed, but only the {state} screenshot shows it; correct change.kept"
            gaps = condition_gaps(*pair) if all(pair) else ()
            if gaps:
                yield (f"{cid} compares {level} pictures taken under different conditions ("
                       + ", ".join(f"{name} {old} before, {new} after" for name, old, new in gaps)
                       + "); capture both alike, or name the criterion in limitations with why they differ")


ID_PATTERN = re.compile(r"\b(?:RUN|ART)-\d{3,}\b")


# summary_leaks searches every field for every known string. With at least LEAK_KNOWN known strings and
# LEAK_FIELDS fields, it first reads which LEAK_MARKS a field lacks; it stops after LEAK_FUTILE fields in
# a row that this narrows to nothing less than every known string. Below that, the search costs less.
LEAK_KNOWN = 64
LEAK_FIELDS = 256
LEAK_FUTILE = 4
LEAK_MARKS = ("::", "/", "\\", ".")


# macOS reaches /var, /tmp and /etc through /private: the record keeps the resolved spelling, while
# text written by hand usually has the short one, so each known path is searched in both.
PRIVATE_ALIASES = ("/var/", "/tmp/", "/etc/")


def path_spellings(path):
    """PATH and, under one of macOS's /private aliases, its other spelling."""
    for alias in PRIVATE_ALIASES:
        if path.startswith("/private" + alias):
            return (path, path[len("/private"):])
        if path.startswith(alias):
            return (path, "/private" + path)
    return (path,)


def leak_terms(record):
    """(string, what it is) for each string the record knows that summary.html must not show: the local
    paths (the repository, a run's working directory, a capture's source) in each spelling, cited test
    names and the assessor."""
    meta = record["meta"]
    paths = {meta.get("repo", "")} | {r.get("cwd", "") for r in record.get("runs", [])} \
        | {a.get("source", "") for a in record.get("artifacts", [])}
    paths = {spelling for p in paths for spelling in path_spellings(p)}
    known = [(p, "a local path") for p in sorted(paths) if len(p) > 1 and ("/" in p or "\\" in p)]
    known += [(c["test"], "a test name") for crit in record.get("criteria", []) for c in crit.get("checks", [])
              if c.get("test") and any(mark in c["test"] for mark in ("::", "/", "."))]
    if len(meta.get("assessor") or "") >= 4:
        known.append((meta["assessor"], "the assessor"))
    return known


def exposed(text, known):
    """What TEXT would show a client that the summary leaves out, from KNOWN (`leak_terms`) and the
    run and artifact ID pattern, each named once."""
    found = [what for value, what in known if value in text]
    if ID_PATTERN.search(text):
        found.append("a run or artifact ID")
    return list(dict.fromkeys(found))


def summary_leaks(record):
    """Free text that summary.html shows to a client (the feature, each statement and change, each picture
    observation's expected and observed text) must not carry what the summary leaves out: a local path
    the record knows (the repository, a run's working directory, a capture's source), a cited test, a
    run or artifact ID, or the assessor. Known strings only, so a plain word is never a violation."""
    meta = record["meta"]
    known = leak_terms(record)
    fields = [("meta", "feature", meta.get("feature", ""))]
    for c in record["criteria"]:
        fields.append((c["id"], "statement", c.get("statement", "")))
        fields += [(c["id"], f"change {key}", c["change"][key]) for key in ("before", "after", "impact", "kept") if key in c.get("change", {})]
        for obs in c.get("observations", []):
            if obs["level"] in MEDIA_LEVELS:
                fields += [(c["id"], "expected", obs.get("expected", "")), (c["id"], "observed", obs.get("observed", ""))]
    # A field that lacks a mark cannot contain a known string holding it: with many fields and known
    # strings, each field is searched only for those without its missing marks, in KNOWN's order.
    narrowing = len(known) >= LEAK_KNOWN and len(fields) >= LEAK_FIELDS
    by_absent, futile = {(False,) * len(LEAK_MARKS): known}, 0
    reported = set()
    for owner, field, text in fields:
        candidates = known
        if narrowing:
            absent = ("::" not in text, "/" not in text, "\\" not in text, "." not in text)
            candidates = by_absent.get(absent)
            if candidates is None:
                candidates = known
                for mark, missing in zip(LEAK_MARKS, absent):
                    if missing:
                        candidates = [entry for entry in candidates if mark not in entry[0]]
                by_absent[absent] = candidates
            futile = futile + 1 if len(candidates) == len(known) else 0
            narrowing = futile < LEAK_FUTILE
        for what in exposed(text, candidates):
            if (owner, field, what) not in reported:
                reported.add((owner, field, what))
                yield (f"summary.html would expose {what} in {owner} {field}; the client summary leaves out paths, "
                       f"test names, run and artifact IDs and the assessor, so reword the text in a new output directory")


def json_report(found, seen):
    """The gate's result for a machine: whether it passed, the record digest it judged, every violation
    and each criterion's declared, computed and effective verdict with its level statuses."""
    record, evaluation = seen["record"], seen["evaluation"]
    meta = record["meta"]
    criteria = []
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        criteria.append({"id": c["id"], "statement": c.get("statement", ""), "declared": c.get("verdict"),
                         "computed": result["computed"], "effective": result["effective"],
                         "levels": {level: {"status": status, "note": note}
                                    for level, (status, note) in result["levels"].items()}})
    tally = {}
    for item in criteria:
        tally[item["effective"]] = tally.get(item["effective"], 0) + 1
    return {"format": "feature-verify-gate/1", "ok": not found, "record_sha256": seen["sha256"],
            "feature": meta.get("feature", ""), "head": meta.get("head"), "base": meta.get("base"),
            "verdicts": tally, "criteria": criteria, "violations": [one_line(line) for line in found]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--allow", action="append", default=[])
    parser.add_argument("--no-render", action="store_true")
    parser.add_argument("--json", action="store_true",
                        help="print the result as one JSON object (feature-verify-gate/1) instead of lines")
    args = parser.parse_args(argv)
    seen = {}
    try:
        found = list(violations(args.out, args.allow, not args.no_render, seen))
    except (RecordError, OSError) as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    if args.json:
        # Escaped lone surrogates are supported by the record (e.g. POSIX names).
        # Keep them lossless without depending on stdout's encoding error policy.
        print(json.dumps(json_report(found, seen), ensure_ascii=True, indent=2))
        return 1 if found else 0
    for line in found:
        print(f"VIOLATION {one_line(line)}")
    if found:
        return 1
    print("contract ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
