#!/usr/bin/env python3
"""Write progress.html: how far a verification has come and when its runs should end.

    python3 progress.py OUT [--open]

The page is a presentation, never evidence. It counts what the record already
holds against what the phases require (criteria, expectations, runs, proofs,
observations, verdicts, videos, pages) and estimates the remaining run time
from the durations of the runs recorded so far. It is rewritten on every save
of verification.json, by render.py, and every few seconds while
run_capture.py runs a command. Over HTTP the page can update in place, with
pause and retry controls; local files have an explicit reload action.
`--open` writes it and opens it in the default browser.

Counting is cheap on purpose: only the record is hashed, and the generated
reports' source stamps are read. A done item means "recorded", not "verified".
The gate decides that.
"""
import argparse
import base64
import contextlib
from datetime import datetime, timezone
import hashlib
import html
import json
import math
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
from vrecord import (AUTOMATED_LEVELS, COMMIT_KEYS, OBSERVED_LEVELS, PERF_LEVEL, RECORD, RUN_LABELS, RUN_LEVELS,
                     RecordError, load, locked, one_line)  # noqa: E402

PAGE = "progress.html"
LIVE = ".progress"       # one marker per running capture; not an output of the report
REFRESH_S = 5
PHASES = ("SCOPE", "PLAN", "RUN", "FALSIFY", "OBSERVE", "JUDGE", "REPORT")
REPORTS = (("dashboard.html", "dashboard"), ("summary.html", "summary"), ("test-report.html", "test_report"))

TEXT = {
    "ja": {
        "title": "検証の進捗", "overall": "記録された項目", "phase": "次に確認するフェーズ", "done": "記録が揃いました",
        "eta": "残りの実行時間（推定）", "finish": "実行の終了見込み", "elapsed": "開始からの経過",
        "eta_none": "最初の run が記録されると表示されます", "eta_note":
        "推定は残りの test/probe run の数に、記録済み run の所要時間の中央値を掛けたものです。"
        "レビューや動画生成の時間は含みません。完了は記録されたことを示し、合否はゲートが判定します。",
        "running": "実行中", "none_running": "実行中の run はありません", "over": "推定を超過",
        "left": "残り", "of": "推定", "items": "項目", "updated": "更新",
        "criteria": "受け入れ基準を記録", "use_cases": "ユースケースを計画", "expected": "期待する見た目・出力を記録",
        "budget": "性能の予算を記録", "run": "{level}/{label} run", "attempt": "{uc} の head 試行（2 回成功）",
        "base_attempt": "{uc} の base 試行", "base_run": "テストの base run（変更前の結果）", "demo": "デモ run", "proof": "{ac} の反証（proof）",
        "observation": "{ac} の {level}（{state}）を観察", "verdict": "全基準の判定を宣言",
        "review_video": "{uc} のレビュー動画", "before_after_video": "{uc} の変更前後の比較動画", "demo_video": "デモ動画", "pages": "dashboard と summary を描画",
        "phase_names": {"SCOPE": "対象を定める", "PLAN": "期待する結果を決める", "RUN": "テストを実行する",
                        "FALSIFY": "反証を確かめる", "OBSERVE": "画面・出力を確認する", "JUDGE": "判定を記録する", "REPORT": "結果を届ける"},
        "phase_notes": {"SCOPE": "要求を受け入れ基準と利用シナリオに整理します。",
                        "PLAN": "確認前に期待する見た目・出力と性能の予算を定めます。",
                        "RUN": "変更前後の実行結果と、繰り返し実行の結果を記録します。",
                        "FALSIFY": "機能がない、または壊れた状態でテストが失敗するか確かめます。",
                        "OBSERVE": "期待する結果と、変更前後の証拠を照合します。",
                        "JUDGE": "各基準の証拠に基づく判定を記録します。",
                        "REPORT": "動画と、現在の記録に対応するレポートを生成します。"},
        "recorded": "記録済み", "waiting": "記録待ち", "next_phase": "次の確認", "phase_heading": "フェーズごとの記録",
        "counts": "{done} / {total} 項目を記録済み", "skip": "進捗の内容へ移動",
        "results": "結果を確認する", "results_note": "記録が揃っていても、検証に合格したとは限りません。判定と未解決の項目はレポートで確認してください。",
        "dashboard": "検証ダッシュボード", "dashboard_note": "基準ごとの判定と、証拠・ログを確認します。",
        "summary": "提出用サマリー", "summary_note": "検証した範囲と未完了の項目を確認します。",
        "test_report": "テスト報告書", "test_report_note": "テストの結果を文書形式で確認します。",
        "report_ready": "現在の記録に対応", "report_stale": "再生成が必要", "report_missing": "まだ生成されていません", "report_unavailable": "読み取りを確認できません",
        "report_stale_note": "現在の記録に対応する出力か確認できません。レポートを再生成してから結果を確認してください。",
        "report_missing_note": "レポートが生成されると、ここから開けます。",
        "report_unavailable_note": "ファイルの読み取り権限や保存状態を確認し、必要に応じてレポートを再生成してください。",
        "updates": "進捗の更新", "pause": "自動更新を停止", "resume": "自動更新を再開", "auto_done": "自動更新は終了しました", "auto_unavailable": "自動更新は利用できません",
        "refresh": "今すぐ更新", "retry": "更新を再試行", "reload": "ページを再読み込み",
        "pause_reload": "自動再読み込みを停止", "resume_reload": "自動再読み込みを開始",
        "update_active": "自動更新中です。5秒ごとに確認し、操作中は表示を切り替えません。",
        "update_paused": "自動更新を停止しています。「今すぐ更新」で最新の進捗を確認できます。",
        "update_loading": "最新の進捗を確認しています。",
        "update_error": "更新できませんでした。表示中の内容は保持しています。接続を確認して再試行してください。",
        "update_deferred": "新しい進捗があります。リンクの操作や文字の選択が終わると反映します。",
        "update_waiting": "操作中のため、自動再読み込みを待機しています。",
        "update_done": "必要な記録が揃いました。結果の合否はレポートで確認してください。",
        "update_context": "この場所の検証対象が変わりました。ページを再読み込みして確認してください。",
        "update_local": "ローカルファイルはページ全体の再読み込みが必要なため、自動更新を停止しています。手動で更新するか、自動再読み込みを開始してください。",
        "update_local_active": "5秒ごとに最新の保存内容を再読み込みします。操作や文字の選択中は待機し、表示位置を復元します。",
        "update_storage": "ブラウザの一時保存を利用できないため、自動再読み込みを停止しています。手動の再読み込みを利用してください。",
        "update_nojs": "この表示は保存時点の進捗です。最新の内容はページを再読み込みして確認してください。",
    },
    "en": {
        "title": "Verification progress", "overall": "Items recorded", "phase": "Next phase to check", "done": "Records complete",
        "eta": "Run time left (estimate)", "finish": "Estimated run end", "elapsed": "Elapsed since start",
        "eta_none": "Shown once the first run is recorded", "eta_note":
        "The estimate multiplies the test/probe runs still needed by the median duration of the recorded runs. "
        "Review and video work is not included. Done means recorded; the gate decides what holds.",
        "running": "Running", "none_running": "No run is in progress", "over": "past the estimate",
        "left": "left", "of": "estimate", "items": "items", "updated": "Updated",
        "criteria": "Criteria recorded", "use_cases": "Use cases planned", "expected": "Expected looks and outputs recorded",
        "budget": "Perf budgets recorded", "run": "{level}/{label} run", "attempt": "{uc} head attempts (2 passing)",
        "base_attempt": "{uc} base attempt", "base_run": "Base run of the tests (results before the change)", "demo": "Demo run", "proof": "{ac} falsified (proof)",
        "observation": "{ac} {level} ({state}) observed", "verdict": "Verdict declared for every criterion",
        "review_video": "{uc} review video", "before_after_video": "{uc} before/after video", "demo_video": "Demo video", "pages": "Dashboard and summary rendered",
        "phase_names": {"SCOPE": "Define the scope", "PLAN": "Set expectations", "RUN": "Run the tests",
                        "FALSIFY": "Check counterexamples", "OBSERVE": "Review the evidence", "JUDGE": "Record verdicts", "REPORT": "Prepare the results"},
        "phase_notes": {"SCOPE": "Turn the request into acceptance criteria and use cases.",
                        "PLAN": "Set expected appearances, outputs and performance budgets before checking.",
                        "RUN": "Record before and after results, including repeated runs.",
                        "FALSIFY": "Check that tests fail when the feature is absent or broken.",
                        "OBSERVE": "Compare before and after evidence with the expected results.",
                        "JUDGE": "Record a verdict for every criterion based on its evidence.",
                        "REPORT": "Generate videos and reports for the current record."},
        "recorded": "Recorded", "waiting": "Awaiting records", "next_phase": "Next to check", "phase_heading": "Records by phase",
        "counts": "{done} of {total} items recorded", "skip": "Skip to progress",
        "results": "Review the results", "results_note": "Complete records do not necessarily mean verification passed. Open a report to check verdicts and unresolved items.",
        "dashboard": "Verification dashboard", "dashboard_note": "Review verdicts, evidence and logs for each criterion.",
        "summary": "Client summary", "summary_note": "Review the verified scope and what remains incomplete.",
        "test_report": "Test report", "test_report_note": "Review test results in a document format.",
        "report_ready": "Matches the current record", "report_stale": "Regeneration needed", "report_missing": "Not generated yet", "report_unavailable": "Cannot read this output",
        "report_stale_note": "This output cannot be matched to the current record. Regenerate the report before reviewing the result.",
        "report_missing_note": "The report will be available here once generated.",
        "report_unavailable_note": "Check file permissions and storage, then regenerate the report if needed.",
        "updates": "Progress updates", "pause": "Pause automatic updates", "resume": "Resume automatic updates", "auto_done": "Automatic updates finished", "auto_unavailable": "Automatic updates unavailable",
        "refresh": "Update now", "retry": "Retry update", "reload": "Reload the page",
        "pause_reload": "Pause automatic reloads", "resume_reload": "Start automatic reloads",
        "update_active": "Checking every 5 seconds. The display stays in place while you use a link or select text.",
        "update_paused": "Automatic updates are paused. Use Update now to check the latest progress.",
        "update_loading": "Checking the latest progress.",
        "update_error": "The update failed. The displayed content is preserved. Check the connection and retry.",
        "update_deferred": "New progress is available. It will appear after you finish using a link or selecting text.",
        "update_waiting": "Automatic reload is waiting while you interact with the page.",
        "update_done": "The required records are complete. Check the reports for the verification result.",
        "update_context": "The verification at this location has changed. Reload the page to review it.",
        "update_local": "Local files need a full page reload, so automatic updates start paused. Reload manually or start automatic reloads.",
        "update_local_active": "Reloading saved content every 5 seconds. Reloads wait while you interact or select text, and restore your reading position.",
        "update_storage": "Browser session storage is unavailable, so automatic reloads are paused. Reload manually to continue.",
        "update_nojs": "This is the saved progress. Reload the page to see the latest content.",
    },
}

CSS = MASTHEAD + """
:root{color-scheme:light;--bg:#f3f2f7;--fg:#26233a;--muted:#615e73;--card:#fff;--line:#dcd9e5;--bar:#6151b7;--ok:#19744e;--accent-bg:#eeebfa;--warn:#805712;--focus:#6151b7}
@media screen and (prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#14131c;--fg:#f4f2fa;--muted:#b9b5c7;--card:#1d1c29;--line:#393646;--bar:#c5bbff;--ok:#81ddb5;--accent-bg:#302a4b;--warn:#f1c774;--focus:#c5bbff}}
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.65 system-ui,sans-serif;overflow-wrap:anywhere}
main{max-width:1040px;margin:0 auto;padding:clamp(16px,4vw,40px)}
.sub{margin:10px 0 0}.masthead{margin-bottom:16px}
.card{min-width:0;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;margin:0 0 16px}
.phases{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:16px}.phases .card{margin:0}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr));gap:14px;margin-bottom:16px}
.stat b{display:block;font-size:22px;font-variant-numeric:tabular-nums}.stat:first-child b{font-size:32px;line-height:1.2;color:var(--bar)}
.stat span{color:var(--muted);font-size:14px}
progress{display:block;appearance:none;width:100%;height:8px;border:0;border-radius:8px;overflow:hidden;background:var(--line);color:var(--bar);margin:12px 0}
progress::-webkit-progress-bar{background:var(--line)}progress::-webkit-progress-value{background:var(--bar)}progress::-moz-progress-bar{background:var(--bar)}
.done progress{color:var(--ok)}.done progress::-webkit-progress-value{background:var(--ok)}.done progress::-moz-progress-bar{background:var(--ok)}
h2{font-size:20px;line-height:1.4;margin:0 0 12px}h3{font-size:17px;line-height:1.45;margin:0}
.phase-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap}
.phase-code{display:block;color:var(--muted);font-size:12px;letter-spacing:.08em;margin-bottom:4px}
.phase-card.current,.phase-card.active{border-inline-start:4px solid var(--bar);padding-inline-start:17px}
.status{display:inline-block;font-size:12px;font-weight:650;color:var(--muted);border:1px solid var(--line);border-radius:6px;padding:3px 7px}
.current .status,.active .status{color:var(--bar);background:var(--accent-bg)}.done .status,.report-ready .status{color:var(--ok)}
.report-stale .status,.report-unavailable .status{color:var(--warn)}.phase-count{font-size:13px;color:var(--muted);margin:4px 0 0;font-variant-numeric:tabular-nums}
ul{list-style:none;margin:12px 0 0;padding:0}.phase-items li,.running-list li{padding:8px 0;display:flex;gap:10px;border-top:1px solid var(--line)}
.item-mark{color:var(--muted);flex:0 0 1em}.ok .item-mark{color:var(--ok)}li>span:not(.item-mark){min-width:0}
li em{margin-left:auto;color:var(--muted);font-size:14px;font-style:normal;white-space:nowrap;font-variant-numeric:tabular-nums}
.note{color:var(--muted);font-size:14px;margin:8px 0 0}code{overflow-wrap:anywhere;font-size:.9em}
a{color:var(--bar);text-underline-offset:3px}a:hover{text-decoration-thickness:2px}
a:focus-visible,button:focus-visible,main:focus-visible{outline:3px solid var(--focus);outline-offset:4px}
button{font:inherit;cursor:pointer;min-height:44px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);padding:8px 12px}
button:hover{border-color:var(--bar);background:var(--accent-bg)}button:disabled{cursor:default;color:var(--muted)}
.refresh-panel{margin:0 0 20px;padding:16px 0;border-bottom:1px solid var(--line)}.refresh-actions{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.refresh-actions a{padding:8px 4px;font-size:14px}.refresh-panel[data-error=true] .note{color:var(--warn)}
.report-links{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:16px 0 0}
.report-links li{border:1px solid var(--line);border-radius:10px;padding:16px;min-width:0}.report-links a{display:block;font-weight:650;min-height:44px}
.report-links h3{min-height:44px;font-size:16px}.report-links .status{margin-top:4px}.section-heading{margin:28px 0 16px}
.skip{position:absolute;top:12px;left:12px;z-index:5;transform:translateY(-200%);background:var(--card);padding:12px;border-radius:8px}.skip:focus{transform:none}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
@media(max-width:720px){.stat:not(:first-child) b{font-size:20px;text-wrap:balance}.stats .stat:nth-child(-n+2){grid-column:1/-1;display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}.report-links{grid-template-columns:1fr}.report-links a,.report-links h3{min-height:0;margin-bottom:10px}.report-links a{padding-block:8px}.running-list li{flex-wrap:wrap}.running-list li em{margin-left:0;white-space:normal}.refresh-actions{align-items:stretch}.refresh-actions button{flex:1 1 160px}.refresh-actions a{flex-basis:100%}.card{padding:18px}.phase-card.current,.phase-card.active{padding-inline-start:15px}}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}
@media print{:root{color-scheme:light;--bg:#fff;--fg:#26233a;--muted:#615e73;--card:#fff;--line:#dcd9e5;--bar:#6151b7;--ok:#19744e;--accent-bg:#eeebfa;--warn:#805712}body{background:#fff}.phases{display:block}.phases .card{margin-bottom:12px}.card{break-inside:avoid}.refresh-panel,.skip,.nojs{display:none}}
"""

SCRIPT = """
(function(){
"use strict";
var d=document,panel=d.getElementById("progress-updates"),content=d.getElementById("progress-content"),
toggle=d.getElementById("progress-toggle"),refresh=d.getElementById("progress-refresh"),status=d.getElementById("progress-status");
if(!panel||!content||!toggle||!refresh||!status)return;
var local=location.protocol!=="http:"&&location.protocol!=="https:",paused=false,busy=false,failed=false,timer=null,pending=null,
storageKey="feature-verify-progress-paused:"+location.pathname,storageUsable=true,lastInteraction=Date.now(),
csp=d.querySelector('meta[http-equiv="Content-Security-Policy"]').getAttribute("content");
try{
var savedPause=sessionStorage.getItem(storageKey);paused=savedPause===null?local:savedPause==="1";
sessionStorage.setItem(storageKey+":probe","1");sessionStorage.removeItem(storageKey+":probe");
}catch(e){storageUsable=false;if(local)paused=true;}
function message(name){var value=panel.getAttribute("data-"+name);if(status.textContent!==value)status.textContent=value;}
function finished(){return content.getAttribute("data-finished")==="true";}
function controls(){
toggle.disabled=(local&&!storageUsable)||finished();toggle.setAttribute("aria-pressed",String(!paused&&!finished()&&!failed&&(!local||storageUsable)));
toggle.textContent=panel.getAttribute(local&&!storageUsable?"data-auto-unavailable":finished()?"data-auto-done":local?(paused?"data-resume-reload":"data-pause-reload"):paused||failed?"data-resume":"data-pause");
refresh.disabled=busy;refresh.textContent=panel.getAttribute(local?"data-reload":failed?"data-retry":"data-refresh");
panel.setAttribute("data-error",String(failed));
}
function idleMessage(){message(local&&!storageUsable?"update-storage":finished()?"update-done":local?(paused?"update-local":"update-local-active"):paused?"update-paused":"update-active");}
function schedule(){
clearTimeout(timer);timer=null;
if(!paused&&(!local||storageUsable)&&!finished()&&!failed&&!busy&&!d.hidden)timer=setTimeout(function(){update(false);},5000);
}
function occupied(){
var focus=d.activeElement,selection=window.getSelection();
return !!(focus&&content.contains(focus)&&focus!==content)||(local&&focus&&focus.tagName==="A")||(selection&&!selection.isCollapsed&&(local||content.contains(selection.anchorNode)||content.contains(selection.focusNode)));
}
function readingPosition(){
var place={context:content.getAttribute("data-context"),x:window.scrollX,y:window.scrollY,anchor:null,offset:0,
focus:panel.contains(d.activeElement)?d.activeElement.id:null};
Array.prototype.some.call(content.querySelectorAll("section[id]"),function(section){
if(section.getBoundingClientRect().bottom>0){place.anchor=section.id;place.offset=section.getBoundingClientRect().top;return true;}return false;});
return place;
}
function savePosition(){
try{sessionStorage.setItem(storageKey+":position",JSON.stringify(readingPosition()));return true;}
catch(e){storageUsable=false;paused=true;controls();idleMessage();return false;}
}
function restorePosition(){
try{
var raw=sessionStorage.getItem(storageKey+":position");sessionStorage.removeItem(storageKey+":position");if(!raw)return;
var place=JSON.parse(raw);if(place.context!==content.getAttribute("data-context"))return;
var anchor=place.anchor&&d.getElementById(place.anchor),focus=place.focus&&d.getElementById(place.focus);
if(focus&&!focus.disabled)focus.focus({preventScroll:true});
if(anchor&&Number.isFinite(place.offset))window.scrollBy(0,anchor.getBoundingClientRect().top-place.offset);
else if(Number.isFinite(place.x)&&Number.isFinite(place.y))window.scrollTo(place.x,place.y);
}catch(e){}
}
function applyPending(manual){
if(!pending||failed)return false;
if(!manual&&(paused||occupied())){if(!paused)message("update-deferred");return false;}
var anchor=null,offset=0;
Array.prototype.some.call(content.querySelectorAll("section[id]"),function(section){
if(section.getBoundingClientRect().bottom>0){anchor=section.id;offset=section.getBoundingClientRect().top;return true;}return false;});
var replacement=d.importNode(pending,true);pending=null;content.replaceWith(replacement);content=replacement;
if(anchor){var next=d.getElementById(anchor);if(next)window.scrollBy(0,next.getBoundingClientRect().top-offset);}
d.title=content.getAttribute("data-title");controls();idleMessage();return true;
}
async function update(manual){
if(busy)return;
if(local){
if(!manual&&(paused||!storageUsable||finished()||d.hidden))return;
if(!manual&&(occupied()||Date.now()-lastInteraction<5000)){message("update-waiting");schedule();return;}
if(savePosition()||manual)location.reload();return;
}
clearTimeout(timer);timer=null;busy=true;failed=false;controls();if(manual)message("update-loading");
var controller=new AbortController(),timeout=setTimeout(function(){controller.abort();},15000);
try{
var response=await fetch(location.href.split("#")[0],{cache:"no-store",redirect:"error",signal:controller.signal});
if(!response.ok)throw new Error("response");
var next=new DOMParser().parseFromString(await response.text(),"text/html"),incoming=next.getElementById("progress-content"),policy=next.querySelector('meta[http-equiv="Content-Security-Policy"]');
if(!next.querySelector('meta[name="feature-verify-progress"][content="1"]')||!incoming)throw new Error("document");
if(incoming.getAttribute("data-context")!==content.getAttribute("data-context")||!policy||policy.getAttribute("content")!==csp)throw new Error("context");
if(!/^[a-f0-9]{64}$/.test(incoming.getAttribute("data-source")||"")||incoming.querySelector("script,style,iframe,object,embed")
||!Number.isFinite(Number(incoming.getAttribute("data-updated")))||Number(incoming.getAttribute("data-updated"))<Number(content.getAttribute("data-updated")))throw new Error("document");
if(incoming.getAttribute("data-updated")!==content.getAttribute("data-updated")||incoming.getAttribute("data-source")!==content.getAttribute("data-source")){
pending=incoming;applyPending(manual);
}else if(!pending)idleMessage();
}catch(error){pending=null;failed=true;message(error.message==="context"?"update-context":"update-error");}
finally{clearTimeout(timeout);busy=false;controls();schedule();}
}
toggle.addEventListener("click",function(){
paused=failed?false:!paused;failed=false;try{sessionStorage.setItem(storageKey,paused?"1":"0");}catch(e){storageUsable=false;if(local)paused=true;}
controls();idleMessage();if(paused){clearTimeout(timer);timer=null;}else{applyPending(false);update(false);}
});
refresh.addEventListener("click",function(){update(true);});
d.addEventListener("focusout",function(){setTimeout(function(){if(applyPending(false))schedule();},0);});
d.addEventListener("selectionchange",function(){if(applyPending(false))schedule();});
d.addEventListener("visibilitychange",function(){schedule();});
panel.hidden=false;controls();idleMessage();
if(local){
d.addEventListener("pointerdown",function(){lastInteraction=Date.now();},{passive:true});
d.addEventListener("keydown",function(){lastInteraction=Date.now();});
window.addEventListener("scroll",function(){lastInteraction=Date.now();},{passive:true});
if(d.readyState==="complete")restorePosition();else window.addEventListener("load",restorePosition,{once:true});
}
schedule();
})();
"""
SCRIPT_HASH = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()


def esc(value):
    return html.escape(str(value), quote=True)


def clean_head(run):
    return run["label"] == "head" and not run.get("dirty")


def passed(run):
    return run.get("exit_code") == 0 and not run.get("timed_out") and not run.get("scenario_problem")


def report_states(out):
    """Read bounded report headers to distinguish current, old and unavailable outputs.

    Matching the source stamp establishes freshness, never evidence integrity or
    a passing verdict. The gate still owns those checks.
    """
    out = Path(out)
    source = out / RECORD
    try:
        digest = None if source.is_symlink() else hashlib.sha256(source.read_bytes()).hexdigest()
    except OSError:
        digest = None
    marker = f'<meta name="feature-verify-source" content="sha256:{digest}">'.encode()
    states = {}
    for filename, _ in REPORTS:
        path = out / filename
        try:
            if path.is_symlink():
                states[filename] = "unavailable"
                continue
            if not path.is_file():
                states[filename] = "unavailable" if path.exists() else "missing"
                continue
            with path.open("rb") as stream:
                header = stream.read(8192).split(b"</head>", 1)[0]
            states[filename] = "ready" if digest and marker in header else "stale"
        except FileNotFoundError:
            states[filename] = "missing"
        except OSError:
            states[filename] = "unavailable"
    return digest, states


def phases(out, record, t, reports=None):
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
    for kind in ("review_video", "before_after_video"):
        videos = {a.get("use_case") for a in arts if a["kind"] == kind}
        report.extend((t[kind].format(uc=uc["id"]), int(uc["id"] in videos), 1, None) for uc in use_cases)
    if need_uc:
        report.append((t["demo_video"], int(any(a["kind"] == "demo_video" for a in arts)), 1, None))
    reports = report_states(out)[1] if reports is None else reports
    report.append((t["pages"], sum(reports.get(name) == "ready" for name in ("dashboard.html", "summary.html")), 2, None))
    return list(zip(PHASES, (scope, plan, run_items, falsify, observe, judge, report)))


def remaining_runs(items):
    """{level: runs still needed} from the RUN items. A mutant run a missing proof may still need is not
    counted: whether one is needed depends on the base run's result."""
    left = {}
    for _, done, needed, level in items:
        left[level] = left.get(level, 0) + needed - done
    return left


def measured_seconds(value):
    """Whether an optional diagnostic is a finite, nonnegative number (not a boolean)."""
    if type(value) not in (int, float) or value < 0:
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def medians(runs):
    """Use available duration samples; legacy runs need not contain a duration."""
    by_level = {}
    for r in runs:
        if measured_seconds(r.get("duration_s")):
            by_level.setdefault(r["level"], []).append(r["duration_s"])
    every = [d for durations in by_level.values() for d in durations]
    estimates = {level: statistics.median(d) for level, d in by_level.items()}
    overall = statistics.median(every) if every else None
    # Averaging two finite floating-point samples can itself overflow.
    return ({level: value for level, value in estimates.items() if measured_seconds(value)},
            overall if measured_seconds(overall) else None)


def usable_marker(entry, now):
    """Live markers are optional diagnostics, not validated verification records."""
    if not isinstance(entry, dict):
        return False
    pid = entry.get("pid")
    if type(pid) is not int or pid <= 0:
        return False
    if entry.get("level") not in RUN_LEVELS:
        return False
    if entry.get("label") not in RUN_LABELS:
        return False
    command = entry.get("command")
    if not isinstance(command, str) or not command.strip():
        return False
    use_case = entry.get("use_case")
    if use_case is not None and (not isinstance(use_case, str) or not use_case.strip()):
        return False
    started = entry.get("started_epoch")
    return measured_seconds(started) and started <= now


def live_runs(out, now=None):
    """The captures running now, dropping markers of processes that are gone."""
    now = time.time() if now is None else now
    found = []
    for path in sorted((out / LIVE).glob("*.json")) if (out / LIVE).is_dir() else ():
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        if not usable_marker(entry, now):
            continue
        try:
            os.kill(entry["pid"], 0)
        except ProcessLookupError:
            with contextlib.suppress(OSError):
                path.unlink()
            continue
        except (OSError, OverflowError):
            # A positive JSON integer may still be outside the platform's PID range.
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


def elapsed_time(created, now):
    """Creation text is not required to be a timestamp by the record schema."""
    if not isinstance(created, str):
        return None
    try:
        elapsed = now - datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        return None
    return elapsed if measured_seconds(elapsed) else None


def page(out, record, now=None):
    now = time.time() if now is None else now
    meta = record["meta"]
    lang = meta.get("lang", "ja") if meta.get("lang") in TEXT else "ja"
    t = TEXT[lang]
    digest, reports = report_states(out)
    groups = phases(out, record, t, reports)
    done = sum(item[1] for _, items in groups for item in items)
    total = sum(item[2] for _, items in groups for item in items)
    current = next((name for name, items in groups if any(item[1] < item[2] for item in items)), None)

    by_level, overall = medians(record.get("runs", []))
    running = live_runs(out, now=now)
    finished = done == total and not running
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
    end = None
    if measured_seconds(eta):
        try:
            end = datetime.fromtimestamp(now + eta)
        except (ValueError, OverflowError, OSError):
            eta = None
    else:
        eta = None

    elapsed = elapsed_time(meta.get("created"), now)
    percentage = done * 100 // total if total else 0
    stats = [(f"{percentage}%", f'{t["recorded"]} · {done}/{total} {t["items"]}'),
             (t["done"] if finished else t["phase_names"].get(current or ("RUN" if running else None), "—"), t["phase"])]
    if not finished:
        stats.append((duration(eta, lang) if eta is not None else "—", t["eta"] if eta is not None else t["eta_none"]))
        if end is not None:
            same_day = end.date() == datetime.fromtimestamp(now).date()
            stats.append((end.strftime("%H:%M" if same_day else "%m-%d %H:%M"), t["finish"]))
    if elapsed is not None:
        stats.append((duration(elapsed, lang), t["elapsed"]))

    title = f'{t["title"]} · {percentage}%'
    context = hashlib.sha256(json.dumps({key: meta.get(key) for key in COMMIT_KEYS + ("created", "feature", "lang")},
                                       sort_keys=True, ensure_ascii=True).encode()).hexdigest()
    update_keys = ("pause", "resume", "auto_done", "auto_unavailable", "refresh", "retry", "reload", "pause_reload", "resume_reload", "update_active", "update_paused",
                   "update_loading", "update_error", "update_deferred", "update_waiting", "update_done", "update_context", "update_local", "update_local_active", "update_storage")
    update_labels = " ".join(f'data-{key.replace("_", "-")}="{esc(t[key])}"' for key in update_keys)
    parts = ["<!doctype html><html lang=\"" + lang + "\"><head><meta charset=\"utf-8\">",
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<meta name="feature-verify-progress" content="1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
             f'script-src \'sha256-{SCRIPT_HASH}\'; connect-src \'self\'; base-uri \'none\'; form-action \'none\'">',
             f'<title>{esc(title)}</title><style>{CSS}</style></head><body>',
             f'<a class="skip" href="#progress-main">{esc(t["skip"])}</a><main id="progress-main" tabindex="-1">',
             f'<header class="masthead"><h1>{esc(t["title"])}</h1>'
             f'<p class="sub">{esc(meta.get("feature", ""))} · head <code>{esc(meta["head"][:12])}</code></p></header>',
             f'<section class="refresh-panel" id="progress-updates" aria-label="{esc(t["updates"])}" {update_labels} hidden>'
             f'<div class="refresh-actions"><button type="button" id="progress-toggle" aria-pressed="true" aria-describedby="progress-status">{esc(t["pause"])}</button>'
             f'<button type="button" id="progress-refresh">{esc(t["refresh"])}</button>'
             f'<a href="{PAGE}">{esc(t["reload"])}</a></div>'
             f'<p class="note" id="progress-status" role="status" aria-live="polite" aria-atomic="true">{esc(t["update_active"])}</p></section>',
             f'<noscript><p class="nojs note">{esc(t["update_nojs"])} <a href="{PAGE}">{esc(t["reload"])}</a></p></noscript>',
             f'<div id="progress-content" data-finished="{str(finished).lower()}" data-context="{context}" '
             f'data-source="{digest or ""}" data-updated="{now:.6f}" data-title="{esc(title)}">',
             f'<section class="card" id="progress-overview" aria-label="{esc(t["overall"])}"><div class="stats">'
             + "".join(f'<div class="stat"><b>{esc(v)}</b><span>{esc(k)}</span></div>' for v, k in stats)
             + f'</div><progress value="{done}" max="{total}" aria-label="{esc(t["overall"])}">{percentage}%</progress>'
             f'<p class="note">{esc(t["eta_note"])}</p></section>',
             f'<section class="card" id="progress-running" aria-labelledby="running-heading"><h2 id="running-heading">{esc(t["running"])}</h2>']
    if running:
        parts.append('<ul class="running-list">')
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
    parts.append(f'</section><section class="card" id="progress-results" aria-labelledby="results-heading"><h2 id="results-heading">{esc(t["results"])}</h2>'
                 f'<p class="note">{esc(t["results_note"])}</p><ul class="report-links">')
    for filename, label in REPORTS:
        state = reports[filename]
        heading = (f'<h3><a href="{filename}">{esc(t[label])}</a></h3>' if state in ("ready", "stale") else f'<h3>{esc(t[label])}</h3>')
        note = (f'<p class="note">{esc(t["report_" + state + "_note"])}</p>' if state != "ready" else "")
        parts.append(f'<li class="report-{state}">{heading}<span class="status">{esc(t["report_" + state])}</span>'
                     f'<p class="note">{esc(t[label + "_note"])}</p>{note}</li>')
    parts.append(f'</ul></section><h2 class="section-heading" id="phases-heading">{esc(t["phase_heading"])}</h2><div class="phases" aria-labelledby="phases-heading">')
    for number, (name, items) in enumerate(groups, 1):
        if not items:
            continue
        got, need = sum(item[1] for item in items), sum(item[2] for item in items)
        state = "active" if name == "RUN" and running else "done" if got == need else "current" if name == current else "waiting"
        state_label = {"done": "recorded", "active": "running", "current": "next_phase", "waiting": "waiting"}[state]
        anchor = "phase-" + name.lower()
        parts.append(f'<section class="card phase-card {state}" id="{anchor}" aria-labelledby="{anchor}-heading">'
                     f'<div class="phase-head"><h3 id="{anchor}-heading"><span class="phase-code">{number:02d} {name}</span>{esc(t["phase_names"][name])}</h3>'
                     f'<span class="status">{esc(t[state_label])}</span></div><p class="note">{esc(t["phase_notes"][name])}</p>'
                     f'<progress value="{got}" max="{need}" aria-label="{esc(t["phase_names"][name])}">{got}/{need}</progress>'
                     f'<p class="phase-count">{esc(t["counts"].format(done=got, total=need))}</p><ul class="phase-items">')
        parts.extend(f'<li class="{"ok" if d == n else ""}"><span class="item-mark" aria-hidden="true">{"✓" if d == n else "○"}</span>'
                     f'<span>{esc(label)}</span><em><span class="sr-only">{esc(t["recorded"]) if d == n else esc(t["waiting"])}: </span>{d}/{n}</em></li>'
                     for label, d, n, *_ in items)
        parts.append("</ul></section>")
    stamp = datetime.fromtimestamp(now, timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    parts.append(f'</div><p class="note">{esc(t["updated"])} <time datetime="{datetime.fromtimestamp(now, timezone.utc).isoformat()}">{esc(stamp)}</time></p></div></main>'
                 f'<script>{SCRIPT}</script></body></html>\n')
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


# Most captures end before the first refresh is due, so the watcher waits first and only then loads this
# module: started and stopped with every run, it takes little from the tests it runs beside.
WATCHER = ("import sys, time; time.sleep(float(sys.argv[1])); sys.path.insert(0, sys.argv[2]); "
           "import progress; progress.watch(sys.argv[3], int(sys.argv[4]))")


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
        try:
            watcher = subprocess.Popen([sys.executable, "-S", "-c", WATCHER, str(REFRESH_S),
                                        str(Path(__file__).resolve().parent), str(out), str(os.getpid())],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       start_new_session=True)
        except OSError as exc:
            print(f"warning: {PAGE} will not update during this run: {one_line(exc)}", file=sys.stderr)
    try:
        yield
    finally:
        if watcher is not None:
            with contextlib.suppress(OSError):
                watcher.terminate()
            with contextlib.suppress(OSError):
                watcher.wait()
        with contextlib.suppress(OSError):
            marker.unlink()


def watch(out, pid):
    """Rewrite the page now and every REFRESH_S seconds until PID ends (or this process is terminated)."""
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        refresh(out)
        time.sleep(REFRESH_S)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--open", action="store_true", help="open the page in the default browser")
    args = parser.parse_args(argv)
    out = Path(args.out)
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
