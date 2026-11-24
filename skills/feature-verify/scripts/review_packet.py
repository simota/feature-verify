#!/usr/bin/env python3
"""Hand a criterion's pictures to another reviewer without the assessor's view, and fold the answers back.

    python3 review_packet.py OUT pack AC-001 --to DIR
    python3 review_packet.py OUT pack-criteria --source FILE [--source FILE …] --to DIR
    python3 review_packet.py OUT fold DIR

`pack` writes a new, empty DIR (outside OUT) with what an independent reviewer
needs and nothing more (reference/visual-evidence.md §Independence): the
criterion's statement, and for each screenshot or keyframe its observations cite,
a neutral copy (item-01.png …) with the `expected` text of its level and state.
The assessor's observed text, matches, verdict, limitations and name are left
out. It also writes `answers.json`, the form the reviewer fills in: their name,
and per item what they see and whether it matches.

`fold` reads DIR/answers.json, checks every copy is still the bytes the record
holds, and writes DIR/fragment.json: the criterion's current observations plus
one per answer, with `reviewer` set to the reviewer's name and `expected`
repeated verbatim. Merge it with `record.py merge OUT DIR/fragment.json`; this
script never writes the record. A reviewer named like the assessor is refused:
that would be a self-review.

`pack-criteria` hands the criteria themselves to another reviewer
(reference/criteria.md §Independent review): a copy of each source text the
criteria were derived from (source-01.md …) and every criterion's ID, statement
and cited source, never its levels, checks, observations or verdict. The
reviewer answers with every requirement of the sources that no criterion
covers (`missing`) and every criterion that asks less than its source
(`weaker`), each quoting the source verbatim. `fold` of such a packet checks
the copies are unchanged, that each quote is in one of them and each named
criterion is in the record with the packed statement, and writes
DIR/fragment.json holding one `decisions` entry per finding, or one saying the
reviewer found none.

Exit codes: 0 written, 1 refused (reason on stderr), 2 unreadable record.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (  # noqa: E402
    IMAGE_KINDS, MEDIA_LEVELS, RecordError, load, locked, observation_key, parse_json, safe_artifact_path,
)

PACKET = "packet.json"
ANSWERS = "answers.json"
FRAGMENT = "fragment.json"
CRITERIA_KIND = "criteria"
FINDINGS = {
    "missing": "a requirement of a source that no criterion covers; give no criterion",
    "weaker": "a criterion that asks less than its source: a dropped case, value, actor or condition; name the criterion",
}
FINDING = {"kind": " or ".join(FINDINGS), "criterion": "AC-… for weaker, null for missing",
           "quote": "the source's words, verbatim", "note": "what the criteria leave out or weaken"}
DECISION = {
    "en": {"missing": "Criteria review by {reviewer}: no criterion covers the source \"{quote}\": {note}",
           "weaker": "Criteria review by {reviewer}: {criterion} asks less than the source \"{quote}\": {note}",
           "none": "Criteria review by {reviewer}: every requirement of {count} source(s) is covered by a criterion "
                   "at least as strong"},
    "ja": {"missing": "{reviewer} による基準レビュー: 出典の「{quote}」を扱う基準がありません: {note}",
           "weaker": "{reviewer} による基準レビュー: {criterion} は出典の「{quote}」より弱い要求です: {note}",
           "none": "{reviewer} による基準レビュー: 出典 {count} 件のすべての要求が、同等以上の強さの基準で扱われています"},
}


def criterion(record, cid):
    found = next((c for c in record["criteria"] if c["id"] == cid), None)
    if found is None:
        raise RecordError(f"{cid} is not a criterion in the record")
    return found


def empty_target(out, target):
    target = target.resolve()
    root = out.resolve()
    if target == root or root in target.parents or target in root.parents:
        raise RecordError(f"{target} must be outside the output directory")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise RecordError(f"{target} must be a new, empty directory")
    return target


def pack(out, cid, target):
    target = empty_target(out, target)
    with locked(out, write=False):
        record = load(out)
        c = criterion(record, cid)
        arts = {a["id"]: a for a in record["artifacts"]}
        expected = c.get("expected", {})
        items, seen = [], set()
        for obs in c.get("observations", []):
            art = arts.get(obs["artifact"])
            key = observation_key(obs)
            if obs["level"] not in MEDIA_LEVELS or not art or art["kind"] not in IMAGE_KINDS or key not in expected:
                continue
            if (art["id"], key) in seen:
                continue
            seen.add((art["id"], key))
            items.append((art, obs, key))
        if not items:
            raise RecordError(f"{cid} cites no screenshot or keyframe with a recorded expectation to review")
        target.mkdir(parents=True, exist_ok=True)
        packet = {"criterion": cid, "statement": c.get("statement", ""), "items": []}
        for number, (art, obs, key) in enumerate(items, 1):
            name = f"item-{number:02d}{Path(art['path']).suffix.lower()}"
            shutil.copyfile(safe_artifact_path(out, art["path"]), target / name)
            packet["items"].append({"item": number, "file": name, "artifact": art["id"], "level": obs["level"],
                                    "state": obs.get("state", "after"), "expected": expected[key],
                                    "sha256": art["sha256"]})
    (target / PACKET).write_text(json.dumps(packet, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    answers = {"reviewer": "", "answers": [{"item": i["item"], "observed": "", "matches": None} for i in packet["items"]]}
    (target / ANSWERS).write_text(json.dumps(answers, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"packed {len(packet['items'])} item(s) of {cid} into {target}; give the reviewer only this directory")


def pack_criteria(out, sources, target):
    target = empty_target(out, target)
    texts = []
    for path in sources:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise RecordError(f"{path}: a source must be UTF-8 text") from exc
        if not text.strip():
            raise RecordError(f"{path}: the source is empty")
        texts.append((path, text))
    with locked(out, write=False):
        record = load(out)
        criteria = [{"id": c["id"], "statement": c["statement"], "source": c.get("source", "")}
                    for c in record["criteria"]]
    if not criteria:
        raise RecordError("the record has no criteria to review; merge them first")
    target.mkdir(parents=True, exist_ok=True)
    packet = {"kind": CRITERIA_KIND, "sources": [], "criteria": criteria, "findings": FINDINGS,
              "finding": FINDING}
    for number, (path, text) in enumerate(texts, 1):
        name = f"source-{number:02d}{path.suffix.lower() or '.txt'}"
        (target / name).write_text(text, encoding="utf-8")
        packet["sources"].append({"file": name, "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    (target / PACKET).write_text(json.dumps(packet, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    answers = {"reviewer": "", "complete": None, "findings": []}
    (target / ANSWERS).write_text(json.dumps(answers, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"packed {len(criteria)} criteria and {len(texts)} source(s) into {target}; "
          "give the reviewer only this directory")


def read_json(path):
    try:
        return parse_json(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise RecordError(f"{path}: not readable JSON ({exc})") from exc


def named_reviewer(source, answers):
    reviewer = answers.get("reviewer") if isinstance(answers, dict) else None
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise RecordError(f"{source / ANSWERS}: name the reviewer")
    return reviewer.strip()


def not_the_assessor(record, reviewer):
    if reviewer == (record["meta"].get("assessor") or "").strip():
        raise RecordError(f"{reviewer!r} is the assessor; another reviewer's answers are folded, not a self-review")


def flat(text):
    return " ".join(text.split())


def fold(out, source):
    source = source.resolve()
    packet = read_json(source / PACKET)
    answers = read_json(source / ANSWERS)
    if isinstance(packet, dict) and packet.get("kind") == CRITERIA_KIND:
        return fold_criteria(out, source, packet, answers)
    reviewer = named_reviewer(source, answers)
    items = {i["item"]: i for i in packet["items"]}
    given = answers.get("answers")
    if not isinstance(given, list) or sorted(a.get("item") for a in given if isinstance(a, dict)) != sorted(items):
        raise RecordError(f"{source / ANSWERS}: answer every item of the packet once")
    for answer in given:
        if not isinstance(answer.get("observed"), str) or not answer["observed"].strip():
            raise RecordError(f"{source / ANSWERS}: item {answer['item']} has no observed text")
        if type(answer.get("matches")) is not bool:
            raise RecordError(f"{source / ANSWERS}: item {answer['item']} needs matches true or false")
    with locked(out, write=False):
        record = load(out)
        not_the_assessor(record, reviewer)
        c = criterion(record, packet["criterion"])
        arts = {a["id"]: a for a in record["artifacts"]}
        for item in items.values():
            copy = hashlib.sha256((source / item["file"]).read_bytes()).hexdigest()
            art = arts.get(item["artifact"])
            if not art or copy != item["sha256"] or art["sha256"] != item["sha256"]:
                raise RecordError(f"{item['file']} is not the evidence {item['artifact']} the record holds")
        added = []
        for answer in sorted(given, key=lambda a: a["item"]):
            item = items[answer["item"]]
            obs = {"artifact": item["artifact"], "level": item["level"], "expected": item["expected"],
                   "observed": answer["observed"].strip(), "matches": answer["matches"], "reviewer": reviewer}
            if item["state"] == "before":
                obs["state"] = "before"
            added.append(obs)
        fragment = {"criteria": [{"id": c["id"], "observations": list(c.get("observations", [])) + added}]}
    (source / FRAGMENT).write_text(json.dumps(fragment, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {source / FRAGMENT} with {len(added)} observation(s) by {reviewer}; "
          f"merge it: python3 record.py merge {out} {source / FRAGMENT}")


def fold_criteria(out, source, packet, answers):
    reviewer = named_reviewer(source, answers)
    if answers.get("complete") is not True:
        raise RecordError(f"{source / ANSWERS}: set complete to true once every source and criterion is read")
    findings = answers.get("findings")
    if not isinstance(findings, list) or not all(isinstance(f, dict) for f in findings):
        raise RecordError(f"{source / ANSWERS}: findings must be a list of objects")
    packed = {c["id"]: c["statement"] for c in packet["criteria"]}
    texts = []
    for entry in packet["sources"]:
        data = (source / entry["file"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise RecordError(f"{entry['file']} is not the source text that was packed")
        texts.append(flat(data.decode("utf-8")))
    for number, finding in enumerate(findings, 1):
        where = f"{source / ANSWERS}: finding {number}"
        if finding.get("kind") not in FINDINGS:
            raise RecordError(f"{where} needs kind {' or '.join(FINDINGS)}")
        for key in ("quote", "note"):
            if not isinstance(finding.get(key), str) or not finding[key].strip():
                raise RecordError(f"{where} has no {key}")
        if not any(flat(finding["quote"]) in text for text in texts):
            raise RecordError(f"{where} quotes text that is in no source")
        named = finding.get("criterion")
        if finding["kind"] == "weaker" and named not in packed:
            raise RecordError(f"{where} is weaker but names no packed criterion")
        if finding["kind"] == "missing" and named is not None:
            raise RecordError(f"{where} is missing and names {named}; a weaker criterion is kind weaker")
    with locked(out, write=False):
        record = load(out)
        not_the_assessor(record, reviewer)
        recorded = {c["id"]: c["statement"] for c in record["criteria"]}
        unreviewed = sorted(set(recorded) - set(packed))
        if unreviewed:
            raise RecordError(f"{', '.join(unreviewed)} was merged after the packet; pack the criteria again")
        for cid, statement in packed.items():
            if recorded.get(cid) != statement:
                raise RecordError(f"{cid} as packed is not the criterion this record holds")
        text = DECISION.get(record["meta"].get("lang"), DECISION["en"])
    decisions = [text[f["kind"]].format(reviewer=reviewer, criterion=f.get("criterion"), quote=flat(f["quote"]),
                                        note=f["note"].strip()) for f in findings]
    if not decisions:
        decisions = [text["none"].format(reviewer=reviewer, count=len(texts))]
    (source / FRAGMENT).write_text(json.dumps({"decisions": decisions}, ensure_ascii=False, indent=1) + "\n",
                                   encoding="utf-8")
    print(f"wrote {source / FRAGMENT} with {len(findings)} finding(s) by {reviewer}; "
          f"merge it: python3 record.py merge {out} {source / FRAGMENT}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("criterion")
    p.add_argument("--to", required=True)
    p = sub.add_parser("pack-criteria")
    p.add_argument("--source", action="append", required=True, type=Path)
    p.add_argument("--to", required=True)
    p = sub.add_parser("fold")
    p.add_argument("packet")
    args = parser.parse_args(argv)
    out = Path(args.out)
    try:
        if args.cmd == "pack":
            pack(out, args.criterion, Path(args.to))
        elif args.cmd == "pack-criteria":
            pack_criteria(out, args.source, Path(args.to))
        else:
            fold(out, Path(args.packet))
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
