"""What changed, for whom, what did not, and how far to trust it: the first thing both reports show.

`panel` renders the record's gravest change as one large comparison and the others as a short list, from the
same evaluation as the rest of the page. How a change is shown follows from its evidence, never from a choice
made by hand (`view`):

  new / gone   the criterion's `change.absent`: the thing did not exist on that side
  numbers      a perf level: both medians and every sample on one axis per metric
  items        an output level: the keys or lines that differ, not two files to compare by eye
  flow         a use case whose recorded steps differ: both paths, a repeated round shown once with its count
  time         a use-case recording that settles sooner or later: stills at the same seconds after the same action
  same         pictures that do not differ: says so, and shows what the tests saw instead
  layout       most of the screen was rebuilt: both screens whole
  spot         anything else: the changed place cut out of both screens at one scale, and where it is

Pictures are cut from the hashed files at render time and embedded; the originals stay linked. A detected
change that no criterion mentions is named, so a side effect cannot hide in a passing verdict. Display only:
no level or verdict reads this module.
"""
import base64
from difflib import SequenceMatcher
import html
import json
from pathlib import Path
import re

import imagediff
from pairing import condition_gaps, element_changes, picture_changes, placed, read_layout
from vrecord import EFFECTS, IMAGE_KINDS, MEDIA_LEVELS, STATES, case_matches, finite_number, safe_artifact_path

KEPT = 6                 # so many unchanged parts are named; the rest are counted
LAYOUT_SHARE = 0.5       # this much of a screen rebuilt: cutting out one place would mislead
LISTED = 6               # detected changes named; the rest are counted
CROP_WIDTH, CROP_LIMIT = 520, 900
CROP_HEIGHT = 340
SCATTERED_HEIGHT = 230   # pieces in several rows: the first few show the pattern, the text names the rest
TEXT_BYTES = 256 * 1024
SETTLED = 0.4            # seconds two recordings must settle apart to be a change in time
NOISE, NOISE_SHARE = 40, 0.0005

TEXT = {
    "ja": {"title": "変わったこと", "before": "変更前", "after": "変更後", "impact": "影響", "stayed": "同じ点", "ratio": "{old} と {new} は、どの要素でも {n} 倍の関係で、大小は変わらない", "mapped": "{path} は書き方だけが変わり、値の対応は1対1（{pairs}）", "others": "ほかの変化", "found": "画面で見つかった変化",
           "found_items": "出力で見つかった変化", "kept": "変わっていないこと", "trust": "この比較の信用度",
           "limits": "確認していないこと・注意", "effects": {"improved": "良くなった", "worsened": "悪くなった", "mixed": "良い面と悪い面", "unchanged": "変わらない"},
           "failed": "基準を満たしていない", "extra": "要確認", "caveat": "基準にない変化もあります。", "extra_say": "受け入れ基準にない変化: {items}", "original": "元の画像", 
           "added": "「{name}」が加わった", "removed": "「{name}」がなくなった", "text": "「{old}」→「{new}」", "in": "{place}: ", "times": "（{n}か所）", "times_in": "（{n}か所: {rows}）",
           "style": "「{name}」の見た目が変わった", "resized": "「{name}」の大きさが {old} → {new} px に変わった", "pixels": "上から{at}%の位置で表示が変わった",
           "band_added": "上から{at}%の位置に高さ{h}pxの部分が加わった", "band_removed": "上から{at}%の位置にあった高さ{h}pxの部分がなくなった",
           "contains": "（{items}）", "more": "ほか{n}件", "unexplained": "受け入れ基準にない変化", "noted": "受け入れ基準にない変化", "here_added": "ここに加わる", "here_removed": "ここにあった",
           "kept_headings": "{names}の内容は同じ", "kept_columns": "表の{names}の列は同じ", "kept_cells": "「{name}」の列は{all}か所のうち{n}か所が同じ", "kept_controls": "押せる・入力できる部分も残っている: {names}", "kept_more": " ほか{n}件", "kept_count": "変更前の文言{all}項目のうち{n}項目がそのまま残る", "kept_examples": "（例: {names}）", "kept_shift": "変化より後ろの内容は、位置が{way}へ{n}pxずれただけ",
           "down": "下", "up": "上", "right": "右", "left": "左", "kept_rows": "画面の高さの{n}%は同じ表示", "kept_ac": "変わらないことを確かめた: {statement}",
           "kept_unknown": "この比較からは分かりません", "kept_items": "{n}項目の値は同じ（{names}）", "kept_result": "最後の結果は同じ: {names}", "kept_none": "変わっていない項目はありません",
           "kept_absent": "片方にしかないため、画面どうしの一致は比べられません",
           "real_test": "実際の画面を同じテスト・同じ操作で撮影", "real": "どちらも実際の画面。撮影したテストが同じとは記録されていない", "real_output": "どちらも実際に実行した出力",
           "real_perf": "どちらも実測値。同じマシンで変更前{b}回・変更後{h}回、中央値を比較", "real_flow": "どちらも同じテストで実際に操作した記録", "real_mixed": "どちらも実測値だが、測ったマシンが違う",
           "same_conditions": "条件も同じ（{names}）", "gaps": "そろっていない条件: {names}", "no_conditions": "撮影条件は記録されていない（画像の幅は{w}px → {h}px）",
           "repeat_same": "撮り直しても同じ画面", "repeat_differs": "変更後を撮り直すと{n}か所が変わる。変更ではない揺れを含む可能性がある",
           "proof": "テストは変更を見分けている（変更前のコードでは失敗: {message}）", "proof_broke": "テストは変更を見分けている（変更前のコードでは成功、変更後は失敗）", "elsewhere": "ほか{n}か所は、ほかの基準の変化", "others_n": "ほかの確認項目（{n}件）", "proof_plain": "テストは変更を見分けている（変更前のコードでは失敗、変更後は成功）", "no_proof": "変更前後の違いを見分けるテストの記録はない",
           "same": "画面の見た目に差はありません", "same_why": "変わったのは動きや値です。テストが見た違い:", "passed": "成功", "failed_test": "失敗", "wrong": "変更後のテストも失敗している",
           "apart": "同じ操作で開く画面が、共通する文言のない別の画面になっている", "absent_before": "変更前には存在しなかった", "absent_after": "変更後には存在しない", "absent_note": "撮り忘れではなく、存在しなかったと記録されています。画像は同じ操作をしたときの画面です。",
           "missing": "撮影されていません。存在しなかったのかは記録されていないので、比較は成り立ちません", "undecodable": "切り出せない形式のため全体を表示しています",
           "unlike": "画面幅が違うため、変化の場所は比べていません（{b}px → {h}px）", "action_count": "操作 {bs}回 → {hs}回", "flow_count": "画面の移動 {b}回 → {h}回、操作 {bs}回 → {hs}回", "round": "この{n}画面を{k}回くり返す", "steps": "手順", "end": "完了",
           "time_count": "操作してから画面が落ち着くまで 約{b}秒 → 約{h}秒", "time_note": "録画の静止画から求めた値で、誤差は約±{step}秒", "seconds": "約{s}秒", "at": "{s}秒後", "settled": "表示完了", "waiting": "まだ変わる",
           "metric_down": "減った", "metric_up": "増えた", "metric_flat": "同じ", "better": "良化", "worse": "悪化", "within": "許される悪化は{allowed}まで（範囲内）", "median_of": "中央値、{n}回", "output_same": "出力は変更前と同じです", "output_uncompared": "出力が大きいか片方にないため、自動では比べていません。証拠のファイルを見てください",
           "item_added": "追加", "item_removed": "削除", "item_changed": "変更", "absent_value": "なし", "types": {"str": "文字列", "int": "数値", "float": "数値", "bool": "真偽値", "NoneType": "null", "list": "配列", "dict": "オブジェクト"},
           "limit_more": "ほか{n}件は検証レポートに記載", "conditions": {"viewport": "画面", "pixel_ratio": "画素密度", "language": "言語", "time_zone": "時刻帯", "theme": "テーマ", "motion": "動きの設定", "fonts": "フォントの読み込み", "browser": "ブラウザー"},
           "sep": "、", "map": "。左の図は画面全体での位置", "scale": "同じ倍率で切り出し", "whole": "画面全体", "list_note": "影響の重い順", "location": "場所: {place}", "to": " → "},
    "en": {"title": "What changed", "before": "Before", "after": "After", "impact": "Effect", "stayed": "Same", "ratio": "{new} is {n} times {old} in every element, so their order is the same", "mapped": "{path} only changed its notation, one value for one ({pairs})", "others": "Other changes", "found": "Changes found on the screen",
           "found_items": "Changes found in the output", "kept": "What did not change", "trust": "How far to trust this comparison",
           "limits": "Not checked, or to note", "effects": {"improved": "Better", "worsened": "Worse", "mixed": "Better and worse", "unchanged": "No change"},
           "failed": "Requirement not met", "extra": "Check", "caveat": " Note: a change that no criterion mentions was found; see “Check” below.", "extra_say": "No criterion mentions: {items}", "original": "Original picture", 
           "added": "“{name}” was added", "removed": "“{name}” is gone", "text": "“{old}” → “{new}”", "in": "{place}: ", "times": " ({n} places)", "times_in": " ({n} places: {rows})",
           "style": "“{name}” looks different", "resized": "“{name}” went from {old} to {new} px", "pixels": "The display changed {at}% down the screen",
           "band_added": "A part {h} px high was added {at}% down the screen", "band_removed": "A part {h} px high, {at}% down the screen, is gone",
           "contains": " ({items})", "more": "{n} more", "unexplained": "No criterion mentions this", "noted": "No criterion mentions this", "here_added": "Added here", "here_removed": "Was here",
           "kept_headings": "{names} hold the same content", "kept_columns": "The columns {names} are the same", "kept_cells": "{n} of the {all} cells under “{name}” are the same", "kept_controls": "These buttons, links and fields are still there: {names}", "kept_more": " and {n} more", "kept_count": "{n} of the {all} texts on the old screen are still there", "kept_examples": " (such as {names})", "kept_shift": "What follows the change only moved {way} by {n} px",
           "down": "down", "up": "up", "right": "right", "left": "left", "kept_rows": "{n}% of the screen's height looks the same", "kept_ac": "Checked to be unchanged: {statement}",
           "kept_unknown": "This comparison does not tell", "kept_items": "{n} values are the same ({names})", "kept_result": "The final result is the same: {names}", "kept_none": "Nothing stayed the same",
           "kept_absent": "It exists on one side only, so the screens cannot be matched",
           "real_test": "Both are real screens, captured by the same steps of the same test", "real": "Both are real screens; the record does not say that one test captured both", "real_output": "Both are the output of real runs",
           "real_perf": "Both are measured on the same machine: {b} runs before and {h} after, medians compared", "real_flow": "Both were recorded while the same test operated the app", "real_mixed": "Both are measured, but on different machines",
           "same_conditions": "Captured under the same conditions ({names})", "gaps": "Conditions that differ: {names}", "no_conditions": "Capture conditions were not recorded (picture width {w} px → {h} px)",
           "repeat_same": "Capturing the after screen again gave the same picture", "repeat_differs": "Capturing the after screen again changes {n} places, so some differences may not come from the change",
           "proof": "The test tells the two apart (it fails on the old code: {message})", "proof_broke": "The test tells the two apart (it passes on the old code and fails on the new)", "elsewhere": "{n} more belong to other criteria", "others_n": "Other criteria ({n})", "proof_plain": "The test tells the two apart (it fails on the old code and passes on the new)", "no_proof": "No recorded test tells the old code from the new",
           "same": "The screens look the same", "same_why": "The change is in behaviour or values. What the test saw:", "passed": "passed", "failed_test": "failed", "wrong": "The test fails after the change too",
           "apart": "The same steps open another screen, with no text in common", "absent_before": "Did not exist before the change", "absent_after": "Does not exist after the change", "absent_note": "Not a missed capture: the record says it does not exist. The picture shows the screen after the same steps.",
           "missing": "Not captured. The record does not say it did not exist, so there is no comparison", "undecodable": "Shown whole: this format cannot be cut",
           "unlike": "The screen widths differ, so places were not compared ({b} px → {h} px)", "action_count": "Actions {bs} → {hs}", "flow_count": "Screen changes {b} → {h}, actions {bs} → {hs}", "round": "These {n} screens, {k} times", "steps": "Steps", "end": "Done",
           "time_count": "From the action until the screen settles: about {b} s → about {h} s", "time_note": "Read from stills of the recordings, within about ±{step} s", "seconds": "about {s} s", "at": "after {s} s", "settled": "Settled", "waiting": "Still changing",
           "metric_down": "down", "metric_up": "up", "metric_flat": "same", "better": "better", "worse": "worse", "within": "within the allowed {allowed}", "median_of": "median of {n}", "output_same": "The output is the same as before", "output_uncompared": "The output is too large or missing on one side, so it was not compared. See the evidence files",
           "item_added": "added", "item_removed": "removed", "item_changed": "changed", "absent_value": "absent", "types": {"str": "text", "int": "number", "float": "number", "bool": "true/false", "NoneType": "null", "list": "list", "dict": "object"},
           "limit_more": "{n} more in the verification report", "conditions": {"viewport": "screen", "pixel_ratio": "pixel ratio", "language": "language", "time_zone": "time zone", "theme": "theme", "motion": "motion", "fonts": "font loading", "browser": "browser"},
           "sep": ", ", "map": ". The picture on the left shows where on the whole screen", "scale": "cut out at one scale", "whole": "Whole screen", "list_note": "Gravest first", "location": "Where: {place}", "to": " → "},
}

CSS = """
.chg{--cb:#64748b;--ca:#2563eb;--cbad:var(--failed,var(--bad));--cm:var(--muted);--cl:var(--line);margin:0;min-width:0}
.chg h2.chg-t{margin:0 0 10px;padding:0;border:0;font-size:1rem;line-height:1.5;display:flex;gap:8px;align-items:center;letter-spacing:0}
.chg-eff{flex:none;display:inline-block;white-space:nowrap;font-size:.85rem;font-weight:700;line-height:1.5;padding:2px 10px;border-radius:6px;border:1.5px solid currentColor}
.chg-eff.worsened,.chg-eff.failed{color:var(--cbad)}.chg-eff.mixed{color:var(--weak)}.chg-eff.improved{color:var(--ok)}.chg-eff.unchanged{color:var(--cm)}
.chg-say{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 12px;margin:0 0 14px}
.chg-say dt{font-size:.85rem;font-weight:700;color:var(--cm);line-height:1.75rem}.chg-say dd{margin:0;line-height:1.75rem}
.chg-say .now{font-weight:700;font-size:1.15rem}.chg-say :is(dt.x,.extra){color:var(--cbad)}.chg-say dt.b,.chg-diff .was{color:color-mix(in srgb,var(--cb) 60%,var(--fg))}.chg-say dt.a,.chg-diff .is{color:color-mix(in srgb,var(--ca) 65%,var(--fg))}
.chg-body{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);gap:20px;align-items:start}
.chg-body.wide{grid-template-columns:minmax(0,1fr)}.chg-body.wide .chg-info{display:block;columns:3;column-gap:24px}.chg-body.wide .chg-info section{break-inside:avoid;margin:0 0 14px}
.chg-pics{display:grid;gap:10px;min-width:0}.chg-pics.across{grid-template-columns:repeat(2,minmax(0,1fr))}
.chg-pic{margin:0;min-width:0;border:2px solid var(--cb);border-radius:8px;overflow:hidden;background:#fff}
.chg-pic.after{border-color:var(--ca)}.chg-pic>figcaption{display:flex;flex-wrap:wrap;gap:2px 10px;margin:0;padding:3px 10px;font-size:.82rem;line-height:1.6;background:var(--cb);color:#fff}
.chg-pic.after>figcaption{background:var(--ca)}.chg-pic>figcaption b{color:#fff;font-weight:700}.chg-pic>figcaption a{color:#fff;text-decoration:underline;margin-left:auto}
.chg-cut{position:relative;display:block;margin:0 auto;max-width:100%}.chg-cut img{display:block;width:100%;height:auto;border:0;border-radius:0;background:none}
.chg-mark{position:absolute;outline:2.5px solid #d6006f;outline-offset:3px;border-radius:2px}
.chg-mark.gone{outline-style:dashed}.chg :is(.chg-flow,.chg-pics,.chg-num) p{margin:0}.chg-diff{margin:0}
.chg-mark.left i{left:auto;right:calc(100% + 5px)}.chg-mark i{position:absolute;left:calc(100% + 5px);top:-4px;min-width:19px;height:19px;border-radius:10px;background:#d6006f;color:#fff;font:700 12px/19px sans-serif;text-align:center}
.chg-mark i b{font-weight:600;padding:0 8px 0 5px}.chg-mark i:has(b){padding-left:7px}.chg-mark i{white-space:nowrap}.chg-mark.bare i{display:none}.chg-mark.over i{left:-4px;right:auto;top:auto;bottom:calc(100% + 6px)}
.chg-here{position:absolute;left:0;right:0;border-top:2.5px dashed #d6006f}.chg-here i{position:absolute;right:8px;top:-11px;background:#d6006f;color:#fff;font:700 12px/1.6 var(--sans);padding:0 8px;border-radius:4px}
.chg-gap{margin:0;padding:18px 14px;color:#374151;font-size:.92rem}.chg-where{display:flex;gap:12px;align-items:center;margin:0;font-size:.85rem;color:var(--cm)}
.chg-map{position:relative;flex:none;width:130px;overflow:hidden;border:1px solid var(--cl);background:#fff}.chg-map img{display:block;width:100%;height:auto;opacity:.6;border:0;border-radius:0}
.chg-map.tall{width:92px}.chg-map b{position:absolute;transform:translate(-50%,-50%);min-width:15px;height:15px;border-radius:8px;background:#d6006f;color:#fff;font:700 10px/15px sans-serif;text-align:center}.chg-map i{position:absolute;outline:2px solid #d6006f;min-height:4px;min-width:4px;background:#d6006f22}
.chg-info{display:grid;gap:12px 20px;min-width:0;font-size:.88rem;line-height:1.6}.chg-info h3{margin:0 0 4px;font-size:.88rem;line-height:1.5;font-weight:700}
.chg-info ul,.chg-info ol{margin:0;padding:0;list-style:none;display:grid;gap:4px}.chg-info li{padding-left:1.5em;position:relative}
.chg-info li>.n{position:absolute;left:0;top:2px;min-width:18px;height:18px;border-radius:9px;background:#d6006f;color:#fff;font:700 11px/18px sans-serif;text-align:center}
.chg-info li>.m{position:absolute;left:0;font-weight:700}.chg-info .m.y{color:var(--ok)}.chg-info .m.w{color:var(--weak)}
.chg-tag{display:inline-block;font-size:.78rem;font-weight:700;line-height:1.5;padding:0 7px;border-radius:4px;margin-left:4px;border:1px solid currentColor;color:var(--cm)}.chg-tag.alert{color:var(--cbad)}
.chg-diff{width:100%;min-width:0;table-layout:fixed;border-collapse:collapse;font-size:.92rem}.chg-diff th,.chg-diff td{display:table-cell;text-align:left;padding:7px 9px;border-bottom:1px solid var(--cl);vertical-align:top;overflow-wrap:anywhere}
.chg-diff th[scope=col]{font-size:.8rem;background:none}.chg-diff .is{font-weight:700}.chg-diff del{text-decoration-thickness:1px}
.chg-num{display:grid;gap:14px}.chg-num h4{margin:0 0 4px;display:flex;flex-wrap:wrap;gap:2px 10px;font-size:.95rem;text-transform:none;letter-spacing:0}
.chg-bar{display:grid;grid-template-columns:4.2em minmax(0,1fr) 7.5em;gap:8px;align-items:center;font-size:.88rem;line-height:1.5}
.chg-bar .track{position:relative;height:16px}.chg-bar .fill{position:absolute;inset:0 auto 0 0;background:var(--cb);border-radius:2px;min-width:2px}.chg-bar.after .fill{background:var(--ca)}
.chg-bar .dot{position:absolute;top:4px;width:8px;height:8px;margin-left:-4px;border-radius:50%;background:#fff;border:1.5px solid #111827}.chg-bar b{font-variant-numeric:tabular-nums}
.chg-flow{display:grid;gap:12px}.chg-path{margin:0;padding:8px 10px 10px;border:2px solid var(--cb);border-radius:8px}.chg-path.after{border-color:var(--ca)}
.chg-path>p{margin:0 0 6px;font-size:.88rem;font-weight:700}.chg-steps{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-start;margin:0;padding:0;list-style:none}
.chg-steps>li{flex:0 1 calc(25% - 34px);min-width:130px;font-size:.85rem;line-height:1.5;padding:0}.chg-steps img{display:block;width:100%;height:auto;border:1px solid var(--cl);border-radius:4px}
.chg-steps .act{color:var(--cm)}.chg-steps .round{flex:0 0 100px;min-width:0;align-self:center;font-weight:700;color:var(--cbad)}
.chg-still{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}.chg-still figure{margin:0;font-size:.82rem;line-height:1.5}.chg-still img{display:block;width:100%;height:auto;border:1px solid var(--cl)}
.chg-still .done{color:var(--ok);font-weight:700}
.chg-more{list-style:none;margin:0;padding:0;display:grid;gap:14px}.chg-card{border:1px solid var(--cl);border-radius:10px;padding:14px 16px;min-width:0;scroll-margin-top:80px}
.chg-card .chg-body{grid-template-columns:minmax(0,1fr) minmax(0,1.2fr)}.chg-card .chg-body.wide{grid-template-columns:minmax(0,1fr)}.chg-card .chg-say .now{font-size:1rem}
.hero>.chg{padding-top:18px}
.hero.compact .hero-main{padding-block:10px;gap:12px;align-items:center}.hero.compact .hero-icon{width:34px;height:34px;font-size:18px}
.hero.compact .hero-main h1{font-size:1.25rem;line-height:1.4;letter-spacing:0;margin:0}.hero.compact .hero-main .lead{font-size:.88rem}
.hero.compact .feature-name{margin:0;font-size:.92rem}.hero.compact .eyebrow{display:none}
.concl+.chg{margin-top:22px}main:has(>.chg) .doc-head{padding-block:18px;margin-bottom:8px}main:has(>.chg) .doc-head h1{font-size:1.5rem;margin:0}
main:has(>.chg) .concl{padding:14px 20px;gap:14px}main:has(>.chg) .concl .icon{width:34px;height:34px;font-size:18px}main:has(>.chg) .concl .tone{font-size:1.25rem;margin:0}
main:has(>.chg) .concl .scope{margin:6px 0 0;padding:0;border:0;font-size:.8rem}.chg-list>h2{margin:32px 0 14px}.chg-list .note{font-size:.85rem;font-weight:400}
@media screen and (max-width:900px){.chg-body,.chg-card .chg-body{grid-template-columns:minmax(0,1fr)}.chg-body.wide .chg-info{columns:2}}
@media screen and (max-width:720px){.chg-pics.across{grid-template-columns:minmax(0,1fr)}.chg-still{grid-template-columns:repeat(2,minmax(0,1fr))}
.chg-cut.near{max-width:none;width:var(--w)!important;margin:0 0 0 calc(-1*clamp(0px,var(--x)*var(--w) - 28px,max(0px,var(--w) - 100%)))}.chg-here i{right:auto;left:calc(var(--x)*100% + 170px)}
.chg-say{gap:3px 8px;margin-bottom:10px}.chg-say dt,.chg-say dd{line-height:1.5}.chg-say dt{font-size:.78rem;padding-top:1px}.chg-say dd{font-size:.92rem}.chg-say .now{font-size:1rem}
.chg h2.chg-t{margin-bottom:6px}.hero.compact>.chg{padding-top:10px}.hero.compact .hero-main{padding:8px 12px}.hero.compact .hero-main .lead{font-size:.8rem;line-height:1.5}
.hero.compact .hero-main h1{font-size:1.1rem}.hero.compact .feature-name{line-height:1.5}main:has(.hero.compact){padding-top:8px}
.hero.compact .masthead::after,.hero.compact .masthead::before{display:none}.near .chg-mark.left i{right:auto;left:-6px;top:-13px}
.chg-steps>li{flex-basis:46%}.chg-body.wide .chg-info{columns:1}
.chg-diff{display:table;width:100%}.chg-diff tbody{display:table-row-group}.chg-diff tr{display:table-row}.chg-diff thead{display:table-header-group;position:static;clip:auto;height:auto;width:auto;margin:0}}
@media print{.chg,.chg-pic,.chg-mark i,.chg-here i,.chg-bar .fill,.chg-info .n,.chg-pic>figcaption{-webkit-print-color-adjust:exact;print-color-adjust:exact}
.chg-pic,.chg-path,.chg-still figure,.chg-info section{break-inside:avoid}
.chg-body.wide .chg-info{display:grid;columns:auto;grid-template-columns:repeat(2,minmax(0,1fr))}.chg-pic>figcaption a{display:none}}
"""


def esc(value):
    return html.escape(str(value), quote=True)


def on_white(row):
    if not max(row[3::4]):
        return b"\xff" * len(row)
    seen = bytearray(row)
    for i in range(3, len(row), 4):
        alpha = row[i]
        if alpha != 255:
            seen[i - 3:i + 1] = *((v * alpha + 255 * (255 - alpha) + 127) // 255 for v in row[i - 3:i]), 255
    return bytes(seen)


def squash(text):
    return re.sub(r"\s+", "", str(text))


def short(text, limit=60):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


class Panel:
    def __init__(self, out, record, evaluation, broken, lang, use_cases=None, client=False):
        self.out, self.record, self.evaluation, self.broken = Path(out), record, evaluation, broken
        self.t, self.use_cases, self.client = TEXT[lang], use_cases or {}, client
        # A picture of a format without a readable size is still shown, at an ordinary screen's size.
        self.arts = {a["id"]: {**a, "width": a.get("width") or 1280, "height": a.get("height") or 800} if a["kind"] in IMAGE_KINDS else a
                     for a in record["artifacts"]}
        self.known = []
        if client:
            from contract_check import leak_terms
            self.known = leak_terms(record)
        self.runs = {r["id"]: r for r in record.get("runs", [])}
        self.layouts = {a["describes"]: a for a in record["artifacts"] if a.get("describes") and a["id"] not in broken}
        self.pairs = {}
        # What is written about each criterion: a change on the screen belongs to the criterion that mentions it.
        self.written = {c["id"]: squash(" ".join([c.get("statement", ""), *c.get("expected", {}).values(),
                                                  *(o.get("observed", "") for o in c.get("observations", [])),
                                                  *(str(v) for k, v in c.get("change", {}).items() if k != "kept")])) for c in record["criteria"]}
        self.said = squash(" ".join(x for c in record["criteria"] for x in [
            c.get("statement", ""), *c.get("expected", {}).values(), *(o.get("observed", "") for o in c.get("observations", []))]))
        self.noted = squash(" ".join(record.get("limitations", []) + record.get("decisions", [])))

    # --- evidence -----------------------------------------------------------------------------------------

    def path(self, art):
        return safe_artifact_path(self.out, art["path"])

    def shown(self, c, level):
        """The before and after artifact each side is represented by, chosen as everywhere else in the reports."""
        from render import representative
        chosen = {}
        for state in STATES:
            cited = [o for o in c.get("observations", []) if o["level"] == level and o.get("state", "after") == state]
            obs = representative(cited, lambda o: o["artifact"] in self.arts and o["artifact"] not in self.broken)
            art = self.arts.get(obs["artifact"]) if obs else None
            chosen[state] = art if art and art["id"] not in self.broken else None
        return chosen

    def layout(self, art):
        described = self.layouts.get(art["id"])
        return read_layout(self.path(described)) if described else None

    def difference(self, before, after):
        """The changes between two pictures: by element when both have a layout, else by aligned rows."""
        key = (before["id"], after["id"])
        if key not in self.pairs:
            old, new = self.layout(before), self.layout(after)
            sizes = [(a.get("width") or 0, a.get("height") or 0) for a in (before, after)]
            same = before["sha256"] == after["sha256"] or imagediff.same_pixels(self.path(before), self.path(after))
            found = None
            if not same and sizes[0][0] == sizes[1][0]:
                found = (element_changes(old, new, *sizes) if old and new else None)
                # A picture can differ where no element does (a chart, a photograph): the rows still show it.
                if not found or not found["changes"]:
                    found = picture_changes(self.path(before), self.path(after))
            self.pairs[key] = {"same": same, "found": found, "layouts": (old, new) if old and new else None}
            for change in (found or {}).get("changes", ()):
                change["tag"] = self.coverage(change)
        return self.pairs[key]

    @staticmethod
    def mentions(said, texts):
        """Whether SAID holds one of TEXTS, or quotes three characters or more that one of them contains."""
        quoted = [a or b or c for a, b, c in re.findall("「([^」]{3,})」|“([^”]{3,})”|\"([^\"]{3,})\"", said)]
        return any(x in said or any(q in x for q in quoted) for x in texts)

    def owned(self, c, change):
        texts = [change["from"], change["to"]] if change["kind"] == "text" else [*change["texts"], *change["name"].split(" / "), *change.get("columns", ())]
        return self.mentions(self.written[c["id"]], [x for x in map(squash, texts) if len(x) > 1])

    def relevant(self, c, found, lead):
        """The changes one of several criteria is about; the leading one also shows what no criterion mentions."""
        own = [x for x in found["changes"] if self.owned(c, x)] if len(self.record["criteria"]) > 1 else []
        return [x for x in found["changes"] if x in own or (lead and x["tag"])] if own else found["changes"]

    def coverage(self, change):
        """"unexplained" when nothing written about the change mentions it, "noted" when only a limitation does."""
        texts = [change["to"]] if change["kind"] == "text" else [*change["texts"], *change["name"].split(" / "), *change.get("columns", ())]    # a lost column goes by its title too
        texts = [x for x in map(squash, texts) if len(x) > 1]
        if not texts or change["kind"] in ("style", "pixels") or change.get("renumbered"):
            return ""
        if self.mentions(self.said, texts):
            return ""
        return "noted" if any(x in self.noted for x in texts) else "unexplained"

    def warned(self, texts):
        """The first sentence of the limitation or decision that names one of TEXTS: what the change means, not only what differs."""
        for line in self.record.get("limitations", []) + self.record.get("decisions", []):
            if any(x in squash(line) for x in texts) and self.tellable(line):
                return short(re.split(r"(?<=。)|(?<=\.)\s", line.strip())[0].rstrip("。."), 90)
        return ""

    def extras(self, c, kind, pictures):
        """What no criterion mentions, on the picture pairs of this view: the assessor's sentence, else what differs."""
        said = []
        for old, new in pictures:
            found = self.difference(old, new)["found"] or {}
            if kind == "flow" and found.get("rebuilt", 0) >= LAYOUT_SHARE:     # another screen starts the path: the steps show that
                continue
            for x in found.get("changes", []):
                # What a new screen or a new path adds is its point; what it drops or rewords is the question.
                if x["tag"] and not (kind in ("layout", "flow") and x["kind"] == "added"):
                    said.append((x["tag"] != "noted", self.warned([t for t in map(squash, x["texts"]) if len(t) > 1]) or self.say(x)))
        return list(dict.fromkeys(text for _, text in sorted(said, key=lambda s: s[0])))

    def ends(self, c, kind):
        """The pictures to compare in words: of a path, its first screens and its last ones, never one on the way."""
        if kind == "flow":
            pairs = []
            for n in (0, -1):
                arts = [self.arts.get(a["manifest"]["steps"][n].get("screenshot", "")) if a["manifest"].get("steps") else None for a in self.attempts(c)]
                if all(a and a["id"] not in self.broken and a["id"] in self.layouts for a in arts):
                    pairs.append(tuple(arts))
            if len(pairs) == 2:
                return pairs
        shown = self.shown(c, "visual")
        return [(shown["before"], shown["after"])] if all(shown.values()) else []

    # --- which view ---------------------------------------------------------------------------------------

    def view(self, c):
        """(kind, material): how this criterion's change is shown, decided by its evidence alone."""
        result, absent = self.evaluation[c["id"]], c.get("change", {}).get("absent")
        level = next((l for l in MEDIA_LEVELS if any(o["level"] == l for o in c.get("observations", []))), None)
        pictures = self.shown(c, level) if level else {}
        both = all(pictures.get(s) and pictures[s]["kind"] in IMAGE_KINDS for s in STATES)
        shared = (self.difference(pictures["before"], pictures["after"])["found"] or {}).get("kept") if both else 0
        if absent and level and not shared:        # a part missing from a screen both sides have is drawn in its place
            return ("new" if absent == "before" else "gone"), pictures
        details = [d for rows in result.get("perf", []) for d in rows or () if d.get("base") and d.get("head")]
        if details:
            return "numbers", details
        if any(o["level"] == "output" for o in c.get("observations", [])):
            return "items", self.shown(c, "output")
        attempt = self.attempts(c)
        if attempt:
            steps = [(a["manifest"] or {}).get("steps") or [] for a in attempt]
            keys = [[(s["system"], s["screen"], (s.get("action") or {}).get("label")) for s in side] for side in steps]
            if all(keys) and keys[0] != keys[1] and [k[:2] for k in keys[0]] != [k[:2] for k in keys[1]]:
                return "flow", steps
            timing = self.timing(attempt, c)
            if timing:
                return "time", timing
        if not level:
            return "tests", None
        if not all(pictures.values()) or any(p["kind"] not in IMAGE_KINDS for p in pictures.values()):
            return "missing", pictures
        pair = self.difference(pictures["before"], pictures["after"])
        if pair["same"]:
            return "same", pictures
        if not pair["found"] or not pair["found"]["changes"]:
            return "whole", pictures
        if pair["found"]["kept"] == 0:
            return "apart", pictures               # nothing in common: another page, not a changed one
        return ("layout" if pair["found"]["rebuilt"] >= LAYOUT_SHARE else "spot"), pictures

    def attempts(self, c):
        """The base and head attempts of the use case that records this criterion, when both can be compared."""
        from scenarios import comparison_attempts
        for plan in self.record.get("use_cases", []):
            if c["id"] in plan["criteria"] and plan["id"] in self.use_cases:
                pair = comparison_attempts(self.use_cases[plan["id"]].get("attempts", []))
                if pair and all(a.get("manifest") for a in pair):
                    return pair
        return None

    def timing(self, attempt, c):
        """Stills of both recordings of one checkpoint, timed from the same action; None unless they settle apart."""
        plan = next(p for p in self.record["use_cases"] if c["id"] in p["criteria"])
        for cp in plan["checkpoints"]:
            if cp["criterion"] != c["id"]:
                continue
            sides = [next(filter(None, (self.stills(run, cp) for run in [a, *self.siblings(plan, a)])), None) for a in attempt]
            if all(sides) and all(s["settled"] is not None for s in sides):
                # It settled between two stills: the middle is the best estimate, half their distance the error.
                waits = [max(0, (s["settled"]["at_s"] + s["before"]["at_s"]) / 2 - s["start"]) for s in sides]
                step = max(b["at_s"] - a["at_s"] for s in sides for a, b in zip(s["frames"], s["frames"][1:]))
                if abs(waits[0] - waits[1]) >= max(SETTLED, step * 0.9):
                    return {"sides": sides, "waits": waits, "step": step}
        return None

    def siblings(self, plan, attempt):
        """Other intact attempts of the same side, newest first: stills may have been taken from one of them."""
        return [a for a in reversed(self.use_cases[plan["id"]]["attempts"]) if a is not attempt and a.get("manifest")
                and a["integrity_ok"] and a["run"].get("label") == attempt["run"].get("label")]

    def stills(self, attempt, cp):
        """The stills inside one checkpoint's stretch of an attempt's recording, with the two it settled between."""
        video = next((x.get("video") for x in attempt["manifest"]["checkpoints"] if x["id"] == cp["id"]), None)
        frames = sorted((f for f in self.record["artifacts"] if video and f.get("derived_from") == video["artifact"] and f["kind"] == "keyframe"
                         and not f.get("sheet") and f["id"] not in self.broken and finite_number(f.get("at_s"))
                         and video["start_s"] <= f["at_s"] <= video["end_s"]), key=lambda f: f["at_s"])
        if len(frames) < 2:
            return None
        settled = self.settled(frames)
        return {"start": video["start_s"], "frames": frames, "settled": settled, "before": frames[frames.index(settled) - 1] if settled else None}

    def settled(self, frames):
        """The first still after which the recording no longer changes; None when it never changes."""
        rows = [self.pixels(f) for f in frames]
        if any(r is None for r in rows):
            return None
        last = next((i for i in range(len(rows) - 1, 0, -1) if self.moved(rows[i - 1], rows[i])), None)
        return frames[last] if last is not None else None

    def pixels(self, art):
        """(width, height, RGBA rows) as seen on white: a transparent pixel's own colour is never shown."""
        try:
            width, height, rows = imagediff.decode(self.path(art))
            return width, height, [row if min(row[3::4]) == 255 else on_white(row) for row in rows]
        except (OSError, imagediff.Unsupported, ValueError, IndexError):
            return None

    @staticmethod
    def moved(a, b):
        """Where two frames of a compressed recording differ beyond its own noise, as a box, or None."""
        if a[:2] != b[:2]:
            return (0, 0, *b[:2])
        found, box = 0, [a[0], a[1], -1, -1]
        for y in range(0, a[1], 3):
            if a[2][y] != b[2][y]:
                xs = sorted({i for c in range(3) for i, (p, q) in enumerate(zip(a[2][y][c::12], b[2][y][c::12])) if abs(p - q) > NOISE})
                if xs:
                    found += len(xs)
                    box = [min(box[0], xs[0] * 3), min(box[1], y), max(box[2], xs[-1] * 3), max(box[3], y)]
        return (box[0], box[1], box[2] - box[0] + 3, box[3] - box[1] + 3) if found > a[0] * a[1] / 9 * NOISE_SHARE else None

    # --- pictures -----------------------------------------------------------------------------------------

    def cut(self, art, box, limit=None):
        """(data URI, width) of BOX cut from a picture at its own pixels, or averaged down to LIMIT wide."""
        decoded = self.pixels(art)
        if not decoded:
            return None
        width, height, rows = decoded
        x, y, w, h = box
        x, y = max(0, min(x, width - 1)), max(0, min(y, height - 1))
        w, h = min(w, width - x), min(h, height - y)
        k = max(1, -(-w // limit)) if limit else 1
        lines = []
        for top in range(y, y + h - h % k if h >= k else y + h, k):
            band = [row[x * 4:(x + w) * 4] for row in rows[top:top + k]]
            line = bytearray(w // k * 3)
            for c in range(3):
                if k == 1:
                    line[c::3] = band[0][c::4]
                else:
                    parts = [row[(c + 4 * dx)::4 * k][:w // k] for row in band for dx in range(k)]
                    n = len(parts)
                    line[c::3] = bytes(sum(column) // n for column in zip(*parts))
            lines.append(bytes(line))
        return "data:image/png;base64," + base64.b64encode(imagediff._png(w // k, len(lines), lines)).decode(), w // k

    def ratio(self, art):
        layout = self.layout(art)
        return (layout["conditions"].get("pixel_ratio") if layout else None) or 1

    def original(self, art):
        if self.client:
            return ""
        return f'<a href="#lb-{esc(art["id"])}">{esc(self.t["original"])}</a>'

    def figure(self, state, art, box, marks="", note="", alt="", limit=None, near=None):
        """One side: a named, bordered cut whose marks are placed in percent of the cut."""
        head = f'<figcaption><b>{esc(self.t[state])}</b>{f"<span>{esc(note)}</span>" if note else ""}{self.original(art) if art else ""}</figcaption>'
        piece = self.cut(art, box, limit) if art else None
        if not piece:
            body = f'<p class="chg-gap">{esc(self.t["undecodable"] if art else self.t["missing"])}</p>'
            if art and not self.client:
                body += f'<img style="width:100%" src="{esc(art["path"])}" alt="{esc(alt)}">'
        else:
            width = piece[1] if limit else round(piece[1] / self.ratio(art))
            style = f"width:{width}px"
            if near:       # a phone shows the changed part at a readable size instead of the whole cut
                scale = max(min(1, 330 * self.ratio(art) / (near[2] + 50)), min(1, 330 / width))
                style = f"--w:{round(width * scale)}px;--x:{max(0, near[0] - box[0]) / box[2]:.3f};" + style
            body = f'<span class="chg-cut{" near" if near else ""}" style="{style}"><img src="{piece[0]}" alt="{esc(alt)}">{marks}</span>'
        return f'<figure class="chg-pic {state}">{head}{body}</figure>'

    @staticmethod
    def mark(box, window, number, cls="", label=""):
        x, y, w, h = (box[0] - window[0], box[1] - window[1], box[2], box[3])
        if x + w <= 0 or y + h <= 0 or x >= window[2] or y >= window[3]:
            return ""
        x0, y0, x1, y1 = max(0, x), max(0, y), min(window[2], x + w), min(window[3], y + h)
        side = "" if x1 + 26 < window[2] else " left"
        return (f'<span class="chg-mark{cls}{side}" aria-hidden="true" style="left:{100 * x0 / window[2]:.2f}%;top:{100 * y0 / window[3]:.2f}%;'
                f'width:{100 * (x1 - x0) / window[2]:.2f}%;height:{100 * (y1 - y0) / window[3]:.2f}%"><i>{number}{f"<b>{esc(label)}</b>" if label else ""}</i></span>')

    def focus(self, c, changes):
        """The change this criterion is about: the one its own words name, else the largest."""
        own = c.get("change", {})
        words = squash(" ".join([c.get("statement", ""), *c.get("expected", {}).values(), *(o.get("observed", "") for o in c.get("observations", [])),
                                 str(own.get("before", "")), str(own.get("after", ""))]))

        def weight(change):
            texts = {squash(x) for x in [*change["texts"], change["name"], change["heading"] if change["kind"] == "added" else ""] if len(squash(x)) > 1}
            box = change.get("after") or change.get("before")
            return (sum(len(x) for x in texts if x in words), change["kind"] != "style", box[2] * box[3])
        return max(changes, key=weight)

    def windows(self, change, before, after):
        """The two cuts around a change: one size and scale, both placed so that what surrounds it lines up."""
        r = self.ratio(after)
        old, new = change.get("before"), change.get("after")
        have = new or old
        width = min(max(round(CROP_WIDTH * r), have[2] + round(110 * r)), round(CROP_LIMIT * r), min(before["width"], after["width"]))
        above, below = round(64 * r), round(40 * r)
        height = min(max((old or have)[3], (new or have)[3]) + above + below, round((SCATTERED_HEIGHT if change.get("ghosts") else CROP_HEIGHT) * r))
        left = max(0, min(have[0] - round(55 * r), after["width"] - width))
        # The side without the change shows where it would be: just after the element before it.
        if old and new:
            shift = old[0] - new[0]
            lefts = [max(0, min(left + (shift if abs(shift) > width // 3 else 0), before["width"] - width)), left]
            tops, heights, here = [old[1] - above, new[1] - above], [height, height], None
        else:
            anchor, twin = change.get("anchor"), change.get("anchor_after")
            top, here = have[1] - above, None
            if change.get("ghosts"):               # pieces inside lines that remain: the same lines on both sides
                dx, dy = (change["ghosts"][0][k] - change["boxes"][0][k] for k in (0, 1))
                other, strip, aside = top + dy, height, max(0, min(left + (dx if abs(dx) > 8 * r else 0), before["width"] - width))
            else:                                  # a block: where the lines around it now meet
                line = anchor[1] + anchor[3] + round(8 * r) if anchor and twin else 0
                after_it = change.get("next")
                if anchor and after_it and line < after_it[1] < line + 200 * r:
                    line = (anchor[1] + anchor[3] + after_it[1]) // 2
                other, strip, aside = line - above, min(height, above + round(80 * r)), left
                here = (0 if new else 1, line)
            lefts, tops, heights = ([aside, left], [other, top], [strip, height]) if new else ([left, aside], [top, other], [height, strip])
        found = []
        for side, art in enumerate((before, after)):
            h = min(heights[side], art["height"])
            found.append([lefts[side], max(0, min(tops[side], art["height"] - h)), width, h])
        # Widen both cuts alike until neither slices through a line of text.
        layouts = [self.layout(a) for a in (before, after)]
        if all(layouts):
            texts = [[e["box"] for e in placed(layout, (a["width"], a["height"])) if e["text"] and e["box"][3] < 60 * r]
                     for layout, a in zip(layouts, (before, after))]
            spare, up, down = round(6 * r), 0, 0
            for (x, y, w, h), boxes in zip(found, texts):
                inside = [b for b in boxes if b[0] < x + w and b[0] + b[2] > x]
                up = max([up, *(y - b[1] + spare for b in inside if b[1] < y < b[1] + b[3])])
                down = max([down, *(b[1] + b[3] - y - h + spare for b in inside if b[1] < y + h < b[1] + b[3])])
            for window, art in zip(found, (before, after)):
                window[1], window[3] = max(0, window[1] - up), min(window[3] + up + down, art["height"] - max(0, window[1] - up))
        return [tuple(w) for w in found], here

    def spot(self, c, pictures, compact=False):
        before, after = pictures["before"], pictures["after"]
        changes = self.difference(before, after)["found"]["changes"]
        lead = self.focus(c, changes)
        (old, new), here = self.windows(lead, before, after)
        marks = [[], []]
        shown = self.relevant(c, self.difference(before, after)["found"], not compact)
        for n, change in enumerate(changes, 1):
            if change is not lead and (n > LISTED or change not in shown):
                continue
            for side, (state, window) in enumerate((("before", old), ("after", new))):
                pieces = change["boxes"] if change.get("ghosts") else [change[state]] if change.get(state) else []
                if change.get(state):
                    rows = change.get("rows") if change.get("ghosts") else None
                    marks[side] += [self.mark(box, window, n, label=short(rows[k], 16) if rows else "") for k, box in enumerate(pieces)]
                elif change.get("ghosts"):
                    absent = self.t["here_added" if change["kind"] == "added" else "here_removed"]
                    # Beside others the label would cover them: then only the first is labelled, above it.
                    over = len(change["ghosts"]) == 1 or change["kind"] == "added" or not any(change.get("rows", []))
                    marks[side] += [self.mark(box, window, n, (" gone over" if k == 0 else " gone bare") if over else " gone", absent) for k, box in enumerate(change["ghosts"])]
        if here:
            side, line = here
            window = (old, new)[side]
            label = self.t["here_added" if side == 0 else "here_removed"]
            marks[side].append(f'<span class="chg-here" style="top:{max(0, min(100, 100 * (line - window[1]) / window[3])):.2f}%"><i>{esc(label)}</i></span>')
        say = self.say(lead)
        row = short(lead["row"], 30) if lead.get("row") and lead["count"] == 1 else ""       # the cut may not reach the name of its row
        parts = [self.figure(state, art, window, "".join(m), note=row, alt=f'{self.t[state]}: {say}', near=spot)
                 for state, art, window, m, spot in (("before", before, old, marks[0], self.spots(lead, "before")), ("after", after, new, marks[1], self.spots(lead, "after")))]
        side = "after" if lead.get("after") else "before"
        others = [(n, ch[side]) for n, ch in enumerate(changes[:LISTED], 1) if ch.get(side)]
        place = "" if compact else self.locator(pictures[side], new if side == "after" else old, lead, others)
        return f'<div class="chg-pics">{"".join(parts)}{place}</div>', lead

    @staticmethod
    def spots(change, state):
        """The box a phone keeps in view on one side: the change, or the place it is missing from."""
        ghosts = change.get("ghosts")
        return change.get(state) or (ghosts[0] if ghosts else change.get("after") or change.get("before"))

    def locator(self, art, window, change, others):
        """Where on the whole screen the cut comes from."""
        piece = self.cut(art, (0, 0, art["width"], art["height"]), 160)
        place = change["heading"] or ""
        picture = ""
        if piece:
            x, y, w, h = window
            picture = (f'<span class="chg-map{" tall" if art["height"] > 1.3 * art["width"] else ""}"><img src="{piece[0]}" alt=""><i style="left:{100 * x / art["width"]:.1f}%;top:{100 * y / art["height"]:.1f}%;'
                       f'width:{100 * w / art["width"]:.1f}%;height:{100 * h / art["height"]:.1f}%"></i>'
                       + "".join(f'<b style="left:{100 * b[0] / art["width"]:.1f}%;top:{100 * (b[1] + b[3] / 2) / art["height"]:.1f}%">{n}</b>'
                                 for n, b in others) + "</span>")
            place = place or " "
        text = (self.t["location"].format(place=short(place)) + " · " if place.strip() else "") + self.t["scale"]
        if picture:
            text += self.t["map"]
        return f'<p class="chg-where">{picture}<span>{esc(text)}</span></p>'

    def whole(self, pictures, marks=True):
        """Both screens whole, trimmed to the part that holds something, numbered where changes were found."""
        arts = [pictures[s] for s in STATES]
        pair = self.difference(*arts) if marks else None
        changes = (pair["found"] or {}).get("changes", []) if pair else []
        parts, bottom = [], max(self.filled(a) / a["width"] for a in arts)
        for state, art in zip(STATES, arts):
            window = (0, 0, art["width"], min(art["height"], round(art["width"] * min(bottom, 1.6))))
            found = "".join(self.mark(ch[state], window, n) for n, ch in enumerate(changes, 1) if ch.get(state) and n <= LISTED)
            parts.append(self.figure(state, art, window, found, note=self.t["whole"], alt=f'{self.t[state]}: {self.t["whole"]}', limit=1000))
        return f'<div class="chg-pics across">{"".join(parts)}</div>'

    def filled(self, art):
        """How far down the picture holds anything: an empty rest of the page only makes the screen smaller."""
        decoded = self.pixels(art)
        if not decoded:
            return art["height"]
        width, height, rows = decoded
        last = height
        while last > 1 and rows[last - 1] == rows[height - 1]:
            last -= 1
        # A frame of footers or side rules repeats too; keep a little air below the last line.
        return min(height, max(last + round(24 * self.ratio(art)), width // 5))

    def absent(self, kind, pictures):
        """One side does not exist: say so, show what the same steps gave there, and the other side large."""
        gone = "before" if kind == "new" else "after"
        parts = []
        for state in STATES:
            art = pictures.get(state)
            if art and art["kind"] in IMAGE_KINDS:
                layout, w, h = self.layout(art), art["width"], self.filled(art)
                if layout:
                    boxes = [e["box"] for e in placed(layout, (w, h))]
                    r = self.ratio(art)
                    right, bottom = (max((b[i] + b[i + 2] for b in boxes), default=n) for i, n in ((0, w), (1, h)))
                    w, h = min(w, max(right + round(30 * r), round(CROP_WIDTH * r))), min(h, bottom + round(30 * r))
                h = min(h, round(w * (0.35 if state == gone else 0.9)))
                note = self.t["absent_" + gone] if state == gone else ""
                parts.append(self.figure(state, art, (0, 0, w, h), note=note, alt=f"{self.t[state]}: {note}", limit=1000))
            else:
                text = self.t["absent_" + gone] if state == gone else self.t["missing"]
                parts.append(f'<figure class="chg-pic {state}"><figcaption><b>{esc(self.t[state])}</b></figcaption><p class="chg-gap">{esc(text)}</p></figure>')
        return f'<div class="chg-pics">{"".join(parts)}<p class="chg-where">{esc(self.t["absent_note"])}</p></div>'

    # --- values -------------------------------------------------------------------------------------------

    def test_lines(self, c):
        """What each side's tests saw, from the JUnit messages: the evidence of a change no picture shows."""
        result, rows = self.evaluation[c["id"]], []
        counters = result.get("counter") or [[] for _ in c.get("checks", [])]
        for check, (status, _), counter in zip(c.get("checks", []), result["checks"], counters):
            if "test" not in check:
                continue
            red = next((e for e in counter if e["label"] == "base"), None)
            rows.append((red, status))
        return rows

    def same(self, c, pictures):
        after = pictures.get("after")
        rows = "".join(
            f'<tr><td class="was">{esc(self.t["failed_test"])}: {esc(short(red["message"], 160)) if red.get("message") and self.tellable(red["message"]) else ""}</td>'
            f'<td class="is">{esc(self.t["passed"] if status in ("ok", "weak") else self.t["wrong"])}</td></tr>'
            for red, status in self.test_lines(c) if red)
        table = (f'<p>{esc(self.t["same_why"])}</p><table class="chg-diff"><thead><tr><th scope="col">{esc(self.t["before"])}</th><th scope="col">{esc(self.t["after"])}</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table>') if rows else ""
        picture = ""
        if after and after["kind"] in IMAGE_KINDS:
            piece = self.cut(after, (0, 0, after["width"], min(self.filled(after), after["width"])), 640)
            both = f'{self.t["before"]} = {self.t["after"]}'
            picture = (f'<figure class="chg-pic same"><figcaption><b>{esc(both)}</b><span>{esc(self.t["same"])}</span>{self.original(after)}</figcaption>'
                       f'<span class="chg-cut" style="width:{piece[1]}px"><img src="{piece[0]}" alt="{esc(both)}"></span></figure>') if piece else ""
        return f'<div class="chg-pics">{table}{picture}</div>'

    def items(self, arts):
        """(rows, same count): the keys of two JSON documents, or the lines of two texts, that differ."""
        raw = []
        for state in STATES:
            art = arts.get(state)
            if not art:
                return None
            data = self.path(art).read_bytes()[:TEXT_BYTES + 1]
            if len(data) > TEXT_BYTES:
                return None
            raw.append(data.decode("utf-8", "replace"))
        try:
            values = [json.loads(x) for x in raw]
            if not all(isinstance(v, (dict, list)) for v in values):
                raise ValueError
        except (ValueError, RecursionError):
            lines = [x.splitlines() for x in raw]
            if max(map(len, lines)) >= 3000 and lines[0] != lines[1]:
                return None                            # too long to match line by line: not compared, which is not "the same"
            rows, same = [], []
            for tag, i0, i1, j0, j1 in SequenceMatcher(None, *lines, autojunk=False).get_opcodes() if lines[0] != lines[1] else [("equal", 0, len(lines[0]), 0, 0)]:
                if tag == "equal":
                    same += lines[0][i0:i1]
                    continue
                for n in range(max(i1 - i0, j1 - j0)):
                    old, new = (lines[0][i0 + n] if i0 + n < i1 else None), (lines[1][j0 + n] if j0 + n < j1 else None)
                    rows.append({"path": f"{(j0 if new is not None else i0) + n + 1}", "old": old, "new": new, "count": 1, "kind": "", "texts": [new if new is not None else old]})
            return rows, [x for x in same if x.strip()]
        rows, same = [], []
        MISSING = object()

        def names_of(old, new):
            """What tells the elements of two lists apart: a field every element has and no two of a side share."""
            both = old + new
            if not both or not all(isinstance(x, dict) for x in both):
                return None
            fields = [k for k in both[0] if all(isinstance(x.get(k), (str, int)) and not isinstance(x.get(k), bool) for x in both)]
            fields = [k for k in fields if all(len({x[k] for x in side}) == len(side) for side in (old, new))]
            if not fields:
                return None
            usual = ("id", "key", "name", "code")
            shared = {k: len({x[k] for x in old} & {x[k] for x in new}) for k in fields}
            k = max(fields, key=lambda k: (k in usual, shared[k], -fields.index(k)))
            return [[f"{k}={x[k]}" for x in side] for side in (old, new)] if shared[k] or k in usual else None

        def walk(old, new, path):
            if isinstance(old, dict) and isinstance(new, dict):
                for k in [*old, *(k for k in new if k not in old)]:
                    walk(old.get(k, MISSING), new.get(k, MISSING), path + [str(k)])
            elif isinstance(old, list) and isinstance(new, list):
                names = names_of(old, new)
                if names:                          # matched by identity, not by position
                    for i, k in enumerate(names[0]):
                        walk(old[i], new[names[1].index(k)] if k in names[1] else MISSING, path + [f"[{k}]"])
                    for i, k in enumerate(names[1]):
                        if k not in names[0]:
                            walk(MISSING, new[i], path + [f"[{k}]"])
                    if [k for k in names[0] if k in names[1]] != [k for k in names[1] if k in names[0]]:
                        rows.append({"path": path + ["[]"], "old": ", ".join(names[0]), "new": ", ".join(names[1])})
                else:
                    for i in range(max(len(old), len(new))):
                        walk(old[i] if i < len(old) else MISSING, new[i] if i < len(new) else MISSING, path + [f"[{i}]"])
            elif type(old) is type(new) and old == new and old is not MISSING:
                same.append(".".join(path).replace(".[", "[") + f" = {json.dumps(new, ensure_ascii=False)}")
            else:
                rows.append({"path": path, "old": old, "new": new})
        walk(values[0], values[1], [])
        merged = {}
        for row in rows:
            old, new = row["old"], row["new"]
            general = ".".join("[]" if p.startswith("[") else p for p in row["path"]).replace(".[", "[")
            exact = ".".join(row["path"]).replace(".[", "[")
            kind = "item_added" if old is MISSING else "item_removed" if new is MISSING else "item_changed"
            types = (type(old).__name__, type(new).__name__) if kind == "item_changed" and type(old) is not type(new) else None
            key = (general, kind, types)
            in_all = types or kind != "item_changed" and "[]" in general and not general.endswith("[]")
            if key in merged and in_all:           # the same key or type changed in every element is one change
                merged[key]["count"] += 1
                values = ["" if x is MISSING else json.dumps(x, ensure_ascii=False) for x in (old, new)]
                side = "old" if kind == "item_removed" else "new"
                merged[key]["values"][".".join(row["path"][:-1])] = (old, new)
                if types and merged[key]["count"] <= KEPT:             # each old value with its new one, in the same place
                    merged[key]["old"], merged[key]["new"] = (f'{merged[key][state]} / {x}' for state, x in zip(("old", "new"), values))
                elif types and merged[key]["count"] == KEPT + 1:
                    merged[key]["old"], merged[key]["new"] = (merged[key][state] + " / …" for state in ("old", "new"))
                elif not types and values[side == "new"] not in merged[key][side].split(" / "):
                    merged[key][side] += " / " + values[side == "new"]
                merged[key]["path"] = general
                continue
            show = [None if v is MISSING else json.dumps(v, ensure_ascii=False) for v in (old, new)]
            entry = {"path": exact, "old": show[0], "new": show[1], "count": 1, "kind": kind, "types": types, "texts": [show[1] or show[0]],
                     "values": {".".join(row["path"][:-1]): (old, new)}}
            merged[key if in_all else (exact, kind, None)] = entry
        return list(merged.values()), same

    def steady(self, rows):
        """What a rewritten field still says: another unit under a new key, or each old value under one new spelling."""
        lines = []
        number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
        gone, come = ([r for r in rows if r["kind"] == kind and r["count"] > 1] for kind in ("item_removed", "item_added"))
        for a in gone:
            for b in come:
                pairs = [(a["values"][k][0], b["values"][k][1]) for k in a["values"] if k in b["values"]]
                if a["values"].keys() != b["values"].keys() or not all(number(x) for p in pairs for x in p) or len({x for x, _ in pairs if x}) < 2:
                    continue
                n = next(y / x for x, y in pairs if x)
                if n > 0 and all(abs(y - x * n) <= 1e-6 * max(abs(y), 1e-9) for x, y in pairs):
                    lines.append(self.t["ratio"].format(old=a["path"], new=b["path"].split(".")[-1], n=f"{n:.6g}"))
        for r in rows:
            if r.get("types"):
                pairs = list(dict.fromkeys(tuple(json.dumps(x, ensure_ascii=False) for x in p) for p in r["values"].values()))
                # A value that recurs and always turns into the same one shows the mapping; all different values do not.
                if len(pairs) < r["count"] and len(pairs) == len({x for x, _ in pairs}) == len({y for _, y in pairs}) <= KEPT and len(pairs) > 1:
                    lines.append(self.t["mapped"].format(path=r["path"], pairs=self.t["sep"].join(f"{x} → {y}" for x, y in pairs)))
        return lines

    def unasked(self, row):
        """Whether no criterion names a changed key or line; an element of a list goes by its own values."""
        where = row["path"].split("[")[-1] if row["path"].endswith("]") else row["path"].split(".")[-1]
        words = [squash(x) for x in re.findall(r"[^\s\"{}\[\],:.=]+", where if row["kind"] else row["texts"][0])]
        words = [x for x in words if not x.isdigit() or len(x) > 1]
        # A criterion about something that is gone, or new, names it in its change.
        side = {"item_removed": "after", "item_added": "before"}.get(row["kind"])
        for c in self.record["criteria"]:
            if side and row["path"].endswith("]") and c.get("change", {}).get("absent") == side and words and words[-1] in squash(c["change"]["before"] + c["change"]["after"]):
                return False
        named = [x for x in words if x in self.said]
        return bool(words) and (len(named) < len(words) if row["path"].endswith("]") else not named)

    def item_table(self, rows):
        body = []
        for row in rows[:LISTED * 2]:
            kinds = self.t["types"]
            note = f' ({kinds[row["types"][0]]}{self.t["to"]}{kinds[row["types"][1]]})' if row.get("types") else ""
            count = self.t["times"].format(n=row["count"]) if row["count"] > 1 else ""
            label = f'<br><span class="chg-tag">{esc(self.t[row["kind"]])}</span>' if row["kind"] else ""
            body.append(f'<tr><td><code>{esc(row["path"]).replace(".", ".<wbr>").replace("[", "<wbr>[")}</code>{esc(count)}{label}</td>'
                        + "".join(f'<td class="{cls}">{f"<code>{esc(short(row[key], 120))}</code>" if row[key] is not None else esc(self.t["absent_value"])}{esc(extra)}</td>'
                                  for cls, key, extra in (("was", "old", ""), ("is", "new", note))) + "</tr>")
        more = f'<p class="note">{esc(self.t["more"].format(n=len(rows) - LISTED * 2))}</p>' if len(rows) > LISTED * 2 else ""
        return (f'<table class="chg-diff"><thead><tr><th scope="col"></th><th scope="col">{esc(self.t["before"])}</th><th scope="col">{esc(self.t["after"])}</th></tr></thead>'
                f'<tbody>{"".join(body)}</tbody></table>{more}')

    def numbers(self, details):
        from render import change_percent, metric_value, percent
        parts = []
        for d in details:
            values = [v for v in d["base"] + d["head"] if v is not None]
            old, new = d.get("base_median"), d.get("head_median")
            top = max([v for v in values if v > 0], default=0)
            way, verdict = self.moved_metric(d)
            bars = []
            for state, key, mid in (("before", "base", old), ("after", "head", new)):
                def at(v):
                    return max(0.0, min(100.0, 100 * float(v / top))) if top else 0
                dots = "".join(f'<span class="dot" style="left:{at(v):.2f}%"></span>' for v in d[key] if v is not None) if len(set(d[key])) > 1 else ""
                fill = f'<span class="fill" style="width:{at(mid):.2f}%"></span>' if mid is not None else ""
                bars.append(f'<div class="chg-bar {state}"><span>{esc(self.t[state])}</span><span class="track">{fill}{dots}</span>'
                            f'<span><b>{esc(metric_value(d["metric"], mid))}</b></span></div>')
            allowed = f'{"−" if d["direction"] == "higher" else "+"}{percent(d["max_regression"])}'
            tag = f'<span class="chg-tag{" alert" if d["status"] == "failed" else ""}">{esc(verdict)}</span>' if verdict else ""
            parts.append(f'<div><h4><code>{esc(d["metric"])}</code><span>{esc(change_percent(d.get("change")))} {esc(way)}</span>{tag}'
                         f'<span class="note">{esc(self.t["median_of"].format(n=min(len(d["base"]), len(d["head"]))))} · {esc(self.t["within"].format(allowed=allowed) if d["status"] == "ok" else d["status"] + " " + allowed)}</span></h4>{"".join(bars)}</div>')
        return f'<div class="chg-num">{"".join(parts)}</div>'

    def moved_metric(self, d):
        old, new = d.get("base_median"), d.get("head_median")
        if old is None or new is None:
            return "—", ""
        if new == old:
            return self.t["metric_flat"], ""
        better = (new > old) == (d["direction"] == "higher")
        return self.t["metric_up" if new > old else "metric_down"], self.t["better" if better else "worse"]

    # --- steps and time -----------------------------------------------------------------------------------

    @staticmethod
    def rounds(steps):
        """(first, length, times) of the longest repeated round of steps, or None."""
        # Two steps are a round's same step only under the same title, but for a number in it ("2 of 3").
        keys = [(s["system"], s["screen"], re.sub(r"\d+", "#", s["title"]), (s.get("action") or {}).get("label")) for s in steps]
        best = None
        for size in range(1, len(keys) // 2 + 1):
            for first in range(len(keys) - 2 * size + 1):
                times = 1
                while keys[first + times * size:first + (times + 1) * size] == keys[first:first + size]:
                    times += 1
                if times > 1 and (not best or size * times > best[1] * best[2]):
                    best = (first, size, times)
        return best

    @staticmethod
    def screens(steps):
        keys = [(s["system"], s["screen"]) for s in steps]
        return sum(a != b for a, b in zip(keys, keys[1:]))

    def flow_count(self, sides):
        moved = any(map(self.screens, sides))
        return self.t["flow_count" if moved else "action_count"].format(b=self.screens(sides[0]), h=self.screens(sides[1]),
                                           **{k: sum("action" in s for s in side) for k, side in zip(("bs", "hs"), sides)})

    def flow(self, sides):
        parts = [f'<p><b>{esc(self.flow_count(sides))}</b></p>']
        arts = [self.arts.get(s.get("screenshot", "")) for side in sides for s in side]
        # One height for every step, so the same screen has the same size wherever it appears.
        reach = max([self.filled(a) / a["width"] for a in {a["id"]: a for a in arts if a and a["id"] not in self.broken}.values()], default=1)
        for state, steps in zip(STATES, sides):
            loop, shown = self.rounds(steps), []
            skip = range(loop[0] + loop[1], loop[0] + loop[1] * loop[2]) if loop else ()
            for n, step in enumerate(steps):
                if n in skip:
                    continue
                art = self.arts.get(step.get("screenshot", ""))
                piece = self.cut(art, (0, 0, art["width"], min(art["height"], round(art["width"] * reach))), 640) if art and art["id"] not in self.broken else None
                action = f'<br><span class="act">{esc(step["action"]["label"])}</span>' if step.get("action") else f'<br><span class="act">{esc(self.t["end"])}</span>' if n == len(steps) - 1 else ""
                picture = f'<img src="{piece[0]}" alt="{esc(step["title"])}">' if piece else ""
                shown.append(f'<li>{picture}{n + 1}. {esc(step["title"])}{action}</li>')
                if loop and n == loop[0] + loop[1] - 1:
                    shown.append(f'<li class="round"><span aria-hidden="true">↻</span> {esc(self.t["round"].format(n=loop[1], k=loop[2]))}</li>')
            parts.append(f'<div class="chg-path {state}"><p>{esc(self.t[state])}</p><ol class="chg-steps">{"".join(shown)}</ol></div>')
        return f'<div class="chg-flow">{"".join(parts)}</div>'

    def time_count(self, timing):
        return self.t["time_count"].format(b=f'{timing["waits"][0]:.1f}', h=f'{timing["waits"][1]:.1f}')

    def time(self, timing):
        """Both waits on one axis, then what each screen showed at the same seconds after the same action."""
        waits, sides = timing["waits"], timing["sides"]
        top = max(waits)
        bars = "".join(f'<div class="chg-bar {state}"><span>{esc(self.t[state])}</span><span class="track"><span class="fill" style="width:{100 * w / top:.1f}%"></span></span>'
                       f'<span><b>{esc(self.t["seconds"].format(s=f"{w:.1f}"))}</b></span></div>' for state, w in zip(STATES, waits))
        step = timing["step"]
        times = sorted({0.0, round(min(waits) / 2, 1), round(min(waits) + step, 1), round(top + step, 1)})
        # One region for every still: wherever either recording changed.
        boxes = [b for s in sides for x, y in zip(s["frames"], s["frames"][1:]) for b in [self.moved(self.pixels(x), self.pixels(y))] if b]
        x0, y0, x1, y1 = min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
        full = sides[0]["frames"][0]
        width = min(full["width"], max(CROP_WIDTH, x1 - x0 + 60))
        window = (max(0, min(x0 - 30, full["width"] - width)), max(0, y0 - 30), width, max(120, min(y1 - y0 + 60, 460)))
        rows = []
        for state, side, wait in zip(STATES, sides, waits):
            cells = []
            for at in times:
                frame = max((f for f in side["frames"] if f["at_s"] - side["start"] <= at + 0.06), key=lambda f: f["at_s"], default=side["frames"][0])
                piece = self.cut(frame, window, CROP_WIDTH)
                done = frame["at_s"] >= side["settled"]["at_s"]
                cells.append(f'<figure>{esc(self.t["at"].format(s=f"{at:g}"))} <span class="{"done" if done else ""}">{esc(self.t["settled" if done else "waiting"])}</span>'
                             + (f'<img src="{piece[0]}" alt="{esc(self.t[state])} {at:g} s">' if piece else "") + "</figure>")
            rows.append(f'<div class="chg-path {state}"><p>{esc(self.t[state])}</p><div class="chg-still">{"".join(cells)}</div></div>')
        note = self.t["time_note"].format(step=f'{timing["step"] / 2:.2g}')
        return (f'<div class="chg-flow"><p><b>{esc(self.time_count(timing))}</b><br><span class="note">{esc(note)}</span></p>'
                f'<div>{bars}</div>{"".join(rows)}</div>')

    # --- words --------------------------------------------------------------------------------------------

    def say(self, change):
        t, name = self.t, short(change["name"], 40)
        box = change.get("after") or change.get("before")
        at = round(100 * box[1] / max(1, box[1] + box[3])) if not change["texts"] else 0
        if change["kind"] == "text":
            heading = short(change["heading"], 24)
            place = f"{heading} › {name}" if name and heading and heading != name else name or heading
            say = (t["in"].format(place=place) if place and heading not in (change["from"], change["to"]) else "") + t["text"].format(old=short(change["from"], 50), new=short(change["to"], 50))
        elif change["kind"] == "style":
            sizes = change.get("resized")
            say = (t["resized"].format(name=name, old="×".join(map(str, sizes[0])), new="×".join(map(str, sizes[1]))) if sizes else t["style"].format(name=name))
        elif change["kind"] == "pixels":
            return t["pixels"].format(at=change.get("at", at))
        elif not change["texts"]:
            return t["band_" + change["kind"]].format(at=change.get("at", at), h=box[3])
        else:
            inner = [x for x in dict.fromkeys(short(x.rstrip("。"), 24) for x in change["texts"]) if x != name][:4]
            shown = name if name else " / ".join(inner)
            say = t[change["kind"]].format(name=shown) + (t["contains"].format(items=t["sep"].join(inner)) if inner and shown != " / ".join(inner) and " / " not in shown else "")
            if len(set(change["texts"])) == 1 and change["count"] > 1:
                rows = [short(x, 20) for x in dict.fromkeys(change.get("rows", ())) if x]
                more = [t["more"].format(n=len(rows) - 3)] if len(rows) > 3 else []
                say += t["times"].format(n=change["count"]) if not rows else t["times_in"].format(n=change["count"], rows=t["sep"].join(rows[:3] + more))
        return say + (t["times"].format(n=change["count"]) if change["kind"] == "text" and change["count"] > 1 else "")

    def found_lines(self, pictures, c, lead=True):
        found = self.difference(pictures["before"], pictures["after"])["found"]
        lines, shown = [], self.relevant(c, found, lead)
        def alarming(change):                      # a new screen is there to add things
            return change["tag"] == "unexplained" and not (change["kind"] == "added" and found["rebuilt"] >= LAYOUT_SHARE)
        for n, change in enumerate(found["changes"], 1):
            change["at"] = round(100 * (change.get("after") or change.get("before"))[1] / max(1, pictures["after"]["height"]))
            if n <= LISTED and change in shown:
                tag = f'<span class="chg-tag{" alert" if alarming(change) else ""}">{esc(self.t[change["tag"]])}</span>' if change["tag"] else ""
                lines.append(f'<li><span class="n">{n}</span>{esc(self.say(change))}{tag}</li>')
        elsewhere = sum(1 for x in found["changes"] if x not in shown and not x["tag"])
        if elsewhere:
            lines.append(f'<li>{esc(self.t["elsewhere"].format(n=elsewhere))}</li>')
        hidden = [x for x in found["changes"][LISTED:] if x in shown]
        if hidden:
            alarm = [c for c in hidden if alarming(c)]
            lines += [f'<li><span class="n">!</span>{esc(self.say(c))}<span class="chg-tag alert">{esc(self.t["unexplained"])}</span></li>' for c in alarm]
            if len(hidden) > len(alarm):
                lines.append(f'<li>{esc(self.t["more"].format(n=len(hidden) - len(alarm)))}</li>')
        return lines

    def quoted(self, names, limit=5):
        t = self.t
        mark = "「{}」" if t is TEXT["ja"] else "“{}”"
        return ("" if t is TEXT["ja"] else ", ").join(mark.format(short(n, 24)) for n in names[:limit]) + (f' {t["more"].format(n=len(names) - limit)}' if len(names) > limit else "")

    def kept_parts(self, found):
        """The parts of a screen that stayed, by name: sections, table columns, controls, then the count."""
        t, lines = self.t, []
        for key in ("kept_headings", "kept_columns", "kept_controls"):
            if found[key]:
                lines.append(t[key].format(names=self.quoted(found[key], KEPT)))
        lines += [t["kept_cells"].format(name=name, n=n, all=total) for name, n, total in found["kept_cells"][:2]]
        if found["kept"]:
            examples = found["kept_examples"] if not lines else []
            lines.append(t["kept_count"].format(n=found["kept"], all=found["texts"])
                         + (t["kept_examples"].format(names=t["sep"].join(short(x, 20) for x in examples)) if examples else ""))
        return lines

    def kept_values(self, same):
        """The equal values of an output: a value outside lists as it is, the elements of a list by what stayed in them."""
        lists, names = {}, []
        for line in same:
            path, _, value = line.partition(" = ")
            head, bracket, rest = path.partition("[")
            who, closed, field = rest.partition("]")
            if bracket and closed and "[" not in field:
                fields = lists.setdefault(head, {}).setdefault(who, [])
                fields.append(field.lstrip("."))
            else:
                names.append(short(line, 40))
        for head, elements in lists.items():
            shared = [f for f in next(iter(elements.values())) if f and all(f in fields for fields in elements.values())]
            who = self.t["sep"].join(list(elements)[:KEPT]) + (self.t["kept_more"].format(n=len(elements) - KEPT) if len(elements) > KEPT else "")
            names.append(f"{head}[{who}]" + (f': {self.t["sep"].join(shared[:KEPT])}' if shared else ""))
        return names[:KEPT]

    def kept_lines(self, c, kind, material):
        t, lines = self.t, []
        if kind in ("spot", "layout", "whole"):
            found = self.difference(material["before"], material["after"])["found"]
            if found and found["kept"] is None:
                if kind == "spot" and found["rebuilt"] < 1:
                    lines.append(t["kept_rows"].format(n=round(100 * (1 - found["rebuilt"]))))
            elif found:
                lines += self.kept_parts(found)
            if found and found["shift"] and kind == "spot":
                dx, dy = found["shift"]
                way, n = (("down" if dy > 0 else "up"), abs(dy)) if abs(dy) >= abs(dx) else (("right" if dx > 0 else "left"), abs(dx))
                lines.append(t["kept_shift"].format(way=t[way], n=n))
        elif kind == "same":
            lines.append(t["same"])
        elif kind in ("new", "gone", "apart"):
            lines.append(t["kept_absent" if kind != "apart" else "apart"])
        elif kind == "items" and material:
            same = material[1]
            lines.append(t["kept_items"].format(n=len(same), names=t["sep"].join(self.kept_values(same))) if same else t["kept_none"])
            lines += self.steady(material[0])
        elif kind in ("flow", "time"):
            pair = self.attempts(c)
            values = [{cp["id"]: cp.get("actual") for cp in a["manifest"]["checkpoints"]} for a in pair]
            same = [f"{k}: {json.dumps(v, ensure_ascii=False)}" for cid, old in values[0].items() if isinstance(old, dict) and isinstance(values[1].get(cid), dict)
                    for k, v in old.items() if k in values[1][cid] and type(v) is type(values[1][cid][k]) and v == values[1][cid][k]]
            if same:
                lines.append(t["kept_result"].format(names=t["sep"].join(same[:4])))
            ends = self.ends(c, kind)
            found = self.difference(*ends[-1])["found"] if ends else None
            if found and found["kept"]:
                lines += self.kept_parts(found)
        for other in self.record["criteria"]:
            if other.get("change", {}).get("effect") == "unchanged" and other is not c and self.evaluation[other["id"]]["effective"] not in ("Failed",):
                lines.append(t["kept_ac"].format(statement=other.get("statement", "")))
        return lines or [t["kept_unknown"]]

    def trust_lines(self, c, kind, material):
        """(mark, text): y supports the comparison, w weakens it."""
        t, lines = self.t, []
        pictures = material if kind in ("spot", "layout", "whole", "same", "new", "gone", "apart") else None
        if kind in ("flow", "time"):
            lines.append(("y", t["real_flow"]))
            pictures = self.shown(c, "visual")
        if pictures and all(pictures.get(s) and pictures[s]["kind"] in IMAGE_KINDS for s in STATES):
            before, after = pictures["before"], pictures["after"]
            origins = [Path(a.get("origin", a["path"])).name for a in (before, after)]
            runs = [self.runs.get(a.get("run") or self.arts.get(a.get("derived_from"), {}).get("run"), {}) for a in (before, after)]
            alike = all(runs) and runs[0].get("command") == runs[1].get("command") and origins[0] == origins[1]
            if not alike:
                lines.append(("w", t["real"]))
            elif kind not in ("flow", "time"):
                lines.append(("y", t["real_test"]))
            layouts = [self.layout(a) for a in (before, after)]
            if all(layouts):
                gaps = condition_gaps(*layouts)
                if gaps:
                    lines.append(("w", t["gaps"].format(names=t["sep"].join(f'{t["conditions"][n]} {a} → {b}' for n, a, b in gaps))))
                else:
                    names = [f'{t["conditions"]["viewport"]} {layouts[0]["conditions"].get("viewport")}'] + [t["conditions"][n] for n in ("language", "time_zone", "theme")]
                    lines.append(("y", t["same_conditions"].format(names=t["sep"].join(names))))
            else:
                lines.append(("w", t["no_conditions"].format(w=before.get("width"), h=after.get("width"))))
            repeat = self.repeat(after)
            if repeat is not None:
                lines.append(("y", t["repeat_same"]) if repeat == 0 else ("w", t["repeat_differs"].format(n=repeat)))
        elif kind == "items":
            lines.append(("y", t["real_output"]))
        elif kind == "numbers":
            hosts = {json.dumps(self.runs[r].get("host"), sort_keys=True) for d in material for r in d["base_runs"] + d["head_runs"] if r in self.runs}
            d = material[0]
            lines.append(("y", t["real_perf"].format(b=len(d["base"]), h=len(d["head"]))) if len(hosts) == 1 else ("w", t["real_mixed"]))
        tests = self.test_lines(c)
        red = next((r for r, status in tests if r and status == "ok"), None)
        if red and kind != "same":
            lines.append(("y", t["proof"].format(message=short(red["message"], 90)) if red.get("message") and self.tellable(red["message"]) else t["proof_plain"]))
        elif self.broke(c):
            red = True
            lines.append(("y", t["proof_broke"]))
        elif tests and not any(r for r, _ in tests):
            lines.append(("w", t["no_proof"]))
        good = [x for m, x in lines if m == "y"]
        if pictures and len(good) > 2:       # the three facts of one capture read as one line
            lines = [("y", t["sep"].join(good[:-1] if red and kind != "same" else good))] + ([("y", good[-1])] if red and kind != "same" else []) + [x for x in lines if x[0] != "y"]
        return lines

    def broke(self, c):
        """Whether a test of C passed at the base and failed at the head: it tells the two apart as well."""
        def seen(label, status, name):
            return any(case["status"] in status and case_matches(name, case) for r in self.record.get("runs", []) if r.get("label") == label
                       for case in r.get("junit", {}).get("cases", []))
        names = [x["test"] for x in c.get("checks", []) if "test" in x]
        return any(seen("base", ("passed",), n) and seen("head", ("failed", "error"), n) for n in names)

    def repeat(self, art):
        """How many places another head run's capture of the same screen differs in; None without one."""
        if not art.get("run") or not art.get("origin"):
            return None
        for other in self.record["artifacts"]:
            run = self.runs.get(other.get("run"), {})
            if (other.get("origin") == art["origin"] and other["kind"] == art["kind"] and other["id"] != art["id"] and other["id"] not in self.broken
                    and run.get("label") == "head" and not run.get("dirty") and other.get("commit") == art.get("commit")):
                if imagediff.same_pixels(self.path(art), self.path(other)):
                    return 0
                found = picture_changes(self.path(art), self.path(other))
                return max(1, len(found["changes"])) if found else None
        return None

    # --- the panel ----------------------------------------------------------------------------------------

    def rank(self, c):
        failed = self.evaluation[c["id"]]["effective"] == "Failed"
        effect = c.get("change", {}).get("effect")
        return (not failed, EFFECTS.index(effect) if effect else 1.5)

    def effect(self, c):
        change, failed = c.get("change", {}), self.evaluation[c["id"]]["effective"] == "Failed"
        parts = f'<span class="chg-eff failed">{esc(self.t["failed"])}</span>' if failed else ""
        if change:
            parts += f'<span class="chg-eff {change["effect"]}">{esc(self.t["effects"][change["effect"]])}</span>'
        return parts

    def words(self, c, first=True):
        """The recorded change in words; a record without one falls back to what the reviewers observed."""
        change = c.get("change")
        if change:
            rows = [("b", "before", change["before"], "was"), ("a", "after", change["after"], "now"), ("", "impact", change["impact"], ""),
                    *([("", "stayed", change["kept"], "")] if "kept" in change else [])]
        else:
            rows = []
            for mark, state, cls in (("b", "before", "was"), ("a", "after", "now")):
                said = [o for o in c.get("observations", []) if o.get("state", "after") == state]
                said = min(said, key=lambda o: o["matches"])["observed"] if said else None
                if said:
                    rows.append((mark, state, said, cls))
            rows = rows or [("a", "after", c.get("statement", ""), "now")]
        kind, material = self.view(c)
        extra = []
        if first and kind in ("spot", "layout", "flow", "time"):
            extra = self.extras(c, kind, [(material["before"], material["after"])] if kind in ("spot", "layout") else self.ends(c, kind))
        elif first and kind == "items" and self.items(material):
            for row in self.items(material)[0]:
                if self.unasked(row):
                    name = squash(re.split(r"[=.\[]", row["path"].rstrip("]"))[-1])
                    extra.append((self.warned([name]) if len(name) > 1 else "") or (f'{row["path"]} {self.t[row["kind"]]}' if row["kind"] else short(row["texts"][0])))
            extra = list(dict.fromkeys(extra))
        if extra:
            said = " / ".join(extra[:2]) + (f' / {self.t["more"].format(n=len(extra) - 2)}' if len(extra) > 2 else "")
            rows.append(("x", "extra", self.t["extra_say"].format(items=said), "extra"))
        return "<dl class=\"chg-say\">" + "".join(f'<dt class="{m}">{esc(self.t[k])}</dt><dd class="{cls}">{esc(v)}</dd>' for m, k, v, cls in rows) + "</dl>"

    def body(self, c, lead):
        """The view and, beside it, what was found, what stayed and how far to trust it."""
        t = self.t
        kind, material = self.view(c)
        visual, lines, title = "", [], t["found"]
        if kind == "spot":
            visual = self.spot(c, material, compact=not lead)[0]
            lines = self.found_lines(material, c, lead)
        elif kind == "layout":
            visual, lines = self.whole(material), self.found_lines(material, c, lead)
        elif kind == "whole":
            sizes = [material[s].get("width") for s in STATES]
            visual = self.whole(material, marks=False)
            lines = [f'<li>{esc(t["unlike"].format(b=sizes[0], h=sizes[1]))}</li>'] if sizes[0] != sizes[1] else []
        elif kind in ("new", "gone"):
            visual = self.absent(kind, material)
        elif kind == "apart":
            visual, lines = self.whole(material, marks=False), [f'<li>{esc(t["apart"])}</li>']
        elif kind == "same":
            visual = self.same(c, material)
        elif kind == "missing":
            visual = '<div class="chg-pics">' + "".join(
                self.figure(s, a, (0, 0, a["width"], min(a["height"], a["width"])), alt=t[s], limit=640) if a and a["kind"] in IMAGE_KINDS else
                f'<figure class="chg-pic {s}"><figcaption><b>{esc(t[s])}</b></figcaption><p class="chg-gap">{esc(t["missing"])}</p></figure>'
                for s in STATES for a in [material.get(s)]) + "</div>"
        elif kind == "numbers":
            visual = self.numbers(material)
        elif kind == "items":
            compared = self.items(material)
            if not compared:
                visual = f'<p class="chg-gap">{esc(t["output_uncompared"])}</p>'
            else:
                rows, _ = compared
                visual = self.item_table(rows) if rows else f'<p><b>{esc(t["output_same"])}</b></p>'
                for row in rows:
                    if self.unasked(row):
                        lines.append(f'<li><span class="n">!</span><code>{esc(row["path"])}</code><span class="chg-tag alert">{esc(t["unexplained"])}</span></li>')
            title, material = t["found_items"], compared
        elif kind == "flow":
            visual = self.flow(material)
            ends = self.ends(c, kind)                  # where the path starts tells what the reader now presses
            if len(ends) == 2 and (self.difference(*ends[0])["found"] or {}).get("changes"):
                lines = list(dict.fromkeys(re.sub(r'<span class="n">.*?</span>', '<span class="m">•</span>', x) for x in self.found_lines(dict(zip(STATES, ends[0])), c, lead)))
        elif kind == "time":
            visual = self.time(material)
            pictures = self.shown(c, "visual")         # what is there once settled, next to how long it took
            pair = self.difference(pictures["before"], pictures["after"]) if all(pictures.values()) else {}
            if (pair.get("found") or {}).get("changes"):
                lines = [x.replace('<span class="n">', '<span class="m" hidden>') for x in self.found_lines(pictures, c, lead)]
        elif kind == "tests":
            visual = self.same(c, {}) if any(r for r, _ in self.test_lines(c)) else ""
        wide = kind in ("layout", "whole", "apart", "flow", "time")

        def section(heading, items, cls=""):
            return f'<section{cls}><h3>{esc(heading)}</h3><ul>{"".join(items)}</ul></section>' if items else ""
        info = section(title, lines)
        trust = [f'<li><span class="m {m}" aria-hidden="true">{"✓" if m == "y" else "!"}</span>{esc(x)}</li>' for m, x in self.trust_lines(c, kind, material)]
        if lead:
            info += section(t["kept"], [f'<li><span class="m" aria-hidden="true">=</span>{esc(x)}</li>' for x in self.kept_lines(c, kind, material)])
            info += section(t["trust"], trust)
            failed = tuple(x["id"] for x in self.record["criteria"] if self.evaluation[x["id"]]["effective"] == "Failed")
            # What a failed criterion found is told as a change above; this list is what nobody checked.
            limits = [x for x in self.record.get("limitations", []) + self.record.get("decisions", []) if not failed or not x.lstrip("[*`").startswith(failed)]
            told = [x for x in limits if self.tellable(x)][:4]
            noted = [f'<li><span class="m w" aria-hidden="true">!</span>{esc(x)}</li>' for x in told]
            if len(limits) > len(told):
                noted.append(f'<li>{esc(t["limit_more"].format(n=len(limits) - len(told)))}</li>')
            info += section(t["limits"], noted)
        else:
            info += section(t["trust"], [x for x in trust if '"m w"' in x])
        return f'<div class="chg-body{" wide" if wide else ""}" data-view="{kind}">{visual}<div class="chg-info">{info}</div></div>'

    def tellable(self, text):
        """Whether TEXT may appear on this page: the client summary shows no path, test name, run or assessor."""
        from contract_check import exposed
        return not self.client or not exposed(text, self.known)

    def link(self, c):
        return f'#summary-{c["id"]}' if self.client else f'#{c["id"]}'

    def html(self):
        t = self.t
        shown = sorted((c for c in self.record["criteria"] if self.evaluation[c["id"]]["effective"] != "NotApplicable"
                        and (c.get("change") or c.get("observations") or any(d.get("base") for rows in self.evaluation[c["id"]].get("perf", []) for d in rows or ()))), key=self.rank)
        if not shown:
            return "", ""
        lead, rest = shown[0], shown[1:]
        others = ""
        if rest:
            others = (f'<section><h3>{esc(t["others_n"].format(n=len(rest)))}</h3><ul>' + "".join(
                f'<li><span class="m" aria-hidden="true">•</span><a href="#change-{esc(c["id"])}">{esc(short(c.get("change", {}).get("after") or c.get("statement", ""), 60))}</a> {self.effect(c)}</li>'
                for c in rest[:6]) + (f'<li>{esc(t["more"].format(n=len(rest) - 6))}</li>' if len(rest) > 6 else "") + "</ul></section>")
        body = self.body(lead, True).replace('<div class="chg-info">', f'<div class="chg-info">{others}', 1)
        top = (f'<section class="chg" id="change" aria-labelledby="change-title"><h2 class="chg-t" id="change-title">{esc(t["title"])} {self.effect(lead)}</h2>'
               f'{self.words(lead)}{body}</section>')
        more = "".join(f'<li class="chg-card" id="change-{esc(c["id"])}"><h3 class="chg-t"><a href="{esc(self.link(c))}">{esc(c["id"])}</a> {self.effect(c)}</h3>'
                       f'{self.words(c, False)}{self.body(c, False)}</li>' for c in rest)
        listed = (f'<section class="chg chg-list"><h2 id="changes">{esc(t["others"])} <span class="note">{esc(t["list_note"])}</span></h2>'
                  f'<ol class="chg-more">{more}</ol></section>') if more else ""
        return top, listed


def caveat(lead, lang):
    """What the conclusion must add when LEAD, the first screen's comparison, holds a change nobody asked for."""
    return TEXT[lang]["caveat"] if '<dd class="extra">' in lead else ""


def panel(out, record, evaluation, broken, lang, use_cases=None, client=False):
    """(the gravest change for the first screen, the list of the others), both empty when nothing is compared."""
    return Panel(out, record, evaluation, broken, lang, use_cases, client).html()
