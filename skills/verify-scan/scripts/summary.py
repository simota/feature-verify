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

Why a criterion falls short is built from the level states alone, never from the evaluator's notes
or the record's limitations: those name test cases, runs and commands. The page leaves out what is
internal to the verification: local paths, commands, logs, test names, run IDs, the assessor and the
text of gate violations. It has no script, loads nothing, and carries the same
<meta name="verify-scan-source"> stamp as the dashboard; contract_check.py compares it.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render import ICON, SEVERITY, conclusion, counted, esc, verdict_tally  # noqa: E402
from vrecord import LEVELS, RECORD, atomic_write, one_line  # noqa: E402

SUMMARY = "summary.html"
STATUSES = ("ok", "weak", "failed", "missing")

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
           "integrity": "Integrity",
           "integrity_body": "This document was generated from the verification record {record} (SHA-256 {sha}). "
                             "The detailed evidence is in dashboard.html and the record in the same output."},
}

CSS = """
:root{color-scheme:light;--fg:#1f2328;--muted:#59636e;--line:#d8dee4;--soft:#f6f8fa;--ok:#1a7f37;--weak:#9a6700;
--amber:#d4a72c;--grey:#afb8c1;--bad:#cf222e;--na:#8250df;
--sans:"Hiragino Sans","Noto Sans JP",-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;
--mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace}
*{box-sizing:border-box}body{margin:0;background:#eef1f4;color:var(--fg);font:14px/1.7 var(--sans)}
main{max-width:900px;margin:24px auto;background:#fff;padding:48px 56px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
code{font:.92em var(--mono)}
.doc-head{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;border-bottom:2px solid var(--fg);padding-bottom:12px}
.doc-head .kind{margin:0;font-size:12px;letter-spacing:.12em;color:var(--muted)}.doc-head h1{margin:2px 0 0;font-size:24px;line-height:1.35}
.doc-head .meta{text-align:right;font-size:12px;color:var(--muted);white-space:nowrap}
h2{font-size:16px;margin:36px 0 12px}
.concl{margin-top:24px;border-radius:8px;padding:20px 24px;display:flex;gap:18px;border:1px solid #aceebb;background:#f6fff8}
.concl.warn{border-color:#f5e0a0;background:#fffbea}.concl.bad{border-color:#ffcecb;background:#fff5f5}
.concl .icon{flex:none;width:44px;height:44px;border-radius:50%;color:#fff;font:700 24px/44px var(--sans);text-align:center;background:var(--ok)}
.concl.warn .icon{background:var(--amber)}.concl.bad .icon{background:var(--bad)}
.concl .label{margin:0;font-size:12px;color:var(--muted)}.concl p{margin:0}
.concl .tone{margin:0 0 4px;font-size:20px;font-weight:700;color:var(--ok)}.concl.warn .tone{color:var(--weak)}.concl.bad .tone{color:var(--bad)}
dl.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));border:1px solid var(--line);border-radius:8px;margin:0}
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
.pend .head{display:flex;gap:10px;align-items:center}.pend .stmt{margin:2px 0;font-weight:600}
.pend .why{margin:0;font-size:13px;color:var(--muted)}
.cid{font:600 12px var(--mono);white-space:nowrap}
.v{display:inline-block;font-size:12px;font-weight:700;padding:1px 8px;border-radius:10px;white-space:nowrap}
.v.Verified{background:#dafbe1;color:var(--ok)}.v.Partial{background:#fff8c5;color:var(--weak)}
.v.Unverified{background:#eaeef2;color:var(--muted)}.v.Failed{background:#ffebe9;color:var(--bad)}
.v.NotApplicable{background:#fbefff;color:var(--na)}
table{width:100%;border-collapse:collapse;font-size:13px}
th{font-size:11px;color:var(--muted);font-weight:600;text-align:left;border-bottom:2px solid var(--line);padding:6px 8px}
td{border-bottom:1px solid var(--line);padding:10px 8px;vertical-align:top}
ul.lv{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:auto auto;gap:2px 12px;width:max-content}
ul.lv li{display:contents}.lvn{color:var(--muted)}.st{font-weight:600}
.s-ok{color:var(--ok)}.s-weak{color:var(--weak)}.s-failed{color:var(--bad)}.s-missing{color:var(--muted)}
.legend{font-size:12px;color:var(--muted);margin:10px 0 0;display:flex;flex-wrap:wrap;gap:4px 18px}.legend b{font-weight:600}
.note{color:var(--muted)}
footer{font-size:12px;color:var(--muted);border-top:1px solid var(--line);margin-top:40px;padding-top:12px}
footer b{color:var(--fg)}footer code{font-size:11px;word-break:break-all}
@media screen and (max-width:600px){body{background:#fff}main{margin:0;padding:20px 16px;box-shadow:none}
.doc-head{flex-wrap:wrap;align-items:flex-start}.doc-head .meta{text-align:left;white-space:normal}.concl{padding:16px;gap:12px}
table,tbody,tr,td{display:block}thead{display:none}tr{border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:0 0 10px}
td{border:0;padding:2px 0}}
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
    rows = []
    for c in by_urgency(record, evaluation):
        result = evaluation[c["id"]]
        levels = "".join(f'<li><span class="lvn">{esc(t["level_names"][lvl])}</span>'
                         f'<span class="st s-{esc(result["levels"][lvl][0])}">'
                         f'{esc(t["status_names"][result["levels"][lvl][0]])}</span></li>'
                         for lvl in LEVELS if lvl in result["levels"])
        empty = t["not_required"] if result["effective"] == "NotApplicable" else t["unplanned"]
        rows.append(f'<tr><td class="cid">{esc(c["id"])}</td><td>{esc(c.get("statement", ""))}</td>'
                    f'<td>{verdict(result["effective"], t)}</td>'
                    f'<td>{"<ul class=lv>" + levels + "</ul>" if levels else esc(empty)}</td></tr>')
    legend = "".join(f'<span><b class="s-{s}">{esc(t["status_names"][s])}</b> {esc(t["status_notes"][s])}</span>'
                     for s in STATUSES)
    return (f'<h2>{esc(t["criteria"])}</h2><table><thead><tr><th>ID</th><th>{esc(t["statement"])}</th>'
            f'<th>{esc(t["verdict"])}</th><th>{esc(t["breakdown"])}</th></tr></thead><tbody>' + "".join(rows)
            + f'</tbody></table><p class="legend">{legend}</p>')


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
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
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
        f'<footer><b>{esc(t["integrity"])}</b><br>{esc(t["integrity_body"].format(record=RECORD, sha=digest))}</footer>',
        "</main></body></html>\n"])
    atomic_write(out / SUMMARY, page)
    print(one_line(f"rendered {out / SUMMARY}"))
