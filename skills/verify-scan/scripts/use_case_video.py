#!/usr/bin/env python3
"""Build a complete, scoped review movie for one recorded use-case attempt.

    python3 use_case_video.py OUT UC-001 --run RUN-001 [--timeout SECONDS]

The silent MP4 contains the declared scope, every ordered checkpoint's expected
and actual JSON, source video intervals and a computed summary. Text is burned
into the picture and paginated, never silently shortened. Raw recordings and
their audio remain untouched. A review_video is derived presentation, not new
evidence; its input digest lets the gate reject an obsolete presentation.

ffmpeg with libx264, subtitles/libass and fonts for the record's text is required.
Every decoder/encoder invocation is bounded. Exit codes: 0 saved, 1 refused,
2 unreadable record, 3 ffmpeg/font/decoding failure.
"""
import argparse
import copy
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from keyframes import VIDEO_FORMATS, ffmpeg  # noqa: E402
from vrecord import (COMPARISON_LABELS, RecordError, artifact_problems, finite_number, load, locked,  # noqa: E402
                     register_artifact, registering, safe_artifact_path, save,
                     sha256_file, wait_for_own_children)

FPS = 24
WIDTH, HEIGHT = 1280, 720
CARD_SECONDS = 6
LINE_WIDTH = 70
TITLE_WIDTH = 58
PAGE_LINES = 14
MAX_PAGES = 240
MAX_TEXT = 200_000
TEXT = {
    "en": {
        "review": "Use-case review", "run": "Run", "correlation": "Entity / correlation",
        "scope": "Declared acceptance criteria", "before": "Before (base)", "after": "After (head)",
        "expected": "Expected", "actual": "Actual", "missing": "NOT CAPTURED",
        "system": "Application / system", "test": "Test", "evidence": "Source evidence",
        "problems": "Gaps and failures", "summary": "Verification summary",
        "attempt": "This attempt", "overall": "Recorded checks (movie delivery is checked separately)",
        "raw": "Recorded source interval", "no_video": "No source video for this checkpoint",
        "scope_note": "This review covers only the declared criteria and checkpoints.",
        "derived": "Derived review; the original recordings and evidence are retained.",
        "escaped": "Braces and backslashes are displayed as literal Unicode escapes.",
        "pending": "Missing or failed checks remain unverified; a movie does not prove them.",
        "page": "Page", "checkpoint": "Checkpoint", "result": "Result",
        "criteria": "Acceptance criterion results", "input": "Review input SHA-256", "visual_review": "Recorded visual review",
    },
    "ja": {
        "review": "ユースケースの検証動画", "run": "実行", "correlation": "対象データ・照合ID",
        "scope": "対象の受け入れ基準", "before": "変更前（base）", "after": "変更後（head）",
        "expected": "期待値", "actual": "実測値", "missing": "未収集",
        "system": "アプリケーション・システム", "test": "テスト", "evidence": "元の証拠",
        "problems": "不足・失敗", "summary": "検証結果", "attempt": "この実行",
        "overall": "記録済み検証の判定（動画の保存状況は別途確認）", "raw": "元の録画の該当区間",
        "no_video": "この確認項目の元動画はありません", "scope_note": "宣言した受け入れ基準と確認項目の範囲を示します。",
        "derived": "確認用の派生動画です。元の録画と証拠も保存されています。",
        "escaped": "波括弧・バックスラッシュは文字を表す Unicode エスケープで表示します。",
        "pending": "不足・失敗は未検証のままです。動画の存在だけでは確認済みになりません。",
        "page": "ページ", "checkpoint": "確認項目", "result": "結果",
        "criteria": "受け入れ基準の判定", "input": "検証内容の SHA-256", "visual_review": "記録された映像レビュー",
    },
}


def display_json(value):
    """Keep JSON types visible: false, 0, null, an empty string and missing differ."""
    compact = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    if len(wrapped(compact)) == 1:
        return compact
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)


def wrapped(text, width=LINE_WIDTH):
    """Wrap also CJK/long JSON tokens, using display cells rather than byte lengths."""
    text = str(text).encode("utf-8", "backslashreplace").decode("utf-8")
    result = []
    for paragraph in text.expandtabs(2).splitlines() or [""]:
        line, count = "", 0
        for char in paragraph:
            # Measure the exact safe text libass will draw, including literal
            # Unicode escapes. Braces must not expand beyond the right edge.
            shown = ass_text(char)
            size = sum(0 if unicodedata.combining(c) else
                       2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in shown)
            if line and count + size > width:
                boundary = line.rfind(" ")
                if boundary > len(line) // 2:
                    result.append(line[:boundary])
                    line = line[boundary + 1:]
                    count = sum(0 if unicodedata.combining(c) else
                                2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in ass_text(line))
                else:
                    result.append(line)
                    line, count = "", 0
            line += char
            count += size
        result.append(line)
    return result


def pages(title, paragraphs, labels):
    text = "\n".join(str(value) for value in paragraphs)
    if len(text) > MAX_TEXT:
        raise RecordError("checkpoint text is too large for a complete review video; capture the required fields only")
    lines = wrapped(text)
    chunks = [lines[i:i + PAGE_LINES] for i in range(0, len(lines), PAGE_LINES)]
    headings = wrapped(title, TITLE_WIDTH)
    if len(headings) > 2:
        # Preserve a long title in the paginated body rather than clipping it.
        chunks = [*pages(labels["review"], [title, text], labels)]
        return chunks
    return [{"title": headings, "lines": chunk,
             "footer": f'{labels["page"]} {i + 1}/{len(chunks)}', "duration_s": CARD_SECONDS}
            for i, chunk in enumerate(chunks)]


def source_ids(context):
    run, manifest = context["run"], context.get("manifest") or {}
    ids = set(run.get("artifacts", []))
    for key in ("log", "junit_artifact", "junit_paths_artifact", "scenario_artifact", "scenario_binding_artifact"):
        if isinstance(run.get(key), str):
            ids.add(run[key])
    for key in ("source_artifact", "manifest_artifact"):
        value = run.get("scenario", {}).get(key)
        if isinstance(value, str):
            ids.add(value)
    for checkpoint in manifest.get("checkpoints", []):
        ids.update(checkpoint.get("evidence", []))
        if checkpoint.get("video", {}).get("artifact"):
            ids.add(checkpoint["video"]["artifact"])
    return sorted(ids)


def story(context, overall, input_digest, lang="ja", criteria=None):
    """Presentation data is built from the evaluator, never a caller-supplied success flag."""
    labels = TEXT.get(lang, TEXT["en"])
    plan, run = context["plan"], context["run"]
    manifest = context.get("manifest") or {}
    state = "before" if run["label"] == "base" else "after"
    correlation = manifest.get("correlation_id", labels["missing"])
    intro = [f'{labels["run"]}: {run["id"]} / {labels[state]}',
             f'{labels["correlation"]}: {correlation}',
             f'{labels["scope"]}: {", ".join(plan["criteria"])}',
             f'Commit: {run.get("commit", labels["missing"])}', ""]
    for system in plan["systems"]:
        revision = manifest.get("systems", {}).get(system["id"], labels["missing"])
        intro.append(f'{system["id"]} / {system["name"]} ({system["kind"]}): {revision}')
    intro.extend(["", labels["scope_note"], labels["derived"], labels["escaped"]])
    segments = [{"kind": "card", "card": card} for card in
                pages(f'{plan["id"]}: {plan["title"]}', intro, labels)]
    systems = {system["id"]: system for system in plan["systems"]}
    observed = {item["id"]: item for item in manifest.get("checkpoints", [])}
    evaluated = {item["id"]: item for item in context.get("checkpoints", [])}
    for checkpoint in plan["checkpoints"]:
        cid = checkpoint["id"]
        actual, result = observed.get(cid, {}), evaluated.get(cid, {})
        system = systems[checkpoint["system"]]
        paragraphs = [checkpoint["description"],
                      f'{labels["system"]}: {system["id"]} / {system["name"]} ({system["kind"]})',
                      f'{checkpoint["criterion"]} / {labels["test"]}: {checkpoint["test"]}',
                      f'{labels["correlation"]}: {actual.get("correlation_id", labels["missing"])}',
                      f'{labels["result"]}: {result.get("status", "missing")}',
                      f'{labels["expected"]}:', display_json(checkpoint["expected"][state]),
                      f'{labels["actual"]}:', display_json(actual["actual"]) if "actual" in actual else labels["missing"]]
        paragraphs.extend(f'{labels["problems"]}: {problem}' for problem in result.get("problems", []))
        for review in result.get("reviews", []):
            paragraphs.extend([f'{labels["visual_review"]}: {review["at_s"]:g}s / {review["status"]}',
                               f'{labels["expected"]}: {review["expected"]}', f'{labels["actual"]}: {review["observed"]}'])
        paragraphs.extend(f'{labels["visual_review"]}: {problem}' for problem in context.get("review_problems", [])
                          if problem.startswith(cid + ":"))
        sources = list(actual.get("evidence", []))
        if actual.get("video", {}).get("artifact"):
            sources.append(actual["video"]["artifact"])
        paragraphs.append(f'{labels["evidence"]}: {", ".join(sources) or labels["missing"]}')
        if system["kind"] in ("ui", "admin") and not actual.get("video"):
            paragraphs.append(labels["no_video"])
        for card in pages(f'{cid}: {checkpoint["description"]}', paragraphs, labels):
            segments.append({"kind": "card", "checkpoint": cid, "card": card})
        if actual.get("video"):
            segment = actual["video"]
            segments.append({"kind": "clip", "checkpoint": cid, **segment,
                             "label": f'{cid} / {system["name"]} / {correlation} / {labels["raw"]}'})
    ending = [f'{labels["attempt"]}: {context.get("status", "missing")}',
              f'{labels["overall"]}: {overall.get("status", "Unverified")}', ""]
    for checkpoint in plan["checkpoints"]:
        result = evaluated.get(checkpoint["id"], {})
        ending.append(f'{checkpoint["id"]}: {result.get("status", "missing")} / {checkpoint["description"]}')
    for cid in plan["criteria"]:
        result = (criteria or {}).get(cid, {})
        ending.append(f'{cid}: {result.get("effective", result.get("computed", "Unverified"))}')
    for problem in list(dict.fromkeys([*context.get("problems", []), *overall.get("problems", []),
                                       *context.get("review_problems", [])])):
        ending.append(f'{labels["problems"]}: {problem}')
    ending.extend(["", labels["scope_note"], labels["pending"],
                   f'{labels["input"]}: {input_digest}'])
    segments.extend({"kind": "card", "card": card} for card in
                    pages(f'{labels["summary"]}: {overall.get("status", "Unverified")}', ending, labels))
    if sum(segment["kind"] == "card" for segment in segments) > MAX_PAGES:
        raise RecordError("review requires too many text pages; reduce captured fields without omitting required checks")
    return segments


def ass_text(text):
    """A lossless visible escape form, with no untrusted ASS override syntax.

    libass ignores format characters in an override block, so WORD_JOINER is
    not an escape. Encode braces AND backslashes, keeping a literal '\\u007b'
    distinguishable from an original opening brace.
    """
    return "".join(("\\u%04x" % ord(char) if ord(char) <= 0xffff else "\\U%08x" % ord(char))
                   if char in "{}\\" or unicodedata.category(char) in ("Cc", "Cf") else char for char in str(text))


def subtitle_file(path, title, lines, footer, duration, overlay=False):
    header = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {WIDTH}", f"PlayResY: {HEIGHT}",
              "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
              "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
              "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
              "Alignment, MarginL, MarginR, MarginV, Encoding",
              "Style: Default,DejaVu Sans Mono,26,&H00F7F7F7,&H00F7F7F7,&H0010151C,&H0010151C,0,0,0,0,100,100,0,0,1,1,0,7,0,0,0,1",
              "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    centis = math.ceil(duration * 100)
    end = f"{centis // 360000}:{centis // 6000 % 60:02d}:{centis // 100 % 60:02d}.{centis % 100:02d}"
    entries = []
    if overlay:
        entries = [(26, 24 + index * 28, 23, line) for index, line in enumerate(wrapped(title, 76)[:2])]
    else:
        entries.extend((48, 35 + index * 40, 32, line) for index, line in enumerate(title))
        entries.extend((48, 144 + index * 33, 26, line) for index, line in enumerate(lines))
        entries.append((48, 660, 20, footer))
    for x, y, size, line in entries:
        header.append(f"Dialogue: 0,0:00:00.00,{end},Default,,0,0,0,,{{\\pos({x},{y})\\fs{size}}}{ass_text(line)}")
    path.write_text("\n".join(header) + "\n", encoding="utf-8")


def run_ffmpeg(binary, arguments, timeout):
    result = ffmpeg(binary, ["-v", "info", "-y", "-threads", "1", "-filter_threads", "1", *arguments], timeout)
    if result.returncode:
        raise RecordError("ffmpeg could not build the review video: " + result.stderr.strip()[-800:], code=3)
    # libass first logs a missing glyph in the primary font, then may find a
    # suitable CJK fallback. Only the final failure means text is unreadable.
    if re.search(r"failed to find any fallback", result.stderr, re.IGNORECASE):
        raise RecordError("a font cannot display the review text; install fonts for its language and try again", code=3)
    return result


def progress(result, field):
    values = re.findall(r"^" + re.escape(field) + r"=\s*(\d+)\s*$", result.stdout, re.MULTILINE)
    return int(values[-1]) if values else 0


def decoded_duration(binary, source, timeout):
    # Read frames, not a caller-supplied duration or an untrusted container tag.
    result = run_ffmpeg(binary, ["-protocol_whitelist", "file,pipe", "-format_whitelist", VIDEO_FORMATS,
                                "-i", str(source), "-map", "0:v:0", "-an", "-vf", f"setpts=PTS-STARTPTS,fps={FPS}",
                                "-progress", "pipe:1", "-f", "null", "-"], timeout)
    # null muxer's progress ends at the last frame's PTS, excluding the frame
    # itself. Count normalized, decoded frames to include the actual end state.
    duration = progress(result, "frame") / FPS
    if duration <= 0:
        raise RecordError("source video contains no decodable frames", code=3)
    return duration


def publish_encoded(source, target, expected_bytes=None):
    """Publish only a complete encoder output; readers never use a file still being finalized."""
    if not source.is_file() or not source.stat().st_size:
        raise RecordError("ffmpeg did not write a complete video file", code=3)
    if expected_bytes and source.stat().st_size != expected_bytes:
        raise RecordError("ffmpeg output size differs from its completed encode", code=3)
    checksum = sha256_file(source)
    staging = target.with_name(target.name + ".partial")
    with source.open("rb") as incoming, staging.open("xb") as outgoing:
        shutil.copyfileobj(incoming, outgoing)
        outgoing.flush()
        os.fsync(outgoing.fileno())
    if sha256_file(staging) != checksum or sha256_file(source) != checksum:
        raise RecordError("video file changed while being finalized", code=3)
    staging.replace(target)


def encode(binary, scratch, segments, sources, timeout):
    """Return movie and chapter times, retaining every ordered checkpoint."""
    duration_by_source = {}
    for segment in segments:
        if segment["kind"] != "clip":
            continue
        source = sources.get(segment["artifact"])
        if source is None:
            raise RecordError(f'{segment["artifact"]}: source recording is missing or not intact')
        if source not in duration_by_source:
            duration_by_source[source] = decoded_duration(binary, source, timeout)
        start, end = segment["start_s"], segment["end_s"]
        if not finite_number(start) or not finite_number(end) or not 0 <= start < end:
            raise RecordError("source video interval must have finite 0 <= start_s < end_s")
        if end > duration_by_source[source] + 0.001:
            raise RecordError(f'{segment["artifact"]}: checkpoint interval ends after the decoded video '
                              f'({end:g}s > {duration_by_source[source]:g}s)')
    outputs, chapters, clock = [], [], 0.0
    for index, segment in enumerate(segments):
        captions = scratch / f"segment-{index:04d}.ass"
        target = scratch / f"segment-{index:04d}.mp4"
        working = scratch / f"encoding-{index:04d}.mp4"
        if segment["kind"] == "card":
            card = segment["card"]
            duration = card["duration_s"]
            subtitle_file(captions, card["title"], card["lines"], card["footer"], duration)
            inputs = ["-f", "lavfi", "-i", f"color=c=0x10151c:s={WIDTH}x{HEIGHT}:r={FPS}"]
            filters = []
        else:
            duration = segment["end_s"] - segment["start_s"]
            subtitle_file(captions, segment["label"], [], "", duration, overlay=True)
            inputs = ["-protocol_whitelist", "file,pipe", "-format_whitelist", VIDEO_FORMATS,
                      "-ss", str(segment["start_s"]), "-i", str(sources[segment["artifact"]])]
            # Reserve a separate heading band: source UI pixels must never be
            # hidden behind the role/correlation label.
            filters = [f"scale={WIDTH}:{HEIGHT - 90}:force_original_aspect_ratio=decrease",
                       f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:90+({HEIGHT - 90}-ih)/2", "setsar=1", f"fps={FPS}", "setpts=PTS-STARTPTS",
                       "drawbox=x=0:y=0:w=iw:h=90:color=black@0.65:t=fill"]
        # Temporary names contain only controlled ASCII; subtitle syntax never sees record strings.
        filters.append("subtitles=" + str(captions))
        result = run_ffmpeg(binary, [*inputs, "-map", "0:v:0", "-an", "-map_metadata", "-1",
                                    "-vf", ",".join(filters), "-t", f"{duration:.9f}",
                                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                                    "-pix_fmt", "yuv420p", "-r", str(FPS), "-threads", "1",
                                    "-progress", "pipe:1", str(working)], timeout)
        frames = progress(result, "frame")
        if frames / FPS < duration - 1 / FPS - 0.001:
            raise RecordError("ffmpeg did not encode the complete checkpoint interval", code=3)
        publish_encoded(working, target, expected_bytes=progress(result, "total_size"))
        until = clock + frames / FPS
        cid = segment.get("checkpoint")
        if cid:
            if chapters and chapters[-1]["checkpoint"] == cid:
                chapters[-1]["end_s"] = round(until, 6)
            else:
                chapters.append({"checkpoint": cid, "start_s": round(clock, 6), "end_s": round(until, 6)})
        outputs.append(target)
        clock = until
    concat = scratch / "segments.txt"
    concat.write_text("".join(f"file '{path.name}'\n" for path in outputs), encoding="utf-8")
    target = scratch / "review.mp4"
    working = scratch / "review-encoding.mp4"
    run_ffmpeg(binary, ["-protocol_whitelist", "file,pipe", "-f", "concat", "-safe", "1",
                        "-i", str(concat), "-map", "0:v:0", "-an", "-c:v", "copy", "-map_metadata", "-1",
                        "-movflags", "+faststart", str(working)], timeout)
    publish_encoded(working, target)
    decoded = decoded_duration(binary, target, timeout)
    if abs(decoded - clock) > 2 / FPS + 0.001:
        raise RecordError("the completed review movie does not contain the full checkpoint timeline", code=3)
    return target, chapters, round(clock, 6)


def create(out, use_case_id, run_id, timeout):
    import scenarios
    from vrecord import evaluate_all
    binary = shutil.which("ffmpeg")
    if not binary:
        raise RecordError("ffmpeg not found; use-case review video was not created", code=3)
    with tempfile.TemporaryDirectory(prefix="verify-scan-video-") as name:
        scratch = Path(name)
        with locked(out):
            record = load(out)
            evaluation, broken, invalid = evaluate_all(out, record, include_use_cases=False)
            context = scenarios.review_context(out, record, use_case_id, run_id, evaluation=evaluation)
            if context["run"]["label"] not in COMPARISON_LABELS:
                raise RecordError("a use-case review movie requires a head or base attempt")
            digest = scenarios.use_case_input_digest(out, record, context["plan"], context["run"], evaluation=evaluation)
            overall = scenarios.evaluate_use_cases(out, record, evaluation=evaluation, broken=broken,
                                                   invalid=invalid, require_video=False)[use_case_id]
            context["review_problems"] = scenarios.review_problems(out, record, context["plan"], context, evaluation=evaluation)
            if context["review_problems"] and overall["status"] == "Verified":
                overall = {**overall, "status": "Partial"}
            arts = {artifact["id"]: artifact for artifact in record["artifacts"]}
            criteria = {criterion["id"]: criterion for criterion in record["criteria"]}
            observed = {cp["id"]: cp for cp in (context.get("manifest") or {}).get("checkpoints", [])}
            for checkpoint, result in zip(context["plan"]["checkpoints"], context["checkpoints"]):
                video = observed.get(checkpoint["id"], {}).get("video", {})
                criterion = criteria.get(checkpoint["criterion"], {})
                result["reviews"] = []
                for observation, status in zip(criterion.get("observations", []), evaluation.get(criterion.get("id"), {}).get("observations", [])):
                    frame = arts.get(observation["artifact"], {})
                    at = frame.get("at_s")
                    if (observation["level"] == "video" and observation.get("state", "after") == context["state"]
                            and video and frame.get("derived_from") == video["artifact"] and finite_number(at)
                            and video["start_s"] <= at <= video["end_s"]):
                        result["reviews"].append({"at_s": at, "status": status[0], "expected": observation["expected"],
                                                  "observed": observation["observed"]})
            segments = story(context, overall, digest, record["meta"].get("lang", "ja"), evaluation)
            origins, frozen = {}, {}
            for aid in source_ids(context):
                artifact = arts.get(aid)
                if not artifact or aid in broken:
                    raise RecordError(f"{aid}: source evidence is missing or changed; cannot present it in a review movie")
                if artifact.get("run") != run_id or artifact["kind"] in ("review_video", "narration"):
                    raise RecordError(f"{aid}: source evidence does not belong to this recorded attempt")
                origins[aid] = artifact["sha256"]
                if artifact["kind"] == "video":
                    frozen[aid] = scratch / (aid + Path(artifact["path"]).suffix)
                    shutil.copyfile(safe_artifact_path(out, artifact["path"]), frozen[aid])
                    if sha256_file(frozen[aid]) != artifact["sha256"]:
                        raise RecordError(f"{aid}: source video changed while being copied")
            snapshot = copy.deepcopy(context)
        movie, chapters, duration = encode(binary, scratch, segments, frozen, timeout)
        named = scratch / f"{use_case_id}-{run_id}-review.mp4"
        movie.rename(named)
        with locked(out):
            record = load(out)
            current = scenarios.review_context(out, record, use_case_id, run_id)
            if scenarios.use_case_input_digest(out, record, current["plan"], current["run"]) != digest:
                raise RecordError("use-case evidence or results changed while generating the review; run use_case_video.py again")
            arts = {artifact["id"]: artifact for artifact in record["artifacts"]}
            broken = artifact_problems(out, record)
            if any(aid in broken or arts.get(aid, {}).get("sha256") != checksum for aid, checksum in origins.items()):
                raise RecordError("source evidence changed while generating the review video")
            with registering(out, record):
                entry = register_artifact(out, record, named, "review_video", use_case=use_case_id, run=run_id,
                                          commit=snapshot["run"].get("commit"), input_sha256=digest,
                                          sources=sorted(origins), chapters=chapters, video_duration_s=duration)
                save(out, record)
        return entry


def main(argv=None):
    wait_for_own_children()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("use_case")
    parser.add_argument("--run", required=True)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        if not finite_number(args.timeout) or args.timeout <= 0:
            raise RecordError("--timeout must be finite and greater than zero")
        entry = create(args.out, args.use_case, args.run, args.timeout)
        print(f'{entry["id"]} review_video {args.use_case}/{args.run}: {entry["path"]} '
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
