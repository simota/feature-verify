#!/usr/bin/env python3
"""Build one movie that shows a use case before and after the change, side by side.

    python3 before_after_video.py OUT UC-001 [--before RUN-004] [--after RUN-002] [--timeout SECONDS]

The silent MP4 (1920x1080, 30 fps) gives every planned checkpoint one scene: the base recording on the
left and the head recording on the right start together and run at one speed with every wait kept, each
under its elapsed seconds; the one that ends first is marked finished and holds its last frame, then what each showed is written under it. A checkpoint without footage becomes a table of its
actual values before and after, the changed ones first. A checkpoint one side never reached says so. The
last page lists every checkpoint's change and whether the head result is as expected.

Without --before / --after it shows the latest complete passing head attempt and the latest usable base
attempt recorded on the same device. Pacing and drawing are video_scenes.py's, evidence handling is
use_case_video.py's. A before_after_video is derived presentation, never evidence; its input digest
covers both attempts, so the gate rejects an obsolete one.

Exit codes: 0 saved, 1 refused, 2 unreadable record, 3 ffmpeg/font/decoding failure.
"""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenarios  # noqa: E402
import use_case_video as review  # noqa: E402
from review_text import MISSING  # noqa: E402
from video_scenes import (HEADER_HEIGHT, HEIGHT, MARGIN, WIDTH, block, box_item, chip, encode, header,  # noqa: E402
                          icon_item, reading_seconds, text_item)
from vrecord import (RecordError, evaluate_all, finite_number, load, locked, register_artifact,  # noqa: E402
                     registering, save, wait_for_own_children)

STATES = ("before", "after")
GAP = 24
PANEL_WIDTH = (WIDTH - 3 * GAP) // 2
PANEL_Y, PANEL_HEIGHT = 168, 700
PANELS = {"before": (GAP, PANEL_Y, PANEL_WIDTH, PANEL_HEIGHT),
          "after": (2 * GAP + PANEL_WIDTH, PANEL_Y, PANEL_WIDTH, PANEL_HEIGHT)}
CAPTION_Y = (PANEL_Y + PANEL_HEIGHT + HEIGHT) // 2
SUMMARY_ROWS = 6
TEXT = {
    "en": {"title": "Before / after", "same": "No change", "changed": "Changed",
           "unreached": "Not reached before the change", "uncaptured": "Not captured",
           "result": "After the change", "unrecorded": "No recording",
           "incomparable": "Not captured on both sides, so not compared"},
    "ja": {"title": "変更前と変更後の比較", "same": "変化なし", "changed": "変化あり",
           "unreached": "変更前はここまで到達していません", "uncaptured": "未収集",
           "result": "変更後の結果", "unrecorded": "録画なし",
           "incomparable": "片方が未収集のため、変化は比べられません"},
}


def side(context, checkpoint, labels):
    """One state's captured value, footage, result and caption at a checkpoint."""
    captured = {item["id"]: item for item in (context.get("manifest") or {}).get("checkpoints", [])}.get(checkpoint["id"], {})
    result = {item["id"]: item for item in context["checkpoints"]}.get(checkpoint["id"], {})
    actual = captured.get("actual", MISSING)
    observed = [item["observed"] for item in result.get("reviews", [])]
    if actual is MISSING:
        caption = labels["unreached"] if context["state"] == "before" else labels["uncaptured"]
    else:
        caption = " / ".join(dict.fromkeys(observed)) or review.value_text(actual, labels)
    return {"actual": actual, "video": captured.get("video"), "status": result.get("status", "missing"), "caption": caption,
            "expected": [item["expected"] for item in result.get("reviews", [])]}


def state_chips(labels):
    return [(labels[state], state) for state in STATES]


def footage_scene(checkpoint, sides, labels, index, total):
    """Both recordings in step, then what each one showed."""
    items = header([], checkpoint["description"], index, total)
    clips = []
    for state in STATES:
        x, y, width, height = PANELS[state]
        items += chip(labels[state], x, HEADER_HEIGHT + 36, state)[0]
        if sides[state]["video"]:
            clips.append({**sides[state]["video"], "box": PANELS[state], "note_at": (x + width, HEADER_HEIGHT + 36)})
        else:
            placeholder = sides[state]["caption"] if sides[state]["actual"] is MISSING else labels["unrecorded"]
            items += [box_item(x, y, width, height, "surface"),
                      *block(placeholder, x + width // 2, y + height // 2, width - 120, (36, 30), 2, colour="muted", align=5)]
    look = sides["after"]["expected"] or [review.value_text(checkpoint["expected"]["after"], labels)]
    watch = " / ".join(dict.fromkeys(look))
    span = ("play", 0, 1)
    items += [text_item(labels["watch"], MARGIN, CAPTION_Y, 30, "muted", True, span=span),
              *block(watch, MARGIN + 220, CAPTION_Y, WIDTH - 2 * MARGIN - 220, (36, 32, 28), 3, span=span)]
    for state in STATES:
        x, _, width, _ = PANELS[state]
        status = sides[state]["status"] if state == "after" else None
        left = 76 if status else 12
        if status:
            items.append(icon_item(status, x + 8, CAPTION_Y, 48, ("result", 0, 1)))
        items += block(sides[state]["caption"], x + left, CAPTION_Y, width - left - 12, (34, 30, 26), 3, span=("result", 0, 1))
    return {"section": "footage", "items": items, "clips": clips, "watch_s": reading_seconds(labels["watch"], watch),
            "result_s": reading_seconds(*(sides[state]["caption"] for state in STATES))}


def values_scene(checkpoint, sides, labels, index, total):
    """The captured values before and after, the changed ones first, and whether the head values are as expected."""
    before, after = (sides[state]["actual"] for state in STATES)
    rows = [] if before is after is MISSING else review.field_rows(before, after, labels)
    for row in rows:
        row["mark"] = "changed"
        if before is MISSING:
            row["expected"] = labels["uncaptured"]
        if after is MISSING:
            row["actual"] = labels["uncaptured"]
    reasons = [labels["unreached"]] if before is MISSING else []
    status = sides["after"]["status"]
    drawn, texts = review.table([labels["field"], labels["before"], labels["after"]], rows, labels, reasons)
    change = labels["incomparable"] if before is MISSING or after is MISSING else labels["changed"] if any(row["status"] != "equal" for row in rows) else labels["same"]
    return {"section": "values", "duration_s": review.page_seconds([checkpoint["description"], change, *texts]),
            "items": [*header([], checkpoint["description"], index, total), *drawn,
                      *review.footer(f'{labels["result"]}: {labels[status]}', change, status)]}


def results_page(plan, pairs, runs, labels):
    """Each checkpoint's caption before and after, the head results not as expected first."""
    items = [text_item(labels["summary"], MARGIN, 80, 44, bold=True)]
    edges, widths = {"check": MARGIN + 72, "before": 660, "after": 1280}, {"check": 510, "before": 580, "after": 570}
    for state in STATES:
        items += chip(labels[state], edges[state], 160, state)[0]
    texts, y = [], 250
    ordered = sorted(zip(plan["checkpoints"], pairs), key=lambda pair: pair[1]["after"]["status"] == "ok")
    for checkpoint, sides in ordered[:SUMMARY_ROWS]:
        items += [box_item(MARGIN - 16, y - 50, WIDTH - 2 * MARGIN + 32, 100, "surface", radius=12),
                  icon_item(sides["after"]["status"], MARGIN + 8, y, 44)]
        cells = {"check": checkpoint["description"], **{state: sides[state]["caption"] for state in STATES}}
        for key, text in cells.items():
            items += block(text, edges[key], y, widths[key], (30, 26, 24), 2, colour="muted" if key == "before" else "text",
                           bold=key == "check")
            texts.append(text)
        y += 114
    if len(plan["checkpoints"]) > SUMMARY_ROWS:
        texts.append(labels["more_items"].format(count=len(plan["checkpoints"]) - SUMMARY_ROWS))
        items.append(text_item(texts[-1], MARGIN + 72, y - 14, 28, "muted"))
    identity = " · ".join([plan["id"], *(f'{labels[state]} {run["id"]} {str(run.get("commit", ""))[:12]}'
                                         for state, run in zip(STATES, runs))])
    items += [*block(identity, MARGIN, 964, WIDTH - 2 * MARGIN, (24, 20), colour="muted"),
              *block(labels["scope"], MARGIN, 1012, WIDTH - 2 * MARGIN, (24, 20), colour="muted")]
    return {"section": "summary", "items": items, "duration_s": review.page_seconds([*texts, labels["scope"]], review.CLOSING_SECONDS)}


def story(before, after, lang="ja", changes=None):
    """The comparison as scenes, from two evaluated attempts of the same plan. CHANGES holds each criterion's
    recorded `change`: with one checkpoint for the criterion, its words caption the two recordings."""
    labels = {**review.TEXT.get(lang, review.TEXT["en"]), **TEXT.get(lang, TEXT["en"])}
    plan = after["plan"]
    total = len(plan["checkpoints"])
    pairs = [{"before": side(before, cp, labels), "after": side(after, cp, labels)} for cp in plan["checkpoints"]]
    for cp, sides in zip(plan["checkpoints"], pairs):
        told = (changes or {}).get(cp["criterion"])
        if told and sum(other["criterion"] == cp["criterion"] for other in plan["checkpoints"]) == 1:
            for state in STATES:
                if sides[state]["actual"] is not MISSING:
                    sides[state]["caption"] = told[state]
    passed = sum(sides["after"]["status"] == "ok" for sides in pairs)
    scenes = [review.title_page(state_chips(labels), f'{labels["title"]} {plan["id"]}', plan["title"],
                                [(labels["result"], f'{labels[after["status"]]} {passed} / {total}', after["status"])],
                                [(str(index), (cp["description"], None)) for index, cp in enumerate(plan["checkpoints"], 1)],
                                labels)]
    for index, (checkpoint, sides) in enumerate(zip(plan["checkpoints"], pairs), 1):
        recorded = any(sides[state]["video"] for state in STATES)
        if recorded:
            scenes.append({**footage_scene(checkpoint, sides, labels, index, total), "checkpoint": checkpoint["id"]})
        if not recorded or sides["after"]["status"] != "ok":
            scenes.append({**values_scene(checkpoint, sides, labels, index, total), "checkpoint": checkpoint["id"]})
    scenes.append(results_page(plan, pairs, (before["run"], after["run"]), labels))
    return scenes


def selected_runs(result, use_case_id, before_id, after_id):
    """The base and head attempts to show: the ones named, otherwise the evaluator's comparable pair."""
    attempts = {attempt["run_id"]: attempt for attempt in result["attempts"]}
    for run_id, label in ((before_id, "base"), (after_id, "head")):
        if run_id and (run_id not in attempts or attempts[run_id]["run"]["label"] != label):
            raise RecordError(f"{run_id} is not a {label} attempt of {use_case_id}")
    usable = [attempt for attempt in attempts.values()
              if attempt["run_id"] in (before_id, after_id)
              or not {"base": before_id, "head": after_id}.get(attempt["run"]["label"])]
    pair = scenarios.comparison_attempts(usable)
    if pair is None:
        raise RecordError(f"{use_case_id} has no head attempt and usable base attempt recorded on the same device; "
                          "record both with run_capture.py --use-case (reference/cross-application.md)")
    return [attempt["run_id"] for attempt in pair]


def create(out, use_case_id, before_id, after_id, timeout):
    binary = shutil.which("ffmpeg")
    if not binary:
        raise RecordError("ffmpeg not found; before/after video was not created", code=3)
    with tempfile.TemporaryDirectory(prefix="feature-verify-compare-") as name:
        scratch = Path(name)
        with locked(out):
            record = load(out)
            evaluation, broken, invalid = evaluate_all(out, record, include_use_cases=False)
            results = scenarios.evaluate_use_cases(out, record, evaluation=evaluation, broken=broken, invalid=invalid)
            if use_case_id not in results:
                raise RecordError(f"{use_case_id} is not a planned use case")
            runs = selected_runs(results[use_case_id], use_case_id, before_id, after_id)
            materials = [review.prepare(out, record, use_case_id, run_id, scratch, evaluation, broken, invalid) for run_id in runs]
            lang = record["meta"].get("lang", "ja")
        scenes = story(*(material["context"] for material in materials), lang,
                       {c["id"]: c["change"] for c in record["criteria"] if c.get("change")})
        recordings = {aid: path for material in materials for aid, path in material["frozen"].items()}
        movie, chapters, duration = encode(binary, scratch, scenes, recordings, timeout, review.TEXT.get(lang, review.TEXT["en"]))
        named = scratch / f"{use_case_id}-before-after.mp4"
        movie.rename(named)
        with locked(out):
            record = load(out)
            for material in materials:
                review.require_unchanged(out, record, use_case_id, material, "before_after_video.py")
            with registering(out, record):
                entry = register_artifact(out, record, named, "before_after_video", use_case=use_case_id, runs=runs,
                                          commit=materials[1]["context"]["run"].get("commit"),
                                          input_sha256=scenarios.comparison_input_digest(*(m["digest"] for m in materials)),
                                          sources=sorted({aid for material in materials for aid in material["origins"]}),
                                          chapters=chapters, video_duration_s=duration)
                save(out, record)
        return entry


def main(argv=None):
    wait_for_own_children()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("use_case")
    parser.add_argument("--before", metavar="RUN", help="base attempt to show")
    parser.add_argument("--after", metavar="RUN", help="head attempt to show")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        if not finite_number(args.timeout) or args.timeout <= 0:
            raise RecordError("--timeout must be finite and greater than zero")
        entry = create(args.out, args.use_case, args.before, args.after, args.timeout)
        print(f'{entry["id"]} before_after_video {args.use_case}/{" -> ".join(entry["runs"])}: {entry["path"]} '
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
