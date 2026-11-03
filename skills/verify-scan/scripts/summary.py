#!/usr/bin/env python3
"""Write OUT/summary.html, the verification summary handed to a client.

render.py calls render_summary after the dashboard, from the same evaluation, so the two pages never
disagree. The summary is one self-contained page meant to be read or printed to PDF by someone who
did not run the verification:

- the conclusion first, with the same tone as the dashboard (problem found, not fully verified, or
  none); open gate violations are counted, never quoted
- the feature, the pinned commits, the number of criteria, and the effective verdicts as a bar with
  their counts
- every criterion that is not Verified or NotApplicable, most urgent first, with why in fixed words:
  which required level is not `ok` and its state, a use case that failed it or is still open, or that the
  declared verdict is more cautious than the evidence
- every criterion with its statement, effective verdict and the state of each required level, then
  what each state means
- the before and after of each criterion's screen and video level: the observation the dashboard's
  comparison shows for each side (a mismatch first), its picture embedded as a data: URI (none when the
  evidence changed or the file is larger than EMBED_LIMIT), what was expected and what was observed
- for a perf criterion, each metric's base and head medians, change, budget and state

Why a criterion falls short is built from the level states alone, never from the evaluator's notes
or the record's limitations: those name test cases, runs and commands. The page leaves out what is
internal to the verification: local paths, commands, logs, test names, run IDs, the assessor and the
text of gate violations. It has no script, loads nothing, and carries the same
<meta name="verify-scan-source"> stamp as the dashboard; contract_check.py compares it.
"""
from pathlib import Path
import base64
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render import (ICON, SEVERITY, by_level, change_percent, conclusion, counted, esc, metric_value,  # noqa: E402
                    percent, representative, verdict_tally)
from vrecord import IMAGE_KINDS, LEVELS, MEDIA_LEVELS, PERF_LEVEL, RECORD, atomic_write, one_line, safe_artifact_path  # noqa: E402

SUMMARY = "summary.html"
STATUSES = ("ok", "weak", "failed", "missing")
EMBED_LIMIT = 2 * 1024 * 1024       # bytes of one picture embedded; the standard library cannot shrink it
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}

TEXT = {
    "ja": {"title": "検証サマリー", "conclusion": "結論", "good": "検証済み",
           "warn": "検証未完了", "bad": "問題あり",
           "good_body": "受け入れ基準 {n} 件すべてが、記録された証拠によって検証されました。",
           "na_note": "（対象外 {n} 件）",
           "bad_failed": "受け入れ基準 {n} 件で、要求どおりに動作しないことが確認されました。",
           "bad_broken": "証拠ファイル {n} 件が収集時から変更または欠落しています。",
           "open_body": "受け入れ基準 {n} 件はまだ十分に検証されていません。",
           "no_failure": "要求に反する動作は見つかっていません。",
           "gate_body": "機械検査で未解決の指摘が {n} 件あります。",
           "empty": "受け入れ基準が記録されていません。",
           "overview": "概要", "feature": "対象機能", "head": "検証したコミット", "base": "比較した変更前",
           "created": "作成日", "count": "受け入れ基準", "count_n": "{n} 件", "verdicts": "判定の内訳",
           "pending": "未達の受け入れ基準", "criteria": "受け入れ基準ごとの結果",
           "statement": "要求", "verdict": "判定", "breakdown": "検証の内訳",
           "verdict_names": {"Verified": "検証済み", "Partial": "一部検証", "Unverified": "未検証",
                             "Failed": "失敗", "NotApplicable": "対象外"},
           "level_names": {"unit": "単体テスト", "e2e": "E2E テスト", "perf": "性能", "visual": "画面",
                           "video": "動画", "output": "出力"},
           "status_names": {"ok": "確認済み", "weak": "不十分", "failed": "失敗", "missing": "未実施"},
           "status_notes": {"ok": "記録された証拠で確認", "weak": "実施したが回数・再現性などが基準に届かない",
                            "failed": "要求と異なる結果を確認", "missing": "証拠がない"},
           "reason": "{level}が{status}", "reason_sep": "・",
           "use_case_open": "利用シナリオの検証が未完了", "use_case_failed": "利用シナリオで要求と異なる結果を確認",
           "declared": "検証者が証拠より慎重な判定としました",
           "no_evidence": "証拠が不足しています",
           "not_required": "今回の検証範囲外として合意済み", "unplanned": "必要な検証の種類が未指定",
           "none": "受け入れ基準はありません。",
           "compare": "変更前後の比較",
           "compare_note": "記録された観察をそのまま並べた提示です。判定は上の表のとおりで、この比較が判定を変えることはありません。",
           "before": "変更前", "after": "変更後", "expected": "期待", "observed": "観察",
           "matches": "一致", "mismatch": "不一致", "not_captured": "未収集",
           "broken": "証拠が収集時から変更されたため表示できません",
           "too_large": "画像が大きいため、ダッシュボードで確認してください",
           "not_embeddable": "この形式の画像は埋め込めないため、ダッシュボードで確認してください",
           "more_failing": "ほかに不一致の観察が {n} 件あります",
           "perf": "性能", "metric": "指標", "median": "中央値", "change": "変化", "budget": "許容幅", "limit": "上限", "state": "状態",
           "integrity": "照合情報",
           "integrity_body": "この文書は検証記録 {record}（SHA-256 {sha}）から生成されました。"
                             "詳細な証拠は同じ出力に含まれる dashboard.html と検証記録で確認できます。"},
    "en": {"title": "Verification summary", "conclusion": "Conclusion", "good": "Verified",
           "warn": "Verification not complete", "bad": "Problems found",
           "good_body": ("The one acceptance criterion is verified by recorded evidence.",
                         "All {n} acceptance criteria are verified by recorded evidence."),
           "na_note": " ({n} not applicable)",
           "bad_failed": ("{n} acceptance criterion was shown not to behave as required.",
                          "{n} acceptance criteria were shown not to behave as required."),
           "bad_broken": ("{n} evidence file changed or went missing since capture.",
                          "{n} evidence files changed or went missing since capture."),
           "open_body": ("{n} acceptance criterion is not fully verified yet.",
                         "{n} acceptance criteria are not fully verified yet."),
           "no_failure": "No behaviour contrary to the requirements was found.",
           "gate_body": ("The automated checks report {n} open issue.", "The automated checks report {n} open issues."),
           "empty": "No acceptance criteria are recorded.",
           "overview": "Overview", "feature": "Feature", "head": "Verified commit", "base": "Compared with",
           "created": "Date", "count": "Acceptance criteria", "count_n": "{n}", "verdicts": "Verdicts",
           "pending": "Acceptance criteria not met", "criteria": "Results by acceptance criterion",
           "statement": "Requirement", "verdict": "Verdict", "breakdown": "Evidence by kind",
           "verdict_names": {"Verified": "Verified", "Partial": "Partially verified", "Unverified": "Unverified",
                             "Failed": "Failed", "NotApplicable": "Not applicable"},
           "level_names": {"unit": "Unit tests", "e2e": "E2E tests", "perf": "Performance", "visual": "Screens",
                           "video": "Video", "output": "Output"},
           "status_names": {"ok": "confirmed", "weak": "insufficient", "failed": "failed", "missing": "not done"},
           "status_notes": {"ok": "confirmed by recorded evidence",
                            "weak": "done, but short of the bar for repeats, stability or similar",
                            "failed": "a result contrary to the requirement", "missing": "no evidence"},
           "reason": "{level} {status}", "reason_sep": "; ",
           "use_case_open": "use-case verification not complete",
           "use_case_failed": "a use-case scenario showed a result contrary to the requirement",
           "declared": "the assessor recorded a more cautious verdict than the evidence",
           "no_evidence": "the evidence is incomplete",
           "not_required": "agreed to be out of scope for this verification",
           "unplanned": "Required evidence kinds have not been specified", "none": "There are no acceptance criteria.",
           "compare": "Before and after",
           "compare_note": "The recorded observations, shown as they were written. The verdicts are those in the table above; this comparison never changes them.",
           "before": "Before", "after": "After", "expected": "Expected", "observed": "Observed",
           "matches": "matches", "mismatch": "does not match", "not_captured": "not captured",
           "broken": "Not shown: the evidence changed since it was captured",
           "too_large": "The picture is too large to embed; see the dashboard",
           "not_embeddable": "This picture format cannot be embedded; see the dashboard",
           "more_failing": ("{n} more observation does not match", "{n} more observations do not match"),
           "perf": "Performance", "metric": "Metric", "median": "median", "change": "Change", "budget": "Allowed", "limit": "limit", "state": "State",
           "integrity": "Integrity",
           "integrity_body": "This document was generated from the verification record {record} (SHA-256 {sha}). "
                             "The detailed evidence is in dashboard.html and the record in the same output."},
}

CSS = """
:root{color-scheme:light;--fg:#1f2328;--muted:#59636e;--line:#d8dee4;--soft:#f6f8fa;--ok:#1a7f37;--weak:#9a6700;
--amber:#d4a72c;--grey:#afb8c1;--bad:#cf222e;--na:#8250df;
--sans:"Hiragino Sans","Noto Sans JP",-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;
--mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace}
*{box-sizing:border-box}body{margin:0;background:#eef1f4;color:var(--fg);font:14px/1.7 var(--sans);overflow-wrap:anywhere}
main{max-width:900px;margin:24px auto;background:#fff;padding:48px 56px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
code{font:.92em var(--mono)}
.doc-head{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;border-bottom:2px solid var(--fg);padding-bottom:12px}
.doc-head>div,.concl>div,dl.facts>div,.pair .head>*,.pair .sides>figure{min-width:0}
.doc-head .kind{margin:0;font-size:12px;letter-spacing:.12em;color:var(--muted)}.doc-head h1{margin:2px 0 0;font-size:24px;line-height:1.35}
.doc-head .meta{flex:none;text-align:right;font-size:12px;color:var(--muted);white-space:nowrap}
h2{font-size:16px;margin:36px 0 12px}
.concl{margin-top:24px;border-radius:8px;padding:20px 24px;display:flex;gap:18px;border:1px solid #aceebb;background:#f6fff8}
.concl.warn{border-color:#f5e0a0;background:#fffbea}.concl.bad{border-color:#ffcecb;background:#fff5f5}
.concl .icon{flex:none;width:44px;height:44px;border-radius:50%;color:#fff;font:700 24px/44px var(--sans);text-align:center;background:var(--ok)}
.concl.warn .icon{background:var(--amber)}.concl.bad .icon{background:var(--bad)}
.concl .label{margin:0;font-size:12px;color:var(--muted)}.concl p{margin:0}
.concl .tone{margin:0 0 4px;font-size:20px;font-weight:700;color:var(--ok)}.concl.warn .tone{color:var(--weak)}.concl.bad .tone{color:var(--bad)}
dl.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr));border:1px solid var(--line);border-radius:8px;margin:0}
dl.facts div{padding:12px 16px;border-right:1px solid var(--line)}dl.facts div:last-child{border-right:0}
dl.facts dt{font-size:11px;color:var(--muted)}dl.facts dd{margin:2px 0 0;font-weight:600}
.bar{display:flex;height:10px;border-radius:5px;overflow:hidden;margin:16px 0 8px;gap:2px}
.b.Verified,.dot.Verified{background:var(--ok)}.b.Partial,.dot.Partial{background:var(--amber)}
.b.Unverified,.dot.Unverified{background:var(--grey)}.b.Failed,.dot.Failed{background:var(--bad)}
.b.NotApplicable,.dot.NotApplicable{background:var(--na)}
ul.tally{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:18px;font-size:13px}
ul.tally li{display:flex;align-items:center;gap:6px}ul.tally b{font-size:15px}.dot{width:10px;height:10px;border-radius:50%}
ol.pending{list-style:none;padding:0;margin:0;display:grid;gap:10px}
.pend{border:1px solid var(--line);border-left:4px solid var(--amber);border-radius:6px;padding:10px 16px}
.pend.Failed{border-left-color:var(--bad)}.pend.Unverified{border-left-color:var(--grey)}
.pend .head{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.pend .stmt{margin:2px 0;font-weight:600}
.pend .why{margin:0;font-size:13px;color:var(--muted)}
.cid{font:600 12px var(--mono);white-space:nowrap}
.v{display:inline-block;font-size:12px;font-weight:700;padding:1px 8px;border-radius:10px;white-space:nowrap}
.v.Verified{background:#dafbe1;color:var(--ok)}.v.Partial{background:#fff8c5;color:var(--weak)}
.v.Unverified{background:#eaeef2;color:var(--muted)}.v.Failed{background:#ffebe9;color:var(--bad)}
.v.NotApplicable{background:#fbefff;color:var(--na)}
table{width:100%;border-collapse:collapse;font-size:13px}
th{font-size:11px;color:var(--muted);font-weight:600;text-align:left;border-bottom:2px solid var(--line);padding:6px 8px}
td{border-bottom:1px solid var(--line);padding:10px 8px;vertical-align:top}
ul.lv{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:minmax(0,auto) minmax(0,auto);gap:2px 12px;width:max-content;max-width:100%}
ul.lv li{display:contents}.lvn{color:var(--muted)}.st{font-weight:600}
.s-ok{color:var(--ok)}.s-weak{color:var(--weak)}.s-failed{color:var(--bad)}.s-missing{color:var(--muted)}
.legend{font-size:12px;color:var(--muted);margin:10px 0 0;display:flex;flex-wrap:wrap;gap:4px 18px}.legend b{font-weight:600}
.note{color:var(--muted)}
.pairs{display:grid;gap:18px}.pair{border:1px solid var(--line);border-radius:8px;padding:12px 16px;break-inside:avoid}
.pair .head{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.pair .stmt{font-weight:600}
.pair .sides{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:8px}
figure{margin:0}figure img{display:block;max-width:100%;height:auto;border:1px solid var(--line);border-radius:4px}
.side{font-size:11px;font-weight:700;letter-spacing:.06em;color:var(--muted)}
figcaption{font-size:12px;margin-top:6px}figcaption b{color:var(--muted);font-weight:600}
.m-ok{color:var(--ok);font-weight:600}.m-bad{color:var(--bad);font-weight:600}
.gap{margin:0;padding:24px 12px;border:1px dashed var(--line);border-radius:4px;text-align:center;font-size:12px;color:var(--muted)}
td.num{text-align:right;font-variant-numeric:tabular-nums;font-family:var(--mono)}
footer{font-size:12px;color:var(--muted);border-top:1px solid var(--line);margin-top:40px;padding-top:12px}
footer b{color:var(--fg)}footer code{font-size:11px;word-break:break-all}
@media screen and (max-width:600px){body{background:#fff}main{margin:0;padding:20px 16px;box-shadow:none}
.doc-head{flex-wrap:wrap;align-items:flex-start}.doc-head .meta{text-align:left;white-space:normal}.concl{padding:16px;gap:12px}
table,tbody,tr,td{display:block}thead{display:none}tr{border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:0 0 10px}
td{border:0;padding:4px 0}td[data-label]::before{content:attr(data-label);display:block;font-size:11px;font-weight:600;color:var(--muted)}
td.num{text-align:left}.pair .sides{grid-template-columns:1fr}}
@media print{body{background:#fff}main{margin:0;padding:0;box-shadow:none;max-width:none}
.pend,tr,.concl{break-inside:avoid}h2{break-after:avoid}thead{display:table-header-group}}
"""


def reasons(cid, result, t):
    """Why a criterion is not Verified, in fixed words: no test name, run or command can reach the page.
    A use case that failed this criterion is named as a failure, not as unfinished work."""
    if result["effective"] != result["computed"]:
        return [t["declared"]]
    found = [t["reason"].format(level=t["level_names"][lvl], status=t["status_names"][result["levels"][lvl][0]])
             for lvl in LEVELS if lvl in result["levels"] and result["levels"][lvl][0] != "ok"]
    if any(cid in u.get("failed_criteria", ()) for u in result.get("use_cases", {}).values()):
        found.append(t["use_case_failed"])
    elif "use_cases" in result and (not result["use_cases"]
                                    or any(u["status"] != "Verified" for u in result["use_cases"].values())):
        found.append(t["use_case_open"])
    return found or [t["no_evidence"]]


def by_urgency(record, evaluation):
    """Most urgent first, in record order within a verdict."""
    return sorted(record["criteria"], key=lambda c: SEVERITY[evaluation[c["id"]]["effective"]])


def verdict(name, t):
    return f'<span class="v {esc(name)}">{esc(t["verdict_names"][name])}</span>'


def overview(record, tally, t):
    meta = record["meta"]
    facts = [(t["feature"], esc(meta.get("feature", ""))), (t["head"], f'<code>{esc(meta["head"][:12])}</code>')]
    if meta.get("base"):
        facts.append((t["base"], f'<code>{esc(meta["base"][:12])}</code>'))
    facts.append((t["count"], esc(t["count_n"].format(n=len(record["criteria"])))))
    parts = [f'<h2>{esc(t["overview"])}</h2><dl class="facts">'
             + "".join(f"<div><dt>{esc(label)}</dt><dd>{value}</dd></div>" for label, value in facts) + "</dl>"]
    shown = [(v, n) for v, n in tally.items() if n]
    if shown:
        label = ", ".join(f'{t["verdict_names"][v]} {n}' for v, n in shown)
        parts.append(f'<div class="bar" role="img" aria-label="{esc(t["verdicts"])}: {esc(label)}">'
                     + "".join(f'<span class="b {esc(v)}" style="flex:{n}"></span>' for v, n in shown) + "</div>"
                     + '<ul class="tally">' + "".join(f'<li><span class="dot {esc(v)}"></span>'
                                                     f'{esc(t["verdict_names"][v])}<b>{n}</b></li>' for v, n in shown)
                     + "</ul>")
    return "".join(parts)


def pending(record, evaluation, t):
    items = [f'<li class="pend {esc(evaluation[c["id"]]["effective"])}"><div class="head">'
             f'<span class="cid">{esc(c["id"])}</span>{verdict(evaluation[c["id"]]["effective"], t)}</div>'
             f'<p class="stmt">{esc(c.get("statement", ""))}</p>'
             f'<p class="why">{esc(t["reason_sep"].join(reasons(c["id"], evaluation[c["id"]], t)))}</p></li>'
             for c in by_urgency(record, evaluation)
             if evaluation[c["id"]]["effective"] not in ("Verified", "NotApplicable")]
    return f'<h2>{esc(t["pending"])}</h2><ol class="pending">{"".join(items)}</ol>' if items else ""


def criteria_table(record, evaluation, t):
    if not record["criteria"]:
        return f'<h2>{esc(t["criteria"])}</h2><p class="note">{esc(t["none"])}</p>'
    labels = ("ID", t["statement"], t["verdict"], t["breakdown"])
    rows = []
    for c in by_urgency(record, evaluation):
        result = evaluation[c["id"]]
        levels = "".join(f'<li><span class="lvn">{esc(t["level_names"][lvl])}</span>'
                         f'<span class="st s-{esc(result["levels"][lvl][0])}">'
                         f'{esc(t["status_names"][result["levels"][lvl][0]])}</span></li>'
                         for lvl in LEVELS if lvl in result["levels"])
        empty = t["not_required"] if result["effective"] == "NotApplicable" else t["unplanned"]
        rows.append(f'<tr><td class="cid" data-label="{esc(labels[0])}">{esc(c["id"])}</td>'
                    f'<td data-label="{esc(labels[1])}">{esc(c.get("statement", ""))}</td>'
                    f'<td data-label="{esc(labels[2])}">{verdict(result["effective"], t)}</td>'
                    f'<td data-label="{esc(labels[3])}">{"<ul class=lv>" + levels + "</ul>" if levels else esc(empty)}</td></tr>')
    legend = "".join(f'<span><b class="s-{s}">{esc(t["status_names"][s])}</b> {esc(t["status_notes"][s])}</span>'
                     for s in STATUSES)
    return (f'<h2>{esc(t["criteria"])}</h2><table><thead><tr>'
            + "".join(f'<th>{esc(label)}</th>' for label in labels) + '</tr></thead><tbody>' + "".join(rows)
            + f'</tbody></table><p class="legend">{legend}</p>')


def embedded(out, art, broken, t):
    """The picture as a data: URI, or why it is not shown. Its alt text is the side's name, never the
    artifact's ID or path."""
    if art["id"] in broken:
        return f'<p class="gap">{esc(t["broken"])}</p>'
    mime = MIME.get(Path(art["path"]).suffix.lower())
    if not mime:
        return f'<p class="gap">{esc(t["not_embeddable"])}</p>'
    if art.get("bytes", 0) > EMBED_LIMIT:
        return f'<p class="gap">{esc(t["too_large"])}</p>'
    data = safe_artifact_path(out, art["path"]).read_bytes()
    return f'<img src="data:{mime};base64,{base64.b64encode(data).decode()}" alt="">'


def comparisons(out, record, evaluation, broken, t):
    """One pair per criterion and picture level: each side the observation the dashboard shows for it."""
    arts = {a["id"]: a for a in record["artifacts"]}

    def displayable(o):
        return bool(arts.get(o["artifact"]) and o["artifact"] not in broken
                    and arts[o["artifact"]]["kind"] in IMAGE_KINDS)
    pairs = []
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        for level, items in by_level(c, result):
            if level not in MEDIA_LEVELS:
                continue
            sides = []
            for state in ("before", "after"):
                shown = [obs for obs, _ in items if obs.get("state", "after") == state]
                obs = representative(shown, displayable)
                if obs is None:
                    sides.append(f'<figure><span class="side">{esc(t[state])}</span>'
                                 f'<p class="gap">{esc(t["not_captured"])}</p></figure>')
                    continue
                art = arts.get(obs["artifact"])
                picture = (embedded(out, art, broken, t) if art and art["kind"] in IMAGE_KINDS
                           else f'<p class="gap">{esc(t["broken"] if obs["artifact"] in broken else t["not_embeddable"])}</p>')
                mark = (f'<span class="m-ok">✓ {esc(t["matches"])}</span>' if obs["matches"]
                        else f'<span class="m-bad">✕ {esc(t["mismatch"])}</span>')
                failing = sum(not o["matches"] for o in shown if o is not obs)
                more = f'<br><span class="m-bad">{esc(counted(t, "more_failing", failing))}</span>' if failing else ""
                sides.append(f'<figure><span class="side">{esc(t[state])}</span>{picture}<figcaption>'
                             f'<b>{esc(t["expected"])}</b> {esc(obs["expected"])}<br>'
                             f'<b>{esc(t["observed"])}</b> {esc(obs["observed"])} {mark}{more}</figcaption></figure>')
            pairs.append(f'<div class="pair"><div class="head"><span class="cid">{esc(c["id"])}</span>'
                         f'<span class="stmt">{esc(c.get("statement", ""))}</span>'
                         f'<span class="note">{esc(t["level_names"][level])}</span>{verdict(result["effective"], t)}</div>'
                         f'<div class="sides">{"".join(sides)}</div></div>')
    if not pairs:
        return ""
    return (f'<h2>{esc(t["compare"])}</h2><p class="note">{esc(t["compare_note"])}</p>'
            f'<div class="pairs">{"".join(pairs)}</div>')


def perf_section(record, evaluation, t):
    """Each perf metric's base and head medians beside its budget, in the level's own words."""
    labels = ("ID", t["metric"], f'{t["before"]} {t["median"]}', f'{t["after"]} {t["median"]}',
              t["change"], t["budget"], t["state"])
    rows = []
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        for check, details in zip(c.get("checks", []), result["perf"]):
            if check["level"] != PERF_LEVEL:
                continue
            for d in details:
                allowed = (("−" if d["direction"] == "higher" else "+") + percent(d["max_regression"])
                           + (f' · {t["limit"]} {metric_value(d["metric"], d["limit"])}' if d.get("limit") is not None else ""))
                rows.append(f'<tr><td class="cid" data-label="{esc(labels[0])}">{esc(c["id"])}</td>'
                            f'<td data-label="{esc(labels[1])}"><code>{esc(d["metric"])}</code></td>'
                            f'<td class="num" data-label="{esc(labels[2])}">{esc(metric_value(d["metric"], d.get("base_median")))}</td>'
                            f'<td class="num" data-label="{esc(labels[3])}">{esc(metric_value(d["metric"], d.get("head_median")))}</td>'
                            f'<td class="num" data-label="{esc(labels[4])}">{esc(change_percent(d.get("change")))}</td>'
                            f'<td class="num" data-label="{esc(labels[5])}">{esc(allowed)}</td>'
                            f'<td data-label="{esc(labels[6])}"><span class="st s-{esc(d["status"])}">{esc(t["status_names"][d["status"]])}</span></td></tr>')
    if not rows:
        return ""
    return (f'<h2>{esc(t["perf"])}</h2><table><thead><tr>'
            + "".join(f'<th>{esc(label)}</th>' for label in labels)
            + f'</tr></thead><tbody>{"".join(rows)}</tbody></table>')


def render_summary(out, record, evaluation, broken, gate, digest, lang):
    """Write OUT/summary.html from an evaluation already computed under the record's lock."""
    t = TEXT[lang]
    tally = verdict_tally(evaluation)
    tone, lines = conclusion(tally, broken, gate)
    lead = ("" if lang == "ja" else " ").join(counted(t, k, n) for k, n in lines)
    if tone == "good" and tally["NotApplicable"]:
        lead = lead.rstrip("。.") + t["na_note"].format(n=tally["NotApplicable"]) + ("。" if lang == "ja" else ".")
    meta = record["meta"]
    feature = meta.get("feature", "")
    page = "".join([
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; '
        'script-src \'none\'; base-uri \'none\'; form-action \'none\'">',
        f'<meta name="verify-scan-source" content="sha256:{digest}">',
        f'<title>{esc(t["title"])}{" · " + esc(feature) if feature else ""}</title><style>{CSS}</style></head><body><main>',
        f'<header class="doc-head"><div><p class="kind">{esc(t["title"])}</p><h1>{esc(feature or t["title"])}</h1></div>'
        f'<div class="meta">' + (f'{esc(t["created"])} {esc(meta["created"][:10])}<br>' if meta.get("created") else "")
        + f'{esc(t["head"])} <code>{esc(meta["head"][:12])}</code></div></header>',
        f'<section class="concl {tone}"><div class="icon" aria-hidden="true">{ICON[tone]}</div><div>'
        f'<p class="label">{esc(t["conclusion"])}</p><p class="tone">{esc(t[tone])}</p><p>{esc(lead)}</p></div></section>',
        overview(record, tally, t),
        pending(record, evaluation, t),
        criteria_table(record, evaluation, t),
        comparisons(out, record, evaluation, broken, t),
        perf_section(record, evaluation, t),
        f'<footer><b>{esc(t["integrity"])}</b><br>{esc(t["integrity_body"].format(record=RECORD, sha=digest))}</footer>',
        "</main></body></html>\n"])
    atomic_write(out / SUMMARY, page)
    print(one_line(f"rendered {out / SUMMARY}"))
