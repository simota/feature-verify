#!/usr/bin/env python3
"""Build one full happy-path demo movie that plays every use case end to end.

    python3 demo_video.py OUT [--timeout SECONDS]

For each planned use case, in plan order, the movie takes its latest complete passing
head attempt and shows its recorded application clips checkpoint by checkpoint, with
the data checkpoints' actual values on cards between them. A demo_video is derived
presentation, never evidence: it stitches no failed or partial attempt in, and is
refused until every use case has a complete passing head attempt. Its input digest
lets the gate reject an obsolete demo.

ffmpeg with libx264, subtitles/libass and fonts for the record's text is required.
Exit codes: 0 saved, 1 refused, 2 unreadable record, 3 ffmpeg/font/decoding failure.
"""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenarios  # noqa: E402
from use_case_video import (MAX_PAGES, clip_overlay, display_json, encode, pages,  # noqa: E402
                            source_ids, status_text)
from use_case_video import TEXT as REVIEW_TEXT  # noqa: E402
from vrecord import (RecordError, artifact_problems, evaluate_all, finite_number, load, locked,  # noqa: E402
                     register_artifact, registering, safe_artifact_path, save, sha256_file,
                     wait_for_own_children)

TEXT = {
    "en": {"demo": "Happy-path demo", "use_cases": "Use cases, in order", "commit": "Commit (head)",
           "scope": "Each use case plays its recorded, complete passing head attempt from first to last checkpoint.",
           "derived": "Derived presentation; the verdicts and raw recordings are in the dashboard.",
           "run": "Run", "correlation": "Entity / correlation", "system": "Application / system",
           "checkpoints": "Checkpoints", "actual": "Actual", "result": "Result", "end": "End of demo",
           "input": "Demo input SHA-256"},
    "ja": {"demo": "正常系デモ", "use_cases": "ユースケース（再生順）", "commit": "コミット（head）",
           "scope": "各ユースケースを、記録された完全合格の head 実行で最初から最後の確認項目まで通して再生します。",
           "derived": "確認用の派生動画です。判定と元の録画はダッシュボードにあります。",
           "run": "実行", "correlation": "対象データ・照合ID", "system": "アプリケーション・システム",
           "checkpoints": "確認項目", "actual": "実測値", "result": "結果", "end": "デモ終了",
           "input": "デモ内容の SHA-256"},
}


def story(record, selection, input_digest, lang="ja"):
    """Opening, then each use case's title card and checkpoints in order, then a closing card."""
    labels = {**REVIEW_TEXT.get(lang, REVIEW_TEXT["en"]), **TEXT.get(lang, TEXT["en"])}
    meta = record["meta"]
    plans = {plan["id"]: plan for plan in record["use_cases"]}
    feature = meta.get("feature") or labels["demo"]
    opening = [f'{labels["commit"]}: {meta.get("head", "")}', "", f'{labels["use_cases"]}:',
               *(f'{index}. {uid}: {plans[uid]["title"]}' for index, (uid, _) in enumerate(selection, 1)),
               "", labels["scope"], labels["derived"]]
    segments = [{"kind": "card", "section": "opening", "card": card}
                for card in pages(f'{labels["demo"]}: {feature}', opening, labels, "ok")]
    for index, (uid, attempt) in enumerate(selection, 1):
        plan, run = plans[uid], attempt["run"]
        manifest = attempt.get("manifest") or {}
        systems = {system["id"]: system for system in plan["systems"]}
        observed = {cp["id"]: cp for cp in manifest.get("checkpoints", [])}
        title = [f'{labels["run"]}: {run["id"]}',
                 f'{labels["correlation"]}: {manifest.get("correlation_id", labels["missing"])}',
                 f'{labels["system"]}: ' + ", ".join(f'{s["name"]} ({s["kind"]})' for s in plan["systems"]),
                 f'{labels["checkpoints"]}:',
                 *(f'{cp["id"]}: {cp["description"]}' for cp in plan["checkpoints"])]
        part = [{"kind": "card", "section": "use_case", "card": card}
                for card in pages(f'{index}/{len(selection)} {uid}: {plan["title"]}', title, labels, "ok")]
        total = len(plan["checkpoints"])
        for position, checkpoint in enumerate(plan["checkpoints"], 1):
            cid, actual = checkpoint["id"], observed[checkpoint["id"]]
            system = systems[checkpoint["system"]]
            heading = f'{uid} > {cid} ({position}/{total}) | {status_text("ok", labels)} | {checkpoint["description"]}'
            if actual.get("video"):
                video = actual["video"]
                fields = [heading, f'{system["name"]} ({system["kind"]}) | {checkpoint["criterion"]} | {run["id"]}']
                part.append({"kind": "clip", "artifact": video["artifact"], "start_s": video["start_s"],
                             "end_s": video["end_s"], "status": "ok", "label": "\n".join(fields),
                             "overlay": clip_overlay(fields, video["end_s"] - video["start_s"], labels)})
            else:
                lines = [f'{labels["system"]}: {system["name"]} ({system["kind"]})',
                         f'{labels["actual"]}: {display_json(actual["actual"])}',
                         f'{labels["result"]}: {status_text("ok", labels)}']
                part.extend({"kind": "card", "section": "checkpoint", "card": card} for card in
                            pages(f'{uid} > {cid} ({position}/{total}): {checkpoint["description"]}', lines, labels, "ok"))
        segments.extend({**item, "checkpoint": uid} for item in part)
    closing = [*(f'{uid}: {status_text("ok", labels)} / {attempt["run_id"]} / {plans[uid]["title"]}'
                 for uid, attempt in selection),
               "", labels["derived"], f'{labels["input"]}:', input_digest]
    segments.extend({"kind": "card", "section": "closing", "card": card}
                    for card in pages(labels["end"], closing, labels, "ok"))
    if sum(segment["kind"] == "card" for segment in segments) > MAX_PAGES:
        raise RecordError("demo requires too many text pages")
    return segments


def create(out, timeout):
    binary = shutil.which("ffmpeg")
    if not binary:
        raise RecordError("ffmpeg not found; demo video was not created", code=3)
    with tempfile.TemporaryDirectory(prefix="verify-scan-demo-") as name:
        scratch = Path(name)
        with locked(out):
            record = load(out)
            if not record.get("use_cases"):
                raise RecordError("a demo video plays planned use cases; none are recorded")
            evaluation, broken, invalid = evaluate_all(out, record, include_use_cases=False)
            results = scenarios.evaluate_use_cases(out, record, evaluation=evaluation, broken=broken,
                                                   invalid=invalid, require_video=False)
            selection = scenarios.demo_selection(results)
            if selection is None:
                missing = [uid for uid, result in results.items()
                           if not any(a["run"].get("label") == "head" and a["status"] == "ok"
                                      for a in result["attempts"])]
                raise RecordError("no complete passing head attempt for " + ", ".join(missing)
                                  + "; a happy-path demo shows only complete passing attempts")
            digest = scenarios.demo_input_digest(out, record, selection, evaluation, broken)
            segments = story(record, selection, digest, record["meta"].get("lang", "ja"))
            arts = {artifact["id"]: artifact for artifact in record["artifacts"]}
            origins, frozen = {}, {}
            for _, attempt in selection:
                context = {"run": attempt["run"], "manifest": attempt["manifest"]}
                for aid in source_ids(context):
                    artifact = arts.get(aid)
                    if not artifact or aid in broken:
                        raise RecordError(f"{aid}: source evidence is missing or changed; cannot present it in a demo")
                    if artifact.get("run") != attempt["run_id"] or artifact["kind"] in ("review_video", "demo_video",
                                                                                         "narration"):
                        raise RecordError(f"{aid}: source evidence does not belong to the selected attempt")
                    origins[aid] = artifact["sha256"]
                    if artifact["kind"] == "video":
                        frozen[aid] = scratch / (aid + Path(artifact["path"]).suffix)
                        shutil.copyfile(safe_artifact_path(out, artifact["path"]), frozen[aid])
                        if sha256_file(frozen[aid]) != artifact["sha256"]:
                            raise RecordError(f"{aid}: source video changed while being copied")
            runs = [attempt["run_id"] for _, attempt in selection]
        movie, chapters, duration = encode(binary, scratch, segments, frozen, timeout)
        named = scratch / "happy-path-demo.mp4"
        movie.rename(named)
        with locked(out):
            record = load(out)
            evaluation, broken, invalid = evaluate_all(out, record, include_use_cases=False)
            results = scenarios.evaluate_use_cases(out, record, evaluation=evaluation, broken=broken,
                                                   invalid=invalid, require_video=False)
            current = scenarios.demo_selection(results)
            if current is None or scenarios.demo_input_digest(out, record, current, evaluation, broken) != digest:
                raise RecordError("use-case evidence or results changed while generating the demo; run demo_video.py again")
            arts = {artifact["id"]: artifact for artifact in record["artifacts"]}
            broken = artifact_problems(out, record)
            if any(aid in broken or arts.get(aid, {}).get("sha256") != checksum for aid, checksum in origins.items()):
                raise RecordError("source evidence changed while generating the demo video")
            with registering(out, record):
                entry = register_artifact(out, record, named, "demo_video", commit=record["meta"].get("head"),
                                          runs=runs, input_sha256=digest, sources=sorted(origins),
                                          chapters=[{"use_case": c["checkpoint"], "start_s": c["start_s"],
                                                     "end_s": c["end_s"]} for c in chapters],
                                          video_duration_s=duration)
                save(out, record)
        return entry


def main(argv=None):
    wait_for_own_children()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        if not finite_number(args.timeout) or args.timeout <= 0:
            raise RecordError("--timeout must be finite and greater than zero")
        entry = create(args.out, args.timeout)
        print(f'{entry["id"]} demo_video {", ".join(entry["runs"])}: {entry["path"]} '
              f'sha256:{entry["sha256"][:12]}')
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
