#!/usr/bin/env python3
"""Create verification.json and merge criteria fragments into it.

    python3 record.py init OUT --feature TEXT --repo REPO --head REF [--base REF] [--lang ja|en] [--assessor TEXT] [--previous OLD_OUT]
    python3 record.py merge OUT FRAGMENT [FRAGMENT ...]

`init` creates OUT (which must be absent or empty, and outside REPO's work
tree) and its verification.json, pinning `meta.head` (and `meta.base` when
given; it must be a different commit) to full commit SHAs resolved in REPO.
Pins come only from `init`; no fragment can change them.

A fragment is a JSON file written with the host's file-write tool (never a
shell heredoc or a generated script). It may hold:

- `criteria`: matched by `id` (AC-001...). A known criterion is updated key by
  key, a new one appended. Nested lists (`checks`, `observations`) replace the
  recorded list whole, so send the full list. `expected` ({"visual": text,
  "video": text, "before:visual": text, "before:video": text}) states what each
  image must show after the change and before it (an observation with
  `"state": "before"` repeats the `before:` text); it must be recorded in an
  earlier merge than any observation of that level, each observation's
  `expected` must repeat it verbatim, and it cannot change after it is first recorded.
  `budget` ({"wall_s": {"max_regression": 0.1, "limit": 30}, ...}) states what a
  perf level must stay within; it must be recorded before any perf run exists
  and cannot change after (reference/perf.md).
  Likewise `statement` and `source` cannot change and `levels` cannot shrink once
  recorded, and a cited check or observation whose evidence shows a failure
  cannot be removed or edited. Existing citations also stay while captured
  evidence is damaged or JUnit file identities cannot be established
- `meta`: merged key by key, except the pinned keys `head`, `base`, `repo`, `created`, `previous`
- `limitations`, `decisions`, `next_steps`: appended without duplicates

`runs` and `artifacts` are written only by run_capture.py, artifact_capture.py
and keyframes.py; a fragment that names them is refused. A fragment adds at
most five new criteria. One merge call writes all of its fragments or none, so
a refused call loses only the fragments passed with it.

Exit codes: 0 written, 1 fragment refused (reason on stderr), 2 unreadable input.
"""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (  # noqa: E402
    LOCK, PERF_LEVEL, RecordError, evaluate_all, failed_evidence, git, git_commit, load, locked, observation_key, one_line,
    parse_json, save, utc_now, wait_for_own_children,
)

from validation import (  # noqa: E402
    LIST_SECTIONS, list_value, require, string_list, validate_criterion, validate_meta, validate_record,
)

PINNED_META = {"head", "base", "repo", "created", "require_use_cases", "previous"}
MAX_NEW = 5


def previous_snapshot(previous, target, repo):
    """The earlier output directory this one replaces, pinned: its record's SHA-256, head and creation
    time and the effective verdict of each of its criteria as evaluated now. Shown on the dashboard as
    where this verification came from; it is never evidence for this one."""
    import hashlib
    from vrecord import evaluate
    source = previous.resolve()
    if source == target or target in source.parents or source in target.parents:
        raise RecordError(f"--previous {previous} must be another output directory, not this one or around it")
    if not (source / "verification.json").is_file() or (source / "verification.json").is_symlink():
        raise RecordError(f"--previous {previous} has no verification.json; name an earlier verify-scan output directory")
    with locked(source, write=False):
        raw = (source / "verification.json").read_bytes()
        earlier = load(source)
        if Path(earlier["meta"]["repo"]).resolve() != repo:
            raise RecordError(f"--previous {previous} verified another repository ({earlier['meta']['repo']})")
        evaluation, _ = evaluate(source, earlier)
    snapshot = {"path": str(source), "sha256": hashlib.sha256(raw).hexdigest(), "head": earlier["meta"]["head"],
                "verdicts": {cid: result["effective"] for cid, result in evaluation.items()}}
    if earlier["meta"].get("created"):
        snapshot["created"] = earlier["meta"]["created"]
    return snapshot


def init(args):
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        raise RecordError(f"{out} is not empty; every run starts in a new, empty output directory")
    repo = Path(args.repo).resolve()
    top = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
    target = out.resolve()
    # Compared by file identity, not spelling: on a case-insensitive file system (macOS)
    # /Users/x/App and /users/x/app/report name the same tree.
    if any(ancestor.exists() and os.path.samefile(ancestor, top) for ancestor in (target, *target.parents)):
        # Evidence inside the checkout would make runs dirty and lets the tests under review touch it.
        raise RecordError(f"{out} is inside the repository under test ({top}); use a directory outside it")
    meta = {
        "feature": args.feature,
        "repo": str(repo),
        "head": git_commit(repo, args.head),
        "lang": args.lang or "ja",
        "assessor": args.assessor or "",
        "created": utc_now(),
    }
    if args.base:
        meta["base"] = git_commit(repo, args.base)
        if meta["base"] == meta["head"]:
            raise RecordError(f"--base {args.base} is the head commit; a base run must lack the feature "
                              "(pass the commit before the feature, such as the merge base with the target branch)")
    if getattr(args, "require_use_cases", False):
        meta["require_use_cases"] = True
    if getattr(args, "previous", None):
        meta["previous"] = previous_snapshot(Path(args.previous), target, repo)
    record = {"schema_version": 1, "meta": meta, "criteria": [], "runs": [], "artifacts": [],
              "limitations": [], "decisions": [], "next_steps": []}
    # Refused before anything is created: a lock or evidence/ left behind would make OUT not empty.
    validate_record(record)
    out.mkdir(parents=True, exist_ok=True)
    with locked(out):
        if any(path.name != LOCK for path in out.iterdir()):
            raise RecordError(f"{out} is not empty; another initializer may have written it")
        (out / "evidence").mkdir()
        save(out, record)
    print(one_line(f"created {out / 'verification.json'} head={meta['head'][:12]}"
                   + (f" base={meta['base'][:12]}" if "base" in meta else "")))
    if not args.lang:
        print("note: no --lang given; the report will be in Japanese (pass --lang en for English)", file=sys.stderr)


def check_expected_first(c, prior, earlier):
    """Freeze PLAN text, including across deletion/replacement of observations."""
    current = (prior or {}).get("expected", {})
    # Merged level by level: a fragment adds expectations, it never has to repeat earlier ones.
    proposed = {**current, **c.get("expected", {})}
    if "expected" in c:
        c["expected"] = proposed
    for level, text in current.items():
        if proposed.get(level) != text:
            raise RecordError(f"{c['id']}: expected[{level}] is recorded and cannot change or be removed")
    for obs in c.get("observations", []):
        key = observation_key(obs)
        if key not in earlier or proposed.get(key) != earlier[key]:
            raise RecordError(f"{c['id']}: merge expected[{key}] in PLAN, before opening any image, "
                              "then the observations in a later merge")
        if obs["expected"] != earlier[key]:
            raise RecordError(f"{c['id']}: an observation's expected must repeat expected[{key}] verbatim")


def check_budget_first(c, prior, runs):
    """A budget is set before anything is timed, like an expectation before any image is opened:
    one chosen after seeing the numbers would fit them."""
    if "budget" not in c:
        return
    if prior and "budget" in prior:
        if c["budget"] != prior["budget"]:
            raise RecordError(f"{c['id']}: budget is recorded and cannot change")
        return
    if any(run["level"] == PERF_LEVEL for run in runs):
        raise RecordError(f"{c['id']}: merge the budget in PLAN, before the first perf run; this output "
                          "directory already has one, so start over in a new one")


def citation(item):
    """A check or observation with its defaults spelled out: `"state": "after"` and `"proof": false`
    cite the same evidence as leaving them out, so re-sending one is not an edit."""
    if "artifact" in item:
        return {**item, "state": item.get("state", "after")}
    return {**item, "proof": bool(item.get("proof"))}


def cites(items, item):
    return citation(item) in [citation(i) for i in items]


def check_scope_kept(c, prior, failed, broken=(), unbound=()):
    """What a criterion requires cannot be narrowed once recorded, and evidence of a failure
    cannot be dropped or rewritten: either would turn a computed Failed or Partial into Verified."""
    if not prior:
        return
    for key in ("statement", "source"):
        if key in prior and key in c and c[key] != prior[key]:
            raise RecordError(f"{c['id']}: {key} is recorded and cannot change; "
                              "correct a criterion in a new output directory")
    dropped = set(prior.get("levels", [])) - set(c.get("levels", prior.get("levels", [])))
    if dropped:
        raise RecordError(f"{c['id']}: levels {sorted(dropped)} are recorded and cannot be removed")
    for item in failed:
        section = "checks" if "run" in item else "observations"
        if section in c and not cites(c[section], item):
            cited = item.get("test") or item.get("artifact") or item["run"]
            raise RecordError(f"{c['id']}: {cited} shows a failure and stays cited; declare Failed instead")
    # A missing or changed artifact makes a previously failing item weak, not exonerated. Until
    # integrity is restored, keep all existing citations: their verdict may depend on another
    # run's log/JUnit or a keyframe's source video, not only the file named by the citation.
    # Unbound JUnit paths can likewise hide which test a recorded failure belongs to.
    if broken or unbound:
        for section in ("checks", "observations"):
            if section in c and any(not cites(c[section], item) for item in prior.get(section, [])):
                reason = ("captured evidence is missing or modified" if broken
                          else "captured JUnit file identities cannot be established")
                raise RecordError(f"{c['id']}: {section} cannot be removed or edited while {reason}; "
                                  "restore it before changing existing citations")


def merge(args):
    out = Path(args.out)
    with locked(out):
        record = merge_locked(out, args.fragments)
    print(one_line(f"merged {len(args.fragments)} fragment(s) into {out / 'verification.json'}"))
    # A typo in a cited ID is merged (a later capture may still record it) but said at once,
    # not first at the gate.
    runs = {run["id"] for run in record["runs"]}
    arts = {art["id"] for art in record["artifacts"]}
    for c in record["criteria"]:
        for check in c.get("checks", []):
            if check["run"] not in runs:
                print(f"warning: {c['id']} cites {check['run']}, which is not a recorded run", file=sys.stderr)
        for obs in c.get("observations", []):
            if obs["artifact"] not in arts:
                print(f"warning: {c['id']} cites {obs['artifact']}, which is not a recorded artifact", file=sys.stderr)


def merge_locked(out, fragments):
    from scenarios import exact_equal, validate_use_case
    record = load(out)
    earlier = {c["id"]: dict(c.get("expected", {})) for c in record["criteria"]}
    unbound = {}
    evaluation, broken, _ = evaluate_all(out, record, unbound)
    failed = failed_evidence(out, record, evaluation)
    for path in fragments:
        try:
            fragment = parse_json(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError) as exc:
            raise RecordError(f"{path}: unreadable fragment ({exc})", code=2)
        if not isinstance(fragment, dict):
            raise RecordError(f"{path}: a fragment is a JSON object")
        owned = {"runs", "artifacts", "schema_version"} & set(fragment)
        if owned:
            raise RecordError(f"{path}: {sorted(owned)} are written only by the capture scripts")
        unknown = set(fragment) - {"meta", "criteria", "use_cases", *LIST_SECTIONS}
        if unknown:
            raise RecordError(f"{path}: unknown top-level keys {sorted(unknown)}")
        meta = fragment.get("meta", {})
        validate_meta(meta, partial=True)
        criteria = fragment.get("criteria", [])
        list_value(criteria, "fragment.criteria")
        for criterion in criteria:
            validate_criterion(criterion, partial=True)
        require(len({c["id"] for c in criteria}) == len(criteria), "fragment: duplicate criterion IDs")
        use_cases = fragment.get("use_cases", [])
        list_value(use_cases, "fragment.use_cases")
        for use_case in use_cases:
            validate_use_case(use_case)
        require(len({p["id"] for p in use_cases}) == len(use_cases), "fragment: duplicate use-case IDs")
        for section in LIST_SECTIONS:
            string_list(fragment.get(section, []), section)
        if PINNED_META & set(meta):
            raise RecordError(f"{path}: meta keys {sorted(PINNED_META & set(meta))} are pinned by `record.py init`")
        # Who the assessor is tells the dashboard which reviews are self-reviews: renamed after a
        # review, it would relabel the assessor's own reviews as another reviewer's. `init` without
        # --assessor records "", which names no one yet.
        if "assessor" in meta and record["meta"].get("assessor") and meta["assessor"] != record["meta"]["assessor"]:
            raise RecordError(f"{path}: meta.assessor is recorded and cannot change")
        record["meta"].update(meta)
        known_cases = {p["id"]: p for p in record.get("use_cases", [])}
        for use_case in use_cases:
            prior = known_cases.get(use_case["id"])
            if prior and not exact_equal(prior, use_case):
                raise RecordError(f"{use_case['id']}: the use-case plan is recorded and cannot change")
            if not prior:
                if any(run.get("scenario") for run in record["runs"]):
                    raise RecordError(f"{use_case['id']}: merge every use-case plan before the first scenario run")
                record.setdefault("use_cases", []).append(use_case)
                known_cases[use_case["id"]] = use_case
        known = {c["id"]: c for c in record["criteria"]}
        new = [c for c in fragment.get("criteria", []) if c.get("id") not in known]
        if len(new) > MAX_NEW:
            raise RecordError(f"{path}: adds {len(new)} criteria; at most {MAX_NEW} per fragment")
        for c in fragment.get("criteria", []):
            check_expected_first(c, known.get(c["id"]), earlier.get(c["id"], {}))
            check_budget_first(c, known.get(c["id"]), record["runs"])
            check_scope_kept(c, known.get(c["id"]), failed.get(c["id"], []), broken, unbound)
            candidate = {**known.get(c["id"], {}), **c}
            validate_criterion(candidate)
            if c["id"] in known:
                known[c["id"]].update(candidate)
            else:
                record["criteria"].append(c)
                known[c["id"]] = c
        for section in LIST_SECTIONS:
            for item in fragment.get(section, []):
                if item not in record[section]:
                    record[section].append(item)
    record["criteria"].sort(key=lambda c: c["id"])
    if "use_cases" in record:
        record["use_cases"].sort(key=lambda p: p["id"])
    save(out, record)
    return record


def main(argv=None):
    wait_for_own_children()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("out")
    p.add_argument("--feature", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--head", required=True)
    p.add_argument("--base")
    p.add_argument("--lang", choices=("ja", "en"))
    p.add_argument("--assessor")
    p.add_argument("--previous", help="the earlier output directory this one replaces (shown, never evidence)")
    p.add_argument("--require-use-cases", action="store_true",
                   help="require complete use-case coverage and saved before/after review videos")
    p.set_defaults(func=init)
    p = sub.add_parser("merge")
    p.add_argument("out")
    p.add_argument("fragments", nargs="+")
    p.set_defaults(func=merge)
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
