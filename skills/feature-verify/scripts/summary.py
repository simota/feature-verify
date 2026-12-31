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
  declared verdict is more cautious than the evidence, and a next action built from those same states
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
<meta name="feature-verify-source"> stamp as the dashboard; contract_check.py compares it.
"""
from pathlib import Path
import base64
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render import (ICON, SEVERITY, by_level, change_percent, conclusion, counted, esc, metric_value,  # noqa: E402
                    percent, representative, verdict_tally)
import change as change_view  # noqa: E402
import diff_profile  # noqa: E402
from report_style import MASTHEAD  # noqa: E402
from vrecord import IMAGE_KINDS, LEVELS, MEDIA_LEVELS, PERF_LEVEL, RECORD, atomic_write, one_line, safe_artifact_path  # noqa: E402

SUMMARY = "summary.html"
STATUSES = ("ok", "weak", "failed", "missing")
EMBED_LIMIT = 2 * 1024 * 1024       # bytes of one picture embedded; the standard library cannot shrink it
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}

TEXT = {
    "ja": {"title": "検証サマリー", "conclusion": "結論", "good": "検証済み",
           "warn": "検証未完了", "bad": "問題あり", "neutral": "検証対象なし",
           "na_body": "受け入れ基準 {n} 件はすべて対象外です。検証済みの対象はありません。",
           "scope": "この結論は、記録された受け入れ基準と対象コミットの範囲に限ります。範囲外の動作を保証するものではありません。",
           "profile_scope": "ご依頼により、変更内容に応じた軽量な検証です。変更されたファイルの種類から不要なものとして、次を省略しました: {items}。",
           "profile_items": {"use_cases": "画面を通した利用シナリオとデモ動画", "screenshot": "変更前後の画面写真",
                             "video": "変更前後の画面動画"}, "profile_sep": "、",
           "navigation": "サマリー内の移動", "skip": "本文へ移動",
           "good_body": "受け入れ基準 {n} 件すべてが、記録された証拠によって検証されました。",
           "na_note": "（対象外 {n} 件）",
           "bad_failed": "受け入れ基準 {n} 件の判定が Failed です。",
           "bad_broken": "証拠ファイル {n} 件が収集時から変更または欠落しています。",
           "open_body": "受け入れ基準 {n} 件はまだ十分に検証されていません。",
           "no_failure": "要求に反する動作は見つかっていません。",
           "gate_body": "機械検査で未解決の指摘が {n} 件あります。",
           "empty": "受け入れ基準が記録されていません。",
           "overview": "概要", "feature": "対象機能", "head": "対象コミット", "base": "比較した変更前",
           "created": "作成日", "count": "受け入れ基準", "count_n": "{n} 件", "verdicts": "判定の内訳",
           "pending": "未達の受け入れ基準", "criteria": "受け入れ基準ごとの結果", "next": "次の対応",
           "action_level": "{level}：{action}",
           "status_actions": {"failed": "要求と異なる結果を修正し、再検証してください。",
                              "weak": "回数・再現性などの不足している確認を補い、再検証してください。",
                              "missing": "必要な検証を実施し、結果の証拠を記録してください。"},
           "action_declared": "慎重な判定の理由と、追加確認の要否を検証者に確認してください。",
           "action_unplanned": "必要な検証の種類と完了条件を確定し、検証を実施してください。",
           "action_use_case_failed": "不一致のある利用シナリオを修正し、再検証してください。",
           "action_use_case_open": "未完了の利用シナリオを最後まで検証してください。",
           "action_evidence": "不足している証拠を確認し、必要な検証を完了してください。",
           "action_gate": "機械検査の指摘を検証担当者が確認し、証拠とレポートを再生成してください。",
           "action_broken": "変更または欠落した証拠を再収集し、検証をやり直してください。",
           "action_empty": "受け入れ基準と検証範囲を定めてから、検証を実施してください。",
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
           "compare_level": "{level}の比較", "perf_result": "性能の結果", "back_result": "{id} の結果へ戻る",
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
           "warn": "Verification not complete", "bad": "Problems found", "neutral": "No applicable criteria",
           "na_body": ("The one acceptance criterion is out of scope. No applicable criterion was verified.",
                       "All {n} acceptance criteria are out of scope. No applicable criterion was verified."),
           "scope": "This conclusion covers only the recorded acceptance criteria and the identified commit. It does not establish behaviour outside that scope.",
           "profile_scope": "At your request, this is a lightweight check scoped to the change. From the kinds of files it changes, these were not needed and were left out: {items}.",
           "profile_items": {"use_cases": "end-to-end usage scenarios and the demo video", "screenshot": "before and after screenshots",
                             "video": "before and after screen videos"}, "profile_sep": ", ",
           "navigation": "Summary navigation", "skip": "Skip to main content",
           "good_body": ("The one acceptance criterion is verified by recorded evidence.",
                         "All {n} acceptance criteria are verified by recorded evidence."),
           "na_note": " ({n} not applicable)",
           "bad_failed": ("{n} acceptance criterion has a Failed verdict.",
                          "{n} acceptance criteria have a Failed verdict."),
           "bad_broken": ("{n} evidence file changed or went missing since capture.",
                          "{n} evidence files changed or went missing since capture."),
           "open_body": ("{n} acceptance criterion is not fully verified yet.",
                         "{n} acceptance criteria are not fully verified yet."),
           "no_failure": "No behaviour contrary to the requirements was found.",
           "gate_body": ("The automated checks report {n} open issue.", "The automated checks report {n} open issues."),
           "empty": "No acceptance criteria are recorded.",
           "overview": "Overview", "feature": "Feature", "head": "Recorded commit", "base": "Compared with",
           "created": "Date", "count": "Acceptance criteria", "count_n": "{n}", "verdicts": "Verdicts",
           "pending": "Acceptance criteria not met", "criteria": "Results by acceptance criterion", "next": "Next action",
           "action_level": "{level}: {action}",
           "status_actions": {"failed": "Fix the result that differs from the requirement, then verify it again.",
                              "weak": "Complete the missing checks for repeats, stability or similar, then verify again.",
                              "missing": "Run the required verification and record its evidence."},
           "action_declared": "Ask the assessor why the verdict is more cautious and whether further checks are needed.",
           "action_unplanned": "Define the required evidence kinds and completion criteria, then run the verification.",
           "action_use_case_failed": "Fix the failing use-case scenario, then verify it again.",
           "action_use_case_open": "Complete verification of the unfinished use-case scenarios.",
           "action_evidence": "Identify the missing evidence and complete the required verification.",
           "action_gate": "Have the verification owner review the automated findings, then regenerate the evidence and report.",
           "action_broken": "Capture the changed or missing evidence again and repeat the verification.",
           "action_empty": "Define the acceptance criteria and verification scope before running the verification.",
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
           "compare_level": "Compare {level}", "perf_result": "Performance results", "back_result": "Back to {id} results",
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

CSS = MASTHEAD + """
:root{color-scheme:light;--fg:#26233a;--muted:#615e73;--line:#d7d4df;--soft:#f3f2f8;--ok:#14683f;--weak:#805700;
--amber:#c79728;--grey:#a8a6b4;--bad:#aa2444;--na:#683dac;--link:#5243a8;--page:#eeedf3;--surface:#fff;
--ok-line:#aceebb;--ok-tint:#f6fff8;--weak-line:#f5e0a0;--weak-tint:#fffbea;--bad-line:#ffcecb;--bad-tint:#fff5f5;
--ok-chip:#dafbe1;--weak-chip:#fff8c5;--grey-chip:#eaeef2;--bad-chip:#ffebe9;--na-chip:#fbefff;
--nav-hover:#e9e6f7;--row-alt:#faf9fc;--row-hover:#f4f2fa;--row-target:#edeafa;
--sans:"Hiragino Sans","Noto Sans JP",-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;
--mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--fg);font:16px/1.7 var(--sans);overflow-wrap:anywhere}
main{width:calc(100% - 48px);max-width:1040px;min-width:0;margin:32px auto;background:var(--surface);padding:clamp(20px,4vw,48px);
border:1px solid var(--line);border-radius:20px;box-shadow:0 12px 40px #2420460b}
a{color:var(--link);text-underline-offset:3px}a:hover{text-decoration-thickness:2px}
a:focus-visible,[tabindex]:focus-visible{outline:3px solid var(--link);outline-offset:4px}
.skip{position:absolute;left:16px;top:8px;transform:translateY(-200%);background:var(--surface);padding:8px 12px;z-index:1}
.skip:focus{transform:none}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.doc-nav{display:flex;gap:4px;flex-wrap:wrap;margin:8px 0 0;padding:4px 0;border-bottom:1px solid var(--line);font-size:14px}
.doc-nav a{display:inline-flex;align-items:center;min-height:40px;max-width:100%;padding:6px 12px;border-radius:6px;text-decoration:none}
.doc-nav a:hover{background:var(--nav-hover);text-decoration:underline}
[id]{scroll-margin-top:16px}
code{font:.92em var(--mono);overflow-wrap:anywhere}
.doc-head{display:grid;gap:20px}
.doc-head>div,.concl>div,dl.facts>div,.pair,.pair .head>*,.pair .sides>figure{min-width:0}
.doc-head .kind{margin:0 0 10px;font-size:14px;font-weight:650;letter-spacing:.08em}
.doc-head .meta{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 18px;font-size:14px}
@media screen{.doc-head .kind,.doc-head .meta{color:#d7d4f2}}
h2{font-size:24px;line-height:1.4;letter-spacing:-.025em;margin:44px 0 16px;padding-bottom:10px;border-bottom:2px solid var(--line)}
.concl{margin-top:24px;border-radius:12px;padding:24px;display:flex;gap:18px;border:1px solid var(--ok-line);background:var(--ok-tint)}
.concl.warn{border-color:var(--weak-line);background:var(--weak-tint)}.concl.bad{border-color:var(--bad-line);background:var(--bad-tint)}
.concl.neutral{border-color:var(--line);background:var(--soft)}
.concl .icon{flex:none;width:44px;height:44px;border-radius:50%;color:#fff;font:700 24px/44px var(--sans);text-align:center;background:var(--ok)}
.concl.warn .icon{background:var(--weak)}.concl.bad .icon{background:var(--bad)}
.concl.neutral .icon{background:var(--muted)}
.concl .label{margin:0;padding:0;border:0;font-size:14px;color:var(--muted)}.concl p{margin:0}
.concl .tone{margin:2px 0 8px;font-size:clamp(24px,3vw,34px);line-height:1.3;font-weight:700;color:var(--ok)}.concl.warn .tone{color:var(--weak)}.concl.bad .tone{color:var(--bad)}
.concl.neutral .tone{color:var(--muted)}.concl .scope{margin-top:16px;padding-top:12px;border-top:1px solid var(--line);font-size:14px;color:var(--muted)}
.concl .follow-up{margin-top:14px;font-size:16px}
dl.facts{display:flex;flex-wrap:wrap;gap:1px;background:var(--line);border:1px solid var(--line);border-radius:10px;overflow:hidden;margin:0}
dl.facts div{flex:1 1 180px;padding:16px 20px;background:var(--surface)}dl.facts div:first-child{flex-basis:100%}
dl.facts dt{font-size:14px;color:var(--muted)}dl.facts dd{margin:4px 0 0;font-weight:600}
.bar{display:flex;height:10px;border-radius:5px;overflow:hidden;margin:16px 0 8px;gap:2px}
.b.Verified,.dot.Verified{background:var(--ok)}.b.Partial,.dot.Partial{background:var(--amber)}
.b.Unverified,.dot.Unverified{background:var(--grey)}.b.Failed,.dot.Failed{background:var(--bad)}
.b.NotApplicable,.dot.NotApplicable{background:var(--na)}
ul.tally{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:8px 20px;font-size:14px}
ul.tally li{display:flex;align-items:center;gap:8px}ul.tally b{font-size:18px}.dot{flex:none;width:10px;height:10px;border-radius:50%}
ol.pending{list-style:none;padding:0;margin:0;display:grid;gap:16px}
.pend{min-width:0;border:1px solid var(--line);border-left:4px solid var(--amber);border-radius:10px;padding:18px 20px}
.pend.Failed{border-left-color:var(--bad)}.pend.Unverified{border-left-color:var(--grey)}
.pend .head{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.pend .stmt{margin:10px 0 6px;font-weight:600}
.pend .why{margin:0;font-size:14px;color:var(--muted)}
.pend .next{margin:14px 0 0;padding-top:12px;border-top:1px solid var(--line);font-size:14px}
.pend ul{margin:6px 0 0;padding-left:1.2em;font-size:16px}.pend li+li{margin-top:6px}
.cid{font:600 14px/1.6 var(--mono);white-space:nowrap}
.v{display:inline-block;max-width:100%;font-size:14px;line-height:1.5;font-weight:700;padding:3px 10px;border-radius:8px;white-space:normal}
.v.Verified{background:var(--ok-chip);color:var(--ok)}.v.Partial{background:var(--weak-chip);color:var(--weak)}
.v.Unverified{background:var(--grey-chip);color:var(--muted)}.v.Failed{background:var(--bad-chip);color:var(--bad)}
.v.NotApplicable{background:var(--na-chip);color:var(--na)}
.table-wrap{max-width:100%;overflow-x:auto;border:1px solid var(--line);border-radius:10px}
.evidence-links{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:10px}
.evidence-links a,.criterion-return{display:inline-flex;align-items:center;min-height:44px;font-size:14px}
.evidence-links a{font-weight:600}
table{width:100%;min-width:680px;border-collapse:collapse;font-size:15px}.performance-table{min-width:800px}
th{font-size:14px;color:var(--fg);background:var(--soft);font-weight:600;text-align:left;border-bottom:2px solid var(--line);padding:12px}
td{border-bottom:1px solid var(--line);padding:14px 12px;vertical-align:top}
tbody tr:last-child td{border-bottom:0}tbody tr:nth-child(even){background:var(--row-alt)}tbody tr:hover{background:var(--row-hover)}
tr:target{background:var(--row-target);box-shadow:inset 4px 0 var(--link)}
ul.lv{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:minmax(0,auto) minmax(0,auto);gap:2px 12px;width:max-content;max-width:100%}
ul.lv li{display:contents}.lvn{color:var(--muted)}.st{font-weight:600}
.s-ok{color:var(--ok)}.s-weak{color:var(--weak)}.s-failed{color:var(--bad)}.s-missing{color:var(--muted)}
.legend{font-size:14px;color:var(--muted);margin:16px 0 0;display:flex;flex-wrap:wrap;gap:8px 20px}.legend b{font-weight:600}
.note{color:var(--muted);font-size:14px}
.pairs{display:grid;gap:20px}.pair{border:1px solid var(--line);border-radius:12px;padding:20px;break-inside:avoid}
.pair .head{display:flex;gap:8px 12px;align-items:center;flex-wrap:wrap;padding-bottom:14px;border-bottom:1px solid var(--line)}
.pair .stmt{flex:1 1 260px;margin:0;font-size:16px;line-height:1.6;font-weight:600}
.pair:target{border-color:var(--link);box-shadow:0 0 0 2px var(--row-target)}
.pair .sides{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;margin-top:16px}
figure{margin:0}figure img{display:block;width:100%;max-width:100%;height:auto;object-fit:contain;
object-position:top;border:1px solid var(--line);border-radius:6px;background:var(--soft)}
.side{display:block;margin-bottom:8px;font-size:14px;font-weight:700;letter-spacing:.04em;color:var(--muted)}
figcaption{font-size:14px;line-height:1.75;margin-top:12px}figcaption b{color:var(--fg);font-weight:600}
.m-ok{color:var(--ok);font-weight:600}.m-bad{color:var(--bad);font-weight:600}
.gap{margin:0;padding:28px 16px;border:1px dashed var(--line);border-radius:6px;text-align:center;font-size:14px;color:var(--muted)}
td.num{text-align:right;font-variant-numeric:tabular-nums;font-family:var(--mono)}
footer{font-size:14px;color:var(--muted);border-top:1px solid var(--line);margin-top:48px;padding-top:20px}
footer b{color:var(--fg)}footer code{font-size:14px;overflow-wrap:anywhere}
@media screen and (max-width:720px){body{background:var(--surface)}main{width:100%;margin:0;padding:24px 16px;border:0;border-radius:0;box-shadow:none}
.doc-head{align-items:flex-start}.doc-head .meta{text-align:left}.doc-nav{padding:8px;gap:4px}.doc-nav a{padding:6px 8px}
h2{font-size:20px;margin-top:36px}.concl{padding:18px 16px;gap:12px}.concl .icon{width:36px;height:36px;font-size:20px;line-height:36px}
.concl .tone{font-size:23px}.pend,.pair{padding:16px}.table-wrap{overflow:visible;border:0;border-radius:0}
table,tbody,tr,td{display:block}.table-wrap table{min-width:0}
thead{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
tr{border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:0 0 14px}
td{border:0;padding:6px 0}td[data-label]::before{content:attr(data-label);display:block;margin-bottom:2px;font-size:14px;font-weight:600;color:var(--muted)}
td.num{text-align:left}.pair .sides{grid-template-columns:1fr}}
@media print{body{background:var(--surface)}main{width:auto;margin:0;padding:0;border:0;border-radius:0;box-shadow:none;max-width:none}
.skip,.doc-nav,.evidence-links{display:none}a{color:inherit;text-decoration:none}
.table-wrap{overflow:visible;border:0}.table-wrap table{min-width:0;table-layout:fixed}th,td{padding:8px 6px}.cid{white-space:normal}
.pair{break-inside:auto}figure img{max-height:180mm}.pend,tr,.concl,figure{break-inside:avoid}
h2,.pair .head{break-after:avoid}thead{display:table-header-group}}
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


def next_actions(cid, result, t):
    """Client-safe actions from structured states only, never evaluator notes or free-text advice."""
    if result["effective"] in ("Verified", "NotApplicable"):
        return []
    if result["effective"] != result["computed"]:
        return [t["action_declared"]]
    actions = []
    for lvl in LEVELS:
        if lvl not in result["levels"]:
            continue
        status = result["levels"][lvl][0]
        if status != "ok":
            actions.append(t["action_level"].format(level=t["level_names"][lvl], action=t["status_actions"][status]))
    if not result["levels"]:
        actions.append(t["action_unplanned"])
    use_cases = result.get("use_cases")
    if use_cases is not None:
        if any(cid in u.get("failed_criteria", ()) for u in use_cases.values()):
            actions.append(t["action_use_case_failed"])
        elif not use_cases or any(u["status"] != "Verified" for u in use_cases.values()):
            actions.append(t["action_use_case_open"])
    return actions or [t["action_evidence"]]


def verdict(name, t):
    return f'<span class="v {esc(name)}">{esc(t["verdict_names"][name])}</span>'


def overview(record, tally, t):
    meta = record["meta"]
    facts = [(t["feature"], esc(meta.get("feature", ""))), (t["head"], f'<code>{esc(meta["head"][:12])}</code>')]
    if meta.get("base"):
        facts.append((t["base"], f'<code>{esc(meta["base"][:12])}</code>'))
    facts.append((t["count"], esc(t["count_n"].format(n=len(record["criteria"])))))
    parts = [f'<h2 id="overview">{esc(t["overview"])}</h2><dl class="facts">'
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
             f'<a class="cid" href="#summary-{esc(c["id"])}">{esc(c["id"])}</a>{verdict(evaluation[c["id"]]["effective"], t)}</div>'
             f'<p class="stmt">{esc(c.get("statement", ""))}</p>'
             f'<p class="why">{esc(t["reason_sep"].join(reasons(c["id"], evaluation[c["id"]], t)))}</p>'
             f'<p class="next"><b>{esc(t["next"])}</b></p><ul>'
             + "".join(f'<li>{esc(action)}</li>' for action in next_actions(c["id"], evaluation[c["id"]], t))
             + '</ul></li>'
             for c in by_urgency(record, evaluation)
             if evaluation[c["id"]]["effective"] not in ("Verified", "NotApplicable")]
    return f'<h2 id="pending">{esc(t["pending"])}</h2><ol class="pending">{"".join(items)}</ol>' if items else ""


def criteria_table(record, evaluation, t):
    if not record["criteria"]:
        return f'<h2 id="criteria">{esc(t["criteria"])}</h2><p class="note">{esc(t["none"])}</p>'
    labels = ("ID", t["statement"], t["verdict"], t["breakdown"])
    rows = []
    for c in by_urgency(record, evaluation):
        result = evaluation[c["id"]]
        levels = "".join(f'<li><span class="lvn">{esc(t["level_names"][lvl])}</span>'
                         f'<span class="st s-{esc(result["levels"][lvl][0])}">'
                         f'{esc(t["status_names"][result["levels"][lvl][0]])}</span></li>'
                         for lvl in LEVELS if lvl in result["levels"])
        empty = t["not_required"] if result["effective"] == "NotApplicable" else t["unplanned"]
        destinations = [(f'summary-comparison-{c["id"]}-{level}', t["compare_level"].format(level=t["level_names"][level]))
                        for level, _ in by_level(c, result) if level in MEDIA_LEVELS]
        if any(check["level"] == PERF_LEVEL and details
               for check, details in zip(c.get("checks", []), result["perf"])):
            destinations.append((f'summary-performance-{c["id"]}', t["perf_result"]))
        links = ('<div class="evidence-links">'
                 + "".join(f'<a href="#{esc(anchor)}" aria-label="{esc(c["id"] + ": " + label)}">{esc(label)}</a>'
                           for anchor, label in destinations) + '</div>') if destinations else ""
        rows.append(f'<tr id="summary-{esc(c["id"])}" tabindex="-1"><td class="cid" data-label="{esc(labels[0])}">{esc(c["id"])}</td>'
                    f'<td data-label="{esc(labels[1])}">{esc(c.get("statement", ""))}</td>'
                    f'<td data-label="{esc(labels[2])}">{verdict(result["effective"], t)}</td>'
                    f'<td data-label="{esc(labels[3])}">{"<ul class=lv>" + levels + "</ul>" if levels else esc(empty)}{links}</td></tr>')
    legend = "".join(f'<span><b class="s-{s}">{esc(t["status_names"][s])}</b> {esc(t["status_notes"][s])}</span>'
                     for s in STATUSES)
    return (f'<h2 id="criteria">{esc(t["criteria"])}</h2>'
            '<div class="table-wrap" tabindex="0" role="region" aria-labelledby="criteria">'
            f'<table><caption class="sr-only">{esc(t["criteria"])}</caption><thead><tr>'
            + "".join(f'<th scope="col">{esc(label)}</th>' for label in labels) + '</tr></thead><tbody>' + "".join(rows)
            + f'</tbody></table></div><p class="legend">{legend}</p>')


def embedded(out, art, broken, t, label=""):
    """The picture as a data: URI, or why it is not shown. Its label describes the criterion and side,
    never the artifact's ID or path."""
    if art["id"] in broken:
        return f'<p class="gap">{esc(t["broken"])}</p>'
    mime = MIME.get(Path(art["path"]).suffix.lower())
    if not mime:
        return f'<p class="gap">{esc(t["not_embeddable"])}</p>'
    if art.get("bytes", 0) > EMBED_LIMIT:
        return f'<p class="gap">{esc(t["too_large"])}</p>'
    data = safe_artifact_path(out, art["path"]).read_bytes()
    return f'<img src="data:{mime};base64,{base64.b64encode(data).decode()}" alt="{esc(label)}">'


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
                picture_label = f'{c["id"]} · {t["level_names"][level]} · {t[state]}'
                picture = (embedded(out, art, broken, t, picture_label) if art and art["kind"] in IMAGE_KINDS
                           else f'<p class="gap">{esc(t["broken"] if obs["artifact"] in broken else t["not_embeddable"])}</p>')
                mark = (f'<span class="m-ok">✓ {esc(t["matches"])}</span>' if obs["matches"]
                        else f'<span class="m-bad">✕ {esc(t["mismatch"])}</span>')
                failing = sum(not o["matches"] for o in shown if o is not obs)
                more = f'<br><span class="m-bad">{esc(counted(t, "more_failing", failing))}</span>' if failing else ""
                sides.append(f'<figure><span class="side">{esc(t[state])}</span>{picture}<figcaption>'
                             f'<b>{esc(t["expected"])}</b> {esc(obs["expected"])}<br>'
                             f'<b>{esc(t["observed"])}</b> {esc(obs["observed"])} {mark}{more}</figcaption></figure>')
            pairs.append(f'<div class="pair" id="summary-comparison-{esc(c["id"])}-{esc(level)}" tabindex="-1">'
                         f'<div class="head"><a class="cid criterion-return" href="#summary-{esc(c["id"])}" '
                         f'aria-label="{esc(t["back_result"].format(id=c["id"]))}">{esc(t["back_result"].format(id=c["id"]))}</a>'
                         f'<h3 class="stmt">{esc(c.get("statement", ""))}</h3>'
                         f'<span class="note">{esc(t["level_names"][level])}</span>{verdict(result["effective"], t)}</div>'
                         f'<div class="sides">{"".join(sides)}</div></div>')
    if not pairs:
        return ""
    return (f'<h2 id="comparison">{esc(t["compare"])}</h2><p class="note">{esc(t["compare_note"])}</p>'
            f'<div class="pairs">{"".join(pairs)}</div>')


def perf_section(record, evaluation, t):
    """Each perf metric's base and head medians beside its budget, in the level's own words."""
    labels = ("ID", t["metric"], f'{t["before"]} {t["median"]}', f'{t["after"]} {t["median"]}',
              t["change"], t["budget"], t["state"])
    rows = []
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        first = True
        for check, details in zip(c.get("checks", []), result["perf"]):
            if check["level"] != PERF_LEVEL:
                continue
            for d in details:
                allowed = (("−" if d["direction"] == "higher" else "+") + percent(d["max_regression"])
                           + (f' · {t["limit"]} {metric_value(d["metric"], d["limit"])}' if d.get("limit") is not None else ""))
                anchor = f' id="summary-performance-{esc(c["id"])}" tabindex="-1"' if first else ""
                first = False
                rows.append(f'<tr{anchor}><td class="cid" data-label="{esc(labels[0])}">'
                            f'<a class="criterion-return" href="#summary-{esc(c["id"])}" '
                            f'aria-label="{esc(t["back_result"].format(id=c["id"]))}">{esc(c["id"])}</a></td>'
                            f'<td data-label="{esc(labels[1])}"><code>{esc(d["metric"])}</code></td>'
                            f'<td class="num" data-label="{esc(labels[2])}">{esc(metric_value(d["metric"], d.get("base_median")))}</td>'
                            f'<td class="num" data-label="{esc(labels[3])}">{esc(metric_value(d["metric"], d.get("head_median")))}</td>'
                            f'<td class="num" data-label="{esc(labels[4])}">{esc(change_percent(d.get("change")))}</td>'
                            f'<td class="num" data-label="{esc(labels[5])}">{esc(allowed)}</td>'
                            f'<td data-label="{esc(labels[6])}"><span class="st s-{esc(d["status"])}">{esc(t["status_names"][d["status"]])}</span></td></tr>')
    if not rows:
        return ""
    return (f'<h2 id="performance">{esc(t["perf"])}</h2>'
            '<div class="table-wrap" tabindex="0" role="region" aria-labelledby="performance">'
            f'<table class="performance-table"><caption class="sr-only">{esc(t["perf"])}</caption><thead><tr>'
            + "".join(f'<th scope="col">{esc(label)}</th>' for label in labels)
            + f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def profile_scope(meta, t):
    """One sentence naming what a diff profile left out, without the file names this page never shows."""
    profile = meta.get("profile")
    waived = [name for name in diff_profile.requirements({"app"}) if name not in profile["requires"]] if profile else []
    if not waived:
        return ""
    items = t["profile_sep"].join(t["profile_items"][name] for name in waived)
    return f'<p class="scope">{esc(t["profile_scope"].format(items=items))}</p>'


def render_summary(out, record, evaluation, broken, gate, digest, lang, use_cases=None):
    """Write OUT/summary.html from an evaluation already computed under the record's lock."""
    t = TEXT[lang]
    tally = verdict_tally(evaluation)
    tone, lines = conclusion(tally, broken, gate)
    lead = ("" if lang == "ja" else " ").join(counted(t, k, n) for k, n in lines)
    if tone == "good" and tally["NotApplicable"]:
        lead = lead.rstrip("。.") + t["na_note"].format(n=tally["NotApplicable"]) + ("。" if lang == "ja" else ".")
    meta = record["meta"]
    feature = meta.get("feature", "")
    change, changes = change_view.panel(out, record, evaluation, broken, lang, use_cases, client=True)
    pending_html = pending(record, evaluation, t)
    comparison_html = comparisons(out, record, evaluation, broken, t)
    performance_html = perf_section(record, evaluation, t)
    destinations = [("conclusion", t["conclusion"]), ("overview", t["overview"])]
    if pending_html:
        destinations.append(("pending", t["pending"]))
    destinations.append(("criteria", t["criteria"]))
    if comparison_html:
        destinations.append(("comparison", t["compare"]))
    if performance_html:
        destinations.append(("performance", t["perf"]))
    navigation = (f'<nav class="doc-nav" aria-label="{esc(t["navigation"])}">'
                  + "".join(f'<a href="#{target}">{esc(label)}</a>' for target, label in destinations) + '</nav>')
    # Findings can block an otherwise Verified set of criteria. Give a safe next step even when
    # there are no pending criterion cards; no raw gate text or local command enters this page.
    action_key = "action_broken" if broken else "action_empty" if not record["criteria"] else "action_gate" if gate else None
    follow_up = (f'<p class="follow-up"><b>{esc(t["next"])}</b> {esc(t[action_key])}</p>' if action_key else "")
    page = "".join([
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; '
        'script-src \'none\'; base-uri \'none\'; form-action \'none\'">',
        f'<meta name="feature-verify-source" content="sha256:{digest}">',
        f'<title>{esc(t["title"])}{" · " + esc(feature) if feature else ""}</title><style>{CSS}{change_view.CSS}</style></head><body>',
        f'<a class="skip" href="#summary-main">{esc(t["skip"])}</a><main id="summary-main" tabindex="-1">',
        '<header class="doc-head masthead"><div>'
        + (f'<p class="kind">{esc(t["title"])}</p>' if feature else "")
        + f'<h1>{esc(feature or t["title"])}</h1></div><div class="meta">'
        + (f'<span>{esc(t["created"])} {esc(meta["created"][:10])}</span>' if meta.get("created") else "")
        + f'<span>{esc(t["head"])} <code>{esc(meta["head"][:12])}</code></span></div></header>',
        navigation,
        f'<section class="concl {tone}"><div class="icon" aria-hidden="true">{ICON[tone]}</div><div>'
        f'<h2 class="label" id="conclusion">{esc(t["conclusion"])}</h2><p class="tone">{esc(t[tone])}</p>'
        f'<p>{esc(lead + change_view.caveat(change, lang))}</p>{follow_up}<p class="scope">{esc(t["scope"])}</p>{profile_scope(meta, t)}</div></section>',
        change, changes, overview(record, tally, t),
        pending_html,
        criteria_table(record, evaluation, t),
        comparison_html,
        performance_html,
        f'<footer><b>{esc(t["integrity"])}</b><br>{esc(t["integrity_body"].format(record=RECORD, sha=digest))}</footer>',
        "</main></body></html>\n"])
    atomic_write(out / SUMMARY, page)
    print(one_line(f"rendered {out / SUMMARY}"))
