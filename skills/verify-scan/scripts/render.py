#!/usr/bin/env python3
"""Render OUT/verification.json as OUT/dashboard.html.

    python3 render.py OUT [--lang ja|en]

The dashboard shows, from the computed evaluation (never the declared verdict
alone):

- a verdict bar and counts, then a criteria × levels matrix with the reason
  each level is not `ok`
- per criterion: every cited check with its status and reason, and every
  observation as a card — the image beside its expected and observed text,
  whether it matches, who reviewed it, and why it does or does not count
- per cited video: the player, then a filmstrip of its keyframes in time
  order (cited frames highlighted); each timestamp links into the video
  (`video.webm#t=4.0`), and a contact sheet, when extracted, is shown whole
- an evidence index of every artifact: kind, run, size, dimensions, time,
  original location, short SHA-256, the criteria citing it, and whether it is
  intact; media no criterion cites are marked so a reviewer sees them
- every run with its log, why it does not count, and its JUnit cases, with the
  cited tests marked by criterion

Images open full size in a CSS-only viewer: the page runs no script, and its
Content-Security-Policy allows media only from the output directory, which
opens offline as a unit. The page carries
<meta name="verify-scan-source" content="sha256:..."> with the digest of the
record it was rendered from; contract_check.py compares it.

After writing the page, the summary for the chat is printed: verdict counts,
then each criterion that is not Verified with its reason.

Exit codes: 0 rendered, 2 unreadable record.
"""
import argparse
import hashlib
import html
import shlex
from pathlib import Path
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (  # noqa: E402
    IMAGE_KINDS, LEVELS, RECORD, VERDICTS, RecordError, atomic_write, case_matches, evaluate_all, load, locked,
)

TEXT = {
    "ja": {"title": "機能検証レポート", "feature": "対象機能", "head": "検証コミット", "base": "比較ベース",
           "assessor": "検証者", "created": "作成", "criteria": "受け入れ基準", "declared": "申告",
           "computed": "証拠からの判定", "runs": "実行記録", "level": "レベル", "label": "種別",
           "exit": "終了コード", "tests": "結果", "duration": "所要秒", "log": "ログ",
           "limitations": "制約・未検証", "decisions": "人の判断が必要", "next_steps": "次の手順",
           "expected": "期待", "observed": "観察", "evidence": "証拠", "none": "なし", "summary": "判定の内訳",
           "commit": "コミット", "problem": "証拠にならない理由", "reason": "理由", "checks": "テスト",
           "observations": "観察", "test": "テスト", "run": "実行", "status": "状態", "matches": "一致",
           "mismatch": "不一致", "reviewer": "レビュー", "proof": "反証済み", "proof_needed": "反証が必要", "index": "証拠一覧",
           "kind": "種類", "size": "サイズ", "dims": "寸法", "time": "時刻", "origin": "元の場所",
           "cited": "引用元", "uncited": "未引用", "intact": "完全", "cases": "テストケース",
           "video": "動画", "sheet": "コンタクトシート", "open": "原寸で開く", "close": "閉じる",
           "differs": "申告と証拠からの判定が異なります", "estimated": "推定", "rendered": "生成元",
           "problems": "収集時の問題", "cited_tag": "観察で引用", "via": "経由",
           "tally": "{verdict} {count} 件 / 全 {total} 件",
           "junit": "{passed}/{tests} 件成功・失敗 {failing}・スキップ {skipped}",
           "dirty": "未コミットの変更あり", "overlay": "オーバーレイ", "manual": "手動", "preview": "プレビュー",
           "command": "コマンド", "cwd": "作業ディレクトリ", "note": "メモ",
           "counter": "反証用の変更あり"},
    "en": {"title": "Feature verification report", "feature": "Feature", "head": "Verified commit",
           "base": "Base", "assessor": "Assessor", "created": "Created", "criteria": "Acceptance criteria",
           "declared": "Declared", "computed": "Computed from evidence", "runs": "Runs", "level": "Level",
           "label": "Label", "exit": "Exit", "tests": "Results", "duration": "Seconds", "log": "Log",
           "limitations": "Limitations and unverified", "decisions": "Decisions for a human",
           "next_steps": "Next steps", "expected": "Expected", "observed": "Observed", "evidence": "Evidence",
           "none": "None", "summary": "Verdicts", "commit": "Commit", "problem": "Why it does not count",
           "reason": "Reason", "checks": "Tests", "observations": "Observations", "test": "Test", "run": "Run",
           "status": "Status", "matches": "matches", "mismatch": "does not match", "reviewer": "Reviewer",
           "proof": "falsified", "proof_needed": "falsification required", "index": "Evidence index", "kind": "Kind", "size": "Size",
           "dims": "Dimensions", "time": "Time", "origin": "Original location", "cited": "Cited by",
           "uncited": "not cited", "intact": "intact", "cases": "Test cases", "video": "Video",
           "sheet": "Contact sheet", "open": "Open full size", "close": "Close",
           "differs": "The declared verdict differs from the computed one", "estimated": "estimated",
           "rendered": "Rendered from", "problems": "Capture problems", "cited_tag": "cited",
           "via": "via", "tally": "{verdict} {count} of {total}",
           "junit": "{passed}/{tests} passed, {failing} failing, {skipped} skipped", "dirty": "dirty",
           "overlay": "overlay", "manual": "manual", "preview": "Preview", "command": "Command",
           "cwd": "Working directory", "note": "Note", "counter": "counterexample, changed on purpose"},
}

CSS = """
:root{--bg:#fbfaf7;--fg:#1d1d1b;--muted:#6b6a64;--line:#dedbd2;--card:#fff;--mark:#fff3c4;
--ok:#1f7a4d;--weak:#9a6400;--failed:#b3261e;--missing:#6b6a64;--na:#5b6b8c;--cite:#2463c9}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#161614;--fg:#ecebe6;
--muted:#a3a29b;--line:#34332f;--card:#1f1f1c;--mark:#4a3f12;--ok:#5cc28f;--weak:#e0a84a;--failed:#f2827a;
--missing:#a3a29b;--na:#9fb0d6;--cite:#7fb0ff}}
:root[data-theme="dark"]{--bg:#161614;--fg:#ecebe6;--muted:#a3a29b;--line:#34332f;--card:#1f1f1c;--mark:#4a3f12;
--ok:#5cc28f;--weak:#e0a84a;--failed:#f2827a;--missing:#a3a29b;--na:#9fb0d6;--cite:#7fb0ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.6 system-ui,-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif}
main{max-width:1180px;margin:0 auto;padding:24px 16px 64px}h1{font-size:1.6rem;margin:0 0 4px}
h2{font-size:1.15rem;margin:36px 0 12px;border-bottom:1px solid var(--line);padding-bottom:4px}
h3{margin:0 0 6px;font-size:1.05rem}h4{margin:14px 0 6px;font-size:.95rem}
a{color:inherit}code{font-size:.85em}.meta{color:var(--muted);font-size:.9rem}.meta code{color:var(--fg)}
nav{display:flex;gap:14px;flex-wrap:wrap;font-size:.9rem;margin:12px 0}
.bar{display:flex;height:12px;border-radius:6px;overflow:hidden;border:1px solid var(--line);margin:14px 0 8px}
.bar span{display:block;height:100%}.bar .Verified{background:var(--ok)}.bar .Partial,.bar .Unverified{background:var(--weak)}
.bar .Unverified{opacity:.55}.bar .Failed{background:var(--failed)}.bar .NotApplicable{background:var(--na)}
.tally{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0}.tally span{border:1px solid var(--line);
border-radius:999px;padding:2px 12px;background:var(--card)}
.wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.88rem}
.wrap>table{min-width:600px}.wrap td.note{min-width:240px}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
.chip{display:inline-block;font-weight:600;font-size:.78rem;border-radius:4px;padding:0 6px;border:1px solid;
white-space:nowrap}
.ok,.Verified{color:var(--ok)}.weak,.Partial,.Unverified{color:var(--weak)}.failed,.Failed{color:var(--failed)}
.missing{color:var(--missing)}.NotApplicable{color:var(--na)}
.passed{color:var(--ok)}.skipped,.flaky{color:var(--weak)}.error{color:var(--failed)}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin:14px 0}
.alert{border-left:3px solid var(--failed);padding-left:8px}
.note{color:var(--muted);font-size:.85rem}.levels{margin:6px 0;padding-left:18px}
.obs{display:grid;grid-template-columns:minmax(160px,300px) 1fr;gap:14px;border-top:1px solid var(--line);
padding:12px 0}.obs dl{margin:0;display:grid;grid-template-columns:max-content 1fr;gap:2px 12px}
.obs dt{color:var(--muted);font-size:.85rem}.obs dd{margin:0}
@media (max-width:640px){.obs{grid-template-columns:1fr}}
figure{margin:0}figure img,figure video{display:block;width:100%;border:1px solid var(--line);border-radius:4px;
background:#000}figcaption{font-size:.78rem;color:var(--muted);overflow-wrap:anywhere}
.strip{display:flex;gap:8px;overflow-x:auto;padding:4px 0 8px}.strip figure{flex:0 0 150px}
.strip .cited img{outline:3px solid var(--cite);outline-offset:-3px}.tag{font-size:.72rem;font-weight:600;color:var(--cite)}.thumb{width:72px}
.player{max-width:640px;margin:8px 0}.player video{display:block;width:100%;background:#000;border-radius:4px}
td:first-child a,.chip,code,.nw{white-space:nowrap}code.cmd{white-space:pre-wrap;overflow-wrap:anywhere}
.obs>*{min-width:0}.meta,.card p,.obs dd,li,figcaption,td{overflow-wrap:anywhere}tr.cited td{background:var(--mark)}
details{margin:4px 0}summary{cursor:pointer}
.lb{display:none}.lb:target{display:flex;position:fixed;inset:0;z-index:10;background:rgba(0,0,0,.88);
flex-direction:column;align-items:center;justify-content:center;padding:16px}
.lb img{max-width:100%;max-height:calc(100vh - 80px);object-fit:contain;background:#fff}
.lb a,.lb p{color:#fff;margin:8px 0 0}footer{margin-top:40px;overflow-wrap:anywhere}
@media print{nav,.lb,video{display:none!important}.card,.obs,tr{break-inside:avoid}
details{display:block}details>*{display:block}body{background:#fff;color:#000}}
"""


def esc(value):
    return html.escape(str(value), quote=True)


def chip(status):
    return f'<span class="chip {esc(status)}">{esc(status)}</span>'


def href(art):
    from validation import artifact_path
    return esc(quote(artifact_path(art["path"]).as_posix(), safe="/"))


def link(art, label):
    return f'<a href="{href(art)}">{esc(label)}</a>' if art else esc(label)


def human_bytes(count):
    if count < 1024:
        return f"{count} B"
    return f"{count / 1024:.1f} KB" if count < 1024 * 1024 else f"{count / 1024 / 1024:.1f} MB"


def when(art, t):
    if art.get("sheet"):
        return t["sheet"]
    if "at_s" not in art:
        return ""
    return f't={art["at_s"]:g}s' + (f' ({t["estimated"]})' if art.get("at_s_estimated") else "")


def media(art, t=None, video=None, compact=False):
    """One captioned image or video. Images open in the CSS viewer (#lb-ID); keyframe times
    link into their video at that moment. A compact caption (filmstrips) keeps the ID and time."""
    t = t or TEXT["en"]
    src = href(art)
    caption = esc(art["id"]) if compact else f'{esc(art["id"])} · {esc(art["kind"])} · sha256:{esc(art["sha256"][:12])}'
    if art.get("width") and art.get("height") and not compact:
        caption += f' · {art["width"]}×{art["height"]}'
    if art.get("origin") and not compact:
        # Runners reuse file names per test (test-finished-1.png); the directory names the test.
        caption += f'<br><span title="{esc(art["origin"])}">{esc("/".join(Path(art["origin"]).parts[-2:]))}</span>'
    moment = when(art, t)
    if moment and video and "at_s" in art:
        caption += f'<br><a href="{href(video)}#t={art["at_s"]:g}">▶ {esc(moment)}</a>'
    elif moment:
        caption += f"<br>{esc(moment)}"
    if art["kind"] == "video":
        body = f'<video controls preload="metadata" src="{src}"></video>'
    else:
        body = (f'<a href="#lb-{esc(art["id"])}"><img loading="lazy" src="{src}" '
                f'alt="{esc(art["id"])} {esc(art["kind"])} {esc(moment)}"></a>')
    return f"<figure>{body}<figcaption>{caption}</figcaption></figure>"


def lightbox(art, t):
    return (f'<div class="lb" id="lb-{esc(art["id"])}"><img src="{href(art)}" alt="{esc(art["id"])}">'
            f'<p>{esc(art["id"])} {esc(when(art, t))}</p>'
            f'<p><a href="{href(art)}">{esc(t["open"])}</a> · <a href="#close">{esc(t["close"])}</a></p></div>')


def render(out, lang=None):
    with locked(out):
        render_locked(Path(out), lang)


def citations(record):
    """Artifact and test citations per criterion, for the evidence index and the run tables."""
    arts, tests = {}, {}
    for c in record["criteria"]:
        for obs in c.get("observations", []):
            arts.setdefault(obs["artifact"], []).append(c["id"])
        for check in c.get("checks", []):
            tests.setdefault((check["run"], check["test"]), []).append(c["id"])
    return arts, tests


def criterion_section(c, result, arts, broken, t, run_ids=()):
    # The headline is the verdict the report counts (a more cautious declaration wins); the alert
    # below says when the evidence alone would give another.
    parts = [f'<section class="card" id="{esc(c["id"])}"><h3>{esc(c["id"])} {chip(result["effective"])}</h3>',
             f'<p>{esc(c.get("statement", ""))}</p>']
    if c.get("source"):
        parts.append(f'<p class="note">{esc(c["source"])}</p>')
    declared = c.get("verdict")
    if declared and declared != result["computed"]:
        parts.append(f'<p class="note alert">{esc(t["differs"])}: {esc(t["declared"])} {chip(declared)} · '
                     f'{esc(t["computed"])} {chip(result["computed"])}</p>')
    parts.append('<ul class="levels">' + "".join(
        f'<li><strong>{esc(lvl)}</strong> {chip(s)} <span class="note">{esc(n)}</span></li>'
        for lvl, (s, n) in result["levels"].items()) + "</ul>")
    if c.get("rationale"):
        parts.append(f'<p class="note">{esc(c["rationale"])}</p>')
    if c.get("checks"):
        parts.append(f'<h4>{esc(t["checks"])}</h4><div class="wrap"><table><thead><tr><th>{esc(t["test"])}</th>'
                     f'<th>{esc(t["level"])}</th><th>{esc(t["run"])}</th><th>{esc(t["status"])}</th>'
                     f'<th>{esc(t["reason"])}</th></tr></thead><tbody>')
        for check, (status, note), shown in zip(c["checks"], result["checks"], result["falsified"]):
            # A proof check is "falsified" once a usable counterexample shows it failing, even
            # while an unstable head run keeps it from ok.
            tag = t["proof"] if shown else t["proof_needed"]
            proof = f' <span class="note">· {esc(tag)}</span>' if check.get("proof") else ""
            parts.append(f'<tr><td><code>{esc(check["test"])}</code>{proof}</td><td>{esc(check["level"])}</td>'
                         f'<td>{run_link(check["run"], run_ids)}</td><td>{chip(status)}</td>'
                         f'<td class="note">{esc(note)}</td></tr>')
        parts.append("</tbody></table></div>")
    if c.get("observations"):
        parts.append(f'<h4>{esc(t["observations"])}</h4>')
    videos = []
    for obs, (status, note) in zip(c.get("observations", []), result["observations"]):
        art = arts.get(obs["artifact"])
        source = arts.get(art.get("derived_from", "")) if art else None
        source = source if source and source["kind"] == "video" and source["id"] not in broken else None
        # Only images have a preview and a viewer; anything else cited is a plain link.
        if art and art["id"] not in broken and art["kind"] in IMAGE_KINDS:
            figure = media(art, t, source)
        else:
            usable = art if art and art["id"] not in broken else None
            figure = f'<p class="note">{link(usable, obs["artifact"])}</p>'
        if source and source["id"] not in videos:
            videos.append(source["id"])
        verdict = t["matches"] if obs["matches"] else t["mismatch"]
        parts.append(f'<div class="obs">{figure}<dl>'
                     f'<dt>{esc(t["level"])}</dt><dd>{esc(obs["level"])} {chip(status)}</dd>'
                     f'<dt>{esc(t["expected"])}</dt><dd>{esc(obs["expected"])}</dd>'
                     f'<dt>{esc(t["observed"])}</dt><dd>{esc(obs["observed"])}</dd>'
                     f'<dt>{esc(t["status"])}</dt><dd class="{"ok" if obs["matches"] else "failed"}">{esc(verdict)}</dd>'
                     + (f'<dt>{esc(t["reviewer"])}</dt><dd>{esc(obs["reviewer"])}</dd>' if obs.get("reviewer") else "")
                     + f'<dt>{esc(t["reason"])}</dt><dd class="note">{esc(note)}</dd></dl></div>')
    cited = {obs["artifact"] for obs in c.get("observations", [])}
    for video_id in videos:
        parts.append(filmstrip(arts[video_id], arts, broken, cited, t))
    parts.append("</section>")
    return "".join(parts)


def filmstrip(video, arts, broken, cited, t):
    candidates = sorted((a for a in arts.values() if a.get("derived_from") == video["id"]
                         and a["kind"] == "keyframe" and not a.get("sheet") and a["id"] not in broken),
                        key=lambda a: (a["id"] not in cited, a["id"]))
    # Several extractions of one video repeat moments; show each moment once, preferring a cited frame.
    frames, seen = [], set()
    for frame in candidates:
        moment = frame.get("at_s", frame["id"])
        if moment not in seen:
            seen.add(moment)
            frames.append(frame)
    frames.sort(key=lambda a: (a.get("at_s") is None, a.get("at_s") or 0, a["id"]))
    sheets = [a for a in arts.values() if a.get("derived_from") == video["id"] and a.get("sheet")
              and a["id"] not in broken]
    poster = f' poster="{href(frames[0])}"' if frames else ""
    parts = [f'<h4>{esc(t["video"])} {esc(video["id"])}</h4><div class="player">'
             f'<video controls preload="metadata"{poster} src="{href(video)}"></video>'
             f'<p class="note">sha256:{esc(video["sha256"][:12])} · {esc(human_bytes(video["bytes"]))}'
             + (f' · {frames[-1]["video_duration_s"]:g}s' if frames and frames[-1].get("video_duration_s") else "")
             + "</p></div>"]
    if frames:
        parts.append('<div class="strip">' + "".join(
            f'<div class="{"cited" if f["id"] in cited else ""}">{media(f, t, video, compact=True)}'
            + (f'<span class="tag">{esc(t["cited_tag"])}</span>' if f["id"] in cited else "") + "</div>"
            for f in frames) + "</div>")
    # Each extraction has its own sheet: show the one tiling the cited frames, else the displayed ones.
    shown = {f["id"] for f in frames}
    matching = ([s for s in sheets if cited & set(s.get("frames", []))]
                or [s for s in sheets if shown & set(s.get("frames", []))] or sheets)
    for sheet in matching[-1:]:
        parts.append(f'<details><summary>{esc(t["sheet"])} {esc(sheet["id"])}</summary>{media(sheet, t)}</details>')
    return "".join(parts)


def evidence_index(record, arts, broken, cited_arts, t):
    parts = [f'<h2 id="evidence">{esc(t["index"])}</h2><div class="wrap"><table><thead><tr><th>ID</th><th>{esc(t["preview"])}</th>'
             f'<th>{esc(t["kind"])}</th><th>{esc(t["run"])}</th><th>{esc(t["size"])}</th><th>{esc(t["dims"])}</th>'
             f'<th>{esc(t["time"])}</th><th>{esc(t["origin"])}</th><th>SHA-256</th><th>{esc(t["cited"])}</th>'
             f'<th>{esc(t["status"])}</th></tr></thead><tbody>']
    for art in record["artifacts"]:
        intact = art["id"] not in broken
        thumb = (f'<a href="#lb-{esc(art["id"])}"><img class="thumb" loading="lazy" src="{href(art)}" alt="{esc(art["id"])}"></a>'
                 if intact and art["kind"] in IMAGE_KINDS else "")
        cited = cited_arts.get(art["id"], [])
        # A video is reviewed through its keyframes; credit it with the criteria citing them.
        via = [(cid, a["id"]) for a in record["artifacts"] if a.get("derived_from") == art["id"]
               for cid in cited_arts.get(a["id"], [])]
        if cited or via:
            cited_cell = " ".join([f'<a href="#{esc(cid)}">{esc(cid)}</a>' for cid in dict.fromkeys(cited)]
                                  + [f'<a href="#{esc(cid)}">{esc(cid)}</a> <span class="note">({esc(t["via"])} '
                                     f'{esc(frame)})</span>' for cid, frame in dict.fromkeys(via)])
        elif art["kind"] in ("screenshot", "keyframe", "video"):
            cited_cell = f'<span class="note">{esc(t["uncited"])}</span>'
        else:
            cited_cell = ""
        dims = f'{art["width"]}×{art["height"]}' if art.get("width") else ""
        # Capture copies logs, JUnit and frames through a temporary directory; only these names mean something.
        if art.get("derived_from"):
            origin = f'← {art["derived_from"]}'
        else:
            origin = art.get("origin") or (art.get("source", "") if art.get("manual") else "")
        parts.append(f'<tr><td><a href="{href(art)}">{esc(art["id"])}</a></td><td>{thumb}</td>'
                     f'<td class="nw">{esc(art["kind"])}</td>'
                     f'<td class="nw">{esc(art.get("run", t["manual"] if art.get("manual") else ""))}</td>'
                     f'<td class="nw">{esc(human_bytes(art["bytes"]))}</td><td>{dims}</td><td>{esc(when(art, t))}</td>'
                     f'<td class="note" title="{esc(origin)}">{esc("/".join(Path(origin).parts[-2:]))}'
                     + (f'<br>{esc(t["note"])}: {esc(art["note"])}' if art.get("note") else "") + "</td>"
                     f'<td><code>{esc(art["sha256"][:12])}</code></td><td>{cited_cell}</td>'
                     f'<td>{chip("ok") if intact else chip("failed")}'
                     + ("" if intact else f' <span class="note">{esc(broken[art["id"]])}</span>') + "</td></tr>")
    parts.append("</tbody></table></div>")
    return "".join(parts)


def runs_section(record, arts, broken, invalid, cited_tests, t):
    parts = [f'<h2 id="runs">{esc(t["runs"])}</h2><div class="wrap"><table><thead><tr><th>ID</th>'
             f'<th>{esc(t["level"])}</th><th>{esc(t["label"])}</th><th>{esc(t["commit"])}</th><th>{esc(t["exit"])}</th>'
             f'<th>{esc(t["tests"])}</th><th>{esc(t["duration"])}</th><th>{esc(t["log"])}</th>'
             f'<th>{esc(t["problem"])}</th></tr></thead><tbody>']
    for run in record["runs"]:
        j = run.get("junit")
        results = (esc(t["junit"].format(passed=j["passed"], tests=j["tests"], failing=j["failures"] + j["errors"] + j.get("flaky", 0),
                                         skipped=j["skipped"])) if j else esc(run.get("junit_problem", "—")))
        log = arts.get(run.get("log"))
        log_cell = f'<a href="{href(log)}">{esc(log["id"])}</a>' if log and log["id"] not in broken else "—"
        def usable(art_id):
            # A missing or altered copy is not linked: its index row says what is wrong with it.
            return arts.get(art_id) if art_id not in broken else None
        overlays = "".join(f'<br><span class="note">{esc(t["overlay"])} {link(usable(run.get("overlay_artifact")), Path(o).name)} '
                           f'sha256:{esc(str((run.get("overlay_sha256") or {}).get(o, ""))[:12])}</span>'
                           for o in run.get("overlay", []))
        if run.get("mutation"):
            overlays += f'<br><span class="note">{link(usable(run["mutation"]), "mutation.diff")}</span>'
        if run.get("dirty_reason"):
            overlays += f'<br><span class="note">{esc(run["dirty_reason"])}</span>'
        # A base or mutant run is a counterexample: changed on purpose, so "dirty" is expected there.
        state = (t["counter"] if run["label"] != "head" else t["dirty"]) if run.get("dirty") else ""
        parts.append(f'<tr id="{esc(run["id"])}"><td class="nw">{esc(run["id"])}</td><td>{esc(run["level"])}</td>'
                     f'<td class="nw">{esc(run["label"])}</td><td><code>{esc(run["commit"][:12])}</code>'
                     + (f' ({esc(state)})' if state else "") + overlays + "</td>"
                     f'<td>{esc("—" if run.get("exit_code") is None else run["exit_code"])}</td><td>{results}</td><td>{esc(run.get("duration_s"))}</td>'
                     f'<td class="nw">{log_cell}</td><td class="note">{esc(invalid.get(run["id"], ""))}</td></tr>')
    parts.append("</tbody></table></div>")
    for run in record["runs"]:
        cases = (run.get("junit") or {}).get("cases", [])
        problems = run.get("capture_problems", []) + ([run["checkout_problem"]] if run.get("checkout_problem") else [])
        command = " ".join(shlex.quote(arg) for arg in run.get("command", []))
        cited_here = {test: ids for (rid, test), ids in cited_tests.items() if rid == run["id"]}
        parts.append(f'<details{" open" if run.get("label") == "head" and any(c["status"] != "passed" for c in cases) else ""}>'
                     f'<summary>{esc(run["id"])} · {esc(t["cases"])} {len(cases)}'
                     + (f' · {esc(t["problems"])} {len(problems)}' if problems else "") + "</summary>"
                     f'<p class="note">{esc(t["command"])}: <code class="cmd">{esc(command)}</code><br>'
                     f'{esc(t["cwd"])}: <code class="cmd">{esc(run.get("cwd", ""))}</code></p>')
        if problems:
            parts.append("<ul>" + "".join(f'<li class="note">{esc(p)}</li>' for p in problems) + "</ul>")
        if cases:
            parts.append('<div class="wrap"><table><tbody>')
            for case in cases:
                # The evaluator's own selector rules, so project-qualified citations are marked too.
                ids = [cid for test, owners in cited_here.items() for cid in owners if case_matches(test, case)]
                name = f'{case.get("classname", "")}::{case["name"]}' if case.get("classname") else case["name"]
                if case.get("project"):
                    name = f'{case["project"]}::{name}'
                links = " ".join(f'<a href="#{esc(cid)}">{esc(cid)}</a>' for cid in dict.fromkeys(ids))
                # The failure message lets a reader judge a counterexample's reason (falsification.md).
                message = (f'<br><span class="note">{esc(case["message"])}</span>'
                           if case.get("message") and case["status"] != "passed" else "")
                parts.append(f'<tr class="{"cited" if ids else ""}"><td>{chip(case["status"])}</td>'
                             f'<td><code>{esc(name)}</code>{message}</td><td>{links}</td></tr>')
            parts.append("</tbody></table></div>")
        media_ids = [a for a in run.get("artifacts", []) if a in arts and a not in broken
                     and arts[a]["kind"] == "screenshot"]
        if media_ids:
            parts.append('<div class="strip">' + "".join(media(arts[a], t) for a in media_ids) + "</div>")
        parts.append("</details>")
    return "".join(parts)


def run_link(run_id, run_ids):
    """A link to the run's row, or the bare ID when the record has no such run."""
    return f'<a href="#{esc(run_id)}">{esc(run_id)}</a>' if run_id in run_ids else f"<code>{esc(run_id)}</code>"


# Bidirectional overrides and isolates: text that renders in an order other than it reads.
BIDI_CONTROLS = dict.fromkeys(list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A)))


def one_line(text):
    """Record text in a printed summary line: one line, displayed as stored, so a rationale or test
    name cannot add a line of its own or reorder what follows it."""
    return " ".join(str(text).translate(BIDI_CONTROLS).split())


def verdict_reason(c, result):
    """Why a criterion is not Verified: its rationale when declared out of scope or more cautious than
    the evidence, else its evidence gaps."""
    if result["computed"] == "NotApplicable":
        return c.get("rationale", "")
    if result["effective"] != result["computed"]:
        return f"declared {result['effective']} (evidence: {result['computed']}); {c.get('rationale', '')}".rstrip("; ")
    return "; ".join(f"{lvl}: {note}" for lvl, (status, note) in result["levels"].items() if status != "ok")


def verdict_tally(evaluation):
    tally = {v: 0 for v in VERDICTS}
    for result in evaluation.values():
        tally[result["effective"]] += 1
    return tally


def summary_lines(record, evaluation):
    tally = verdict_tally(evaluation)
    lines = [" · ".join(f"{verdict} {count}" for verdict, count in tally.items() if count)
             or "no acceptance criteria"]
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        if result["effective"] == "Verified":
            continue
        lines.append(f"{c['id']} {result['effective']}: {one_line(verdict_reason(c, result))}")
    return lines


def render_locked(out, lang):
    record = load(out)
    lang = lang or record["meta"].get("lang", "ja")
    t = TEXT[lang]
    evaluation, broken, invalid = evaluate_all(out, record)
    arts = {a["id"]: a for a in record["artifacts"]}
    meta = record["meta"]
    digest = hashlib.sha256((out / RECORD).read_bytes()).hexdigest()
    cited_arts, cited_tests = citations(record)
    tally = verdict_tally(evaluation)
    total = sum(tally.values())

    parts = [f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
             'img-src \'self\' data:; media-src \'self\'; style-src \'unsafe-inline\'; base-uri \'none\'">',
             f'<meta name="verify-scan-source" content="sha256:{digest}">',
             f"<title>{esc(t['title'])}</title><style>{CSS}</style></head><body><main>",
             f"<h1>{esc(t['title'])}</h1>",
             f'<p class="meta">{esc(t["feature"])}: <strong>{esc(meta.get("feature", ""))}</strong><br>'
             f'{esc(t["head"])}: <code>{esc(meta["head"][:12])}</code>'
             + (f' · {esc(t["base"])}: <code>{esc(meta["base"][:12])}</code>' if meta.get("base") else "")
             + (f' · {esc(t["assessor"])}: {esc(meta["assessor"])}' if meta.get("assessor") else "")
             + (f' · {esc(t["created"])}: {esc(meta["created"])}' if meta.get("created") else "") + "</p>"]
    if total:
        parts.append('<div class="bar" role="img" aria-label="' + esc(", ".join(
            f"{v} {n}" for v, n in tally.items() if n)) + '">' + "".join(
            f'<span class="{v}" style="width:{100 * n / total:.2f}%"></span>' for v, n in tally.items() if n) + "</div>")
    parts.append('<div class="tally">' + "".join(
        f'<span class="{esc(v)}">{esc(t["tally"].format(verdict=v, count=n, total=total))}</span>'
        for v, n in tally.items() if n) + "</div>")
    parts.append(f'<nav><a href="#criteria">{esc(t["criteria"])}</a><a href="#evidence">{esc(t["index"])}</a>'
                 f'<a href="#runs">{esc(t["runs"])}</a><a href="#limitations">{esc(t["limitations"])}</a>'
                 f'<a href="#decisions">{esc(t["decisions"])}</a><a href="#next_steps">{esc(t["next_steps"])}</a></nav>')
    parts.append(f'<h2 id="criteria">{esc(t["criteria"])}</h2><div class="wrap"><table><thead><tr><th>ID</th>'
                 f'<th>{esc(t["computed"])}</th><th>{esc(t["declared"])}</th>'
                 + "".join(f"<th>{esc(lvl)}</th>" for lvl in LEVELS) + f'<th>{esc(t["reason"])}</th></tr></thead><tbody>')
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        cells = "".join(
            f'<td title="{esc(result["levels"][lvl][1])}">{chip(result["levels"][lvl][0])}</td>'
            if lvl in result["levels"] else "<td>–</td>" for lvl in LEVELS)
        reason = verdict_reason(c, result)
        parts.append(f'<tr><td><a href="#{esc(c["id"])}">{esc(c["id"])}</a></td>'
                     f'<td>{chip(result["computed"])}</td><td>{esc(c.get("verdict", "—"))}</td>{cells}'
                     f'<td class="note">{esc(reason)}</td></tr>')
    parts.append("</tbody></table></div>")
    run_ids = {run["id"] for run in record["runs"]}
    parts.extend(criterion_section(c, evaluation[c["id"]], arts, broken, t, run_ids) for c in record["criteria"])
    parts.append(evidence_index(record, arts, broken, cited_arts, t))
    parts.append(runs_section(record, arts, broken, invalid, cited_tests, t))
    for section in ("limitations", "decisions", "next_steps"):
        items = record.get(section, [])
        parts.append(f'<h2 id="{section}">{esc(t[section])}</h2>'
                     + ("<ul>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>" if items
                        else f'<p class="note">{esc(t["none"])}</p>'))
    parts.append(f'<footer class="note">{esc(t["rendered"])} {RECORD} sha256:{digest}</footer></main>')
    parts.extend(lightbox(art, t) for art in record["artifacts"]
                 if art["kind"] in IMAGE_KINDS and art["id"] not in broken)
    parts.append("</body></html>\n")
    atomic_write(out / "dashboard.html", "".join(parts))
    print(f"rendered {out / 'dashboard.html'}")
    for line in summary_lines(record, evaluation):
        print(line)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--lang", choices=("ja", "en"))
    args = parser.parse_args(argv)
    try:
        render(args.out, args.lang)
    except RecordError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
