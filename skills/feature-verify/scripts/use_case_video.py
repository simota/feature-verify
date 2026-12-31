#!/usr/bin/env python3
"""Build a short, readable review movie for one recorded use-case attempt.

    python3 use_case_video.py OUT UC-001 --run RUN-001 [--timeout SECONDS]

The silent MP4 (1920x1080, 30 fps) opens with the attempt's result, then gives every planned checkpoint
one scene: its footage with what to look at below it, then the held last frame with what was observed
and the result. A checkpoint without footage, or one that is not as expected, gets a table of its
expected and actual fields, the differing ones first, with the reasons. It ends with every checkpoint's
result. A page shows only what can be read in its time and counts what it leaves to the dashboard, which
holds every field, reason and source. Pacing and drawing are video_scenes.py's.

Raw recordings and their audio remain untouched. A review_video is derived presentation, not new
evidence; its input digest lets the gate reject an obsolete presentation.

ffmpeg with libx264, subtitles/libass and fonts for the record's text is required.
Every decoder/encoder invocation is bounded. Exit codes: 0 saved, 1 refused,
2 unreadable record, 3 ffmpeg/font/decoding failure.
"""
import argparse
import copy
import math
from pathlib import Path
import re
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenarios  # noqa: E402
from review_text import MISSING, comparison_rows  # noqa: E402
from video_scenes import (FOOTER_HEIGHT, HEIGHT, MARGIN, STAGE, WIDTH, block, box_item, chip,  # noqa: E402
                          encode, header, icon_item, reading_seconds, text_item, text_width)
from vrecord import (COMPARISON_LABELS, RecordError, artifact_problems, evaluate_all, finite_number,  # noqa: E402
                     load, locked, register_artifact, registering, safe_artifact_path, save, sha256_file,
                     wait_for_own_children)

FIELD_ROWS = 5
LIST_ROWS = 7
REASON_ROWS = 2
MIN_PAGE_SECONDS = 4.0
OPENING_SECONDS, CLOSING_SECONDS = 9.0, 12.0
FOOTER_Y = HEIGHT - FOOTER_HEIGHT // 2
BODY_WIDTH = WIDTH - 2 * MARGIN
TEXT = {
    "en": {
        "before": "Before", "after": "After", "review": "Use-case review", "attempt": "This recording",
        "overall": "Use case so far", "checks": "What is checked", "summary": "Results", "watch": "Look at",
        "field": "Field", "expected": "Expected", "actual": "Actual", "missing": "NOT CAPTURED", "none": "(absent)",
        "more_fields": "{count} more fields, {different} of them differing: see the dashboard",
        "more_items": "{count} more: see the dashboard",
        "unreviewed": "No reviewed frame of this screen", "no_video": "No recording of this screen",
        "scope": "Covers the declared checkpoints only. Every field, reason and original recording is in the dashboard.",
        "slow": "{rate}x speed", "still": "Unchanged {seconds} s shortened", "elapsed": "{seconds} s", "finished": "Recording ends at {seconds} s",
        "ok": "As expected", "failed": "Not as expected", "weak": "Weak evidence",
        "Verified": "Verified", "Failed": "Failed", "Partial": "Partial", "Unverified": "Unverified",
        "NotApplicable": "Not applicable",
    },
    "ja": {
        "before": "変更前", "after": "変更後", "review": "ユースケースの確認", "attempt": "この録画の結果",
        "overall": "ユースケース全体（現時点）", "checks": "確認すること", "summary": "結果のまとめ", "watch": "見るところ",
        "field": "項目", "expected": "期待値", "actual": "実測値", "missing": "未収集", "none": "（なし）",
        "more_fields": "ほか {count} 項目（うち不一致 {different}）はダッシュボードで確認できます",
        "more_items": "ほか {count} 件はダッシュボードで確認できます",
        "unreviewed": "この画面のレビュー済みフレームはありません", "no_video": "この画面の録画はありません",
        "scope": "宣言した確認項目だけを対象にしています。全項目・理由・元の録画はダッシュボードにあります。",
        "slow": "{rate}倍速", "still": "動きのない {seconds} 秒を短縮", "elapsed": "{seconds} 秒", "finished": "録画はここまで（{seconds} 秒）",
        "ok": "期待どおり", "failed": "期待と不一致", "weak": "証拠が不十分",
        "Verified": "確認済み", "Failed": "失敗", "Partial": "一部確認", "Unverified": "未確認",
        "NotApplicable": "対象外",
    },
}
VERDICT_ICONS = {"Verified": "ok", "Failed": "failed", "Partial": "weak", "Unverified": "missing", "NotApplicable": "missing"}


def field_name(path):
    """`$["order"]["items"][0]` as `order.items[0]`; a key that is not a plain word keeps its quotes."""
    name = re.sub(r'\["([^\W\d]\w*)"\]', r".\1", path.removeprefix("$"))
    return name.removeprefix(".") or "$"


def field_rows(expected, actual, labels):
    """The leaves of two JSON values side by side, those that differ first, each value still typed JSON."""
    def structure(row):
        """An object or array whose fields have rows of their own."""
        types = {row["expected_type"], row["actual_type"]} - {"missing"}
        sizes = (row["expected"], row["actual"])
        return len(types) == 1 and types <= {"object", "array"} and not any(size.endswith("(0)") for size in sizes)

    rows = [{"name": field_name(row["path"]), "expected": row["expected"], "actual": row["actual"], "status": row["status"]}
            for row in comparison_rows(expected, actual, missing_label=labels["none"]) if not structure(row)]
    return sorted(rows, key=lambda row: row["status"] == "equal")


def value_text(value, labels):
    """One recorded value as a caption: its fields as `name: value`."""
    if value is MISSING:
        return labels["missing"]
    rows = field_rows(value, value, labels)
    return rows[0]["expected"] if rows[0]["name"] == "$" else ", ".join(f'{row["name"]}: {row["expected"]}' for row in rows)


def footer(label, text, status=None, span=None, width=BODY_WIDTH):
    """The band below the picture: what to look at, or the result with its mark."""
    items, x = [box_item(0, HEIGHT - FOOTER_HEIGHT, WIDTH, FOOTER_HEIGHT, "surface", span=span)], MARGIN
    if status:
        items += [box_item(0, HEIGHT - FOOTER_HEIGHT, WIDTH, 6, status, span=span), icon_item(status, x, FOOTER_Y, 48, span)]
        x += 64
    items.append(text_item(label, x, FOOTER_Y, 30, status or "muted", True, span=span))
    x += round(text_width(label) * 30) + 32
    return items + block(text, x, FOOTER_Y, MARGIN + width - x, (34, 30, 26), 2, span=span)


def pages(entries, phase):
    """Consecutive captions sharing PHASE by reading time: ([(entry, span)], seconds)."""
    times = [reading_seconds(entry["label"], entry["text"]) for entry in entries]
    total, clock, spans = sum(times), 0.0, []
    for entry, seconds in zip(entries, times):
        spans.append((entry, (phase, clock / total, (clock + seconds) / total)))
        clock += seconds
    return spans, total


def table(columns, rows, labels, reasons=()):
    """Up to FIELD_ROWS fields in columns between the header and the footer: (items, shown texts)."""
    shown, hidden = rows[:FIELD_ROWS], rows[FIELD_ROWS:]
    edges, widths = (MARGIN + 24, 640, 1230), (530, 560, 530)
    items = [text_item(label, x, 146, 28, "muted", True) for x, label in zip(edges, columns)]
    texts, height, y = list(columns), 112, 176
    for row in shown:
        differs = row["status"] != "equal"
        items.append(box_item(MARGIN, y, BODY_WIDTH, height - 12, "surface", radius=12))
        if differs:
            items.append(box_item(MARGIN, y, 10, height - 12, row["mark"], radius=4))
        for x, width, key in zip(edges, widths, ("name", "expected", "actual")):
            colour = row["mark"] if differs and key == "actual" else "muted" if key == "name" else "text"
            items += block(row[key], x, y + (height - 12) // 2, width, (34, 28, 24), 2, colour=colour, bold=key != "name")
            texts.append(row[key])
        y += height
    notes = [*reasons[:REASON_ROWS]]
    if len(reasons) > REASON_ROWS:
        notes.append(labels["more_items"].format(count=len(reasons) - REASON_ROWS))
    if hidden:
        notes.append(labels["more_fields"].format(count=len(hidden), different=sum(row["status"] != "equal" for row in hidden)))
    for note in notes:
        items += block(note, MARGIN + 24, y + 24, BODY_WIDTH - 48, (28, 24), 1, colour="muted")
        texts.append(note)
        y += 44
    return items, texts


def outline(entries, labels, y):
    """A numbered list of at most LIST_ROWS checkpoints: (items, shown texts)."""
    items, texts = [], []
    for number, (text, status) in entries[:LIST_ROWS]:
        if status:
            items.append(icon_item(status, MARGIN, y, 40))
        else:
            items.append(text_item(number, MARGIN + 20, y, 32, "muted", True, 5))
        items += block(text, MARGIN + 72, y, BODY_WIDTH - 72, (36, 30, 26))
        texts.append(text)
        y += 72
    if len(entries) > LIST_ROWS:
        texts.append(labels["more_items"].format(count=len(entries) - LIST_ROWS))
        items.append(text_item(texts[-1], MARGIN + 72, y, 28, "muted"))
    return items, texts


def page_seconds(texts, longest=math.inf):
    """Reading time; a page repeating what the checkpoint scenes say is capped at LONGEST."""
    return min(longest, max(MIN_PAGE_SECONDS, reading_seconds(*dict.fromkeys(texts))))


def title_page(chips, eyebrow, title, results, entries, labels):
    """The opening: what is reviewed, how it went, and the checkpoints to come."""
    items, x = [], MARGIN
    for text, colour in chips:
        drawn, right = chip(text, x, 92, colour, 30)
        items += drawn
        x = right + 16
    items.append(text_item(eyebrow, x + 8, 92, 30, "muted"))
    items += block(title, MARGIN, 210, BODY_WIDTH, (68, 56, 46), 2, bold=True)
    texts, x = [eyebrow, title], MARGIN
    for label, value, status in results:
        items += [text_item(label, x, 326, 26, "muted"), icon_item(status, x, 378, 48),
                  text_item(value, x + 64, 378, 44, status, True)]
        x += max(620, round(text_width(value) * 44) + 140)
        texts += [label, value]
    items += [box_item(MARGIN, 440, BODY_WIDTH, 2, "line"), text_item(labels["checks"], MARGIN, 490, 28, "muted", True)]
    listed, more = outline(entries, labels, 560)
    return {"section": "intro", "items": items + listed, "duration_s": page_seconds([*texts, *more], OPENING_SECONDS)}


def checkpoint_reviews(result, labels):
    """What the reviewed raw frames of a checkpoint were expected to show and showed, mismatches first."""
    reviews = sorted(result.get("reviews", []), key=lambda review: review["status"] == "ok")
    watch = [{"label": labels["watch"], "text": text} for text in dict.fromkeys(review["expected"] for review in reviews)]
    seen = {(review["status"], review["observed"]): None for review in reviews}
    return watch, [{"label": labels[status], "text": text, "status": status} for status, text in seen]


def story(context, overall, lang="ja"):
    """The movie as scenes, built from the evaluator's results, never a caller-supplied success flag."""
    labels = TEXT.get(lang, TEXT["en"])
    plan, run, state = context["plan"], context["run"], context["state"]
    manifest = context.get("manifest") or {}
    observed = {item["id"]: item for item in manifest.get("checkpoints", [])}
    evaluated = {item["id"]: item for item in context["checkpoints"]}
    statuses = {cp["id"]: evaluated.get(cp["id"], {}).get("status", "missing") for cp in plan["checkpoints"]}
    systems = {system["id"]: system for system in plan["systems"]}
    total, reached = len(plan["checkpoints"]), sum(status == "ok" for status in statuses.values())
    attempt = (labels["attempt"], f'{labels[context["status"]]} {reached} / {total}', context["status"])
    verdict = (labels["overall"], labels[overall["status"]], VERDICT_ICONS[overall["status"]])
    chips = [(labels[state], state)]
    scenes = [title_page(chips, f'{labels["review"]} {plan["id"]}', plan["title"],
                         [attempt, verdict] if overall["status"] == "Failed" else [attempt],
                         [(str(index), (cp["description"], None)) for index, cp in enumerate(plan["checkpoints"], 1)], labels)]
    for index, checkpoint in enumerate(plan["checkpoints"], 1):
        cid = checkpoint["id"]
        captured, result, status = observed.get(cid, {}), evaluated.get(cid, {}), statuses[cid]
        expected, actual = checkpoint["expected"][state], captured.get("actual", MISSING)
        system = systems[checkpoint["system"]]
        top = header(chips, checkpoint["description"], index, total)
        reasons = [problem for problem in result.get("problems", []) if problem != scenarios.NOT_CAPTURED]
        if captured.get("video"):
            watch, seen = checkpoint_reviews(result, labels)
            watch = watch or [{"label": labels["watch"], "text": value_text(expected, labels)}]
            seen = seen or [{"label": labels[status], "text": value_text(actual, labels), "status": status},
                            {"label": labels["weak"], "text": labels["unreviewed"], "status": "weak"}]
            watching, watch_s = pages(watch, "play")
            telling, result_s = pages(seen, "result")
            items = list(top)
            for entry, span in watching:
                items += footer(entry["label"], entry["text"], span=span, width=BODY_WIDTH - 330)
            for entry, span in telling:
                items += footer(entry["label"], entry["text"], entry["status"], span)
            scenes.append({"section": "footage", "checkpoint": cid, "items": items, "watch_s": watch_s, "result_s": result_s,
                           "clips": [{**captured["video"], "box": STAGE, "note_at": (WIDTH - MARGIN, FOOTER_Y)}]})
        elif system["kind"] in scenarios.UI_KINDS:
            reasons.append(labels["no_video"])
        if not captured.get("video") or status != "ok":
            rows = field_rows(expected, actual, labels)
            for row in rows:
                row["mark"] = "missing" if actual is MISSING else "failed" if status == "failed" else "weak"
                if actual is MISSING:
                    row["actual"] = labels["missing"]
            drawn, texts = table([labels["field"], labels["expected"], labels["actual"]], rows, labels, reasons)
            scenes.append({"section": "values", "checkpoint": cid, "duration_s": page_seconds([checkpoint["description"], *texts]),
                           "items": [*top, *drawn, *footer(labels[status], system["name"], status)]})
    scenes.append(results_page(chips, plan, [attempt, verdict], statuses, context, labels))
    return scenes


def results_page(chips, plan, results, statuses, context, labels):
    """The closing: each checkpoint's result, those not as expected first, and what the movie covers."""
    entries = sorted(((str(index), (cp["description"], statuses[cp["id"]])) for index, cp in enumerate(plan["checkpoints"], 1)),
                     key=lambda entry: entry[1][1] == "ok")
    drawn, right = chip(chips[0][0], MARGIN, 92, chips[0][1], 30)
    items = [*drawn, text_item(labels["summary"], right + 24, 92, 44, bold=True)]
    x = MARGIN
    texts = [labels["summary"]]
    for label, value, status in results:
        items += [text_item(label, x, 176, 26, "muted"), icon_item(status, x, 228, 44),
                  text_item(value, x + 60, 228, 38, status, True)]
        x += max(620, round(text_width(value) * 38) + 140)
        texts += [label, value]
    items.append(box_item(MARGIN, 284, BODY_WIDTH, 2, "line"))
    listed, more = outline(entries, labels, 344)
    run, systems = context["run"], (context.get("manifest") or {}).get("systems", {})
    identity = " · ".join([plan["id"], run["id"], str(run.get("commit", ""))[:12],
                           *(f'{system["name"]} {systems.get(system["id"], labels["missing"])}' for system in plan["systems"])])
    items += [*listed, *block(identity, MARGIN, 964, BODY_WIDTH, (24, 20), colour="muted"),
              *block(labels["scope"], MARGIN, 1012, BODY_WIDTH, (24, 20), colour="muted")]
    return {"section": "summary", "items": items, "duration_s": page_seconds([*texts, *more, labels["scope"]], CLOSING_SECONDS)}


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


def prepare(out, record, use_case_id, run_id, scratch, evaluation, broken, invalid):
    """One attempt's evaluated context, its input digest and private copies of its recordings, under the lock."""
    context = scenarios.review_context(out, record, use_case_id, run_id, evaluation=evaluation, broken=broken, invalid=invalid)
    if context["run"]["label"] not in COMPARISON_LABELS:
        raise RecordError("a use-case review movie requires a head or base attempt")
    digest = scenarios.use_case_input_digest(out, record, context["plan"], context["run"], evaluation=evaluation, broken=broken)
    arts = {artifact["id"]: artifact for artifact in record["artifacts"]}
    criteria = {criterion["id"]: criterion for criterion in record["criteria"]}
    for checkpoint, result in zip(context["plan"]["checkpoints"], context["checkpoints"]):
        criterion, video = criteria.get(checkpoint["criterion"]), result.get("video")
        result["reviews"] = [{"at_s": frame["at_s"], "status": status[0], "expected": observation["expected"],
                              "observed": observation["observed"]}
                             for observation, status, frame in (scenarios.segment_reviews(
                                 criterion, evaluation[criterion["id"]], arts, video, context["state"])
                                 if video and criterion else ())]
    origins, frozen = {}, {}
    for aid in source_ids(context):
        artifact = arts.get(aid)
        if not artifact or aid in broken:
            raise RecordError(f"{aid}: source evidence is missing or changed; cannot present it in a review movie")
        if artifact.get("run") != run_id or artifact["kind"] in scenarios.PRESENTATION_KINDS:
            raise RecordError(f"{aid}: source evidence does not belong to this recorded attempt")
        origins[aid] = artifact["sha256"]
        if artifact["kind"] == "video":
            frozen[aid] = scratch / (aid + Path(artifact["path"]).suffix)
            shutil.copyfile(safe_artifact_path(out, artifact["path"]), frozen[aid])
            if sha256_file(frozen[aid]) != artifact["sha256"]:
                raise RecordError(f"{aid}: source video changed while being copied")
    return {"context": copy.deepcopy(context), "digest": digest, "origins": origins, "frozen": frozen}


def require_unchanged(out, record, use_case_id, material, script):
    """Refuse to register a movie of evidence that changed while it was being encoded."""
    run_id = material["context"]["run"]["id"]
    current = scenarios.review_context(out, record, use_case_id, run_id)
    if scenarios.use_case_input_digest(out, record, current["plan"], current["run"]) != material["digest"]:
        raise RecordError(f"use-case evidence or results changed while generating the review; run {script} again")
    arts = {artifact["id"]: artifact for artifact in record["artifacts"]}
    broken = artifact_problems(out, record)
    if any(aid in broken or arts.get(aid, {}).get("sha256") != checksum for aid, checksum in material["origins"].items()):
        raise RecordError("source evidence changed while generating the review video")


def create(out, use_case_id, run_id, timeout):
    binary = shutil.which("ffmpeg")
    if not binary:
        raise RecordError("ffmpeg not found; use-case review video was not created", code=3)
    with tempfile.TemporaryDirectory(prefix="feature-verify-video-") as name:
        scratch = Path(name)
        with locked(out):
            record = load(out)
            evaluation, broken, invalid = evaluate_all(out, record, include_use_cases=False)
            material = prepare(out, record, use_case_id, run_id, scratch, evaluation, broken, invalid)
            # Show the actual shared evaluation snapshot, including delivery gaps.
            # The movie being encoded is not registered yet. Do not invent a
            # movie-only success/Partial rule or predict that it will pass the gate.
            overall = scenarios.evaluate_use_cases(out, record, evaluation=evaluation, broken=broken, invalid=invalid)[use_case_id]
            lang = record["meta"].get("lang", "ja")
            scenes = story(material["context"], overall, lang)
        movie, chapters, duration = encode(binary, scratch, scenes, material["frozen"], timeout, TEXT.get(lang, TEXT["en"]))
        named = scratch / f"{use_case_id}-{run_id}-review.mp4"
        movie.rename(named)
        with locked(out):
            record = load(out)
            require_unchanged(out, record, use_case_id, material, "use_case_video.py")
            with registering(out, record):
                entry = register_artifact(out, record, named, "review_video", use_case=use_case_id, run=run_id,
                                          commit=material["context"]["run"].get("commit"), input_sha256=material["digest"],
                                          sources=sorted(material["origins"]), chapters=chapters, video_duration_s=duration)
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
