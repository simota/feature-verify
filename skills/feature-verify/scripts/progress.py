#!/usr/bin/env python3
"""Write progress.html: how far a verification has come and when its runs should end.

    python3 progress.py OUT [--open]

The page is a presentation, never evidence. It counts what the record already
holds against what the phases require (criteria, expectations, runs, proofs,
observations, verdicts, videos, pages) and estimates the remaining run time
from the durations of the runs recorded so far. It is rewritten on every save
of verification.json, by render.py, and every few seconds while
run_capture.py runs a command; it reloads itself until every item is done.
`--open` writes it and opens it in the default browser.

Counting is cheap on purpose: nothing is hashed or parsed beyond the record,
so a done item means "recorded", not "verified". The gate decides that.
"""
import argparse
import contextlib
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
import statistics
import sys
import subprocess
import tempfile
import time
import webbrowser

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_style import MASTHEAD  # noqa: E402
from vrecord import AUTOMATED_LEVELS, OBSERVED_LEVELS, PERF_LEVEL, RecordError, load, locked, one_line  # noqa: E402

PAGE = "progress.html"
LIVE = ".progress"       # one marker per running capture; not an output of the report
REFRESH_S = 5
PHASES = ("SCOPE", "PLAN", "RUN", "FALSIFY", "OBSERVE", "JUDGE", "REPORT")

TEXT = {
    "ja": {
        "title": "検証の進捗", "overall": "全体", "phase": "現在のフェーズ", "done": "完了しました",
        "eta": "残りの実行時間（推定）", "finish": "完了予定", "elapsed": "開始からの経過",
        "eta_none": "最初の run が記録されると表示されます", "eta_note":
        "推定は残りの test/probe run の数に、記録済み run の所要時間の中央値を掛けたものです。"
        "レビューや動画生成の時間は含みません。完了は記録されたことを示し、合否はゲートが判定します。",
        "running": "実行中", "none_running": "実行中の run はありません", "over": "推定を超過",
        "left": "残り", "of": "推定", "items": "項目", "updated": "更新",
        "criteria": "受け入れ基準を記録", "use_cases": "ユースケースを計画", "expected": "期待する見た目・出力を記録",
        "budget": "性能の予算を記録", "run": "{level}/{label} run", "attempt": "{uc} の head 試行（2 回成功）",
        "base_attempt": "{uc} の base 試行", "base_run": "テストの base run（変更前の結果）", "demo": "デモ run", "proof": "{ac} の反証（proof）",
        "observation": "{ac} の {level}（{state}）を観察", "verdict": "全基準の判定を宣言",
        "review_video": "{uc} のレビュー動画", "demo_video": "デモ動画", "pages": "dashboard と summary を描画",
    },
    "en": {
        "title": "Verification progress", "overall": "Overall", "phase": "Current phase", "done": "Done",
        "eta": "Run time left (estimate)", "finish": "Expected end", "elapsed": "Elapsed since start",
        "eta_none": "Shown once the first run is recorded", "eta_note":
        "The estimate multiplies the test/probe runs still needed by the median duration of the recorded runs. "
        "Review and video work is not included. Done means recorded; the gate decides what holds.",
        "running": "Running", "none_running": "No run is in progress", "over": "past the estimate",
        "left": "left", "of": "estimate", "items": "items", "updated": "Updated",
        "criteria": "Criteria recorded", "use_cases": "Use cases planned", "expected": "Expected looks and outputs recorded",
        "budget": "Perf budgets recorded", "run": "{level}/{label} run", "attempt": "{uc} head attempts (2 passing)",
        "base_attempt": "{uc} base attempt", "base_run": "Base run of the tests (results before the change)", "demo": "Demo run", "proof": "{ac} falsified (proof)",
        "observation": "{ac} {level} ({state}) observed", "verdict": "Verdict declared for every criterion",
        "review_video": "{uc} review video", "demo_video": "Demo video", "pages": "Dashboard and summary rendered",
    },
}

CSS = MASTHEAD + """
:root{color-scheme:light;--bg:#f3f2f7;--fg:#26233a;--muted:#615e73;--card:#fff;--line:#dcd9e5;--bar:#6151b7;--ok:#19744e}
@media screen and (prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#14131c;--fg:#f4f2fa;--muted:#aaa6b9;--card:#1d1c29;--line:#393646;--bar:#bbb0ff;--ok:#65cea1}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 system-ui,sans-serif;overflow-wrap:anywhere}
main{max-width:1040px;margin:0 auto;padding:clamp(16px,4vw,40px)}
.sub{margin:10px 0 0}.masthead{margin-bottom:16px}
.card{min-width:0;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;margin:0 0 16px}
.phases{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:16px}.phases .card{margin:0}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr));gap:14px;margin-bottom:16px}
.stat b{display:block;font-size:22px;font-variant-numeric:tabular-nums}.stat:first-child b{font-size:32px;line-height:1.2;color:var(--bar)}
.stat span{color:var(--muted);font-size:14px}
.track{height:10px;background:var(--line);border-radius:5px;overflow:hidden;margin:8px 0}
.track i{display:block;height:100%;background:var(--bar)}.done .track i{background:var(--ok)}
h2{font-size:16px;margin:0;display:flex;justify-content:space-between;gap:8px}h2 small{color:var(--muted);font-weight:400}
ul{list-style:none;margin:8px 0 0;padding:0}li{padding:3px 0;display:flex;gap:8px}li::before{content:"○";color:var(--muted)}
li.ok::before{content:"●";color:var(--ok)}li em{margin-left:auto;color:var(--muted);font-style:normal;white-space:nowrap}
.note{color:var(--muted);font-size:14px}code{overflow-wrap:anywhere}
@media print{body{background:#fff}.phases{display:block}.phases .card{margin-bottom:12px}.card{break-inside:avoid}}
"""


def esc(value):
    return html.escape(str(value), quote=True)


def clean_head(run):
    return run["label"] == "head" and not run.get("dirty")


def passed(run):
    return run.get("exit_code") == 0 and not run.get("timed_out") and not run.get("scenario_problem")


def phases(out, record, t):
    """[(phase, [(label, done, needed, level)])]: what the record holds against what each phase asks for;
    LEVEL names the run level a RUN item waits on, None elsewhere."""
    criteria = record.get("criteria", [])
    use_cases = record.get("use_cases", [])
    runs = record.get("runs", [])
    arts = record.get("artifacts", [])
    meta = record["meta"]
    active = [c for c in criteria if c.get("verdict") != "NotApplicable"]
    levels = {level for c in active for level in c.get("levels", [])}
    need_uc = bool(use_cases or meta.get("require_use_cases"))

    scope = [(t["criteria"], int(bool(criteria)), 1, None)]
    if meta.get("require_use_cases"):
        scope.append((t["use_cases"], int(bool(use_cases)), 1, None))

    wanted = [(c, key) for c in active for level in c.get("levels", []) if level in OBSERVED_LEVELS
              for key in (level, f"before:{level}")]
    plan = []
    if wanted:
        plan.append((t["expected"], sum(key in c.get("expected", {}) for c, key in wanted), len(wanted), None))
    perf = [c for c in active if PERF_LEVEL in c.get("levels", [])]
    if perf:
        plan.append((t["budget"], sum("budget" in c for c in perf), len(perf), None))

    def count(level, label, **match):
        return sum(1 for r in runs if r["level"] == level and r["label"] == label
                   and (label != "head" or clean_head(r))
                   and all((r.get("scenario") or {}).get(k) == v for k, v in match.items()))

    run_items = []
    bases = ("base",) if meta.get("base") else ()
    for level in ("output", PERF_LEVEL):
        if level in levels:
            for label in ("head", *bases):
                run_items.append((t["run"].format(level=level, label=label), min(count(level, label), 1), 1, level))
    if "unit" in levels:
        run_items.append((t["run"].format(level="unit", label="head"), min(count("unit", label="head"), 1), 1, "unit"))
    if use_cases:
        for uc in use_cases:
            good = sum(1 for r in runs if r["level"] == "e2e" and clean_head(r) and passed(r)
                       and (r.get("scenario") or {}).get("use_case") == uc["id"])
            run_items.append((t["attempt"].format(uc=uc["id"]), min(good, 2), 2, "e2e"))
            if bases:
                run_items.append((t["base_attempt"].format(uc=uc["id"]),
                                  min(count("e2e", label="base", use_case=uc["id"]), 1), 1, "e2e"))
        run_items.append((t["demo"], int(any(r.get("demo") and clean_head(r) and passed(r) for r in runs)), 1, "e2e"))
    elif "e2e" in levels:
        good = sum(1 for r in runs if r["level"] == "e2e" and clean_head(r) and passed(r))
        run_items.append((t["run"].format(level="e2e", label="head"), min(good, 2), 2, "e2e"))
    tested = levels & set(AUTOMATED_LEVELS)
    if bases and tested and ("unit" in tested or not use_cases):
        # Each criterion's tests need a before result from some base run of either level; a use case's
        # base attempt above already is one.
        level = "unit" if "unit" in tested else "e2e"
        done = int(any(count(lv, "base") for lv in AUTOMATED_LEVELS))
        run_items.append((t["base_run"], done, 1, level))

    falsify = [(t["proof"].format(ac=c["id"]),
                int(any(ch.get("proof") and ch["level"] in AUTOMATED_LEVELS for ch in c.get("checks", []))), 1, None)
               for c in active if set(c.get("levels", [])) & set(AUTOMATED_LEVELS)]

    observe = []
    for c in active:
        for level in c.get("levels", []):
            if level in OBSERVED_LEVELS:
                for state in ("after", "before"):
                    seen = any(o["level"] == level and o.get("state", "after") == state
                               for o in c.get("observations", []))
                    observe.append((t["observation"].format(ac=c["id"], level=level, state=state), int(seen), 1, None))

    judge = [(t["verdict"], sum("verdict" in c for c in criteria), len(criteria), None)] if criteria else []

    report = []
    videos = {a.get("use_case") for a in arts if a["kind"] == "review_video"}
    report.extend((t["review_video"].format(uc=uc["id"]), int(uc["id"] in videos), 1, None) for uc in use_cases)
    if need_uc:
        report.append((t["demo_video"], int(any(a["kind"] == "demo_video" for a in arts)), 1, None))
    report.append((t["pages"], sum((out / name).is_file() for name in ("dashboard.html", "summary.html")), 2, None))
    return list(zip(PHASES, (scope, plan, run_items, falsify, observe, judge, report)))


def remaining_runs(items):
    """{level: runs still needed} from the RUN items. A mutant run a missing proof may still need is not
    counted: whether one is needed depends on the base run's result."""
    left = {}
    for _, done, needed, level in items:
        left[level] = left.get(level, 0) + needed - done
    return left


def medians(runs):
    by_level = {}
    for r in runs:
        by_level.setdefault(r["level"], []).append(r["duration_s"])
    every = [d for durations in by_level.values() for d in durations]
    return {level: statistics.median(d) for level, d in by_level.items()}, (statistics.median(every) if every else None)


def live_runs(out):
    """The captures running now, dropping markers of processes that are gone."""
    found = []
    for path in sorted((out / LIVE).glob("*.json")) if (out / LIVE).is_dir() else ():
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            os.kill(entry["pid"], 0)
        except ProcessLookupError:
            with contextlib.suppress(OSError):
                path.unlink()
            continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        found.append(entry)
    return found


def duration(seconds, lang):
    seconds = max(0, int(round(seconds)))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if lang == "ja":
        return f"{h}時間{m}分" if h else f"{m}分{s}秒" if m else f"{s}秒"
    return f"{h}h {m}m" if h else f"{m}m {s}s" if m else f"{s}s"


def page(out, record, now=None):
    now = time.time() if now is None else now
    meta = record["meta"]
    lang = meta.get("lang", "ja") if meta.get("lang") in TEXT else "ja"
    t = TEXT[lang]
    groups = phases(out, record, t)
    done = sum(item[1] for _, items in groups for item in items)
    total = sum(item[2] for _, items in groups for item in items)
    finished = done == total
    current = next((name for name, items in groups if any(item[1] < item[2] for item in items)), None)

    by_level, overall = medians(record.get("runs", []))
    running = live_runs(out)
    left = remaining_runs(groups[2][1])
    for entry in running:
        # A running attempt is one of the runs still needed; its rest is counted below.
        if left.get(entry["level"], 0) > 0:
            left[entry["level"]] -= 1
    eta = None
    if overall is not None:
        eta = sum(n * by_level.get(level, overall) for level, n in left.items())
        for entry in running:
            eta += max(0.0, by_level.get(entry["level"], overall) - (now - entry["started_epoch"]))

    created = meta.get("created")
    elapsed = (now - datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()) if created else None
    stats = [(f"{done * 100 // total if total else 0}%", f'{t["overall"]} · {done}/{total} {t["items"]}'),
             (t["done"] if finished else current or "—", t["phase"])]
    if not finished:
        stats.append((duration(eta, lang) if eta is not None else "—", t["eta"] if eta is not None else t["eta_none"]))
        if eta is not None:
            end = datetime.fromtimestamp(now + eta)
            same_day = end.date() == datetime.fromtimestamp(now).date()
            stats.append((end.strftime("%H:%M" if same_day else "%m-%d %H:%M"), t["finish"]))
    if elapsed is not None:
        stats.append((duration(elapsed, lang), t["elapsed"]))

    parts = ["<!doctype html><html lang=\"" + lang + "\"><head><meta charset=\"utf-8\">",
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
             "" if finished else f'<meta http-equiv="refresh" content="{REFRESH_S}">',
             f"<title>{esc(t['title'])} · {done * 100 // total if total else 0}%</title><style>{CSS}</style></head><body><main>",
             f'<header class="masthead"><h1>{esc(t["title"])}</h1>'
             f'<p class="sub">{esc(meta.get("feature", ""))} · head <code>{esc(meta["head"][:12])}</code></p></header>',
             '<section class="card"><div class="stats">'
             + "".join(f'<div class="stat"><b>{esc(v)}</b><span>{esc(k)}</span></div>' for v, k in stats)
             + f'</div><div class="track"><i style="width:{done * 100 / total if total else 0:.1f}%"></i></div>'
             f'<p class="note">{esc(t["eta_note"])}</p></section>',
             f'<section class="card"><h2>{esc(t["running"])}</h2>']
    if running:
        parts.append("<ul>")
        for entry in running:
            took = now - entry["started_epoch"]
            expect = by_level.get(entry["level"], overall)
            tail = (f'{duration(took, lang)} / {t["of"]} {duration(expect, lang)}'
                    + (f' ({t["over"]})' if took > expect else f' · {t["left"]} {duration(expect - took, lang)}')
                    if expect is not None else duration(took, lang))
            what = f'{entry["level"]}/{entry["label"]}' + (f' {entry["use_case"]}' if entry.get("use_case") else "")
            parts.append(f'<li><span>{esc(what)} <code>{esc(entry["command"])}</code></span><em>{esc(tail)}</em></li>')
        parts.append("</ul>")
    else:
        parts.append(f'<p class="note">{esc(t["none_running"])}</p>')
    parts.append('</section><div class="phases">')
    for name, items in groups:
        if not items:
            continue
        got, need = sum(item[1] for item in items), sum(item[2] for item in items)
        parts.append(f'<section class="card{" done" if got == need else ""}"><h2>{name}<small>{got}/{need}</small></h2>'
                     f'<div class="track"><i style="width:{got * 100 / need:.1f}%"></i></div><ul>')
        parts.extend(f'<li class="{"ok" if d == n else ""}"><span>{esc(label)}</span><em>{d}/{n}</em></li>'
                     for label, d, n, *_ in items)
        parts.append("</ul></section>")
    stamp = datetime.fromtimestamp(now, timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    parts.append(f'</div><p class="note">{esc(t["updated"])} {esc(stamp)}</p></main></body></html>\n')
    return "".join(parts)


def write(out, record):
    """Replace OUT/progress.html. Its temporary file lives in OUT/.progress, away from the record's."""
    out = Path(out)
    live = out / LIVE
    live.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=live, prefix="page.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="backslashreplace") as fh:
            fh.write(page(out, record))
        os.chmod(tmp, 0o644)
        os.replace(tmp, out / PAGE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def refresh(out, record=None):
    """Rewrite the page; a page that cannot be written never fails the script that saved the record."""
    try:
        if record is None:
            with locked(out, write=False):
                record = load(out)
        write(out, record)
    except (OSError, RecordError) as exc:
        print(f"warning: {PAGE} not updated: {one_line(exc)}", file=sys.stderr)


@contextlib.contextmanager
def live(out, level, label, command, use_case=None):
    """While the block runs, mark this capture as running and keep a watcher process rewriting the page
    every REFRESH_S seconds. A process, not a thread: the recorder forks the test command with
    preexec_fn, which a second thread can deadlock. A perf run gets no watcher, so nothing else of the
    recorder's runs beside the timed repetitions; its page shows the run from its start."""
    out = Path(out)
    marker = out / LIVE / f"{os.getpid()}.json"
    try:
        marker.parent.mkdir(exist_ok=True)
        marker.write_text(json.dumps({"pid": os.getpid(), "level": level, "label": label, "use_case": use_case,
                                      "command": " ".join(command), "started_epoch": time.time()}), encoding="utf-8")
    except OSError as exc:
        print(f"warning: {PAGE} will not show this run: {one_line(exc)}", file=sys.stderr)
    refresh(out)
    watcher = None
    if level != PERF_LEVEL:
        watcher = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(out), "--watch", str(os.getpid())],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
    try:
        yield
    finally:
        if watcher is not None:
            watcher.terminate()
            watcher.wait()
        with contextlib.suppress(FileNotFoundError):
            marker.unlink()


def watch(out, pid):
    """Rewrite the page every REFRESH_S seconds until PID ends (or this process is terminated)."""
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(REFRESH_S)
        refresh(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--open", action="store_true", help="open the page in the default browser")
    parser.add_argument("--watch", type=int, metavar="PID", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    out = Path(args.out)
    if args.watch:
        watch(out, args.watch)
        return 0
    try:
        with locked(out, write=False):
            write(out, load(out))
    except RecordError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    print(one_line(f"progress {(out / PAGE).resolve()}"))
    if args.open:
        webbrowser.open((out / PAGE).resolve().as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
