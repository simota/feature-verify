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
from keyframes import VIDEO_FORMATS, ffmpeg, ffmpeg_failed  # noqa: E402
from review_text import MISSING, comparison_rows  # noqa: E402
from vrecord import (COMPARISON_LABELS, RecordError, artifact_problems, finite_number, load, locked,  # noqa: E402
                     register_artifact, registering, safe_artifact_path, save,
                     sha256_file, wait_for_own_children)

FPS = 24
WIDTH, HEIGHT = 1280, 720
MIN_CARD_SECONDS = 5
LINE_WIDTH = 70
TITLE_WIDTH = 58
PAGE_LINES = 14
COMPARE_WIDTH = 36
OVERLAY_HEIGHT = 90
# Lines a clip's caption band shows at once, the same limit as narrate.PLAYER_LINES.
OVERLAY_LINES = 2
# Columns of the band's 24px monospace text that fit in 1280px less its 24px margins.
OVERLAY_WIDTH = 84
# Every segment carries the same colour tags. A clip from a recording (often bt470bg) next to an
# untagged card makes a decoder reconfigure its filter graph at the join, restarting fps-filter
# timestamps, so the finished movie fails its own decode check.
COLOR_TAGS = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
MAX_PAGES = 240
MAX_TEXT = 200_000
TEXT = {
    "en": {
        "review": "Use-case review", "run": "Run", "correlation": "Entity / correlation",
        "scope": "Declared acceptance criteria", "before": "Before (base)", "after": "After (head)",
        "expected": "Expected", "actual": "Actual", "missing": "NOT CAPTURED",
        "system": "Application / system", "test": "Test", "evidence": "Source evidence",
        "problems": "Gaps and failures", "summary": "Verification summary",
        "attempt": "This attempt", "overall": "Recorded use-case evaluation before saving this movie",
        "raw": "Recorded source interval", "no_video": "No source video for this checkpoint",
        "scope_note": "This review covers only the declared criteria and checkpoints.",
        "derived": "Derived review; the original recordings and evidence are retained.",
        "escaped": "Braces and backslashes are displayed as literal Unicode escapes.",
        "pending": "Missing or failed checks remain unverified; a movie does not prove them.",
        "page": "Page", "checkpoint": "Checkpoint", "result": "Result",
        "criteria": "Acceptance criterion results", "input": "Review input SHA-256", "visual_review": "Recorded visual review",
        "total": "Checkpoints", "ok": "PASS", "failed": "FAIL", "weak": "WEAK EVIDENCE",
        "position": "Position", "key_missing": "MISSING KEY / ITEM", "comparison": "Expected / Actual comparison",
        "equal": "MATCH", "different": "DIFFERENT", "absent": "MISSING", "field": "Field",
        "comparison_note": "Field differences explain the data; they do not replace the recorded verdict.",
        "snapshot": "Evaluation snapshot before this movie is saved. Re-render and gate for the latest completion result.",
        "no_reviews": "No measured, reviewed keyframe in this interval",
        "review_gaps": "Raw-video review gaps", "continued": "Continued", "details": "Checkpoint details",
        "Verified": "Verified", "Failed": "Failed", "Partial": "Partial", "Unverified": "Unverified",
        "NotApplicable": "Not applicable", "sources_digest": "Input digest includes raw evidence and recorded judgments.",
        "check": "Check", "observation": "Observation", "lead": "What to check",
        "outcome": "What happened and the result", "provenance": "Evidence and provenance",
        "follows": "Expected / actual and the result follow this recording",
    },
    "ja": {
        "review": "ユースケースの検証動画", "run": "実行", "correlation": "対象データ・照合ID",
        "scope": "対象の受け入れ基準", "before": "変更前（base）", "after": "変更後（head）",
        "expected": "期待値", "actual": "実測値", "missing": "未収集",
        "system": "アプリケーション・システム", "test": "テスト", "evidence": "元の証拠",
        "problems": "不足・失敗", "summary": "検証結果", "attempt": "この実行",
        "overall": "動画保存前の記録済みユースケース判定", "raw": "元の録画の該当区間",
        "no_video": "この確認項目の元動画はありません", "scope_note": "宣言した受け入れ基準と確認項目の範囲を示します。",
        "derived": "確認用の派生動画です。元の録画と証拠も保存されています。",
        "escaped": "波括弧・バックスラッシュは文字を表す Unicode エスケープで表示します。",
        "pending": "不足・失敗は未検証のままです。動画の存在だけでは確認済みになりません。",
        "page": "ページ", "checkpoint": "確認項目", "result": "結果",
        "criteria": "受け入れ基準の判定", "input": "検証内容の SHA-256", "visual_review": "記録された映像レビュー",
        "total": "チェックポイント", "ok": "成功", "failed": "失敗", "weak": "弱い証拠",
        "position": "位置", "key_missing": "キー・要素なし", "comparison": "期待値 / 実測値の比較",
        "equal": "一致", "different": "不一致", "absent": "欠落", "field": "フィールド",
        "comparison_note": "差分は値の説明です。記録された判定を書き換えません。",
        "snapshot": "この動画の保存前の評価です。最新の完了判定は再描画・ゲートで確認してください。",
        "no_reviews": "区間内の測定時刻を持つレビュー済みキーフレームなし",
        "review_gaps": "元映像のレビュー不足", "continued": "続き", "details": "チェックポイントの詳細",
        "Verified": "確認済み", "Failed": "失敗", "Partial": "一部確認", "Unverified": "未確認",
        "NotApplicable": "対象外", "sources_digest": "入力ダイジェストは元証拠と記録済み評価を含みます。",
        "check": "チェック", "observation": "観察", "lead": "確認する内容",
        "outcome": "実際の結果と判定", "provenance": "証拠と来歴",
        "follows": "期待値・実測値と判定はこの録画の後に表示します",
    },
}

# Presentation colours only. Verdicts always come from scenarios/vrecord.
COLOURS = {"ok": "70DB9B", "Verified": "70DB9B", "failed": "FF8C91", "Failed": "FF8C91",
           "weak": "F4CA6A", "Partial": "F4CA6A", "missing": "A9B3C2", "Unverified": "A9B3C2",
           "NotApplicable": "A9B3C2", "equal": "70DB9B", "different": "F4CA6A"}


def status_text(status, labels):
    label = labels.get(status, status)
    return status if label == status else f"{status} / {label}"


def measured_time(seconds):
    # str(float) retains the recorded precision; :g silently rounds to six
    # significant digits, which can misidentify a reviewed frame in a long clip.
    return str(seconds).removesuffix(".0")


def display_width(text):
    return sum(0 if unicodedata.combining(char) else
               2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in ass_text(text))


def reading_duration(lines):
    """Allow setup time plus reading at 18 display cells/second, never cap a dense page."""
    cells = sum(display_width(line) for line in lines)
    seconds = max(MIN_CARD_SECONDS, 2 + len(lines) * 0.7, 2 + cells / 18)
    return math.ceil(seconds * FPS) / FPS


def display_json(value):
    """Keep JSON types visible: false, 0, null, an empty string and missing differ."""
    compact = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    if len(wrapped(compact)) == 1:
        return compact
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)


def wrapped(text, width=LINE_WIDTH):
    """Wrap also CJK/long JSON tokens, using display cells rather than byte lengths."""
    result = []
    # Only explicit paragraph newlines are layout. Tabs, CR, Unicode line
    # separators and bidi controls are visible escapes, never silently lost.
    for paragraph in str(text).split("\n"):
        line, count = "", 0
        for char in paragraph:
            # Measure the exact safe text libass will draw, including literal
            # Unicode escapes. Braces must not expand beyond the right edge.
            size = display_width(char)
            while line and count + size > width:
                boundary = line.rfind(" ")
                if boundary > len(line) // 2:
                    # Keep the boundary space: JSON string values can contain
                    # significant repeated or trailing whitespace.
                    result.append(line[:boundary + 1])
                    line = line[boundary + 1:]
                    count = display_width(line)
                else:
                    result.append(line)
                    line, count = "", 0
            line += char
            count += size
        result.append(line)
    return result


def pages(title, paragraphs, labels, status="missing", page_lines=PAGE_LINES):
    text = "\n".join(str(value) for value in paragraphs)
    if len(text) > MAX_TEXT:
        raise RecordError("checkpoint text is too large for a complete review video; capture the required fields only")
    lines = wrapped(text)
    chunks = [lines[i:i + page_lines] for i in range(0, len(lines), page_lines)]
    headings = wrapped(title, TITLE_WIDTH)
    if len(headings) > 2:
        # Preserve a long title in the paginated body rather than clipping it.
        chunks = [*pages(labels["review"], [title, text], labels, status, page_lines)]
        return chunks
    return [{"title": headings, "lines": chunk,
             "status": status, "footer": f'{labels["page"]} {i + 1}/{len(chunks)}',
             "duration_s": reading_duration([*headings, *chunk])}
            for i, chunk in enumerate(chunks)]


def summary_pages(title, paragraphs, labels, status, counts, run_id):
    """Repeat the result, counts and run on each page, even for very long titles."""
    run_label = run_id
    if display_width(run_id) > 36:
        paragraphs = [f'{labels["run"]}: {run_id}', *paragraphs]
        run_label = labels["run"] + " / " + labels["details"]
    cards = pages(title, paragraphs, labels, status, page_lines=8)
    for card in cards:
        card.update(layout="summary", result=status_text(status, labels), counts=counts,
                    count_labels={key: labels[key] for key in counts}, run_id=run_id,
                    run_label=run_label,
                    total=f'{labels["total"]}: {sum(counts.values())}')
        card["duration_s"] = reading_duration([*card["title"], card["result"], run_id,
                                               *card["lines"], *card["count_labels"].values()])
    return cards


def comparison_pages(title, expected, actual, labels, status):
    """Lay out complete aligned fields; a long field continues on subsequent pages."""
    rows = comparison_rows(expected, actual, missing_label=labels["key_missing"], max_text=MAX_TEXT)
    if len(title) > MAX_TEXT:
        raise RecordError("checkpoint text is too large for a complete review video")
    headings = wrapped(title, TITLE_WIDTH)
    chunks, pending = [], []
    if len(headings) > 2:
        headings = wrapped(labels["comparison"], TITLE_WIDTH)
        title_lines = [{"path": line, "status": "missing"} for line in wrapped(title)]
        chunks.extend(title_lines[i:i + PAGE_LINES] for i in range(0, len(title_lines), PAGE_LINES))
    for field_index, row in enumerate(rows, 1):
        mark = labels["absent" if row["status"] == "missing" else row["status"]]
        identifier = f'{labels["field"]} {field_index} | {mark}'
        display = [{"path": line, "status": row["status"]}
                   for line in wrapped(f'{identifier} | {row["path"]}')]
        left = wrapped(row["expected"], COMPARE_WIDTH)
        right = wrapped(labels["missing"] if actual is MISSING else row["actual"], COMPARE_WIDTH)
        for index in range(max(len(left), len(right))):
            display.append({"expected": left[index] if index < len(left) else "",
                            "actual": right[index] if index < len(right) else "", "status": row["status"]})
        if len(display) <= PAGE_LINES:
            if len(pending) + len(display) > PAGE_LINES:
                chunks.append(pending)
                pending = []
            pending.extend(display)
        else:
            if pending:
                chunks.append(pending)
                pending = []
            chunks.append(display[:PAGE_LINES])
            remaining = display[PAGE_LINES:]
            while remaining:
                continuation = {"path": f'{identifier} | {labels["continued"]}', "status": row["status"]}
                chunks.append([continuation, *remaining[:PAGE_LINES - 1]])
                remaining = remaining[PAGE_LINES - 1:]
    if pending:
        chunks.append(pending)
    cards = []
    for index, chunk in enumerate(chunks):
        # lines is also a plain-text representation for accessibility/testing;
        # rendering uses the aligned cells rather than this joined form.
        lines = [item["path"] if "path" in item else item["expected"] + " | " + item["actual"] for item in chunk]
        card = {"layout": "comparison", "title": headings, "lines": lines, "rows": chunk,
                "status": status, "columns": [labels["expected"], labels["actual"]],
                "note": labels["comparison_note"], "footer": f'{labels["page"]} {index + 1}/{len(chunks)}',
                "duration_s": reading_duration([title, *lines, labels["comparison_note"]])}
        cards.append(card)
    return cards


def expected_lines(value, labels):
    """The expected value as one `path = value` line per field: braces would show as escapes."""
    rows = comparison_rows(value, value, missing_label=labels["key_missing"], max_text=MAX_TEXT)
    if rows[0]["expected_type"] not in ("object", "array") or len(rows) == 1:
        return [f'{labels["expected"]}: {rows[0]["expected"]}']
    return [f'{labels["expected"]}:', *(f'{row["path"]} = {row["expected"]}' for row in rows[1:])]


def clip_overlay(fields, duration, labels):
    """Use only the reserved 90px band. Overflow rotates, never truncates the clip or text."""
    lines = [line for field in fields for line in wrapped(field, OVERLAY_WIDTH)]
    panels = [lines[i:i + OVERLAY_LINES] for i in range(0, len(lines), OVERLAY_LINES)]
    # What to check precedes the clip and its result follows it on readable
    # cards. A short clip may not offer enough time to cycle it all; keep a
    # stable CP identity and point to those cards instead of flashing text.
    if len(panels) > 1 and len(panels) * 3 > duration:
        identity = wrapped(fields[0], OVERLAY_WIDTH)
        if len(identity) > OVERLAY_LINES - 1:
            short_id = fields[0].split(" | ", 1)[0]
            identity = [short_id if display_width(short_id) <= OVERLAY_WIDTH else labels["checkpoint"]]
        panels = [[*identity, labels["follows"]]]
    return [{"start_s": duration * i / len(panels), "end_s": duration * (i + 1) / len(panels), "lines": panel}
            for i, panel in enumerate(panels)]


def source_ids(context):
    run, manifest = context["run"], context.get("manifest") or {}
    ids = set(run.get("artifacts", []))
    for key in ("log", "junit_artifact", "junit_paths_artifact"):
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


def story(context, overall, input_digest, lang="ja", criteria=None, statements=None):
    """Presentation data is built from the evaluator, never a caller-supplied success flag."""
    labels = TEXT.get(lang, TEXT["en"])
    plan, run = context["plan"], context["run"]
    manifest = context.get("manifest") or {}
    state = "before" if run["label"] == "base" else "after"
    correlation = manifest.get("correlation_id", labels["missing"])
    systems = {system["id"]: system for system in plan["systems"]}
    observed = {item["id"]: item for item in manifest.get("checkpoints", [])}
    evaluated = {item["id"]: item for item in context.get("checkpoints", [])}
    counts = {key: sum(evaluated.get(cp["id"], {}).get("status", "missing") == key for cp in plan["checkpoints"])
              for key in ("ok", "failed", "weak", "missing")}
    overall_status = overall.get("status", "Unverified")
    # The movie explains itself: open with what is verified and the result,
    # walk each checkpoint, and keep provenance after the checkpoints.
    intro = [plan["title"], f'{labels["system"]}: ' + ", ".join(
                 f'{system["name"]} ({system["kind"]})' for system in plan["systems"]),
             f'{labels["attempt"]}: {status_text(context.get("status", "missing"), labels)}',
             f'{labels["scope"]}:',
             *(f'{cid}: {(statements or {}).get(cid, labels["missing"])}' for cid in plan["criteria"]),
             f'{labels["review_gaps"]}: {len(context.get("review_problems", []))}',
             *context.get("review_problems", [])]
    segments = [{"kind": "card", "section": "intro", "card": card} for card in
                summary_pages(f'{plan["id"]} / {labels[state]}', intro, labels, overall_status, counts, run["id"])]
    details = []
    for position, checkpoint in enumerate(plan["checkpoints"], 1):
        cid = checkpoint["id"]
        actual, result = observed.get(cid, {}), evaluated.get(cid, {})
        system = systems[checkpoint["system"]]
        status = result.get("status", "missing")
        sources = list(dict.fromkeys([*actual.get("evidence", []),
                                     *([actual["video"]["artifact"]] if actual.get("video") else [])]))
        measured = ", ".join(measured_time(review["at_s"]) + "s" for review in result.get("reviews", []))
        source_label = ", ".join(sources) or labels["missing"]
        location = f'{position} / {len(plan["checkpoints"])}'
        # What to check, the screen, then what happened and why: each
        # checkpoint reads on its own; only provenance waits for the appendix.
        lead = [checkpoint["description"],
                f'{checkpoint["criterion"]}: {(statements or {}).get(checkpoint["criterion"], labels["missing"])}',
                f'{labels["system"]}: {system["name"]} ({system["kind"]})',
                *expected_lines(checkpoint["expected"][state], labels)]
        outcome = [f'{labels["result"]}: {status_text(status, labels)}']
        if "actual" not in actual:
            outcome.append(f'{labels["actual"]}: {labels["missing"]}')
        outcome.extend(f'{labels["problems"]}: {problem}' for problem in result.get("problems", []))
        for review in result.get("reviews", []):
            outcome.extend([f'{labels["visual_review"]}: {measured_time(review["at_s"])}s / {status_text(review["status"], labels)}',
                            f'{labels["expected"]}: {review["expected"]}', f'{labels["actual"]}: {review["observed"]}'])
        outcome.extend(f'{labels["visual_review"]}: {problem}' for problem in context.get("review_problems", [])
                       if problem.startswith(cid + ":"))
        provenance = [f'{labels["system"]}: {system["id"]} / {system["name"]} ({system["kind"]})',
                      f'{checkpoint["criterion"]} / {labels["test"]}: {checkpoint["test"]}',
                      f'{labels["correlation"]}: {actual.get("correlation_id", labels["missing"])}',
                      f'{labels["evidence"]}: {source_label}']
        provenance.extend(f'{labels["visual_review"]}: {measured_time(review["at_s"])}s / '
                          f'{labels["evidence"]}: {review.get("artifact", source_label)}'
                          for review in result.get("reviews", []))
        if actual.get("video"):
            video = actual["video"]
            provenance.append(f'{labels["raw"]}: {measured_time(video["start_s"])}s - {measured_time(video["end_s"])}s')
            if not measured:
                outcome.append(labels["no_reviews"])
        if system["kind"] in ("ui", "admin") and not actual.get("video"):
            outcome.append(labels["no_video"])
        main = [{"kind": "card", "section": "lead", "card": card}
                for card in pages(f'{cid} / {location}: {labels["lead"]}', lead, labels, status)]
        if actual.get("video"):
            segment = actual["video"]
            fields = [f'{cid} | {location} | {status_text(status, labels)} | {checkpoint["description"]}',
                      *(f'{labels["expected"]}: {review["expected"]} | {labels["actual"]}: {review["observed"]}'
                        for review in result.get("reviews", [])),
                      f'{system["name"]} ({system["kind"]}) | {checkpoint["criterion"]} | {run["id"]}',
                      f'{labels["evidence"]}: {source_label} | {labels["visual_review"]}: {measured or labels["no_reviews"]}']
            main.append({"kind": "clip", **segment, "status": status, "label": "\n".join(fields),
                         "overlay": clip_overlay(fields, segment["end_s"] - segment["start_s"], labels)})
        main.extend({"kind": "card", "section": "comparison", "card": card}
                    for card in comparison_pages(f'{cid} / {labels["comparison"]}', checkpoint["expected"][state],
                                                 actual.get("actual", MISSING), labels, status))
        main.extend({"kind": "card", "section": "outcome", "card": card}
                    for card in pages(f'{cid} / {labels["outcome"]}', outcome, labels, status))
        segments.extend({**item, "checkpoint": cid} for item in main)
        details.extend({"kind": "card", "section": "provenance", "detail_of": cid, "card": card}
                       for card in pages(f'{cid} / {location} / {labels["provenance"]}', provenance, labels, status))
    segments.extend(details)
    ending = [f'{plan["id"]}: {plan["title"]}',
              f'{labels["attempt"]}: {status_text(context.get("status", "missing"), labels)}',
              f'{labels["overall"]}: {status_text(overall_status, labels)}',
              f'{labels["run"]}: {run["id"]} / {labels[state]}',
              f'Commit: {run.get("commit", labels["missing"])}', f'{labels["correlation"]}: {correlation}']
    for system in plan["systems"]:
        revision = manifest.get("systems", {}).get(system["id"], labels["missing"])
        ending.append(f'{labels["system"]}: {system["id"]} / {system["name"]} ({system["kind"]}): {revision}')
    ending.append("")
    for checkpoint in plan["checkpoints"]:
        result = evaluated.get(checkpoint["id"], {})
        ending.append(f'{checkpoint["id"]}: {status_text(result.get("status", "missing"), labels)} / {checkpoint["description"]}')
        ending.extend(f'{checkpoint["id"]}: {note}' for note in result.get("problems", []))
    ending.append(labels["criteria"])
    for cid in plan["criteria"]:
        result = (criteria or {}).get(cid, {})
        ending.append(f'{cid}: {status_text(result.get("effective", result.get("computed", "Unverified")), labels)}'
                      f' / {(statements or {}).get(cid, labels["missing"])}')
        for level, (status, note) in result.get("levels", {}).items():
            if status != "ok":
                ending.append(f'{cid} / {level}: {status_text(status, labels)} / {note}')
        for section, label in (("checks", "check"), ("observations", "observation")):
            for index, (status, note) in enumerate(result.get(section, []), 1):
                if status != "ok":
                    ending.append(f'{cid} / {labels[label]} {index}: {status_text(status, labels)} / {note}')
    for problem in list(dict.fromkeys([*context.get("problems", []), *overall.get("problems", []),
                                       *overall.get("before_gaps", []), *context.get("review_problems", [])])):
        ending.append(f'{labels["problems"]}: {problem}')
    ending.extend(["", labels["scope_note"], labels["pending"], labels["snapshot"], labels["derived"],
                   labels["escaped"], labels["sources_digest"], f'{labels["input"]}:', input_digest])
    segments.extend({"kind": "card", "section": "summary", "card": card} for card in
                    pages(f'{labels["summary"]}: {status_text(overall_status, labels)}', ending, labels, overall_status))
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
                   if char in "{}\\" or unicodedata.category(char) in ("Cc", "Cf", "Cs", "Zl", "Zp")
                   else char for char in str(text))


def subtitle_file(path, title, lines, footer, duration, overlay=False, card=None, panels=None):
    header = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {WIDTH}", f"PlayResY: {HEIGHT}",
              "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
              "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
              "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
              "Alignment, MarginL, MarginR, MarginV, Encoding",
              "Style: Default,DejaVu Sans Mono,26,&H00F7F7F7,&H00F7F7F7,&H0010151C,&H0010151C,0,0,0,0,100,100,0,0,1,1,0,7,0,0,0,1",
              "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    def stamp(seconds):
        centis = math.ceil(seconds * 100)
        return f"{centis // 360000}:{centis // 6000 % 60:02d}:{centis // 100 % 60:02d}.{centis % 100:02d}"

    def colour(status):
        rgb = COLOURS.get(status, COLOURS["missing"])
        return rgb[4:6] + rgb[2:4] + rgb[0:2]

    def text(x, y, size, line, status=None, bold=False, start=0, end=duration):
        override = f"\\pos({x},{y})\\fs{size}\\b{int(bold)}"
        if status:
            override += f"\\1c&H{colour(status)}&"
        header.append(f"Dialogue: 1,{stamp(start)},{stamp(end)},Default,,0,0,0,,{{{override}}}{ass_text(line)}")

    def box(x, y, width, height, status, alpha="00"):
        header.append(f"Dialogue: 0,0:00:00.00,{stamp(duration)},Default,,0,0,0,,"
                      f"{{\\pos({x},{y})\\p1\\bord0\\shad0\\1c&H{colour(status)}&\\1a&H{alpha}&}}"
                      f"m 0 0 l {width} 0 l {width} {height} l 0 {height}")

    card = card or {}
    status = card.get("status", "missing")
    if overlay:
        for panel in panels or clip_overlay([title], duration, TEXT["en"]):
            for index, line in enumerate(panel["lines"]):
                text(24, HEIGHT - OVERLAY_HEIGHT + 12 + index * 34, 24, line, start=panel["start_s"], end=panel["end_s"])
    else:
        box(0, 0, WIDTH, 7, status)
        for index, line in enumerate(title):
            text(48, 32 + index * 40, 32, line, bold=True)
        if card.get("layout") == "summary":
            text(48, 132, 38, card["result"], status, bold=True)
            text(48, 186, 22, card["run_label"])
            text(664, 186, 22, card["total"])
            for index, (key, count) in enumerate(card["counts"].items()):
                x = 48 + index * 298
                box(x, 226, 278, 77, key, "E8")
                text(x + 14, 230, 18, card["count_labels"][key], key)
                text(x + 14, 255, 32, str(count), key, bold=True)
            for index, line in enumerate(lines):
                text(48, 326 + index * 34, 26, line)
        elif card.get("layout") == "comparison":
            text(48, 120, 25, card["columns"][0], bold=True)
            text(664, 120, 25, card["columns"][1], bold=True)
            box(636, 156, 2, 440, "missing", "80")
            for index, row in enumerate(card["rows"]):
                y = 162 + index * 31
                if "path" in row:
                    text(48, y, 22, row["path"], row["status"], bold=True)
                else:
                    if row["status"] != "equal":
                        box(44, y - 1, 1188, 30, row["status"], "ED")
                    text(48, y, 24, row["expected"], row["status"])
                    text(664, y, 24, row["actual"], row["status"])
            for index, line in enumerate(wrapped(card["note"], 100)):
                text(48, 614 + index * 23, 18, line, "missing")
        else:
            for index, line in enumerate(lines):
                text(48, 148 + index * 33, 26, line)
        text(48, 670, 18, footer, "missing")
    path.write_text("\n".join(header) + "\n", encoding="utf-8")


def run_ffmpeg(binary, arguments, timeout, cwd=None):
    options = {} if cwd is None else {"cwd": cwd}
    result = ffmpeg(binary, ["-v", "level+info", "-xerror", "-y", "-threads", "1", "-filter_threads", "1", *arguments],
                    timeout, **options)
    # Some decoders log damaged frames but return zero, even with -xerror.
    # Never turn error-concealed or duplicated source frames into successful evidence.
    if ffmpeg_failed(result):
        raise RecordError("ffmpeg could not build the review video: " + result.stderr.strip()[-800:], code=3)
    # libass first logs a missing glyph in the primary font, then may find a
    # suitable CJK fallback. Only the final failure means text is unreadable.
    if re.search(r"failed to find any fallback", result.stderr, re.IGNORECASE):
        raise RecordError("a font cannot display the review text; install fonts for its language and try again", code=3)
    return result


def progress(result, field):
    values = re.findall(r"^" + re.escape(field) + r"=\s*(\d+)\s*$", result.stdout, re.MULTILINE)
    return int(values[-1]) if values else 0


def has_subtitles(binary, timeout):
    # Without libass the filter graph fails to parse "subtitles=/path" with a
    # misleading "No option name" error, so name the missing build option instead.
    return bool(re.search(r"^\s*\S+\s+subtitles\s", ffmpeg(binary, ["-filters"], timeout).stdout, re.MULTILINE))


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
    # Resolve PATH entries relative to the caller before changing the encoder's
    # cwd. shutil.which can itself return a relative path (e.g. PATH=bin).
    executable = shutil.which(binary)
    if executable is not None:
        binary = os.path.abspath(executable)
    scratch = scratch.resolve()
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
    if not has_subtitles(binary, timeout):
        raise RecordError("ffmpeg has no subtitles filter; install an ffmpeg built with libass", code=3)
    outputs, chapters, clock = [], [], 0.0
    for index, segment in enumerate(segments):
        captions = scratch / f"segment-{index:04d}.ass"
        target = scratch / f"segment-{index:04d}.mp4"
        working = scratch / f"encoding-{index:04d}.mp4"
        if segment["kind"] == "card":
            card = segment["card"]
            duration = card["duration_s"]
            subtitle_file(captions, card["title"], card["lines"], card["footer"], duration, card=card)
            inputs = ["-f", "lavfi", "-i", f"color=c=0x10151c:s={WIDTH}x{HEIGHT}:r={FPS}"]
            filters = [COLOR_TAGS]
        else:
            duration = segment["end_s"] - segment["start_s"]
            subtitle_file(captions, segment["label"], [], "", duration, overlay=True, panels=segment.get("overlay"))
            inputs = ["-protocol_whitelist", "file,pipe", "-format_whitelist", VIDEO_FORMATS,
                      "-ss", str(segment["start_s"]), "-i", str(sources[segment["artifact"]].resolve())]
            # Reserve a separate caption band at the bottom: source UI pixels must
            # never be hidden behind the role/correlation label.
            filters = [f"scale={WIDTH}:{HEIGHT - OVERLAY_HEIGHT}:force_original_aspect_ratio=decrease"
                       ":out_color_matrix=bt709:out_range=tv",
                       f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:({HEIGHT - OVERLAY_HEIGHT}-ih)/2",
                       "setsar=1", f"fps={FPS}", "setpts=PTS-STARTPTS",
                       f"drawbox=x=0:y={HEIGHT - OVERLAY_HEIGHT}:w=iw:h={OVERLAY_HEIGHT}:color=black@0.72:t=fill", COLOR_TAGS]
        # Only the generated basename enters filtergraph syntax. The temporary
        # parent path can contain commas, quotes, brackets or colons; pass it
        # as cwd instead of trying to escape it through two filter parsers.
        filters.append("subtitles=" + captions.name)
        result = run_ffmpeg(binary, [*inputs, "-map", "0:v:0", "-an", "-map_metadata", "-1",
                                    "-vf", ",".join(filters), "-t", f"{duration:.9f}",
                                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                                    "-pix_fmt", "yuv420p", "-r", str(FPS), "-threads", "1",
                                    # Every segment carries the same chroma siting. A VP8 source keeps
                                    # "center" while generated cards get "left"; when the concatenated
                                    # stream switches, ffmpeg reconfigures the filter graph mid-stream,
                                    # restarts setpts' STARTPTS and the final decode check fails.
                                    "-chroma_sample_location", "left",
                                    "-progress", "pipe:1", str(working)], timeout, cwd=scratch)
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
    with tempfile.TemporaryDirectory(prefix="feature-verify-video-") as name:
        scratch = Path(name)
        with locked(out):
            record = load(out)
            evaluation, broken, invalid = evaluate_all(out, record, include_use_cases=False)
            context = scenarios.review_context(out, record, use_case_id, run_id, evaluation=evaluation,
                                               broken=broken, invalid=invalid)
            if context["run"]["label"] not in COMPARISON_LABELS:
                raise RecordError("a use-case review movie requires a head or base attempt")
            digest = scenarios.use_case_input_digest(out, record, context["plan"], context["run"],
                                                     evaluation=evaluation, broken=broken)
            # Show the actual shared evaluation snapshot, including delivery gaps.
            # The movie being encoded is not registered yet. Do not invent a
            # movie-only success/Partial rule or predict that it will pass the gate.
            use_cases = scenarios.evaluate_use_cases(out, record, evaluation=evaluation, broken=broken, invalid=invalid)
            overall = use_cases[use_case_id]
            context["review_problems"] = scenarios.review_problems(out, record, context["plan"], context, evaluation=evaluation)
            arts = {artifact["id"]: artifact for artifact in record["artifacts"]}
            criteria = {criterion["id"]: criterion for criterion in record["criteria"]}
            observed = {cp["id"]: cp for cp in (context.get("manifest") or {}).get("checkpoints", [])}
            for checkpoint, result in zip(context["plan"]["checkpoints"], context["checkpoints"]):
                video = observed.get(checkpoint["id"], {}).get("video")
                criterion = criteria.get(checkpoint["criterion"])
                found = (scenarios.segment_reviews(criterion, evaluation[criterion["id"]], arts, video, context["state"])
                         if video and criterion else ())
                result["reviews"] = [{"at_s": frame["at_s"], "artifact": frame["id"],
                                      "status": status[0], "expected": observation["expected"],
                                      "observed": observation["observed"]} for observation, status, frame in found]
            effective = copy.deepcopy(evaluation)
            scenarios.apply_use_case_ceilings(record, effective, use_cases)
            segments = story(context, overall, digest, record["meta"].get("lang", "ja"), effective,
                             {cid: criterion.get("statement", "") for cid, criterion in criteria.items()})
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
