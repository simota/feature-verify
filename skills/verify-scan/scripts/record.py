#!/usr/bin/env python3
"""Create verification.json and merge criteria fragments into it.

    python3 record.py init OUT --feature TEXT --repo REPO --head REF [--base REF] [--lang ja|en] [--assessor TEXT]
    python3 record.py merge OUT FRAGMENT [FRAGMENT ...]

`init` creates OUT (which must be absent or empty) and its verification.json,
pinning `meta.head` (and `meta.base` when given) to full commit SHAs resolved
in REPO. Pins come only from `init`; no fragment can change them.

A fragment is a JSON file written with the host's file-write tool (never a
shell heredoc or a generated script). It may hold:

- `criteria`: matched by `id` (AC-001...). A known criterion is updated key by
  key, a new one appended. Nested lists (`checks`, `observations`) replace the
  recorded list whole, so send the full list. `expected` ({"visual": text,
  "video": text}) states what each image must show; it must be recorded in an
  earlier merge than any observation of that level, each observation's
  `expected` must repeat it verbatim, and it cannot change once observed
- `meta`: merged key by key, except the pinned keys `head`, `base`, `repo`
- `limitations`, `decisions`, `next_steps`: appended without duplicates

`runs` and `artifacts` are written only by run_capture.py, artifact_capture.py
and keyframes.py; a fragment that names them is refused. A fragment adds at
most five new criteria, so a refused write loses at most that batch.

Exit codes: 0 written, 1 fragment refused (reason on stderr), 2 unreadable input.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (  # noqa: E402
    AUTOMATED_LEVELS, CRITERION_ID, LEVELS, OBSERVED_LEVELS, RecordError, VERDICTS, git_commit, load,
    locked, save, utc_now,
)

PINNED_META = {"head", "base", "repo", "created"}
LIST_SECTIONS = ("limitations", "decisions", "next_steps")
CRITERION_KEYS = {"id", "statement", "source", "levels", "checks", "observations", "expected",
                  "verdict", "rationale"}
CHECK_KEYS = {"run", "test", "level", "proof"}
OBSERVATION_KEYS = {"artifact", "level", "expected", "observed", "matches", "reviewer"}
MAX_NEW = 5


def init(args):
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        raise RecordError(f"{out} is not empty; every run starts in a new, empty output directory")
    repo = Path(args.repo).resolve()
    meta = {
        "feature": args.feature,
        "repo": str(repo),
        "head": git_commit(repo, args.head),
        "lang": args.lang,
        "assessor": args.assessor or "",
        "created": utc_now(),
    }
    if args.base:
        meta["base"] = git_commit(repo, args.base)
    out.mkdir(parents=True, exist_ok=True)
    record = {"schema_version": 1, "meta": meta, "criteria": [], "runs": [], "artifacts": [],
              "limitations": [], "decisions": [], "next_steps": []}
    save(out, record)
    print(f"created {out / 'verification.json'} head={meta['head'][:12]}"
          + (f" base={meta['base'][:12]}" if "base" in meta else ""))


def check_criterion(c):
    if not isinstance(c, dict) or not CRITERION_ID.fullmatch(str(c.get("id", ""))):
        raise RecordError(f"criterion id must look like AC-001: {c!r:.80}")
    unknown = set(c) - CRITERION_KEYS
    if unknown:
        raise RecordError(f"{c['id']}: unknown keys {sorted(unknown)}")
    for level in c.get("levels", []):
        if level not in LEVELS:
            raise RecordError(f"{c['id']}: level {level!r} is not one of {LEVELS}")
    if "verdict" in c and c["verdict"] not in VERDICTS:
        raise RecordError(f"{c['id']}: verdict {c['verdict']!r} is not one of {VERDICTS}")
    for check in c.get("checks", []):
        if set(check) - CHECK_KEYS or not {"run", "test", "level"} <= set(check):
            raise RecordError(f"{c['id']}: a check needs run, test, level (and optional proof): {check!r:.120}")
        if check["level"] not in AUTOMATED_LEVELS:
            raise RecordError(f"{c['id']}: a check's level is one of {AUTOMATED_LEVELS}, not {check['level']!r}")
    expected = c.get("expected", {})
    if not isinstance(expected, dict) or set(expected) - set(OBSERVED_LEVELS) \
            or not all(isinstance(v, str) and v.strip() for v in expected.values()):
        raise RecordError(f"{c['id']}: expected maps visual/video to the text each image must show")
    for obs in c.get("observations", []):
        if set(obs) - OBSERVATION_KEYS or not {"artifact", "level", "expected", "observed", "matches"} <= set(obs):
            raise RecordError(f"{c['id']}: an observation needs artifact, level, expected, observed, matches: {obs!r:.120}")
        if obs["level"] not in OBSERVED_LEVELS or not isinstance(obs["matches"], bool):
            raise RecordError(f"{c['id']}: an observation's level is one of {OBSERVED_LEVELS} and matches is true/false")


def check_expected_first(c, prior, earlier):
    """An observation may only repeat an `expected` merged before any image was opened: EARLIER
    holds the criterion's `expected` as an earlier `merge` call left it, so a fragment in the
    same call cannot supply it."""
    current = (prior or {}).get("expected", {})
    observed = {o["level"] for o in (prior or {}).get("observations", [])}
    for level, text in c.get("expected", {}).items():
        if level in observed and current.get(level) != text:
            raise RecordError(f"{c['id']}: expected[{level}] is already observed and cannot change")
    for obs in c.get("observations", []):
        if obs["level"] not in earlier or current.get(obs["level"]) != earlier[obs["level"]]:
            raise RecordError(f"{c['id']}: merge expected[{obs['level']}] in PLAN, before opening any image, "
                              "then the observations in a later merge")
        if obs["expected"] != earlier[obs["level"]]:
            raise RecordError(f"{c['id']}: an observation's expected must repeat expected[{obs['level']}] verbatim")


def merge(args):
    out = Path(args.out)
    with locked(out):
        merge_locked(out, args.fragments)
    print(f"merged {len(args.fragments)} fragment(s) into {out / 'verification.json'}")


def merge_locked(out, fragments):
    record = load(out)
    earlier = {c["id"]: dict(c.get("expected", {})) for c in record["criteria"]}
    for path in fragments:
        try:
            fragment = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RecordError(f"{path}: unreadable fragment ({exc})", code=2)
        if not isinstance(fragment, dict):
            raise RecordError(f"{path}: a fragment is a JSON object")
        owned = {"runs", "artifacts", "schema_version"} & set(fragment)
        if owned:
            raise RecordError(f"{path}: {sorted(owned)} are written only by the capture scripts")
        unknown = set(fragment) - {"meta", "criteria", *LIST_SECTIONS}
        if unknown:
            raise RecordError(f"{path}: unknown top-level keys {sorted(unknown)}")
        meta = fragment.get("meta", {})
        if PINNED_META & set(meta):
            raise RecordError(f"{path}: meta keys {sorted(PINNED_META & set(meta))} are pinned by `record.py init`")
        record["meta"].update(meta)
        known = {c["id"]: c for c in record["criteria"]}
        new = [c for c in fragment.get("criteria", []) if c.get("id") not in known]
        if len(new) > MAX_NEW:
            raise RecordError(f"{path}: adds {len(new)} criteria; at most {MAX_NEW} per fragment")
        for c in fragment.get("criteria", []):
            check_criterion(c)
            check_expected_first(c, known.get(c["id"]), earlier.get(c["id"], {}))
            if c["id"] in known:
                known[c["id"]].update(c)
            else:
                record["criteria"].append(c)
                known[c["id"]] = c
        for section in LIST_SECTIONS:
            for item in fragment.get(section, []):
                if item not in record[section]:
                    record[section].append(item)
    record["criteria"].sort(key=lambda c: c["id"])
    save(out, record)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("out")
    p.add_argument("--feature", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--head", required=True)
    p.add_argument("--base")
    p.add_argument("--lang", choices=("ja", "en"), default="ja")
    p.add_argument("--assessor")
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
