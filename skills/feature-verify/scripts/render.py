#!/usr/bin/env python3
"""Render OUT/verification.json as OUT/dashboard.html.

    python3 render.py OUT [--lang ja|en]

The dashboard shows, from the computed evaluation (never the declared verdict
alone):

- a conclusion first: whether a problem was found (a Failed criterion or a
  changed evidence file), whether something is still unverified, or neither,
  with the counts behind it and the gate's record violations at render time
  (contract_check.record_violations: everything but the output set and the
  dashboard stamp), then each criterion and violation that needs attention
- a folded "check it yourself" panel: the gate command, the record's SHA-256 and one cited
  evidence file's to compare with `shasum`, and what a hash does not prove
- a verdict bar and counts, then a criteria × levels matrix with the reason
  each level is not `ok`
- a before-and-after overview: one pair per criterion and level, the before
  picture beside the after one, each with whether it matches what was expected;
  an image pair switches between 2-up, swipe, onion skin and its pixel
  difference (radio buttons, so without script too), each separate region that
  changed boxed and numbered over the pictures and listed as text
- per criterion: every cited check with its status and reason, and every
  observation as a card in its level's before or after column — the image
  above its expected and observed text, whether it matches, who reviewed it
  (a self-review when it names no one or the assessor; the conclusion counts the
  observations another reviewer is declared to have made, never as evidence),
  and why it does or does not count
- per perf check: each budgeted metric's base and head medians, the change, the
  budget, every sample on a shared scale (inline SVG) and the reason; per
  output observation: the captured text, the first before and after marked
  line by line where they differ
- per cited video: the player with captions built from the observations of
  its keyframes (narrate.py) and, when narrate.py made one, the narrated copy
  beside it (marked when its captions differ from the current ones), then a
  filmstrip of its keyframes in time
  order (cited frames highlighted); each timestamp links into the video
  (`video.webm#t=4.0`), and a contact sheet, when extracted, is shown whole
- an evidence index of every artifact: kind, run, size, dimensions, time,
  original location, short SHA-256, the criteria citing it, and whether it is
  intact; media no criterion cites are marked so a reviewer sees them
- every run with its log, why it does not count, and its JUnit cases, with the
  cited tests marked by criterion

The page is laid out as an app: a header with the conclusion's tone, a sidebar
listing every section with its count and every criterion by verdict (it follows
the scroll), and cards for each section.

The page reads completely without script. One fixed inline script, allowed by
its SHA-256 in the Content-Security-Policy and no other, adds filtering by
verdict and text, sortable tables, evidence filters, a theme switch, expand
and collapse, the swipe and onion-skin sliders, the sidebar's position,
checkpoint links that seek their own run's review player, and keyboard
navigation in the image viewer (a CSS-only viewer without it).
Record text is only ever escaped into the page, never handed to
the script as code. The policy allows media only from the output directory,
which opens offline as a unit, and inline captions. The page carries
<meta name="feature-verify-source" content="sha256:..."> with the digest of the
record it was rendered from; contract_check.py compares it.

Also writes screen-transitions.html, a portable view of the recorded flows with embedded screenshots and print/PDF controls.
After the page, summary.py writes summary.html, the client-facing summary, from the same evaluation,
and testdocs.py the test specification, test procedure, test report and LLM execution instructions.
Then the summary for the chat is printed: verdict counts,
then each criterion that is not Verified with its reason, and the absolute
paths of the dashboard, client summary, test specification, test report and
registered DEMO video. Missing or unusable demos are explicit. With --markdown, the paths go to stderr instead
of the reusable PR document on stdout.

Exit codes: 0 rendered, 2 unreadable record.
"""
import argparse
import base64
from contextlib import redirect_stdout
import difflib
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import hashlib
import html
import json
import shlex
import statistics
from pathlib import Path
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from contract_check import FLOW_PAGE, TEST_DOCS, record_violations  # noqa: E402
import change as change_view  # noqa: E402
import diff_profile  # noqa: E402
from report_style import MASTHEAD  # noqa: E402
from vrecord import (  # noqa: E402
    AUTOMATED_LEVELS, IMAGE_KINDS, LEVELS, OBSERVED_LEVELS, PERF_LEVEL, PRINTED_CONTROLS, RECORD, VERDICTS, RecordError, atomic_write, case_selectors, evaluate_all, load, locked, produced_by,
    finite_number, one_line, parse_json, percent, use_case_gap,
)

TEXT = {
    "ja": {"title": "機能検証レポート", "feature": "対象機能", "head": "検証コミット", "base": "比較ベース",
           "assessor": "検証者", "created": "作成", "criteria": "受け入れ基準", "declared": "申告",
           "computed": "証拠からの判定", "effective": "判定", "runs": "実行記録", "level": "レベル", "label": "種別",
           "exit": "終了コード", "tests": "結果", "duration": "所要秒", "log": "ログ",
           "limitations": "制約・未検証", "decisions": "人の判断が必要", "next_steps": "次の手順",
           "expected": "期待", "observed": "観察", "evidence": "証拠", "none": "なし", "summary": "判定の内訳",
           "commit": "コミット", "problem": "証拠にならない理由", "reason": "理由", "checks": "テスト",
           "observations": "観察", "test": "テスト", "run": "実行", "status": "状態", "matches": "一致",
           "mismatch": "不一致", "reviewer": "レビュー", "proof": "反証済み", "proof_needed": "反証が必要", "index": "証拠一覧",
           "kind": "種類", "size": "サイズ", "dims": "寸法", "time": "時刻", "origin": "元の場所",
           "from_test": "撮影したテスト",
           "pair_tests_differ": "変更前と変更後の画像は別々のテストで撮影されています。同じ操作の結果を比べているか確かめてください",
           "test_not_cited": "この基準が引用していないテストで撮影された画像です。基準の確認対象を写しているか確かめてください",
           "cited": "引用元", "uncited": "未引用", "intact": "完全", "cases": "テストケース",
           "video": "動画", "sheet": "コンタクトシート", "open": "原寸で開く", "close": "閉じる",
           "differs": "申告と証拠からの判定が異なります", "estimated": "推定", "rendered": "生成元",
           "problems": "収集時の問題", "cited_tag": "観察で引用", "via": "経由",
           "captions": "字幕", "narration": "ナレーション付き",
           "narration_stale": "この音声は今の観察と異なる字幕から作られています。narrate.py を実行し直してください",
           "tally": "{verdict} {count} 件 / 全 {total} 件",
           "junit": "{passed}/{tests} 件成功・失敗 {failing}・スキップ {skipped}",
           "dirty": "未コミットの変更あり", "overlay": "オーバーレイ", "demo_spec": "デモ用spec", "video_spec": "録画用spec", "manual": "手動", "preview": "プレビュー",
           "dirty_run": "{id} は変更のある作業ツリーで実行されました。dirty なヘッド実行は数えません",
           "command": "コマンド", "cwd": "作業ディレクトリ", "note": "メモ",
           "counter": "反証用の変更あり",
           "conclusion": "結論", "good": "問題なし", "warn": "要確認：検証が完了していません", "bad": "問題あり",
           "good_body": "受け入れ基準 {n} 件すべてが証拠によって検証されました。", "na_note": "（対象外 {n} 件）",
           "bad_failed": "受け入れ基準 {n} 件の判定が Failed です。",
           "bad_broken": "証拠ファイル {n} 件が収集時から変更または欠落しています。",
           "open_body": "受け入れ基準 {n} 件が十分に検証されていません。", "no_failure": "失敗は見つかっていません。",
           "gate_body": "ゲートの違反が {n} 件あります。", "empty": "受け入れ基準が記録されていません。",
           "attention": "要対応", "gate": "ゲート", "gate_ok": "違反なし", "gate_n": "違反 {n} 件", "violation": "違反",
           "gate_note": "描画時点の contract_check の判定（出力ファイル構成とスタンプの確認を除く）",
           "kpi_verified": "検証済みの基準", "kpi_evidence": "完全な証拠", "kpi_runs": "有効な実行",
           "all": "すべて", "issues": "問題のみ", "search": "ID・文言・理由で絞り込み",
           "ev_search": "ID・場所で絞り込み", "kind_all": "すべての種類", "uncited_only": "未引用のみ",
           "broken_only": "破損のみ", "no_match": "条件に一致する項目はありません", "expand": "すべて開く",
           "collapse": "すべて閉じる", "theme_auto": "テーマ: 自動", "theme_light": "テーマ: ライト",
           "theme_dark": "テーマ: ダーク", "print": "印刷", "top": "先頭へ", "copy": "コピー", "copied": "コピーしました", "copy_failed": "コピーできませんでした",
           "lb_hint": "← → で前後の画像 · Esc で閉じる", "actions": "判断・制約・次の手順", "verdicts_label": "判定で絞り込み",
           "state": "時点", "before": "変更前", "after": "変更後", "before_result": "変更前（base）",
           "after_result": "変更後（head）", "compare": "変更前後の比較", "no_capture": "引用なし", "perf": "性能",
           "metric": "指標", "median": "中央値", "change": "変化", "budget": "予算", "limit": "上限",
           "samples": "サンプル", "timed": "計測 {n} 回・中央値 {wall}", "truncated": "以降 {n} 行は表示・比較対象外", "full": "全文",
           "truncated_bytes": "ファイルが {n} KiB を超えています。残りは表示・比較対象外です",
           "diff": "差分", "diff_changed": "画素の {share} が変化 · 範囲 x={x} y={y} {w}×{h}",
           "diff_same": "変更前後の画素が同一で、変化が写っていません", "diff_resized": "サイズが違うため画素を比較していません（{before} → {after}）",
           "diff_unsupported": "差分を計算できません: {reason}", "diff_large": "画像が大きいため差分画像は省略しています",
           "diff_alt": "変更後の画像の上で変化した画素を強調した差分", "overview": "概要", "details": "基準ごとの詳細",
           "sections": "セクション", "mode_2up": "2-up", "mode_swipe": "スワイプ", "mode_onion": "オニオンスキン",
           "modes": "比較の表示方法", "swipe_pos": "スワイプ位置", "onion_op": "変更後の不透明度",
           "diff_legend": "変化した画素と、それを囲む範囲", "regions": "変化した箇所", "show_marks": "変化箇所の枠",
           "region": "x={x} y={y} {w}×{h}（{n} 画素）", "unmarked": "ほか {n} 箇所は小さいか多すぎるため枠なし",
           "kpi_reviewers": "別のレビュー者による観察", "rv_self": "自己レビュー（検証者と同じ）",
           "rv_other": "別のレビュー者（申告）", "rv_unknown": "検証者が未記録のため比較不可",
           "recheck": "自分で確かめる",
           "next": "次の一手", "note_detail": "注記",
           "md_title": "検証結果", "md_gate": "機械検査（描画時点、出力構成とスタンプの確認を除く）",
           "md_violations": "未解決の違反", "md_check": "出力ディレクトリで照合できます。verification.json の SHA-256:",
           "md_scope": "この結論は宣言した受け入れ基準と、記録したビルド（head {head}）の範囲に限ります。ハッシュは記録との違いを検出しますが、署名ではありません。",
           "disagree": "レビュー者の見立てが分かれています（人の判断が必要）: {art} の {level}・{state}",
           "prof_title": "変更に応じた検証範囲",
           "prof_note": "依頼により、変更されたファイルから必要な要件だけを求めています（record.py init --profile auto）。基準ごとのレベルが求める証拠は免除しません",
           "prof_waived": "求めない要件", "prof_files": "変更されたファイル",
           "prof_req": {"use_cases": "ユースケース計画・レビュー動画・デモ動画", "screenshot": "記録全体の変更前後のスクリーンショット",
                        "video": "記録全体の変更前後の動画", "schema": "スキーマスナップショット"},
           "prof_surface": {"app": "画面・設定・依存", "schema": "スキーマ", "test": "テスト", "doc": "文書",
                            "style": "スタイル・画像・文言", "logic": "ロジック"},
           "prev_title": "前回の検証から", "prev_record": "前回の記録", "prev_same": "固定時のまま",
           "prev_changed": "固定時から変わっています", "prev_gone": "前回の記録が見つからないため確認できません",
           "prev_kept": "変化なし: {ids}", "prev_new": "今回の新しい基準: {ids}", "prev_dropped": "前回にあって今回ない基準: {ids}",
           "prev_note": "前回の判定は前回の出力ディレクトリを固定した時点の評価です。前回の証拠は今回の判定に数えていません",
           "causes": {"broken": ('証拠ファイルが収集時から変更または欠落しています', 'ファイルを収集時の内容に戻すか、新しい出力ディレクトリで集め直します', ''), "mismatch": ('観察が期待と一致しません', '機能を直してコミットし、新しい出力ディレクトリで検証し直します（不一致の観察はこの記録から外せません）', ''), "budget": ('性能が予算を超えています', '改善してコミットし、新しい出力ディレクトリで計測し直します', ''), "test_failed": ('head の実行でテストが失敗しました（不安定な失敗を含む）', '失敗の原因を直してコミットし、新しい出力ディレクトリで検証し直します（失敗した実行はこの記録から消えません）', ''), "e2e_repeats": ('安定した通過が 2 回に届いていません', '同じテストを head でもう一度、リトライなしで実行します', 'run_capture.py <out> --level e2e --label head --junit <junit> --collect <dir> -- <e2e command>'), "no_counterexample": ('機能なしで失敗することが示されていません', '新しいテストを base のワークツリーに重ねて実行するか、機能を壊した mutant で実行します（reference/falsification.md）', 'run_capture.py <out> --level <level> --label base --cwd <base worktree> --junit <junit> -- <command>'), "skipped": ('テストが skip されました。skip は通過ではありません', 'skip の原因を直します。skip のあった head 実行は数え直せないため、新しい出力ディレクトリでやり直します', ''), "selector": ('引用したテストが結果の中で一意に特定できません', 'テストを classname::name のように一意に引用し直し、record.py merge します', ''), "not_clean": ('引用した実行が固定した head のクリーンな実行ではありません', '変更と無視されない未追跡ファイルをなくした head で実行し、その実行を引用します', ''), "wrong_level": ('実行のレベルと引用のレベルが違います', 'その実行のレベルに合う check として引用し直します', ''), "proof_audit": ('証明が、宣言した主張を許可された公理だけで示していません', 'sorry・admit・追加の公理を除いた証明をコミットし直すか、主張が違う場合は新しい出力ディレクトリの PLAN で theorems をマージします（reference/proofs.md）', 'run_capture.py <out> --level unit --label head --junit <junit> --proof-report <report> -- <checker command>'), "no_budget": ('性能予算が宣言されていません', '予算は最初の計測より前に固定するため、新しい出力ディレクトリの PLAN で予算をマージします', ''), "perf_base": ('比較できる base の計測がありません', '同じコマンドを base のワークツリーで計測します', 'run_capture.py <out> --level perf --label base|head --repeat <n> -- <command>'), "perf_samples": ('計測の回数・環境が比較に足りません', 'head と base を同じ機械で交互に、必要な回数だけ計測します', 'run_capture.py <out> --level perf --label base|head --repeat <n> -- <command>'), "no_before": ('変更前（base）の証拠がありません', 'base のワークツリーで変更前を撮り、state: before の観察として引用します', 'artifact_capture.py <out> --state before --repo <base worktree> --kind screenshot <file>'), "no_after": ('変更後（head）の証拠がありません', '固定した head で撮った証拠を観察として引用します', ''), "unchanged": ('変更前後の画像が同じで、変化が写っていません', '変化が写る画面を撮り直して引用します', ''), "contact_sheet": ('コンタクトシートは一致の証拠になりません', 'シートに写る個々のキーフレームを引用します', 'keyframes.py <out> <video ART-id> --scene 0.02'), "wrong_kind": ('レベルに合わない種類の証拠です', 'スクショ、動画のキーフレーム、出力ファイルなど、レベルに合う証拠を引用します', 'keyframes.py <out> <video ART-id> --scene 0.02'), "not_cited": ('証拠が引用されていません', 'このレベルの証拠を集め、check か観察として引用します', ''), "unusable_run": ('中断や結果の食い違いで数えられない実行があります', '注記が示す原因を直して実行し直します。head の実行なら新しい出力ディレクトリでやり直します（数えられない実行もこの記録から消えません）', ''), "unknown_citation": ('引用した実行または成果物がこの記録にありません', 'この記録にある RUN・ART の ID で引用し直し、record.py merge します', ''), "perf_value": ('計測値が得られていない回があります', 'コマンドが毎回その値を書き出すようにし、新しい出力ディレクトリで計測し直します（peak_rss_bytes は記録側より多くのメモリを使うコマンドで計測します）', '')},
           "why_red": "赤になった理由", "why_red_none": "機能なしで失敗した実行（base・mutant）はまだありません",
           "why_error": "エラーで終了しています。期待したアサーションで落ちたのか、インポートや環境の問題かを確認してください",
           "why_tampered": "この mutant はテストや実行設定も変えているため、反証に数えていません",
           "why_no_message": "失敗メッセージは記録されていません",
           "why_note": "JUnit に記録されたとおりのメッセージです（最大 200 文字）。正しい原因で失敗したかはレビューで確かめます。この表示で判定は変わりません",
           "recheck_lead": "このページの隣、出力ディレクトリで実行します。<skill> は feature-verify を導入した場所です。",
           "recheck_gate": "ゲート：終了コード 0 なら違反なし、1 なら違反を 1 行ずつ表示します",
           "recheck_record": "このページの生成元の記録：SHA-256 が {sha} であること（Linux では sha256sum）",
           "recheck_file": "証拠 {id}：SHA-256 が {sha} であること。ほかのファイルの値は証拠一覧にあります",
           "recheck_limit": "ハッシュはファイルが記録と違うことを検出しますが、署名ではありません。記録とファイルの両方を"
                            "編集できる人は整合した証拠の束を作れます。また、画像を実際に誰かが見たことは記録では証明できません。"},
    "en": {"title": "Feature verification report", "feature": "Feature", "head": "Recorded commit",
           "base": "Base", "assessor": "Assessor", "created": "Created", "criteria": "Acceptance criteria",
           "declared": "Declared", "computed": "Computed from evidence", "effective": "Verdict", "runs": "Runs",
           "level": "Level", "label": "Label", "exit": "Exit", "tests": "Results", "duration": "Seconds", "log": "Log",
           "limitations": "Limitations and unverified", "decisions": "Decisions for a human",
           "next_steps": "Next steps", "expected": "Expected", "observed": "Observed", "evidence": "Evidence",
           "none": "None", "summary": "Verdicts", "commit": "Commit", "problem": "Why it does not count",
           "reason": "Reason", "checks": "Tests", "observations": "Observations", "test": "Test", "run": "Run",
           "status": "Status", "matches": "matches", "mismatch": "does not match", "reviewer": "Reviewer",
           "proof": "falsified", "proof_needed": "falsification required", "index": "Evidence index", "kind": "Kind", "size": "Size",
           "dims": "Dimensions", "time": "Time", "origin": "Original location", "cited": "Cited by",
           "from_test": "Attached by test",
           "pair_tests_differ": "The before and after pictures were attached by different tests: check that they show the same steps",
           "test_not_cited": "Attached by a test this criterion does not cite: check that it shows what the criterion is about",
           "uncited": "not cited", "intact": "intact", "cases": "Test cases", "video": "Video",
           "sheet": "Contact sheet", "open": "Open full size", "close": "Close",
           "differs": "The declared verdict differs from the computed one", "estimated": "estimated",
           "rendered": "Rendered from", "problems": "Capture problems", "cited_tag": "cited",
           "captions": "Captions", "narration": "Narrated",
           "narration_stale": "This narration speaks captions that differ from the current observations; run narrate.py again",
           "via": "via", "tally": "{verdict} {count} of {total}",
           "junit": "{passed}/{tests} passed, {failing} failing, {skipped} skipped", "dirty": "dirty",
           "dirty_run": "{id} ran on a changed checkout; a dirty head run never counts",
           "overlay": "overlay", "demo_spec": "demo spec", "video_spec": "video spec", "manual": "manual", "preview": "Preview", "command": "Command",
           "cwd": "Working directory", "note": "Note", "counter": "counterexample, changed on purpose",
           "conclusion": "Conclusion", "good": "No problems found", "warn": "Needs attention: not fully verified",
           "bad": "Problems found",
           "good_body": ("The one acceptance criterion is verified by evidence.",
                         "All {n} acceptance criteria are verified by evidence."),
           "na_note": " ({n} not applicable)",
           "bad_failed": ("{n} acceptance criterion has a Failed verdict.", "{n} acceptance criteria have a Failed verdict."),
           "bad_broken": ("{n} evidence file changed or went missing since capture.",
                          "{n} evidence files changed or went missing since capture."),
           "open_body": ("{n} acceptance criterion is not fully verified.", "{n} acceptance criteria are not fully verified."),
           "no_failure": "No failure was found.",
           "gate_body": ("The gate reports {n} violation.", "The gate reports {n} violations."),
           "empty": "No acceptance criteria are recorded.", "attention": "Needs attention", "gate": "Gate",
           "gate_ok": "no violations", "gate_n": ("{n} violation", "{n} violations"), "violation": "VIOLATION",
           "gate_note": "contract_check at render time (the output set and the stamp are not checked here)",
           "kpi_verified": "Criteria verified", "kpi_evidence": "Evidence intact", "kpi_runs": "Runs that count",
           "all": "All", "issues": "Issues only", "search": "Filter by ID, text or reason",
           "ev_search": "Filter by ID or location", "kind_all": "All kinds", "uncited_only": "Uncited only",
           "broken_only": "Broken only", "no_match": "Nothing matches", "expand": "Expand all",
           "collapse": "Collapse all", "theme_auto": "Theme: auto", "theme_light": "Theme: light",
           "theme_dark": "Theme: dark", "print": "Print", "top": "Top", "copy": "Copy", "copied": "Copied", "copy_failed": "Copy failed",
           "lb_hint": "← → for the previous or next image · Esc to close",
           "actions": "Decisions, limitations and next steps", "verdicts_label": "Filter by verdict",
           "state": "State", "before": "Before", "after": "After", "before_result": "Before (base)",
           "after_result": "After (head)", "compare": "Before and after", "no_capture": "none cited", "perf": "Performance",
           "metric": "Metric", "median": "median", "change": "Change", "budget": "Budget", "limit": "limit",
           "samples": "Samples", "timed": "{n} timed, median {wall}", "truncated": ("{n} more line not shown or compared", "{n} more lines not shown or compared"), "full": "full text",
           "truncated_bytes": "File exceeds {n} KiB; the rest is not previewed or compared",
           "diff": "Difference", "diff_changed": "{share} of pixels changed · box x={x} y={y} {w}×{h}",
           "diff_same": "Before and after have the same pixels: no change is shown",
           "diff_resized": "Sizes differ, so pixels are not compared ({before} → {after})",
           "diff_unsupported": "No diff: {reason}", "diff_large": "The picture is too large to embed its diff",
           "diff_alt": "Diff: the changed pixels highlighted on the after picture", "overview": "Overview",
           "details": "Criterion details", "sections": "Sections", "mode_2up": "2-up", "mode_swipe": "Swipe",
           "mode_onion": "Onion skin", "modes": "How to compare", "swipe_pos": "Swipe position",
           "onion_op": "Opacity of the after picture", "diff_legend": "Changed pixels and the box around them",
           "regions": "Changed regions", "show_marks": "Mark changes", "region": "x={x} y={y} {w}×{h} ({n} px)",
           "unmarked": ("{n} more region too small or too many to mark", "{n} more regions too small or too many to mark"),
           "kpi_reviewers": "Observations by another reviewer", "rv_self": "self-review (the assessor)",
           "rv_other": "another reviewer (declared)", "rv_unknown": "no assessor recorded to compare with",
           "recheck": "Check it yourself",
           "next": "Next", "note_detail": "Note",
           "md_title": "Verification", "md_gate": "Gate (as rendered, without the output-set and stamp checks)",
           "md_violations": "Open violations", "md_check": "Check it in the output directory. SHA-256 of verification.json:",
           "md_scope": "This conclusion covers the declared acceptance criteria and the recorded build (head {head}) only. Hashes detect a difference from the record; they are not signatures.",
           "disagree": "Reviewers disagree (a human decides): {art}, {level}, {state}",
           "prof_title": "Scope from the change",
           "prof_note": "At the requester's request, only what the changed files need is required (record.py init --profile auto). Evidence a criterion's levels need is never waived",
           "prof_waived": "Not required", "prof_files": "Changed files",
           "prof_req": {"use_cases": "Use-case plans, review videos and the demo video", "screenshot": "A before and after screenshot in the output",
                        "video": "A before and after video in the output", "schema": "A schema snapshot"},
           "prof_surface": {"app": "Screens, config and dependencies", "schema": "Schema", "test": "Tests", "doc": "Documents",
                            "style": "Styles, images and copy", "logic": "Logic"},
           "prev_title": "Since the previous verification", "prev_record": "Previous record", "prev_same": "unchanged since pinned",
           "prev_changed": "changed since it was pinned", "prev_gone": "cannot be checked: the previous record is not there",
           "prev_kept": "Unchanged: {ids}", "prev_new": "New criteria: {ids}", "prev_dropped": "Criteria no longer present: {ids}",
           "prev_note": "Previous verdicts are as evaluated when the previous output directory was pinned. Its evidence does not count here",
           "causes": {"broken": ('An evidence file changed or went missing since capture', 'Restore the file as captured, or collect it again in a new output directory', ''), "mismatch": ('An observation does not match what was expected', 'Fix the feature, commit, and verify again in a new output directory (a mismatch stays in this record)', ''), "budget": ('Performance is past its budget', 'Improve it, commit, and measure again in a new output directory', ''), "test_failed": ('A test failed in a head run (flaky failures included)', 'Fix the cause, commit, and verify again in a new output directory (a failed run stays in this record)', ''), "e2e_repeats": ('Fewer than two stable passes', 'Run the same test once more at head, without retries', 'run_capture.py <out> --level e2e --label head --junit <junit> --collect <dir> -- <e2e command>'), "no_counterexample": ('Never shown to fail without the feature', 'Run the new tests overlaid on a base worktree, or in a mutant with the feature broken (reference/falsification.md)', 'run_capture.py <out> --level <level> --label base --cwd <base worktree> --junit <junit> -- <command>'), "skipped": ('The test was skipped; a skip is not a pass', 'Fix why it skipped; a head run with a skip keeps counting, so start over in a new output directory', ''), "selector": ('The cited test does not name one case in the results', 'Cite the test uniquely, as classname::name, and merge again', ''), "not_clean": ('The cited run is not a clean run at the pinned head', 'Run at head with no changes or unignored untracked files, and cite that run', ''), "wrong_level": ("The run's level differs from the cited level", "Cite it as a check of the run's own level", ''), "proof_audit": ('The proof does not show the declared statement on allowed axioms alone', 'Commit a proof without sorry, admit or added axioms, or, if the statement differs, merge theorems in PLAN in a new output directory (reference/proofs.md)', 'run_capture.py <out> --level unit --label head --junit <junit> --proof-report <report> -- <checker command>'), "no_budget": ('No performance budget is declared', 'A budget is fixed before the first timing: merge it in PLAN in a new output directory', ''), "perf_base": ('No base timing to compare with', 'Time the same command in the base worktree', 'run_capture.py <out> --level perf --label base|head --repeat <n> -- <command>'), "perf_samples": ('Too few samples, or timed on different machines', 'Time head and base alternately on one machine, as often as required', 'run_capture.py <out> --level perf --label base|head --repeat <n> -- <command>'), "no_before": ('No evidence before the change (base)', 'Capture the screen in the base worktree and cite it with state: before', 'artifact_capture.py <out> --state before --repo <base worktree> --kind screenshot <file>'), "no_after": ('No evidence after the change (head)', 'Cite evidence captured at the pinned head', ''), "unchanged": ('The before and after pictures are the same', 'Capture a screen that shows the change and cite it', ''), "contact_sheet": ('A contact sheet is not evidence of a match', 'Cite the single keyframes the sheet shows', 'keyframes.py <out> <video ART-id> --scene 0.02'), "wrong_kind": ('The evidence is not the kind the level needs', 'Cite a screenshot, a video keyframe or an output file, as the level needs', 'keyframes.py <out> <video ART-id> --scene 0.02'), "not_cited": ('No evidence is cited', 'Collect evidence for this level and cite it as a check or observation', ''), "unusable_run": ('A run cannot count: it was cut short or its results disagree', 'Fix what the note names and run again; for a head run, in a new output directory (a run that cannot count stays in this record)', ''), "unknown_citation": ('The cited run or artifact is not in this record', 'Cite a RUN or ART ID of this record, and merge again', ''), "perf_value": ('Some samples have no value', 'Have the command write the value every repetition, and measure again in a new output directory (peak_rss_bytes needs a command that uses more memory than the recorder)', '')},
           "why_red": "Why it went red", "why_red_none": "No run without the feature (base or mutant) has failed yet",
           "why_error": "It ended in an error: check whether the expected assertion failed, or an import or the environment",
           "why_tampered": "This mutant also changed tests or runner configuration, so it does not count as a counterexample",
           "why_no_message": "No failure message was recorded",
           "why_note": "The message is as the JUnit recorded it (at most 200 characters). Whether it failed for the right cause is for review; this display does not change the verdict",
           "recheck_lead": "Run these in the output directory, beside this page. <skill> is where feature-verify is installed.",
           "recheck_gate": "The gate: exit 0 means no violations, 1 lists each one",
           "recheck_record": "The record this page was rendered from: its SHA-256 must be {sha} (sha256sum on Linux)",
           "recheck_file": "Evidence {id}: its SHA-256 must be {sha}; every other file's is in the evidence index",
           "recheck_limit": "A hash shows that a file differs from the record; it is not a signature. Someone who can edit "
                            "both the record and the files can make a consistent bundle, and the record cannot prove "
                            "that anyone actually looked at a picture."},
}

TEXT["ja"].update({
    "deliverables": "最終成果物（フルパス）", "dashboard_path": "ダッシュボード",
    "summary_path": "サマリー", "specification_path": "テスト仕様書", "report_path": "テスト報告書",
    "test_documents": "テスト文書",
    "demo_path": "DEMO動画",
    "demo_missing": "未生成です。run_capture.py --demo-results で記録し、demo_video.py を実行してください。",
    "demo_unavailable": "欠損・破損のため利用できません。証拠の問題を解消してから demo_video.py を実行してください。",
    "neutral": "受け入れ基準はすべて対象外です",
    "na_body": "受け入れ基準 {n} 件はすべて対象外です。検証済みの基準はありません。",
    "report_scope": "この結論は、記録したコミットと宣言した受け入れ基準の範囲に限ります。対象外の機能や運用環境まで保証するものではありません。",
    "skip": "本文へ移動", "client_summary": "共有用サマリー", "statement": "要件",
    "showing": "全 {total} 件中 {shown} 件を表示", "reset": "表示をリセット",
    "sort_by": "並べ替え", "sort_default": "記録順", "sort_asc": "{label}：昇順", "sort_desc": "{label}：降順",
    "jump_to": "移動先", "jump_action": "移動", "review_criteria": "基準と証拠を確認", "review_attention": "要対応の項目を確認",
    "back_criteria": "基準一覧へ戻る", "not_recorded": "記録はありません。",
    "criteria_empty": "受け入れ基準はまだ記録されていません。対象の要件と必要な検証レベルを記録してから、レポートを生成し直してください。",
    "evidence_empty": "証拠はまだ収集されていません。検証を実行し、生成した証拠を記録してからレポートを更新してください。",
    "runs_empty": "実行記録はありません。検証の実行結果は、記録された後にここへ表示されます。",
    "view_saved": "検索・絞り込み・並べ替えは、このタブで同じ記録を開いている間は保持されます。",
    "search_label": "要件・ID・理由を検索", "evidence_search_label": "証拠のID・出典・引用先を検索",
    "full_digest": "ハッシュ値をすべて表示",
    "reading_guide": "判定の読み方", "criteria_caption": "要件・判定・必要な検証レベルの一覧",
    "level_legend": "ok：証拠が基準を満たしています。weak：証拠が不十分です。failed：失敗または不一致があります。missing：証拠がありません。—：計画に含まれていないレベルです。",
    "verdict_legend": "Verified：必要な検証を満たしています。Partial：一部が未確認です。Unverified：確認できていません。Failed：失敗があります。NotApplicable：理由を記録して対象外としています。",
    "gate_legend": "基準の判定とゲートは別の確認です。全基準が Verified でも、証拠や出力の不備がある場合はゲートに違反が残ります。",
    "no_rationale": "対象外の理由が記録されていません", "no_levels": "必要な検証レベルがありません",
    "no_use_case": "計画されたユースケースで確認されていません",
    "declared_reason": "申告 {effective}（証拠からの判定: {computed}）",
    "review_declaration": "慎重な判定とした理由を確認し、必要な確認や判断を完了します。",
    "review_use_cases": "ユースケースの未達項目と確認用の動画を確認し、不足する検証を完了します。",
    "plan_levels": "対象範囲と必要な検証レベルを決め、証拠を収集します。",
    "verified_reason": "必要な検証を満たしています。", "cli_next": "次の一手",
    "use_cases": "ユースケースごとの検証", "uc_attempts": "すべての実行", "uc_checkpoints": "確認項目",
    "uc_correlation": "対象データ・照合ID", "uc_system": "アプリケーション・システム", "uc_actual": "実測値",
    "uc_missing": "未収集", "uc_movie": "確認用の動画", "uc_raw": "元の録画", "uc_no_movie": "確認用の動画が未生成です",
    "uc_stale": "この動画は現在の証拠・判定と一致しません。生成し直してください。",
    "uc_compare": "変更前と変更後の比較動画",
    "uc_compare_scope": "左が変更前、右が変更後の録画です。確認項目ごとに同時に再生し、最後の画面で止めて比べられます。",
    "uc_compare_none": "比較動画が未生成です。before_after_video.py を実行してください。",
    "uc_scope": "宣言した確認項目の範囲を示します。派生動画は元の証拠の代わりにはなりません。",
    "uc_no_runs": "このユースケースはまだ実行されていません。", "uc_sources": "元の証拠",
    "uc_jump": "動画の該当箇所", "uc_before_gap": "変更前の未到達・不足項目",
    "uc_mutant": "変異版（反証）",
    "demo": "正常系デモ（全ユースケース通し）",
    "demo_chapters": "ユースケースを選んで再生", "video_hint": "細部は動画の全画面表示で確認できます。",
    "demo_scope": "専用の DEMO 実行で全ユースケースを計画順に通して操作した一続きの録画を、切らずに字幕付きで再生します。判定と元の証拠の代わりにはなりません。",
    "demo_none": "正常系デモが未生成です。demo_video.py を実行してください。",
    "demo_blocked": "提示できる DEMO 実行（run_capture.py --demo-results）がないため、正常系デモはまだ作れません。",
    "demo_stale": "このデモは現在の証拠・判定と一致しません。生成し直してください。",
    "flow": "画面遷移図", "flow_scope": "テストが記録した手順（画面・操作・システム間の連携）から描いた、変更前（base）と変更後（head）の遷移です。記録された手順だけを示し、それ以外の導線は示しません。",
    "flow_none": "画面遷移の手順が記録されていません。テストハーネスがシナリオ manifest に steps を書くと描画されます。",
    "flow_device": "表示するデバイス", "flow_desktop": "PC", "flow_mobile": "モバイル",
    "flow_unspecified": "デバイス未指定",
    "flow_export": "画面遷移をHTMLで保存", "flow_print": "画面遷移を印刷 / PDF",
    "flow_report": "画面遷移レポート", "flow_open": "この画面遷移を別ページで開く",
    "flow_export_note": "全ユースケースの図と手順を、画像を埋め込んだHTMLで保存できます。印刷用ページからPDFとしても保存できます。図ごとの保存は、各図のリンクから開くページで行えます。",
    "flow_save": "この図をSVGで保存", "flow_save_open": "この図を保存するページを開く",
    "flow_image_unavailable": "画像を表示できません",
    "flow_export_limited": "容量の上限（画像1枚8 MiB、埋め込み画像全体32 MiB）により、一部の画像を省略しています。画面名と手順はすべて掲載しています。元の画像はダッシュボードで確認できます。",
    "flow_print_note": "印刷時はすべてのデバイスの図を用紙幅に合わせて掲載します。長い図の操作名は下の手順表で確認できます。ブラウザの印刷先でPDF保存を選べます。",
    "flow_no_state": "この状態の手順は記録されていません", "flow_connection": "システム間の連携",
    "flow_added": "追加", "flow_removed": "削除", "flow_changes": "変更前後の差分", "flow_same": "画面と遷移に差はありません。",
    "flow_steps": "すべての手順", "flow_screen": "画面", "flow_action": "操作", "flow_next": "遷移先",
    "flow_count": "{n} 手順",
    "flow_rules": "遷移ルール", "flow_rule": "ルール", "flow_rule_status": "状態",
    "flow_rules_scope": "ユースケース計画で宣言した「到達してはいけない画面」を、記録された手順に当てた結果です。記録された1本の経路だけを調べ、ほかの経路は保証しません。判定には使いません。",
    "flow_rule_never": "到達しない", "flow_rule_after": "この画面の後", "flow_rule_unless": "途中にこの画面がない限り",
    "flow_rule_violated": "違反", "flow_rule_held": "守られています", "flow_rule_unexercised": "条件の画面に到達していません",
    "flow_rule_fixed": "修正済み", "flow_rule_still_violated": "違反が残っています", "flow_rule_untested": "未検証",
    "dataflow": "データフロー図", "dataflow_scope": "記録された手順のうち、システム間の受け渡し（API・DB・ジョブなど）だけを示します。",
    "dataflow_same": "システム間の受け渡しに差はありません。",
    "dataflow_none": "記録されたステップにシステム間の受け渡しはありません。各システムだけを示します。",
    "statechart": "ステートチャート",
    "statechart_scope": "記録された手順を状態遷移として描いた図です。画面ごとに 1 つの状態、システムごとに親の状態を置き、黒丸が開始、二重丸が終了です。遷移ルールに違反した状態に印を付け、違反に至る最短の経路を下に示します。記録された 1 本の経路だけを描き、判定には使いません。",
    "statechart_breaks": "違反", "statechart_may_break": "一部の訪問で違反", "statechart_bug_path": "違反に至る経路",
    "statechart_legend": "凡例", "statechart_paths": "違反に至る最短の経路",
    "statechart_no_break": "この状態では、どの遷移ルールにも違反していません。",
    "statechart_source": "Mermaid ソース",
    "schema": "データ構造（ER図）", "schema_scope": "base と head で同じ出力プローブがダンプしたスキーマから描いた変更前後の ER 図です。表が多い場合は、変更された表と外部キーでつながる表に絞って描きます。差分の一覧はすべてを含みます。",
    "schema_changes": "構造の差分", "schema_changed": "変更", "schema_same": "テーブル・列・キー・インデックスに差はありません。",
    "schema_missing": "この状態のスキーマは取得されていません", "schema_focus": "図示 {n} 表",
})
TEXT["en"].update({
    "deliverables": "Final deliverables (absolute paths)", "dashboard_path": "Dashboard",
    "summary_path": "Summary", "specification_path": "Test specification", "report_path": "Test report",
    "test_documents": "Test documents",
    "demo_path": "DEMO video",
    "demo_missing": "Not generated. Record with run_capture.py --demo-results, then run demo_video.py.",
    "demo_unavailable": "Unavailable: missing or damaged. Resolve the evidence problems, then run demo_video.py.",
    "neutral": "All acceptance criteria are out of scope",
    "na_body": ("The one acceptance criterion is out of scope. No criterion was verified.",
                "All {n} acceptance criteria are out of scope. No criterion was verified."),
    "report_scope": "This conclusion covers the recorded commit and declared acceptance criteria only. It does not establish correctness for other features or operating environments.",
    "skip": "Skip to main content", "client_summary": "Client summary", "statement": "Requirement",
    "showing": "Showing {shown} of {total}", "reset": "Reset view",
    "sort_by": "Sort by", "sort_default": "Recorded order", "sort_asc": "{label}: ascending", "sort_desc": "{label}: descending",
    "jump_to": "Go to", "jump_action": "Go", "review_criteria": "Review criteria and evidence", "review_attention": "Review items needing attention",
    "back_criteria": "Back to criteria", "not_recorded": "Nothing has been recorded.",
    "criteria_empty": "No acceptance criteria have been recorded. Record the requirements and required verification levels, then generate the report again.",
    "evidence_empty": "No evidence has been collected. Run the verification, register its evidence, then update the report.",
    "runs_empty": "No runs have been recorded. Recorded verification runs will appear here.",
    "view_saved": "Search, filters and sorting are kept while this tab displays the same record.",
    "search_label": "Search requirements, IDs and reasons", "evidence_search_label": "Search evidence IDs, sources and citations",
    "full_digest": "Show the full hash",
    "reading_guide": "How to read the verdicts", "criteria_caption": "Requirements, verdicts and required verification levels",
    "level_legend": "ok: evidence meets the criterion. weak: evidence is insufficient. failed: a failure or mismatch was found. missing: evidence is absent. —: the level is not in the plan.",
    "verdict_legend": "Verified: required verification is satisfied. Partial: some verification remains. Unverified: verification is not established. Failed: a failure was found. NotApplicable: excluded with a recorded rationale.",
    "gate_legend": "Criterion verdicts and the gate are separate checks. Even when every criterion is Verified, evidence or output requirements can leave gate violations.",
    "no_rationale": "no rationale recorded", "no_levels": "no required levels",
    "no_use_case": "not covered by a planned use case",
    "declared_reason": "declared {effective} (evidence: {computed})",
    "review_declaration": "Review the reason for the cautious verdict and complete the remaining checks or decisions.",
    "review_use_cases": "Review the unmet use-case checkpoints and review movies, then complete the missing verification.",
    "plan_levels": "Define the scope and required verification levels, then collect evidence.",
    "verified_reason": "Required verification is satisfied.", "cli_next": "next",
    "use_cases": "Verification by use case", "uc_attempts": "Every attempt", "uc_checkpoints": "Checkpoints",
    "uc_correlation": "Entity / correlation", "uc_system": "Application / system", "uc_actual": "Actual",
    "uc_missing": "Not captured", "uc_movie": "Review movie", "uc_raw": "Original recording", "uc_no_movie": "Review movie has not been generated",
    "uc_compare": "Before / after movie",
    "uc_compare_scope": "The recording before the change is on the left, after it on the right. Each checkpoint plays on both sides together and holds the last frames to compare.",
    "uc_compare_none": "The before/after movie has not been generated. Run before_after_video.py.",
    "uc_stale": "This movie no longer matches the evidence or verdicts. Generate it again.",
    "uc_scope": "This covers the declared checkpoints. The derived movie does not replace source evidence.",
    "uc_no_runs": "This use case has not been run yet.", "uc_sources": "Source evidence",
    "uc_jump": "Jump to this checkpoint", "uc_before_gap": "Before: unreached or missing checkpoints",
    "uc_mutant": "Mutant (counterexample)",
    "demo": "Happy-path demo (every use case)",
    "demo_chapters": "Play a use case", "video_hint": "Use the video's full-screen control to inspect details.",
    "demo_scope": "One continuous recording of a demo run that walks every use case in plan order, played uncut with subtitles. It does not replace the verdicts or source evidence.",
    "demo_none": "The happy-path demo has not been generated. Run demo_video.py.",
    "demo_blocked": "No demo run (run_capture.py --demo-results) can be presented yet, so the happy-path demo cannot be built.",
    "demo_stale": "This demo no longer matches the evidence or verdicts. Generate it again.",
    "flow": "Screen transitions", "flow_scope": "Drawn from the steps the tests recorded (screens, actions and connections between systems), before (base) and after (head). Only recorded steps appear; no other path is implied.",
    "flow_none": "No screen-transition steps were recorded. The diagram appears when the test harness writes steps into its scenario manifest.",
    "flow_device": "Device to display", "flow_desktop": "PC", "flow_mobile": "Mobile",
    "flow_unspecified": "Device unspecified",
    "flow_export": "Save screen transitions as HTML", "flow_print": "Print screen transitions / PDF",
    "flow_report": "Screen-transition report", "flow_open": "Open these transitions on a separate page",
    "flow_export_note": "Save diagrams and steps for every use case as HTML with embedded images. The print page also supports saving as PDF. To save one diagram, use the link with that diagram to open its page.",
    "flow_save": "Save this diagram as SVG", "flow_save_open": "Open the page to save this diagram",
    "flow_image_unavailable": "Image unavailable",
    "flow_export_limited": "Some images were omitted to keep within the size limits (8 MiB per image, 32 MiB of embedded image data). All screen names and steps remain. View the original images in the dashboard.",
    "flow_print_note": "Diagrams for every device fit the page when printed. Read the full action names in the step tables below long diagrams. Choose Save as PDF in your browser's print dialog.",
    "flow_no_state": "no steps recorded in this state", "flow_connection": "connection between systems",
    "flow_added": "Added", "flow_removed": "Removed", "flow_changes": "Before → after differences", "flow_same": "Screens and transitions are unchanged.",
    "flow_steps": "Every step", "flow_screen": "Screen", "flow_action": "Action", "flow_next": "Leads to",
    "flow_count": ("{n} step", "{n} steps"),
    "flow_rules": "Transition rules", "flow_rule": "Rule", "flow_rule_status": "Status",
    "flow_rules_scope": "Screens the use-case plan says the flow must never reach, checked against the recorded steps. Only the one recorded path is checked; no other path is covered. Rules set no verdict.",
    "flow_rule_never": "never reaches", "flow_rule_after": "after", "flow_rule_unless": "unless in between",
    "flow_rule_violated": "Violated", "flow_rule_held": "Held", "flow_rule_unexercised": "Opening screen not reached",
    "flow_rule_fixed": "Fixed", "flow_rule_still_violated": "Still violated", "flow_rule_untested": "Untested",
    "dataflow": "Data flow", "dataflow_scope": "Only the hand-overs between systems (API, database, jobs, ...) among the recorded steps.",
    "dataflow_same": "Hand-overs between systems are unchanged.",
    "dataflow_none": "The recorded steps hand nothing over between systems; each system is shown on its own.",
    "statechart": "Statechart",
    "statechart_scope": "The recorded steps drawn as states and transitions: one state per screen inside a parent state per system, a dot for the start and a ringed dot for the end. States that break a transition rule are marked, and the shortest path to each break is listed below. Only the one recorded path is drawn; the chart sets no verdict.",
    "statechart_breaks": "Breaks", "statechart_may_break": "Breaks on some visits", "statechart_bug_path": "On the path to a break",
    "statechart_legend": "Legend", "statechart_paths": "Shortest path to each break",
    "statechart_no_break": "No transition rule breaks in this state.",
    "statechart_source": "Mermaid source",
    "schema": "Data model (ER diagram)", "schema_scope": "ER diagrams before and after the change, drawn from the schema the same output probe dumped at base and at head. With many tables the diagram keeps the changed tables and those linked to them by foreign keys; the list of differences is complete.",
    "schema_changes": "Structural differences", "schema_changed": "Changed", "schema_same": "Tables, columns, keys and indexes are unchanged.",
    "schema_missing": "no schema captured in this state", "schema_focus": ("{n} table drawn", "{n} tables drawn"),
})

# Most urgent first: the order of the matrix when sorted by verdict.
SEVERITY = {"Failed": 0, "Unverified": 1, "Partial": 2, "Verified": 3, "NotApplicable": 4}
ICON = {"good": "✓", "warn": "!", "bad": "✕", "neutral": "—"}

LIGHT = ("color-scheme:light;--bg:#f3f2f7;--surface:#fff;--surface-2:#f7f6fa;--surface-3:#ebe9f2;--fg:#26233a;--muted:#615e73;"
         "--line:#dcd9e5;--line-strong:#a6a1b7;--accent:#5243a8;--accent-soft:#edeafa;--mark:#fff8c5;--ok:#1a7f37;--weak:#9a6700;"
         "--failed:#cf222e;--missing:#59636e;--na:#8250df;--cite:#0969da;--cite-ink:#0550ae;--change:#e6007e;--change-ink:#c0006a;"
         "--ok-ink:#116329;--weak-ink:#7d5300;--failed-ink:#a40e26;--na-ink:#6639ba;"
         "--shadow:0 1px 2px rgba(31,35,40,.06),0 1px 1px rgba(31,35,40,.03)")
DARK = ("color-scheme:dark;--bg:#14131c;--surface:#1d1c29;--surface-2:#191823;--surface-3:#292735;--fg:#f4f2fa;"
        "--muted:#aaa6b9;--line:#393646;--line-strong:#595568;--accent:#bbb0ff;--accent-soft:#302a49;--mark:#3a3216;"
        "--ok:#3fb950;--weak:#d29922;--failed:#f85149;--missing:#9198a1;--na:#ab7df8;--cite:#4493f8;--cite-ink:var(--cite);"
        "--change:#e6007e;--change-ink:#ff6eb4;"
        "--ok-ink:var(--ok);--weak-ink:var(--weak);--failed-ink:#ff7b72;--na-ink:var(--na);"
        "--shadow:0 0 0 1px rgba(0,0,0,.2)")
FONTS = """--sans:-apple-system,BlinkMacSystemFont,"Segoe UI","Hiragino Sans","Noto Sans JP",system-ui,sans-serif;
--mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace"""
# The screen-transition and data-flow drawing rules, shared by the pages and a diagram saved on its own.
FLOW_SVG_CSS = """.flow-svg{display:block;font:12px var(--sans)}
.flow-lane{fill:var(--surface)}.flow-lane.alt{fill:var(--surface-2)}.flow-lane-name{fill:var(--muted);font-weight:600}
.flow-node rect{fill:var(--surface);stroke:var(--line-strong);stroke-width:1.5}.flow-node .flow-thumb{fill:var(--surface-3);stroke:none}
.flow-node.added rect:first-of-type{stroke:var(--ok);stroke-width:3}.flow-node.removed rect:first-of-type{stroke:var(--failed);stroke-width:3;stroke-dasharray:6 4}
.flow-title{fill:var(--fg);font-weight:600}.flow-meta,.flow-kind{fill:var(--muted);font-family:var(--mono);font-size:11px}
.flow-badge{font:700 11px var(--mono);paint-order:stroke;stroke:var(--surface);stroke-width:4px}
.flow-node.added .flow-badge{fill:var(--ok)}.flow-node.removed .flow-badge{fill:var(--failed)}
.flow-edge path{fill:none;stroke:var(--muted);stroke-width:1.6}.flow-edge.connection path{stroke-dasharray:6 4}
.flow-edge.added path{stroke:var(--ok);stroke-width:2.4}.flow-edge.removed path{stroke:var(--failed);stroke-width:2.4}
.flow-edge text{fill:var(--fg);font-size:11px;paint-order:stroke;stroke:var(--surface-2);stroke-width:4px}
.flow-edge.violation path{stroke:var(--failed);stroke-width:3;stroke-dasharray:none}
.flow-node.violation rect:first-of-type{stroke:var(--failed);stroke-width:3;stroke-dasharray:none}.flow-node .flow-rule{fill:var(--failed)}
.sc-parent rect{fill:var(--surface-2);stroke:var(--line-strong);stroke-width:1.2}.sc-parent text{fill:var(--muted);font-weight:600}
.sc-state rect{fill:var(--surface);stroke:var(--line-strong);stroke-width:1.5}.sc-state text{fill:var(--fg)}
.sc-state.g0 rect{fill:color-mix(in srgb,#1680f3 16%,var(--surface))}.sc-state.g1 rect{fill:color-mix(in srgb,#0f9d8a 16%,var(--surface))}
.sc-state.g2 rect{fill:color-mix(in srgb,#8b5cf6 16%,var(--surface))}.sc-state.g3 rect{fill:color-mix(in srgb,#d97706 16%,var(--surface))}
.sc-state.g4 rect{fill:color-mix(in srgb,#db2777 16%,var(--surface))}.sc-state.g5 rect{fill:color-mix(in srgb,#8d6e4f 16%,var(--surface))}
.sc-state.bugPath rect{stroke:var(--accent);stroke-width:2.5}
.sc-state.mayBreak rect{fill:color-mix(in srgb,var(--weak) 14%,var(--surface));stroke:var(--weak);stroke-width:2.5}.sc-state.mayBreak text{fill:var(--weak-ink)}
.sc-state.breaks rect{fill:color-mix(in srgb,var(--failed) 12%,var(--surface));stroke:var(--failed);stroke-width:2.5}.sc-state.breaks text{fill:var(--failed-ink)}
.sc-arrow path{fill:none;stroke:var(--muted);stroke-width:1.6}.sc-arrow text{fill:var(--fg);font-size:11px;paint-order:stroke;stroke:var(--surface);stroke-width:4px}
.sc-start{fill:var(--fg);stroke:none}.sc-end{fill:none;stroke:var(--fg);stroke-width:1.6}
.sc-legend .breaks{color:var(--failed)}.sc-legend .mayBreak{color:var(--weak)}.sc-legend .bugPath{color:var(--accent)}
"""
CSS = """
:root{""" + LIGHT + """;
--radius:12px;--top:64px;""" + FONTS + """}
@media screen and (prefers-color-scheme:dark){:root:not([data-theme="light"]){""" + DARK + """}}
:root[data-theme="dark"]{""" + DARK + """}
""" + MASTHEAD + """
*{box-sizing:border-box}html{scroll-padding-top:calc(var(--top) + 16px)}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.7 var(--sans);-webkit-font-smoothing:antialiased;overflow-wrap:anywhere}
h1,h2,h3,h4{line-height:1.35}
h2{font:700 1.3rem/1.45 var(--sans);margin:48px 0 16px;display:flex;flex-wrap:wrap;align-items:center;gap:10px;letter-spacing:-.005em}
h3{margin:0;font:650 1.05rem/1.5 var(--sans)}h4{margin:24px 0 10px;font-size:.9rem;font-weight:650;color:var(--fg);
text-transform:uppercase;letter-spacing:.06em}
a{color:var(--accent);text-underline-offset:3px;text-decoration-thickness:1px;text-decoration:none}a:hover{text-decoration:underline}
code{font:.9em/1.6 var(--mono)}:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.skip-link{position:fixed;top:8px;left:8px;z-index:40;transform:translateY(-160%);padding:10px 16px;
border:2px solid var(--accent);border-radius:6px;background:var(--surface);color:var(--fg)}
.skip-link:focus{transform:none}
.count{font:600 .8rem/1.7 var(--mono);color:var(--muted);background:var(--surface-3);border-radius:999px;padding:1px 9px}
.note{color:var(--muted);font-size:.9rem}.meta{color:var(--muted);font-size:.9rem;margin:0}.meta code{color:var(--fg)}
.top{position:sticky;top:0;z-index:20;height:var(--top);background:color-mix(in srgb,var(--surface) 86%,transparent);
-webkit-backdrop-filter:saturate(1.6) blur(12px);backdrop-filter:saturate(1.6) blur(12px);border-bottom:1px solid var(--line)}
.top-in{height:100%;padding:0 16px 0 20px;display:flex;align-items:center;gap:16px}
.brand{display:flex;align-items:center;gap:10px;min-width:0;flex:1;color:var(--fg)}.brand:hover{text-decoration:none}
.logo{flex:none;width:28px;height:28px;border-radius:8px;display:grid;place-items:center;font-weight:700;font-size:14px;
color:#fff;background:var(--tone)}
.brand-t{display:flex;align-items:baseline;gap:10px;min-width:0}.brand-t b{font-weight:650;white-space:nowrap}
.brand-t span{color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tools{display:flex;gap:6px;flex-wrap:nowrap}
.btn{font:inherit;font-size:.875rem;font-weight:550;line-height:1.4;border:1px solid var(--line);background:var(--surface);
color:var(--fg);border-radius:8px;padding:9px 14px;min-height:44px;cursor:pointer;white-space:nowrap;box-shadow:var(--shadow)}
.btn:hover{background:var(--surface-3);border-color:var(--line-strong)}
.btn[aria-pressed="true"]{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.btn.primary{background:var(--accent);border-color:var(--accent);color:var(--surface);font-weight:650}
.btn.primary:hover{filter:brightness(.94)}
.feature-name{margin:0 0 12px;font-size:1rem;font-weight:650;line-height:1.65;color:inherit}
.mobile-jump{display:none}.sort-field{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:.9rem}
.sort-field select,.mobile-jump select{font:inherit;color:var(--fg);background:var(--surface);border:1px solid var(--line-strong);
border-radius:8px;min-height:44px;padding:8px 12px;min-width:0;max-width:100%}
.sort-field{margin:0 0 12px}.view-memory{margin:0 0 12px;font-size:.8125rem;color:var(--muted)}
.return-link{margin:18px 0 0;border-top:1px solid var(--line);padding-top:12px}.return-link a{display:inline-flex;align-items:center;min-height:44px}
.shell{display:grid;grid-template-columns:252px minmax(0,1fr)}
.side{position:sticky;top:var(--top);height:calc(100vh - var(--top));overflow-y:auto;padding:16px 10px 40px;
border-right:1px solid var(--line);background:var(--surface);scrollbar-width:thin}
.side nav{display:flex;flex-direction:column;gap:3px}
.side-label{margin:24px 10px 8px;font-size:.8rem;font-weight:650;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
.side-label:first-child{margin-top:0}
nav a{display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:8px;color:var(--fg);font-size:.9rem;
white-space:nowrap}
nav a:hover{background:var(--surface-3);text-decoration:none}
nav a[aria-current]{background:var(--accent-soft);color:var(--accent);font-weight:600}
nav a .count{margin-left:auto}nav a.cl{font:.875rem/1.5 var(--mono)}nav a.cl span:last-child{overflow:hidden;text-overflow:ellipsis}
.vdot{flex:none;width:8px;height:8px;border-radius:50%;background:var(--tone,var(--line-strong))}
main{padding:32px clamp(16px,3vw,40px) 80px;min-width:0;max-width:1440px;width:100%;margin-inline:auto}
html:not(.js) .js-only{display:none!important}@media screen{.is-filtered{display:none!important}}
.good{--tone:var(--ok)}.warn{--tone:var(--weak)}.bad{--tone:var(--failed)}.neutral{--tone:var(--muted)}
.card,.hero,.attention,.lists>section,.crit,.pair,.wrap{background:var(--surface);border:1px solid var(--line);
border-radius:var(--radius);box-shadow:var(--shadow);min-width:0}
.hero{position:relative;overflow:hidden;padding:28px;margin:0}
.hero-main{display:flex;gap:16px;align-items:flex-start}.hero-main>div:last-child{min-width:0}
.hero-icon{flex:none;width:44px;height:44px;border-radius:12px;display:grid;place-items:center;font-size:22px;font-weight:700;
color:var(--tone);background:color-mix(in srgb,var(--tone) 14%,transparent)}
.eyebrow{margin:0;font-size:.8rem;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);font-weight:650}
.hero h1{font:750 clamp(1.4rem,2vw,1.9rem)/1.4 var(--sans);margin:4px 0 10px;letter-spacing:-.01em}.lead{margin:0;font-size:1rem;max-width:56em;color:var(--muted)}
@media screen{
  .hero{--inset:clamp(18px,2.5vw,32px);padding:0 var(--inset) var(--inset)}
  .hero-main{margin-inline:calc(-1 * var(--inset));border-radius:0}
  .hero-main h1{font-size:clamp(1.8rem,3.2vw,2.8rem);line-height:1.2;letter-spacing:-.035em}
  .hero-main :is(.lead,.eyebrow){color:#dedbf5}
  .hero-icon{background:var(--surface);color:var(--tone);border-radius:50%}
}
.kpis{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin:20px 0 16px}
.kpi{margin:0;padding:12px 14px;border:1px solid var(--line);border-radius:8px;background:var(--surface-2)}
.kpi dt{font-size:.875rem;color:var(--muted);font-weight:550}
.kpi dd{margin:6px 0 0;font:700 1.8rem/1.2 var(--sans);font-variant-numeric:tabular-nums;letter-spacing:-.035em}
.kpi dd small{font-size:.875rem;font-weight:400;color:var(--muted)}.kpi.hot dd{color:var(--failed-ink)}.kpi.cool dd{color:var(--weak-ink)}
.meter{display:block;height:4px;margin-top:10px;background:var(--surface-3);border-radius:2px;overflow:hidden}
.meter span{display:block;height:100%;background:var(--ok);border-radius:2px}.kpi.cool .meter span{background:var(--weak)}
.kpi.hot .meter span{background:var(--failed)}.kpi:last-child dd{font-size:1.05rem;line-height:1.9}
.bar{display:flex;gap:2px;height:8px;border-radius:4px;overflow:hidden;background:var(--surface-3);margin:0 0 10px}
.bar span{display:block;height:100%;min-width:4px}.bar .Verified{background:var(--ok)}.bar .Partial,.bar .Unverified{background:var(--weak)}
.bar .Unverified{opacity:.55}.bar .Failed{background:var(--failed)}.bar .NotApplicable{background:var(--na)}
.tally{display:flex;gap:8px;flex-wrap:wrap;margin:0}.tally a{font-size:.875rem;font-weight:600;border-radius:999px;padding:4px 12px;
background:color-mix(in srgb,currentColor 10%,transparent);border:1px solid color-mix(in srgb,currentColor 25%,transparent)}
.tally a:hover{text-decoration:none;border-color:currentColor}
.tally a[aria-current]{border-color:currentColor;background:var(--surface-3)}
.hero .meta{margin-top:16px;padding-top:14px;border-top:1px solid var(--line)}
.scope{margin:14px 0 0;font-size:.9rem;color:var(--muted);max-width:64em}
.report-links{display:flex;flex-wrap:wrap;gap:8px;margin:20px 0 0}
.doc-shelf{margin:20px 0}.doc-shelf h2{margin:0 0 10px;font-size:1.05rem}
.doc-shelf ul{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:10px;list-style:none;margin:0;padding:0}
.doc-shelf a{display:flex;align-items:center;gap:12px;min-height:58px;height:100%;padding:10px 14px;border:1px solid var(--line);
border-radius:var(--radius);color:var(--fg);background:var(--surface);font-weight:650}
.doc-shelf a:hover{border-color:var(--accent);color:var(--accent)}
.doc-shelf a::before{content:"";flex:none;width:24px;height:32px;border-radius:2px 5px 5px 2px;
background:radial-gradient(circle at 65% 35%,var(--cover-disc) 0 3px,transparent 3.5px),
repeating-radial-gradient(ellipse at 110% 110%,transparent 0 3px,var(--cover-lines) 4px 5px,transparent 6px 8px),var(--cover-ink)}
.reading-guide{margin:16px 0;border:1px solid var(--line);border-radius:8px;padding:14px 16px;background:var(--surface)}
.reading-guide p{margin:10px 0 0}.filter-count{margin:0 0 12px;font-size:.875rem;color:var(--muted)}
.attention{padding:4px 0;overflow:hidden}.attention h2{margin:12px 16px 8px}.attention>.note{margin:0 16px 8px}
.attention ol{list-style:none;margin:0;padding:0}.attention li{display:flex;gap:6px 12px;flex-wrap:wrap;align-items:baseline;
padding:14px 20px 14px 17px;border-top:1px solid var(--line);border-left:3px solid transparent}
.attention li:has(.chip.Failed){border-left-color:var(--failed)}.attention li:has(.chip.Partial),
.attention li:has(.chip.Unverified){border-left-color:var(--weak)}.attention li:has(.vio){border-left-color:var(--weak)}
.attention li>a{font-family:var(--mono);font-size:.88rem}
.attention li .what{flex:1 1 320px;min-width:0}.attention li .note{display:block}
.vio{font:600 .8rem/1.6 var(--mono);color:var(--weak-ink);letter-spacing:.04em}
#attention{margin-top:16px}
.recheck{margin-top:20px;padding:16px 20px}.recheck details{border:0;padding:0}.recheck summary{font-weight:650}
.recheck ol{margin:10px 0 8px;padding-left:20px}.recheck li{margin:8px 0}.recheck li code{display:inline-block;margin-top:2px}
.rv{display:inline-block;margin-left:6px;font-size:.8rem;line-height:1.6;padding:2px 8px;border-radius:999px;color:var(--muted);
background:var(--surface-2);border:1px solid var(--line-strong)}
.lists{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}.lists>section{min-width:0;padding:20px}
.lists h3{font:650 1rem/1.5 var(--sans);margin:0 0 12px;display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.lists ul{margin:0;padding-left:20px}.lists li{margin:8px 0}
.lists.compact{display:flex;flex-wrap:wrap;gap:0;border:1px solid var(--line);border-radius:var(--radius);background:var(--surface)}
.lists.compact>section{flex:1 1 220px;display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 16px;
padding:12px 16px;border:0;background:none;box-shadow:none;border-radius:0}
.lists.compact h3,.lists.compact p{margin:0}.lists.compact h3{font-size:.9rem}.lists.compact .count{font-size:.75rem}
.empty-state{padding:20px;border:1px dashed var(--line-strong);border-radius:var(--radius);background:var(--surface-2);color:var(--muted)}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 12px}.seg{display:inline-flex;flex-wrap:wrap;gap:2px;padding:2px;
background:var(--surface-3);border-radius:8px}.seg .btn{border:0;box-shadow:none;background:transparent;color:var(--muted)}
.seg .btn[aria-pressed="true"]{background:var(--surface);color:var(--fg);box-shadow:0 1px 2px rgba(31,35,40,.15)}
.toolbar input[type=search],.toolbar select{font:inherit;font-size:1rem;color:var(--fg);background:var(--surface);
border:1px solid var(--line-strong);border-radius:8px;padding:8px 12px;min-width:0;max-width:100%;min-height:44px}.toolbar input[type=search]{flex:1 1 240px}
.toolbar input::placeholder{color:var(--muted);opacity:1}
.toolbar label{font-size:.9rem;display:flex;gap:6px;align-items:center;min-height:36px;cursor:pointer}
.toolbar .search-field{display:flex;flex:1 1 240px;flex-direction:column;align-items:stretch;gap:4px}
.toolbar .search-field input{flex:none;width:100%}.toolbar:has(.search-field){align-items:end}
.toolbar label:has(input[type=checkbox]){min-height:44px}.toolbar input[type=checkbox]{width:18px;height:18px;accent-color:var(--accent)}
.empty{padding:16px 0;color:var(--muted)}.empty:empty{padding:0}
.sr-only{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
.wrap{overflow-x:auto;max-width:100%;overscroll-behavior-x:contain}
table{border-collapse:collapse;width:100%;font-size:.9rem;line-height:1.65}.wrap>table{min-width:600px}.wrap td.note{min-width:240px}
th,td{border-bottom:1px solid var(--line);padding:12px 16px;text-align:left;vertical-align:top}tbody tr:last-child>td{border-bottom:0}
thead th{color:var(--fg);font-size:.875rem;font-weight:650;white-space:nowrap;background:var(--surface-2)}
tbody tr:hover>td{background:color-mix(in srgb,var(--accent) 4%,transparent)}
td.lv{text-align:center}td.lv-ok{background:color-mix(in srgb,var(--ok) 9%,transparent)}
td.lv-weak{background:color-mix(in srgb,var(--weak) 11%,transparent)}
td.lv-failed{background:color-mix(in srgb,var(--failed) 11%,transparent)}
td.lv-missing{background:repeating-linear-gradient(135deg,transparent 0 5px,color-mix(in srgb,var(--missing) 12%,transparent) 5px 6px)}
td.lv-none{color:var(--muted)}
th .sort{font:inherit;color:inherit;letter-spacing:inherit;background:none;border:0;padding:0;cursor:pointer;text-align:inherit;
min-width:44px;min-height:44px}
th .sort:focus-visible{outline:2px solid var(--accent);outline-offset:2px}.js table.sortable th:after{content:" ↕";opacity:.3}
th[aria-sort=ascending]:after{content:" ↑"!important;opacity:1!important}th[aria-sort=descending]:after{content:" ↓"!important;opacity:1!important}
.print-sort-label{display:none}
td:first-child>a{font-family:var(--mono);font-size:.875rem}
.digest{margin-top:6px;max-width:24em}.digest summary{font-size:.8125rem;min-height:44px;cursor:pointer}
.digest code{overflow-wrap:anywhere;white-space:normal}
td .sub{display:block;color:var(--muted);font-size:.875rem;min-width:150px;max-width:360px;white-space:normal;margin-top:4px}
td .why{display:block;margin-top:8px;padding-left:10px;border-left:3px solid var(--line-strong);font-size:.875rem;min-width:200px;max-width:460px}
.chip{display:inline-block;font:650 .8125rem/1.7 var(--mono);border-radius:999px;padding:2px 10px;white-space:nowrap;
background:color-mix(in srgb,currentColor 11%,transparent);border:1px solid color-mix(in srgb,currentColor 28%,transparent)}
.ok,.Verified{color:var(--ok-ink)}.weak,.Partial,.Unverified{color:var(--weak-ink)}.failed,.Failed{color:var(--failed-ink)}
.missing{color:var(--missing)}.NotApplicable{color:var(--na-ink)}
.passed{color:var(--ok-ink)}.skipped,.flaky{color:var(--weak-ink)}.error{color:var(--failed-ink)}
.crit{padding:24px;margin:0 0 24px;box-shadow:inset 4px 0 var(--tone,var(--line)),var(--shadow)}
.v-Verified{--tone:var(--ok)}.v-Partial,.v-Unverified{--tone:var(--weak)}.v-Failed{--tone:var(--failed)}
.v-NotApplicable{--tone:var(--na)}
.crit-head{display:flex;gap:8px 12px;align-items:center;flex-wrap:wrap}.crit-head h3{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.statement{font-size:1.05rem;line-height:1.75;margin:12px 0 8px;font-weight:600}
.alert{border-left:3px solid var(--failed);padding:4px 10px;background:color-mix(in srgb,var(--failed) 6%,transparent);border-radius:0 6px 6px 0}
.levels{margin:16px 0;padding:0;list-style:none;display:grid;gap:8px}.levels li{display:flex;gap:10px;flex-wrap:wrap;align-items:baseline}
.levels strong{min-width:56px;font:600 .875rem var(--mono);color:var(--muted)}
.crit .wrap{box-shadow:none}
.compare{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));border:1px solid var(--line);border-radius:8px;margin:12px 0 0;overflow:hidden}
.cmp-head{grid-column:1/-1;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;padding:8px 14px;background:var(--surface-2);
border-bottom:1px solid var(--line)}
.cmp-head strong{font:600 .875rem var(--mono)}.cmp-col{min-width:0;padding:16px}
.cmp-col>.state{display:inline-block;margin-bottom:8px}.cmp-col.after{border-left:1px solid var(--line)}
.cmp-none{border:1px dashed var(--line-strong);border-radius:6px;color:var(--muted);font-size:.85rem;padding:24px 12px;
text-align:center;margin:0}
.obs{display:grid;gap:10px;padding:0 0 14px}.obs+.obs{border-top:1px dashed var(--line);padding-top:14px}
.obs dl{margin:0;display:grid;align-content:start;grid-template-columns:max-content minmax(0,1fr);gap:4px 16px}
.obs dt{color:var(--muted);font-size:.875rem}.obs dd{margin:0;min-width:0}
.state{font:650 .8125rem/1.7 var(--sans);border-radius:999px;padding:2px 10px;text-transform:uppercase;letter-spacing:.02em;
background:color-mix(in srgb,currentColor 11%,transparent)}
.state.before{color:var(--muted)}.state.after{color:var(--cite-ink)}
.obs.mismatch{background:color-mix(in srgb,var(--failed) 6%,transparent);box-shadow:inset 3px 0 var(--failed);padding-left:12px;
border-radius:4px}
.pairs{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,380px),1fr));gap:16px}
.pair{min-width:0;overflow:hidden}.pair.wide{grid-column:1/-1}
.pair-head{display:flex;gap:8px 12px;align-items:center;flex-wrap:wrap;padding:14px 16px;font-size:.9rem;background:var(--surface-2);
border-bottom:1px solid var(--line);box-shadow:inset 4px 0 var(--tone,var(--line))}
.pair-head a{font:600 .9rem var(--mono)}.pair-head .lvl{font:600 .8125rem var(--mono);color:var(--muted);background:var(--surface-3);
border-radius:4px;padding:0 6px}
.pair-head .stmt{flex:1 1 100%;min-width:0;color:var(--fg);font-size:.9rem;line-height:1.7;white-space:normal}
.pair-body{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;padding:14px}.pair-body>div{min-width:0}
.pair-body .state{display:inline-block;margin-bottom:6px}
.pair-body img{display:block;width:100%;aspect-ratio:4/3;object-fit:contain;object-position:top;background:var(--surface-2);
border:1px solid var(--line);border-radius:6px}.pair-body .cmp-none{aspect-ratio:4/3;display:grid;place-items:center;padding:8px}
.pair-body .mark{font-size:.875rem;margin:8px 0 0;overflow-wrap:anywhere}
.diff-note{margin:0;font-size:.875rem;color:var(--muted)}.diff-note.weak{color:var(--weak-ink)}
.idiff{position:relative}.idiff>input{position:absolute;opacity:0;pointer-events:none;width:1px;height:1px}
.idiff-bar{display:flex;align-items:center;gap:8px 14px;flex-wrap:wrap;padding:10px 14px 0}
.tabs{display:inline-flex;flex-wrap:wrap;gap:2px;padding:2px;background:var(--surface-3);border-radius:8px;max-width:100%}
.tabs label{padding:7px 12px;border-radius:6px;font-size:.875rem;font-weight:550;color:var(--muted);cursor:pointer;user-select:none;
white-space:nowrap}.tabs label:hover{color:var(--fg)}
.m-2up:checked~.idiff-bar .l-2up,.m-swipe:checked~.idiff-bar .l-swipe,.m-onion:checked~.idiff-bar .l-onion,
.m-diff:checked~.idiff-bar .l-diff{background:var(--surface);color:var(--fg);box-shadow:0 1px 2px rgba(31,35,40,.15)}
.m-2up:focus-visible~.idiff-bar .l-2up,.m-swipe:focus-visible~.idiff-bar .l-swipe,.m-onion:focus-visible~.idiff-bar .l-onion,
.m-diff:focus-visible~.idiff-bar .l-diff{outline:2px solid var(--accent);outline-offset:1px}
.idiff>.view{display:none}.m-2up:checked~.v-2up{display:grid}
.m-swipe:checked~.v-swipe,.m-onion:checked~.v-onion,.m-diff:checked~.v-diff{display:block}
.shot{display:block;position:relative;margin:0 auto;max-width:100%}.shot>a{display:block;height:100%}
.idiff .shot img,.v-diff .shot img{width:100%;height:100%;aspect-ratio:auto;object-fit:contain;object-position:center;margin:0}
.checker,.idiff .pair-body img{background-color:var(--surface);background-image:conic-gradient(var(--surface-3) 25%,transparent 0 50%,
var(--surface-3) 0 75%,transparent 0);background-size:16px 16px}
.v-2up .before img{border-color:color-mix(in srgb,var(--muted) 55%,transparent)}.v-2up .after img{border-color:var(--cite)}
.dims{margin:6px 0 0;font:.8125rem/1.6 var(--mono);color:var(--muted)}
.mix{padding:14px}
.stage{position:relative;margin:0 auto;border:1px solid var(--line);border-radius:6px;overflow:hidden;max-width:100%}
.stage img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;display:block;image-rendering:auto}
.v-swipe .top-img{clip-path:inset(0 0 0 var(--pos,50%))}.v-onion .top-img{opacity:var(--op,.5)}
.handle{position:absolute;top:0;bottom:0;left:var(--pos,50%);width:2px;margin-left:-1px;background:var(--accent);pointer-events:none}
.handle:after{content:"⇔";position:absolute;top:50%;left:50%;width:26px;height:26px;transform:translate(-50%,-50%);border-radius:50%;
background:var(--surface);border:2px solid var(--accent);color:var(--accent);font-size:13px;display:grid;place-items:center}
.stage-head{display:flex;justify-content:space-between;max-width:100%;margin:0 auto 6px}
.stage input[type=range]{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:ew-resize;z-index:2}
.stage:has(input[type=range]:focus-visible){outline:2px solid var(--accent);outline-offset:2px}
.stage:has(input[type=range]:focus-visible) .handle:after{background:var(--accent);color:var(--surface)}
.slider{display:flex;align-items:center;justify-content:center;gap:10px;margin:12px auto 0;font-size:.875rem;color:var(--muted)}
.slider input{width:min(320px,60%);accent-color:var(--accent)}
.v-diff img{display:block;border:1px solid var(--line);border-radius:6px}
.legend{display:flex;align-items:center;justify-content:center;gap:6px;margin:10px 0 0;font-size:.875rem;color:var(--muted)}
.legend i{width:10px;height:10px;border-radius:2px;background:var(--change);display:inline-block}
.marks{position:absolute;inset:0;pointer-events:none;z-index:1}
.rg{position:absolute;box-sizing:content-box;margin:-2px 0 0 -2px;min-width:6px;min-height:6px;border:2px solid var(--change);
border-radius:3px;box-shadow:0 0 0 1px rgba(255,255,255,.85),inset 0 0 0 1px rgba(255,255,255,.6)}
.rg b,.regions b{display:inline-block;min-width:18px;height:18px;padding:0 5px;border-radius:9px;background:var(--change);color:#fff;
font:700 11px/18px var(--sans);text-align:center}.rg b{position:absolute;top:-11px;left:-11px;box-shadow:0 0 0 2px #fff}
.m-marks:not(:checked)~.view .marks{display:none}
.toggle{font-size:.875rem;font-weight:550;color:var(--muted);cursor:pointer;user-select:none;padding:7px 10px;border-radius:999px;
border:1px solid var(--line)}.toggle:before{content:"○ "}
.m-marks:checked~.idiff-bar .toggle{color:var(--change-ink);border-color:var(--change);background:color-mix(in srgb,var(--change) 9%,transparent)}
.m-marks:checked~.idiff-bar .toggle:before{content:"● "}.m-marks:focus-visible~.idiff-bar .toggle{outline:2px solid var(--accent)}
.regions{flex:1 1 100%;display:flex;flex-wrap:wrap;gap:6px 14px;list-style:none;margin:0;padding:0;font:.8125rem/1.6 var(--mono);
color:var(--muted)}.regions li{display:flex;align-items:center;gap:6px}
pre.txt{margin:0;max-height:360px;overflow:auto;background:var(--surface-2);border:1px solid var(--line);border-radius:6px;
padding:12px 0;font:.875rem/1.7 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere}
pre.txt span{display:block;padding:0 10px}pre.txt .del{background:color-mix(in srgb,var(--failed) 14%,transparent)}
pre.txt .add{background:color-mix(in srgb,var(--ok) 16%,transparent)}.pair-body pre.txt{max-height:240px;font-size:.875rem}
.perf td,.perf th{white-space:nowrap}.perf td.num{text-align:right;font-variant-numeric:tabular-nums;font-family:var(--mono)}
.perf td.note{white-space:normal;max-width:36em}
.dots{display:block;width:220px;height:34px}.dots .b{fill:var(--muted)}.dots .h{fill:var(--cite)}
.dots line{stroke-width:2}.dots .bm{stroke:var(--muted)}.dots .hm{stroke:var(--cite)}.dots text{font:9px var(--mono);fill:var(--muted)}
.pair-body .num{font:650 1.3rem/1.3 var(--sans);font-variant-numeric:tabular-nums;margin:4px 0 0}
.pair-body .num small{font-size:.875rem;font-weight:400;color:var(--muted)}
.cases{display:flex;gap:1px;width:120px;max-width:100%;height:5px;margin-top:5px;background:var(--surface-3);border-radius:3px;overflow:hidden}
.cases span{display:block;height:100%}.cases .passed{background:var(--ok)}.cases .failed{background:var(--failed)}
.cases .skipped{background:var(--weak)}
/* Every player, including the standalone DEMO, must fit its card at intrinsic media sizes. */
video{display:block;width:100%;max-width:100%;height:auto;max-height:min(70vh,720px);object-fit:contain;
background:#000;border:1px solid var(--line-strong);border-radius:8px}
video:focus-visible{outline:3px solid var(--accent);outline-offset:4px}
video::cue{font-size:.9em;line-height:1.4;color:#fff;background:rgba(0,0,0,.8)}
video:fullscreen{width:100%;height:100%;max-width:none;max-height:none;border:0;border-radius:0}
video:-webkit-full-screen{width:100%;height:100%;max-width:none;max-height:none;border:0;border-radius:0}
figure{margin:0;min-width:0}figure img{display:block;width:100%;max-width:100%;height:auto;border:1px solid var(--line);
border-radius:8px;background:#000}figcaption{font-size:.875rem;color:var(--muted);overflow-wrap:anywhere;margin-top:8px}
.strip{display:flex;gap:10px;overflow-x:auto;padding:4px 0 8px}.strip figure{flex:0 0 150px}
.strip .cited img{outline:3px solid var(--cite);outline-offset:-3px}.tag{font-size:.8125rem;font-weight:600;color:var(--cite)}
.thumb{width:104px;border-radius:4px;border:1px solid var(--line)}
.players{display:flex;flex-wrap:wrap;gap:20px}.player{flex:1 1 320px;min-width:0;max-width:min(100%,640px);margin:12px 0}
.uc-demo,.use-case,.schema,.lineage{padding:24px;margin:20px 0}
.uc-demo h3,.use-case h3,.schema h3{font:700 1.125rem/1.6 var(--sans)}
.uc-demo>.note{max-width:76ch;margin:10px 0 16px}
.video-chapters{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr));gap:10px;margin:12px 0 0}
.video-chapters a{display:flex;align-items:baseline;gap:10px;padding:10px 12px;border:1px solid var(--line);
border-radius:8px;background:var(--surface-2);font-size:.9rem;line-height:1.6;min-width:0}
.video-chapters a:hover{background:var(--accent-soft);border-color:var(--accent);text-decoration:none}
.video-chapters b{flex:none;font:.8125rem/1.6 var(--mono)}.video-chapters span{min-width:0}
.media-meta{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 16px;margin:16px 0 0;padding-top:14px;
border-top:1px solid var(--line);font-size:.875rem;color:var(--muted)}.media-meta code{font-size:.8125rem}
.media-meta a{text-decoration:underline}.lineage h2{margin:0 0 12px}
.uc-flow{margin:12px 0}.flow{margin:12px 0}.flow figcaption{font-size:.85rem;margin-bottom:6px}
.flow-device-panel{min-width:0}.flow-device-panel+.flow-device-panel{margin-top:24px}
.flow-device-panel>h4{font-size:1rem;text-transform:none;letter-spacing:0}
.flow-scroll{overflow:auto;border:1px solid var(--line);border-radius:6px;background:var(--surface-2)}
.flow-scroll:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.sc-source{max-width:100%;margin:12px 0;padding:12px;border:1px solid var(--line);border-radius:6px;
background:var(--surface-2);font:.8125rem/1.65 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere}
""" + FLOW_SVG_CSS + """.flow-steps td,.flow-steps th{font-size:.875rem}
.flow-rules td{font-size:.875rem;vertical-align:top}.flow-rule-violated b,.flow-rule-still_violated b{color:var(--failed)}
.flow-rule-fixed b,.flow-rule-held b{color:var(--ok)}.flow-rule-untested b{color:var(--weak)}
.flow-changes li.added b{color:var(--ok)}.flow-changes li.removed b{color:var(--failed)}.flow-changes li.changed b{color:var(--weak)}
.flow-tools{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}.flow-tools .btn{min-height:44px}
.erd-svg{display:block;font:12px var(--mono)}.erd-table>rect{fill:var(--surface);stroke:var(--line-strong);stroke-width:1.5}
.erd-head{stroke:var(--line-strong)}.erd-name{fill:var(--fg);font:600 13px var(--sans)}.erd-col text{fill:var(--fg)}
.erd-tag{fill:var(--accent)!important;font-size:10px}.erd-type{fill:var(--muted)!important}
.erd-table.added>rect{stroke:var(--ok);stroke-width:3}.erd-table.removed>rect{stroke:var(--failed);stroke-width:3;stroke-dasharray:6 4}
.erd-table.changed>rect{stroke:var(--weak);stroke-width:2.5}.erd-badge{font:700 11px var(--mono)}
.erd-table.added .erd-badge{fill:var(--ok)}.erd-table.removed .erd-badge{fill:var(--failed)}.erd-table.changed .erd-badge{fill:var(--weak)}
.erd-col.added rect{fill:var(--ok);fill-opacity:.16}.erd-col.removed rect{fill:var(--failed);fill-opacity:.16}
.erd-col.changed rect{fill:var(--weak);fill-opacity:.18}.erd-col.removed text{text-decoration:line-through}
.erd-fk path{fill:none;stroke:var(--muted);stroke-width:1.5}.erd-fk.added path{stroke:var(--ok);stroke-width:2.4}
.erd-fk.removed path{stroke:var(--failed);stroke-width:2.4;stroke-dasharray:6 4}.erd-fk.changed path{stroke:var(--weak)}
.erd-mark{fill:none;stroke:var(--muted);stroke-width:1.4}
.uc-attempt{margin-top:20px}.uc-compare video{width:100%}.uc-movie{width:100%;max-width:960px}
.uc-checkpoints{display:grid;gap:16px;padding:0;list-style:none}.uc-checkpoint{border:1px solid var(--line);border-radius:8px;padding:18px;min-width:0}
.uc-values{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:12px}
.uc-values>div{min-width:0}
.uc-values pre{font:.875rem/1.7 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0;padding:12px;border-radius:6px;background:var(--surface-2)}
.chip,.nw{white-space:nowrap}code{white-space:normal;overflow-wrap:anywhere}code.cmd{white-space:pre-wrap;overflow-wrap:anywhere}
td:has(>.note)>a{text-decoration:underline}.obs>*{min-width:0}.meta,.crit p,.obs dd,li,figcaption,td{overflow-wrap:anywhere}tr.cited td{background:var(--mark)}
details{margin:0;border-bottom:1px solid var(--line);padding:10px 0}
summary{cursor:pointer;font-weight:650;font-size:.95rem;line-height:1.7;padding:4px 0}details[open]>summary{margin-bottom:12px}
summary::marker{color:var(--accent)}
.runs tr:not(.detail)>td{border-bottom:0}.runs tr.detail>td{padding:0 12px 8px;border-bottom:1px solid var(--line)}
.runs tbody tr:hover>td{background:none}.runs details{border:0;padding:0}
.runs details[open]{background:var(--surface-2);padding:8px 12px;border-radius:6px}
.runs summary{font-weight:550;font-size:.875rem;color:var(--fg)}
.copy{font:inherit;font-size:.8125rem;border:1px solid var(--line);background:var(--surface);color:var(--muted);
border-radius:4px;padding:3px 8px;cursor:pointer;margin-left:6px}.copy.done{color:var(--ok-ink);border-color:var(--ok)}.copy.fail{color:var(--failed-ink);border-color:var(--failed)}
.to-top{position:fixed;right:20px;bottom:20px;z-index:6;opacity:0;pointer-events:none;transition:opacity .2s}
.to-top.show{opacity:1;pointer-events:auto}
.lb{display:none}html:not(.js) .lb:target,.js .lb.is-open{display:flex;position:fixed;inset:0;z-index:30;background:rgba(1,4,9,.92);
flex-direction:column;align-items:center;justify-content:flex-start;padding:16px;overflow:auto}
.modal-open{overflow:hidden}
.lb img{flex:0 1 auto;min-height:0;max-width:100%;max-height:100%;object-fit:contain;background:#fff;border-radius:4px;margin-top:auto}
.lb a,.lb p{color:#fff;margin:8px 0 0}.lb>p{flex:none;max-width:100%;text-align:center}
.lb .note,.lb .lb-hint{color:#bbb}.lb .lb-hint{font-size:.8rem;margin-top:4px}
.lb>:last-child{margin-bottom:auto}
.lb-actions{display:flex;flex-wrap:wrap;justify-content:center;gap:8px}
.lb-actions a{display:inline-flex;align-items:center;justify-content:center;min-height:44px;min-width:44px;
margin:0;padding:8px 12px;border:1px solid #8b8b96;border-radius:8px;text-decoration:none;line-height:1.4}
.lb-actions a[href="#close"]{background:#fff;border-color:#fff;color:#26233a;font-weight:650}
.lb-actions a:hover{text-decoration:underline}.lb a:focus-visible{outline:3px solid #fff;outline-offset:3px}
.why-red td{background:var(--surface-2)}.why-red ul{margin:6px 0;padding-left:18px}
.why-msg{margin:8px 0;padding:10px 12px;background:var(--surface);border-left:3px solid var(--accent);font:.875rem/1.7 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere}
.why-warn{display:block;color:var(--weak-ink);font-size:.85rem}
.attention .move{display:block;margin-top:8px}.attention .next{display:block;margin:6px 0 0;padding:10px 12px;border-radius:6px;background:var(--accent-soft);font-size:.9rem}
.attention .next .cmd{display:block;margin-top:4px;font:.875rem/1.6 var(--mono);overflow-wrap:anywhere}.attention details.raw summary{font-size:.875rem;color:var(--muted);cursor:pointer}
.lineage ul{margin:6px 0;padding-left:18px}.lineage.changed,.lineage.gone{border-color:var(--weak)}
.attention .disagree{display:block;margin-top:4px;color:var(--failed-ink);font-size:.85rem}
footer{margin-top:48px;padding-top:16px;border-top:1px solid var(--line);overflow-wrap:anywhere;font-family:var(--mono);font-size:.8125rem}
@media screen and (max-width:1000px){.shell{display:block}.side{position:static;height:auto;border-right:0;border-bottom:1px solid var(--line);
padding:12px 16px}.side nav{flex-direction:row;flex-wrap:wrap}.side-label{flex-basis:100%;margin:12px 10px 4px}
.js .side nav{display:none}.mobile-jump{display:flex;gap:10px;align-items:center;font-size:.9rem}
.mobile-jump select{flex:1;max-width:100%}.side nav a{white-space:normal}}
@media screen and (max-width:720px){:root{--top:0px}.top{position:static;height:auto}
.top-in{height:auto;padding:12px 16px;flex-wrap:wrap;gap:12px}.brand{flex:1 1 100%}.brand-t b{white-space:normal}
.tools{width:100%;display:grid;grid-template-columns:repeat(auto-fit,minmax(76px,1fr))}.tools .btn{min-height:44px;white-space:nowrap;padding-inline:2px;font-size:.72rem}
main{padding-top:20px}.side{padding:8px}.side nav{gap:4px}.side nav a{min-height:44px}
.compare{grid-template-columns:1fr}.cmp-col.after{border-left:0;border-top:1px solid var(--line)}
.hero-main{gap:10px}.hero-icon{width:32px;height:32px;font-size:18px}
.brand-t span{display:none}.kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.kpi{padding:12px}
.lists{grid-template-columns:1fr}.pair-body{grid-template-columns:1fr}.obs dl{grid-template-columns:1fr}.obs dd+dt{margin-top:6px}
.crit,.uc-demo,.use-case,.schema,.lineage{padding:18px 16px}.uc-checkpoint{padding:14px}.cmp-col{padding:14px}
.toolbar .btn{min-height:44px}.toolbar input[type=search],.toolbar .search-field{flex-basis:100%}h2{margin-top:36px}
.report-links .btn{white-space:normal}.sort-field{align-items:stretch}.sort-field select{flex:1;max-width:100%}
.responsive-table,.responsive-table tbody{display:block;width:100%;min-width:0!important}
.responsive-table>thead{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.responsive-table>tbody>tr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));padding:12px;gap:0 12px;border-bottom:1px solid var(--line-strong)}
.responsive-table>tbody>tr:last-child{border-bottom:0}.responsive-table>tbody>tr>td{display:block;min-width:0;max-width:none;width:auto;
padding:10px 0;border-bottom:1px solid var(--line);text-align:left;white-space:normal;overflow-wrap:anywhere}
.responsive-table>tbody>tr>td::before{content:attr(data-label);display:block;color:var(--muted);font:.8125rem/1.5 var(--sans);margin-bottom:5px}
.responsive-table>tbody>tr>td:first-child,.responsive-table>tbody>tr>td.span-wide{grid-column:1/-1}
.responsive-table td .sub,.responsive-table td .why{min-width:0;max-width:none}
.responsive-table .nw{white-space:normal}.responsive-table td.lv{padding:10px;border-radius:6px;margin:4px 0}
.responsive-table .detail{padding-top:0}.responsive-table .detail>td{padding-top:0;border:0;grid-column:1/-1}
.responsive-table .detail>td::before{display:none}.runs>tbody>tr[id]{border-bottom:0}
.responsive-table .thumb{width:144px;max-width:100%}
}
@media (prefers-reduced-motion:reduce){*{transition:none!important;scroll-behavior:auto!important}}
@media print{
:root,:root[data-theme]{""" + LIGHT + """}
.doc-shelf,.mobile-jump,.sort-field,.view-memory,.return-link{display:none}
.modal-open{overflow:visible}
.top,.side,.toolbar,.to-top,.lb,.copy,video,.video-chapters,#demo-chapters,.video-hint,.idiff-bar .tabs,[data-empty],.filter-count,.skip-link,.report-links,.flow-tools{display:none!important}.shell{display:block}
body{background:#fff;color:var(--fg)}main{max-width:none;width:auto;padding:0}
.card,.hero,.attention,.lists>section,.crit,.pair,.wrap{box-shadow:none}
.crit,.obs,.pair,.hero,.compare,.attention{break-inside:auto;overflow:visible}h2,h3,h4{break-after:avoid}
tr,figure{break-inside:avoid}thead{display:table-header-group}
.wrap,.flow-scroll,.strip{overflow:visible}.wrap>table{min-width:0;table-layout:fixed}
.js table.sortable th .sort{display:none}.print-sort-label{display:inline}
.js table.sortable th:after{content:none!important}
table[data-table=criteria] th:first-child{width:40%}table[data-table=criteria] th:nth-child(2){width:16%}
.evidence-table th:nth-child(1){width:9%}.evidence-table th:nth-child(2){width:7%}
.evidence-table th:nth-child(3){width:6%}.evidence-table th:nth-child(4){width:7%}
.evidence-table th:nth-child(5){width:6%}.evidence-table th:nth-child(6){width:7%}
.evidence-table th:nth-child(7){width:5%}.evidence-table th:nth-child(8){width:18%}
.evidence-table th:nth-child(9){width:16%}.evidence-table th:nth-child(10){width:11%}.evidence-table th:nth-child(11){width:8%}
.runs th:nth-child(1){width:9%}.runs th:nth-child(2){width:9%}.runs th:nth-child(3){width:8%}
.runs th:nth-child(4){width:14%}.runs th:nth-child(5){width:6%}.runs th:nth-child(6){width:23%}
.runs th:nth-child(7){width:8%}.runs th:nth-child(8){width:9%}.runs th:nth-child(9){width:14%}
.digest{margin:0}.digest summary{display:none}
.flow-device-panel[hidden]{display:block!important}
th,td{padding:4px 6px;overflow-wrap:anywhere}thead th,.perf td,.perf th,.chip,.nw{white-space:normal}
.wrap td.note,td .sub,td .why{min-width:0;max-width:none}
pre.txt,.pair-body pre.txt{max-height:none;overflow:visible}
.strip{flex-wrap:wrap}.dots,.flow-svg,.erd-svg,.thumb{max-width:100%;height:auto}
.pair-head .stmt{white-space:normal;overflow:visible}.lists,.compare,.pair-body{grid-template-columns:1fr}
.cmp-col>.state{display:block;width:fit-content;break-after:avoid}
.cmp-col.after{border-left:0;border-top:1px solid var(--line)}
.idiff>.v-2up{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))}.idiff>.view:not(.v-2up){display:none!important}
details{display:block}details::details-content{content-visibility:visible}}
"""

# Both reports progressively enhance the same device panels. Without JavaScript all patterns remain
# visible; print CSS also reveals every panel without changing the reader's selected device.
FLOW_DEVICE_SCRIPT = """
(function(){
Array.prototype.forEach.call(document.querySelectorAll(".flow-devices"),function(group){
var buttons=Array.prototype.slice.call(group.querySelectorAll("[data-flow-device]")),
panels=Array.prototype.slice.call(group.querySelectorAll("[data-flow-device-panel]"));
if(!buttons.length)return;
function select(button){
var device=button.getAttribute("data-flow-device");
buttons.forEach(function(item){item.setAttribute("aria-pressed",String(item===button));});
panels.forEach(function(panel){panel.hidden=panel.getAttribute("data-flow-device-panel")!==device;});}
buttons.forEach(function(button,index){
button.addEventListener("click",function(){select(button);});
button.addEventListener("keydown",function(event){
var next=event.key==="ArrowRight"?(index+1)%buttons.length:event.key==="ArrowLeft"?
(index+buttons.length-1)%buttons.length:event.key==="Home"?0:event.key==="End"?buttons.length-1:null;
if(next===null)return;event.preventDefault();select(buttons[next]);buttons[next].focus();});});
select(buttons[0]);
function revealHash(){
var target;try{target=document.getElementById(decodeURIComponent(location.hash.slice(1)));}catch(error){return;}
var panel=target&&target.closest("[data-flow-device-panel]");if(!panel||!group.contains(panel))return;
var button=buttons.find(function(item){return item.getAttribute("aria-controls")===panel.id;});
if(button)select(button);}
window.addEventListener("hashchange",revealHash);revealHash();
});
})();
"""

# The page's only script. It reads labels from data-* attributes and record text from the DOM, so it
# never changes with the record and the Content-Security-Policy can allow exactly this text by hash.
SCRIPT = FLOW_DEVICE_SCRIPT + """
(function(){
var d=document,root=d.documentElement;root.classList.add("js");
function all(s,el){return Array.prototype.slice.call((el||d).querySelectorAll(s));}
function empty(k,none){var em=d.querySelector("[data-empty="+k+"]");if(em)em.textContent=none?"":em.getAttribute("data-label");}
function count(k,shown,total){var el=d.querySelector("[data-count="+k+"]");if(el)el.textContent=el.getAttribute("data-label").replace("{shown}",shown).replace("{total}",total);}
var live=d.querySelector("[data-live]");function say(text){if(live){live.textContent="";setTimeout(function(){live.textContent=text;},50);}}
function store(k,v){try{if(v===undefined)return localStorage.getItem(k);if(v===null)localStorage.removeItem(k);else localStorage.setItem(k,v);}catch(e){}return null;}
var themes=["auto","light","dark"],themeBtn=d.querySelector("[data-act=theme]"),theme=store("feature-verify-theme")||"auto";
if(themes.indexOf(theme)<0)theme="auto";
function applyTheme(){if(theme==="auto")root.removeAttribute("data-theme");else root.setAttribute("data-theme",theme);
if(themeBtn)themeBtn.textContent=themeBtn.getAttribute("data-label-"+theme);}
applyTheme();
// Open disclosures for both the toolbar and the browser's own print command, then restore them.
var printDetails=null;
window.addEventListener("beforeprint",function(){
if(printDetails!==null)return;
printDetails=all("details").map(function(el){var saved={el:el,open:el.open};el.open=true;return saved;});});
window.addEventListener("afterprint",function(){
if(printDetails===null)return;
printDetails.forEach(function(saved){saved.el.open=saved.open;});printDetails=null;});
var vf="all",rows=all("tr[data-cid]"),q=d.querySelector("[data-search=criteria]"),sorts={},viewReady=false;
var stamp=d.querySelector("meta[name='feature-verify-source']"),viewKey="feature-verify-view:"
+(location.pathname||location.href||"").split("#")[0]+":"+(stamp?stamp.getAttribute("content"):"");
function object(value){return value&&typeof value==="object"&&!Array.isArray(value)?value:{};}
function readView(){try{var value=object(JSON.parse(sessionStorage.getItem(viewKey)||"null"));return value.version===1?value:{};}catch(e){return {};}}
var savedView=readView();
function textValue(value){return typeof value==="string"&&value.length<=8192?value:"";}
function saveView(){if(!viewReady)return;var saved=false;
try{sessionStorage.setItem(viewKey,JSON.stringify({version:1,criteria:{query:q?q.value:"",verdict:vf,sort:sorts.criteria?sorts.criteria.value:""},
evidence:{query:ef.q?ef.q.value:"",kind:ef.kind?ef.kind.value:"",uncited:!!(ef.uncited&&ef.uncited.checked),
broken:!!(ef.broken&&ef.broken.checked),sort:sorts.evidence?sorts.evidence.value:""}}));saved=true;}catch(e){}
all("[data-view-memory]").forEach(function(el){el.hidden=!saved;});}
function filterCriteria(){var text=(q?q.value:"").trim().toLowerCase(),shown=0;
rows.forEach(function(r){var v=r.getAttribute("data-verdict"),ok=(vf==="all"||(vf==="issues"?(v!=="Verified"&&v!=="NotApplicable"):v===vf))
&&(!text||r.getAttribute("data-text").indexOf(text)>=0),card=d.getElementById(r.getAttribute("data-cid"));
r.classList.toggle("is-filtered",!ok);if(card)card.classList.toggle("is-filtered",!ok);
var nl=byId&&byId[r.getAttribute("data-cid")];if(nl)nl.classList.toggle("is-filtered",!ok);if(ok)shown++;});
empty("criteria",shown>0||!rows.length);count("criteria",shown,rows.length);
all("[data-vf]").forEach(function(b){var on=b.getAttribute("data-vf")===vf;if(b.tagName==="A"){if(on)b.setAttribute("aria-current","true");else b.removeAttribute("aria-current");}else b.setAttribute("aria-pressed",String(on));});saveView();}
function resetCriteria(){vf="all";if(q)q.value="";if(sorts.criteria)sorts.criteria.apply("");filterCriteria();}
if(q)q.addEventListener("input",filterCriteria);
var ef={};all("[data-ef]").forEach(function(x){ef[x.getAttribute("data-ef")]=x;x.addEventListener("input",filterEvidence);x.addEventListener("change",filterEvidence);});
function filterEvidence(){var k=ef.kind?ef.kind.value:"",text=ef.q?ef.q.value.trim().toLowerCase():"",shown=0,rs=all("tr[data-kind]");
rs.forEach(function(r){var ok=(!k||r.getAttribute("data-kind")===k)&&(!ef.uncited||!ef.uncited.checked||r.getAttribute("data-uncited")==="1")
&&(!ef.broken||!ef.broken.checked||r.getAttribute("data-broken")==="1")&&(!text||r.textContent.toLowerCase().indexOf(text)>=0);
r.classList.toggle("is-filtered",!ok);if(ok)shown++;});
empty("evidence",shown>0||!rs.length);count("evidence",shown,rs.length);saveView();}
function resetEvidence(){Object.keys(ef).forEach(function(k){if(k==="kind"||k==="q")ef[k].value="";else ef[k].checked=false;});
if(sorts.evidence)sorts.evidence.apply("");filterEvidence();}
function key(c){var s=c?c.getAttribute("data-sort"):null;if(s!==null&&s!==""&&!isNaN(s))return Number(s);return c?c.textContent.trim().toLowerCase():"";}
all("table.sortable").forEach(function(tb){var ths=all("thead th",tb),body=tb.tBodies[0];if(!body)return;
var original=all("tr",body),name=tb.getAttribute("data-table"),picker=name?d.querySelector("[data-sort-table="+name+"]"):null,
sort={value:"",apply:function(value,announce){
var match=typeof value==="string"&&value.match(/^(\\d+):(asc|desc)$/),index=match?Number(match[1]):-1;
if(index<0||index>=ths.length){value="";match=null;}
sort.value=value;ths.forEach(function(th){th.removeAttribute("aria-sort");});
var ordered=original.slice();if(match){var dir=match[2]==="asc"?1:-1;ths[index].setAttribute("aria-sort",dir===1?"ascending":"descending");
ordered.sort(function(a,b){var x=key(a.cells[index]),y=key(b.cells[index]);return (x<y?-1:x>y?1:0)*dir
||Number(a.getAttribute("data-record-order"))-Number(b.getAttribute("data-record-order"));});}
ordered.forEach(function(row){body.appendChild(row);});if(picker){picker.value=value;
if(announce){var option=all("option",picker).find(function(item){return item.getAttribute("value")===value;});if(option)say(option.textContent);}}
saveView();}};
original.forEach(function(row,index){row.setAttribute("data-record-order",String(index));});if(name)sorts[name]=sort;
ths.forEach(function(th,i){var btn=d.createElement("button"),printLabel=d.createElement("span");
printLabel.className="print-sort-label";printLabel.textContent=th.textContent;
btn.type="button";btn.className="sort";
while(th.firstChild)btn.appendChild(th.firstChild);th.appendChild(btn);th.appendChild(printLabel);
btn.addEventListener("click",function(){var order=th.getAttribute("aria-sort");sort.apply(order==="descending"?"":i+":"+(order==="ascending"?"desc":"asc"),true);});});
if(picker)picker.addEventListener("change",function(){sort.apply(picker.value,true);});});
// On narrow screens the native selector replaces the clipped header buttons.
// Keep table headers available to assistive technology without invisible tab stops.
if(window.matchMedia){var narrowTables=window.matchMedia("(max-width:720px)");
function syncSortFocus(){all("table.responsive-table th .sort").forEach(function(button){
if(narrowTables.matches)button.setAttribute("tabindex","-1");else button.removeAttribute("tabindex");});}
syncSortFocus();if(narrowTables.addEventListener)narrowTables.addEventListener("change",syncSortFocus);
else if(narrowTables.addListener)narrowTables.addListener(syncSortFocus);}
function restoreView(){var criteria=object(savedView.criteria),evidence=object(savedView.evidence);
if(q)q.value=textValue(criteria.query);
if(["all","issues","Verified","Partial","Failed","Unverified","NotApplicable"].indexOf(criteria.verdict)>=0)vf=criteria.verdict;
if(ef.q)ef.q.value=textValue(evidence.query);
if(ef.kind&&all("option",ef.kind).some(function(item){return item.getAttribute("value")===evidence.kind;}))ef.kind.value=evidence.kind;
if(ef.uncited)ef.uncited.checked=evidence.uncited===true;if(ef.broken)ef.broken.checked=evidence.broken===true;
if(sorts.criteria)sorts.criteria.apply(criteria.sort);if(sorts.evidence)sorts.evidence.apply(evidence.sort);}
d.addEventListener("input",function(e){var t=e.target,m=t.getAttribute&&t.getAttribute("data-mix"),v=t.closest&&t.closest(".view");
if(!m||!v)return;if(m==="swipe")v.style.setProperty("--pos",t.value+"%");else v.style.setProperty("--op",String(t.value/100));});
// Capture record order before restoring table sorts, so an opener index survives a reload.
var lbs=all(".lb"),pictureLinks=all("a[href^='#lb-']"),opener=null,modalBackground=null,modalReturn=null,closingReturn=null;
// Difference viewers are emitted beside comparisons. Move them outside the inert report shell.
lbs.forEach(function(box){if(box.parentElement!==d.body)d.body.appendChild(box);});
function syncModal(box){var opened=box&&box.classList.contains("lb");
// History API changes do not update CSS :target. Keep the visible dialog in step with focus.
lbs.forEach(function(item){item.classList.toggle("is-open",!!opened&&item===box);});
if(opened){if(modalBackground===null){modalBackground=all(".top,.shell,.to-top,.skip-link").map(function(el){var saved={el:el,inert:el.inert};el.inert=true;return saved;});}
root.classList.add("modal-open");(box.querySelector("a[href='#close']")||box).focus();}
else if(modalBackground!==null){modalBackground.forEach(function(saved){saved.el.inert=saved.inert;});modalBackground=null;
root.classList.remove("modal-open");var back=opener||d.querySelector("main");if(back)back.focus();opener=null;}}
function targetFor(hash){if(!hash||hash.charAt(0)!=="#")return null;try{return d.getElementById(decodeURIComponent(hash.slice(1)));}catch(e){return null;}}
function pictureState(){return {featureVerifyImage:1,source:viewKey,hash:modalReturn.hash,
x:modalReturn.x,y:modalReturn.y,opener:pictureLinks.indexOf(opener)};}
// Forward/reload can revisit an image after the live return state was cleared on close.
function restorePicture(){try{var saved=history.state;
if(!saved||saved.featureVerifyImage!==1||saved.source!==viewKey||typeof saved.hash!=="string"||saved.hash.length>8192
||(saved.hash!==""&&saved.hash.charAt(0)!=="#")||!Number.isFinite(saved.x)||!Number.isFinite(saved.y)
||!Number.isInteger(saved.opener)||saved.opener<0||saved.opener>=pictureLinks.length)return;
var target=targetFor(saved.hash);if(target&&target.classList.contains("lb"))return;
opener=pictureLinks[saved.opener];
modalReturn={hash:saved.hash,url:(location.href||"").split("#")[0]+saved.hash,x:saved.x,y:saved.y,pushed:true};
}catch(e){}}
function reveal(target){
if(target.closest(".crit.is-filtered"))resetCriteria();
if(target.closest("tr[data-kind].is-filtered"))resetEvidence();
for(var parent=target;parent;parent=parent.parentElement){if(parent.tagName==="DETAILS")parent.open=true;}
if(!target.matches("a[href],button,input,select,textarea,summary,[tabindex]"))target.setAttribute("tabindex","-1");
target.focus({preventScroll:true});target.scrollIntoView({block:"start"});}
function followHash(hash){
var returning=closingReturn||(modalReturn&&hash===modalReturn.hash?modalReturn:null);
if(returning&&hash===returning.hash){closingReturn=null;modalReturn=null;syncModal(null);window.scrollTo(returning.x,returning.y);return;}
var target=targetFor(hash);if(target&&target.classList.contains("lb")&&!modalReturn)restorePicture();syncModal(target);
if(!target||!target.classList.contains("lb"))modalReturn=null;
if(target&&!target.classList.contains("lb"))reveal(target);}
function show(id){
if(id==="close"&&modalReturn){var saved=modalReturn;closingReturn=saved;
if(saved.pushed&&typeof history!=="undefined"&&typeof history.back==="function"){history.back();return;}
if(typeof history!=="undefined"&&history.replaceState)history.replaceState(null,"",saved.url);else location.replace(saved.hash||"#close");
followHash(saved.hash);return;}
if(modalReturn&&modalReturn.pushed&&typeof history!=="undefined")history.replaceState(pictureState(),"","#"+id);
else location.replace("#"+id);followHash("#"+id);}
// The browser reports a new hash a moment later: following it again would take the focus back from the reader's next step.
var followed=null;
function go(hash){followed=location.hash===hash?null:hash;followHash(hash);}
function openPicture(link){opener=link;var hash=location.hash||"";
modalReturn={hash:hash,url:(location.href||"").split("#")[0]+hash,x:window.scrollX||0,y:window.scrollY||0,pushed:false};
var target=link.getAttribute("href");
try{if(typeof history!=="undefined"&&history.pushState){history.pushState(pictureState(),"",target);modalReturn.pushed=true;followHash(target);return;}}catch(e){}
show(target.slice(1));}
var jump=d.querySelector("[data-jump]"),jumpButton=d.querySelector("[data-act=jump]"),jumpPending=false;
if(jump)jump.addEventListener("change",function(){jumpPending=true;if(jumpButton)jumpButton.disabled=!targetFor("#"+jump.value);});
var pendingReviewSeek=null;
function seekReview(link,e){
if(e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
var player=d.getElementById(link.getAttribute("data-review-player")),value=link.getAttribute("data-review-start"),start=Number(value);
if(!player||player.tagName!=="VIDEO"||!value||!Number.isFinite(start)||start<0
||player.closest(".uc-attempt")!==link.closest(".uc-attempt")
||link.getAttribute("href")!==player.getAttribute("src")+"#t="+value)return;
if(pendingReviewSeek)pendingReviewSeek();
function apply(){if(!Number.isFinite(player.duration)||start>=player.duration)return false;
try{player.currentTime=start;}catch(err){return false;}
player.focus();player.scrollIntoView({block:"nearest"});return true;}
if(player.readyState>0){if(apply())e.preventDefault();return;}
function clear(){player.removeEventListener("loadedmetadata",ready);player.removeEventListener("error",failed);pendingReviewSeek=null;}
function ready(){clear();if(!apply())location.href=link.href;}
function failed(){clear();location.href=link.href;}
pendingReviewSeek=clear;player.addEventListener("loadedmetadata",ready);player.addEventListener("error",failed);
e.preventDefault();player.load();}
d.addEventListener("click",function(e){var t=e.target;if(!t.closest)return;
if(e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
var chapter=t.closest("a[data-review-player]");if(chapter){seekReview(chapter,e);return;}
var lb=t.closest("a[href^='#lb-']");if(lb){e.preventDefault();openPicture(lb);return;}
if(t.closest("a[href='#close']")||(t.classList&&t.classList.contains("lb"))){e.preventDefault();show("close");return;}
var f=t.closest("[data-vf]");if(f){var want=f.getAttribute("data-vf");vf=(f.tagName==="A"&&vf===want)?"all":want;if(q&&f.tagName==="A")q.value="";filterCriteria();}
var anchor=t.closest("a[href^='#']");if(anchor)go(anchor.getAttribute("href"));
var c=t.closest("[data-copy]");if(c){var flash=function(key,cls){var old=c.getAttribute("data-label")||c.textContent;c.setAttribute("data-label",old);
c.textContent=c.getAttribute(key);c.classList.add(cls);say(c.textContent);setTimeout(function(){c.textContent=old;c.classList.remove(cls);},1500);};
if(!navigator.clipboard)flash("data-fail","fail");else navigator.clipboard.writeText(c.getAttribute("data-copy")).then(function(){flash("data-done","done");},function(){flash("data-fail","fail");});}
var b=t.closest("[data-act]");if(!b)return;var a=b.getAttribute("data-act");
if(a==="theme"){theme=themes[(themes.indexOf(theme)+1)%3];store("feature-verify-theme",theme==="auto"?null:theme);applyTheme();}
else if(a==="jump"&&jump){var hash="#"+jump.value;if(targetFor(hash)){jumpPending=false;go(hash);location.hash=hash;}}
else if(a==="expand"||a==="collapse")all("details").forEach(function(x){x.open=a==="expand";});
else if(a==="reset-criteria"){resetCriteria();if(q)q.focus();}
else if(a==="reset-evidence"){resetEvidence();if(ef.q)ef.q.focus();}
else if(a==="print")window.print();else if(a==="top")window.scrollTo(0,0);});
d.addEventListener("keydown",function(e){var cur=d.querySelector(".lb.is-open");
if(cur){if(e.key==="Escape"){e.preventDefault();show("close");}else if(e.key==="ArrowRight"||e.key==="ArrowLeft"){e.preventDefault();
var i=lbs.indexOf(cur)+(e.key==="ArrowRight"?1:-1);show(lbs[(i+lbs.length)%lbs.length].id);}
else if(e.key==="Tab"){var f=all("a[href]",cur),k=f.indexOf(d.activeElement);if(f.length){e.preventDefault();
f[e.shiftKey?(k<=0?f.length-1:k-1):(k<0||k===f.length-1?0:k+1)].focus();}}}});
var topBtn=d.querySelector("[data-act=top]");if(topBtn){function topVisible(){var visible=window.scrollY>600;topBtn.hidden=!visible;topBtn.classList.toggle("show",visible);}
window.addEventListener("scroll",topVisible,{passive:true});topVisible();}
var links=all("nav a"),byId={};links.forEach(function(l){byId[l.getAttribute("href").slice(1)]=l;});
function spy(){var line=window.innerHeight*.3,best={};links.forEach(function(l){var el=d.getElementById(l.getAttribute("href").slice(1));
if(!el||!el.offsetParent)return;var r=el.getBoundingClientRect(),g=l.classList.contains("cl")?"c":"s";if(r.top>line||(g==="c"&&r.bottom<line))return;
if(!best[g]||r.top>best[g].top)best[g]={top:r.top,link:l};});links.forEach(function(l){l.removeAttribute("aria-current");});
Object.keys(best).forEach(function(g){best[g].link.setAttribute("aria-current","true");});
var current=best.c||best.s;if(jump&&current&&!jumpPending&&d.activeElement!==jump&&d.activeElement!==jumpButton){
jump.value=current.link.getAttribute("href").slice(1);if(jumpButton)jumpButton.disabled=false;}}
var spying=false;window.addEventListener("scroll",function(){if(!spying){spying=true;requestAnimationFrame(function(){spying=false;spy();});}},{passive:true});spy();
restoreView();filterCriteria();filterEvidence();viewReady=true;saveView();
window.addEventListener("hashchange",function(){var done=followed;followed=null;if(location.hash!==done)followHash(location.hash);});followHash(location.hash);
})();
"""
SCRIPT_HASH = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()

# Reuse the dashboard's diagram styles, with a fixed light theme and a page layout
# that keeps the full step tables readable when a large diagram is scaled down.
FLOW_REPORT_CSS = CSS + """
:root{--top:0px}body{background:var(--bg)}
.flow-report main{max-width:1400px;margin:0 auto;padding:32px}
.flow-report h1{margin:0}.flow-report .use-case{margin:28px 0}
.flow-source{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 16px;margin:0 0 16px;padding:18px 20px;border-bottom:1px solid var(--line)}
.flow-source dt{font-weight:600;color:var(--muted)}.flow-source dd{margin:0;overflow-wrap:anywhere}
.flow-contents{display:flex;flex-wrap:wrap;gap:8px 20px;padding-left:20px}
.flow-report .flow-steps td{vertical-align:top}.flow-report footer{margin-top:24px}
@media screen and (max-width:720px){.flow-report main{padding:16px}.flow-source{grid-template-columns:1fr}}
@media print{
@page{size:A4 landscape;margin:12mm}
.flow-report main{padding:0;max-width:none}.flow-report .use-case{border:0;padding:0;margin:16px 0;box-shadow:none}
.flow-report{background:#fff}.flow-source{padding:8px 0}
.flow-report .flow-tools,.flow-print-note,.flow-contents{display:none!important}
.flow-report .flow{break-inside:auto}.flow-report .flow-scroll{break-inside:avoid;overflow:visible}
.flow-report .flow-svg{width:100%;max-width:100%;height:auto;max-height:160mm}
.flow-report .wrap{overflow:visible}.flow-report table{min-width:0;width:100%;table-layout:fixed}
.flow-report th,.flow-report td{white-space:normal;overflow-wrap:anywhere}
.flow-report thead{display:table-header-group}.flow-report tr{break-inside:avoid}
.flow-report{print-color-adjust:exact;-webkit-print-color-adjust:exact}
}
"""

# A saved diagram carries its own light palette and heading, and its root fills the window so that a browser
# shows the whole drawing at once. Width and height stay as the natural size for image editors.
FLOW_SAVED_CSS = ":root{" + LIGHT + ";" + FONTS + ";width:100vw;height:100vh}" + FLOW_SVG_CSS

FLOW_REPORT_SCRIPT = FLOW_DEVICE_SCRIPT + """
(function(){
var d=document,saved=null,NS="http://www.w3.org/2000/svg",HEADER=36,STYLE=""" + json.dumps(FLOW_SAVED_CSS) + """;d.documentElement.classList.add("js");
function part(name,attrs,text){
var el=d.createElementNS(NS,name);Object.keys(attrs).forEach(function(k){el.setAttribute(k,attrs[k]);});
if(text)el.textContent=text;return el;}
function saveDiagram(button){
var source=button.closest("figure").querySelector("svg.flow-svg"),copy=source.cloneNode(true),
box=source.getAttribute("viewBox").split(" ").map(Number),title=copy.querySelector("title").textContent,
width=Math.max(box[2],title.length*14+28),height=box[3]+HEADER,after=copy.querySelector("defs").nextSibling;
copy.setAttribute("viewBox","0 "+(-HEADER)+" "+width+" "+height);copy.setAttribute("width",width);copy.setAttribute("height",height);
[part("style",{},STYLE),part("rect",{x:0,y:-HEADER,width:width,height:height,style:"fill:var(--surface)"}),
part("text",{"class":"flow-title",x:14,y:-12,style:"font-size:14px"},title)].forEach(function(el){copy.insertBefore(el,after);});
var url=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(copy)],{type:"image/svg+xml;charset=utf-8"})),link=d.createElement("a");
link.href=url;link.download=button.getAttribute("data-flow-save");d.body.appendChild(link);link.click();link.remove();
setTimeout(function(){URL.revokeObjectURL(url);},60000);}
Array.prototype.forEach.call(d.querySelectorAll("[data-flow-save]"),function(button){
button.addEventListener("click",function(){saveDiagram(button);});});
window.addEventListener("beforeprint",function(){
if(saved!==null)return;
saved=Array.prototype.map.call(d.querySelectorAll("details"),function(el){var item={el:el,open:el.open};el.open=true;return item;});});
window.addEventListener("afterprint",function(){
if(saved===null)return;
saved.forEach(function(item){item.el.open=item.open;});saved=null;});
var button=d.querySelector("[data-act=print]");if(button)button.addEventListener("click",function(){window.print();});
// Wait for embedded screenshots to finish loading before opening the print dialog.
if(location.hash==="#print")window.addEventListener("load",function(){window.print();},{once:true});
})();
"""
FLOW_REPORT_SCRIPT_HASH = base64.b64encode(hashlib.sha256(FLOW_REPORT_SCRIPT.encode()).digest()).decode()
MAX_FLOW_IMAGE_BYTES = 8 * 1024 * 1024
MAX_FLOW_EMBED_BYTES = 32 * 1024 * 1024  # encoded URLs emitted, including repeated images


def counted(t, key, n):
    """t[key] with {n} filled in. An English entry that counts is a (one, many) pair, so 1 reads singular."""
    text = t[key]
    return (text[n != 1] if isinstance(text, tuple) else text).format(n=n)


def esc(value):
    return html.escape(str(value), quote=True)


def chip(status):
    return f'<span class="chip {esc(status)}">{esc(status)}</span>'


def href(art):
    from validation import artifact_path
    return esc(quote(artifact_path(art["path"]).as_posix(), safe="/"))


def link(art, label):
    return f'<a href="{href(art)}">{esc(label)}</a>' if art else esc(label)


def copy_button(value, t):
    return (f'<button type="button" class="copy js-only" data-copy="{esc(value)}" data-done="{esc(t["copied"])}" '
            f'data-fail="{esc(t["copy_failed"])}">'
            f'{esc(t["copy"])}</button>')


def human_bytes(count):
    if count < 1024:
        return f"{count} B"
    return f"{count / 1024:.1f} KB" if count < 1024 * 1024 else f"{count / 1024 / 1024:.1f} MB"


def media_time(seconds):
    """Round-trip decimal seconds: media fragments accept neither exponents nor rounded times."""
    value = format(Decimal(str(seconds)), "f")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return "0" if value == "-0" else value


def when(art, t):
    if art.get("sheet"):
        return t["sheet"]
    if "at_s" not in art:
        return ""
    return f't={media_time(art["at_s"])}s' + (f' ({t["estimated"]})' if art.get("at_s_estimated") else "")


def producers(entries, t):
    """The test cases that attached a file (vrecord.produced_by), each with its status in that run."""
    return "".join(f'<br><span class="note from-test">{esc(t["from_test"])}: <code>{esc(e["test"])}</code> '
                   f'{chip(e["status"])} <span class="nw">{esc(e["run"])}</span></span>' for e in entries)


def media(art, t=None, video=None, compact=False, produced=None):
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
    if produced and not compact and produced.get(art["id"]):
        caption += producers(produced[art["id"]], t)
    moment = when(art, t)
    if moment and video and "at_s" in art:
        caption += f'<br><a href="{href(video)}#t={media_time(art["at_s"])}">▶ {esc(moment)}</a>'
    elif moment:
        caption += f"<br>{esc(moment)}"
    if art["kind"] == "video":
        body = f'<video controls preload="metadata" src="{src}"></video>'
    else:
        body = (f'<a href="#lb-{esc(art["id"])}"><img loading="lazy" src="{src}" '
                f'alt="{esc(art["id"])} {esc(art["kind"])} {esc(moment)}"></a>')
    return f"<figure>{body}<figcaption>{caption}</figcaption></figure>"


def lightbox(art, t, position):
    return (f'<div class="lb" id="lb-{esc(art["id"])}" role="dialog" aria-modal="true" aria-label="{esc(art["id"])}"><img src="{href(art)}" alt="{esc(art["id"])}">'
            f'<p>{esc(art["id"])} {esc(when(art, t))} <span class="note">{position}</span></p>'
            f'<p class="lb-actions"><a href="{href(art)}">{esc(t["open"])}</a><a href="#close">{esc(t["close"])}</a></p>'
            f'<p class="lb-hint js-only">{esc(t["lb_hint"])}</p></div>')


def render(out, lang=None, markdown=False):
    with locked(out):
        render_locked(Path(out), lang, markdown)


def citations(record):
    """Artifact and test citations per criterion, for the evidence index and the run tables."""
    arts, tests = {}, {}
    for c in record["criteria"]:
        for obs in c.get("observations", []):
            arts.setdefault(obs["artifact"], []).append(c["id"])
        for check in c.get("checks", []):
            if "test" in check:
                tests.setdefault((check["run"], check["test"]), []).append(c["id"])
    plans = {plan["id"]: plan for plan in record.get("use_cases", [])}
    for run in record["runs"]:
        plan = plans.get(run.get("scenario", {}).get("use_case"))
        if not plan:
            continue
        for checkpoint in plan["checkpoints"]:
            tests.setdefault((run["id"], checkpoint["test"]), []).append(plan["id"])
        for checkpoint in run.get("scenario", {}).get("manifest", {}).get("checkpoints", []):
            for aid in [*checkpoint.get("evidence", []), checkpoint.get("video", {}).get("artifact")]:
                if aid:
                    arts.setdefault(aid, []).append(plan["id"])
    for artifact in record["artifacts"]:
        if artifact.get("use_case") in plans and artifact["kind"] in ("review_video", "before_after_video"):
            arts.setdefault(artifact["id"], []).append(artifact["use_case"])
        if artifact["kind"] == "demo_video":
            arts.setdefault(artifact["id"], []).extend(c["use_case"] for c in artifact["chapters"] if c["use_case"] in plans)
    return arts, tests


TEXT_LINES = 200
TEXT_BYTES = 256 * 1024


def preview_json(raw):
    """Indent ordinary JSON only when doing so preserves every key and numeric value, within the
    preview's byte budget. Other output stays as written rather than losing evidence to decoding."""
    try:
        value = parse_json(raw)
        chunks, size = [], 0
        for chunk in json.JSONEncoder(indent=2, sort_keys=True, ensure_ascii=False).iterencode(value):
            size += len(chunk.encode("utf-8", "backslashreplace"))
            if size > TEXT_BYTES:
                return raw
            chunks.append(chunk)
        formatted = "".join(chunks)
        # Comparing floats after decoding twice would miss precision loss and underflow in both.
        # Decimal reads the source and rendered number spellings without rounding them to floats.
        def integer(token):
            # Python integers lose this sign, while JSON consumers such as JavaScript preserve it.
            # Decimal equality alone also treats signed zeros as equal.
            if token == "-0":
                raise ValueError("integer negative zero would lose its sign")
            return Decimal(token)
        exact = {"parse_float": Decimal, "parse_int": integer}
        if json.loads(raw, **exact) == json.loads(formatted, **exact):
            return formatted
    except (ValueError, RecursionError, InvalidOperation):
        pass
    return raw


def read_texts(out, record, broken):
    """The text of every intact file an output observation cites, JSON indented with sorted keys so
    a before and an after compare line by line. Read a bounded prefix and retain its truncation state;
    the evidence and its full-text link keep all captured bytes."""
    cited = {o["artifact"] for c in record["criteria"] for o in c.get("observations", []) if o["level"] == "output"}
    from validation import artifact_path
    texts = {}
    for art in record["artifacts"]:
        if art["id"] not in cited or art["id"] in broken or art["kind"] not in ("output", "log"):
            continue
        with (out / artifact_path(art["path"])).open("rb") as source:
            data = source.read(TEXT_BYTES + 1)
        truncated = len(data) > TEXT_BYTES
        raw = data[:TEXT_BYTES].decode("utf-8", "replace")
        if not truncated:
            raw = preview_json(raw)
        texts[art["id"]] = {"lines": raw.splitlines(), "truncated": truncated}
    return texts


def text_pane(lines, marks, t, limit=TEXT_LINES, truncated=False):
    """A text file as lines, those that differ from the other side marked (del before, add after)."""
    shown = "".join(f'<span class="{marks.get(i, "")}">{esc(line) or " "}</span>' for i, line in enumerate(lines[:limit]))
    more = (f'<span class="note">… {esc(counted(t, "truncated", len(lines) - limit))}</span>'
            if len(lines) > limit else "")
    if truncated:
        more += f'<span class="note">… {esc(t["truncated_bytes"].format(n=TEXT_BYTES // 1024))}</span>'
    return f'<pre class="txt">{shown}{more}</pre>'


def diff_marks(before, after):
    """Line marks for a before and an after text: removed or replaced lines before, added ones after."""
    marks = ({}, {})
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag in ("replace", "delete"):
            marks[0].update(dict.fromkeys(range(i1, i2), "del"))
        if tag in ("replace", "insert"):
            marks[1].update(dict.fromkeys(range(j1, j2), "add"))
    return marks


def output_panes(items, texts, t, limit=TEXT_LINES):
    """Each output observation's text by (state, artifact); the first before and the first after
    are marked against each other within the displayed prefix. Hidden repeated lines must not make
    the quadratic sequence comparison stall the report."""
    first = {}
    for obs, _ in items:
        if obs["artifact"] in texts:
            first.setdefault(obs.get("state", "after"), obs["artifact"])
    marks = (diff_marks(texts[first["before"]]["lines"][:limit], texts[first["after"]]["lines"][:limit])
             if {"before", "after"} <= set(first)
             else ({}, {}))
    return {(obs.get("state", "after"), obs["artifact"]):
            text_pane(texts[obs["artifact"]]["lines"],
                      marks[0 if obs.get("state", "after") == "before" else 1]
                      if first.get(obs.get("state", "after")) == obs["artifact"] else {}, t, limit,
                      truncated=texts[obs["artifact"]]["truncated"])
            for obs, _ in items if obs["artifact"] in texts}


def metric_value(name, value):
    if value is None:
        return "—"
    if name == "peak_rss_bytes":
        return human_bytes(int(value))
    return f"{value:.4g} s" if name in ("wall_s", "cpu_s") else f"{value:.4g}"


def dot_strip(detail):
    """Every base and head sample of one metric on a shared scale, medians as ticks: the spread
    the verdict weighed, without a script."""
    values = [v for v in detail["base"] + detail["head"] if v is not None]
    if not values:
        return ""
    low, high = min(values), max(values)
    span = high - low
    # A span can overflow, or round to zero when distinct large integers and floats mix.
    # Only these cases need exact differences; the final position always lies within [0, 1].
    exact = high > low and (not finite_number(span) or span == 0)
    if exact:
        low, high = Fraction(low), Fraction(high)
        span = high - low
    def x(v):
        if high <= low:
            return 110
        position = ((Fraction(v) - low) / span if exact else (v - low) / span)
        return 8 + 204 * float(position)
    rows = []
    for key, y, cls in (("base", 10, "b"), ("head", 26, "h")):
        rows += [f'<circle class="{cls}" cx="{x(v):.1f}" cy="{y}" r="2.5"/>' for v in detail[key] if v is not None]
        mid = detail.get(f"{key}_median")
        if mid is not None:
            rows.append(f'<line class="{cls}m" x1="{x(mid):.1f}" x2="{x(mid):.1f}" y1="{y - 6}" y2="{y + 6}"/>')
    return (f'<svg class="dots" viewBox="0 0 220 34" role="img" aria-label="{esc(detail["metric"])}: base '
            f'{len(detail["base"])}, head {len(detail["head"])} samples">{"".join(rows)}</svg>')


def change_percent(value):
    """A signed change for both the overview and detail table, without overflowing its percent."""
    if value is None:
        return "—"
    return (f"{value:+.1%}" if finite_number(value * 100)
            else ("+" if value >= 0 else "") + percent(value))


def perf_table(details, t):
    rows = []
    for d in details:
        budget = (("−" if d["direction"] == "higher" else "+") + percent(d["max_regression"])
                  + (f' · {t["limit"]} {metric_value(d["metric"], d["limit"])}' if d.get("limit") is not None else ""))
        change = change_percent(d.get("change"))
        rows.append(f'<tr><td><code>{esc(d["metric"])}</code></td>'
                    f'<td class="num">{esc(metric_value(d["metric"], d.get("base_median")))}</td>'
                    f'<td class="num">{esc(metric_value(d["metric"], d.get("head_median")))}</td>'
                    f'<td class="num">{esc(change)}</td><td class="num">{esc(budget)}</td>'
                    f'<td>{dot_strip(d)}</td><td>{chip(d["status"])}</td><td class="note">{esc(d["note"])}</td></tr>')
    return (f'<div class="wrap"><table class="perf"><thead><tr><th>{esc(t["metric"])}</th>'
            f'<th>{esc(t["before"])} {esc(t["median"])}</th><th>{esc(t["after"])} {esc(t["median"])}</th>'
            f'<th>{esc(t["change"])}</th><th>{esc(t["budget"])}</th><th>{esc(t["samples"])}</th>'
            f'<th>{esc(t["status"])}</th><th>{esc(t["reason"])}</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def criterion_section(c, result, arts, broken, t, run_ids=(), texts=None, tracks=None, captions_lang="ja", assessor="",
                      produced=None):
    # The headline is the verdict the report counts (a more cautious declaration wins); the alert
    # below says when the evidence alone would give another.
    parts = [f'<section class="crit v-{esc(result["effective"])}" id="{esc(c["id"])}"><div class="crit-head">'
             f'<h3>{esc(c["id"])} {chip(result["effective"])}</h3>'
             f'</div><p class="statement">{esc(c.get("statement", ""))}</p>']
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
    tests = [i for i, check in enumerate(c.get("checks", [])) if check["level"] in AUTOMATED_LEVELS]
    if tests:
        parts.append(f'<h4>{esc(t["checks"])}</h4><div class="wrap"><table><thead><tr><th>{esc(t["test"])}</th>'
                     f'<th>{esc(t["level"])}</th><th>{esc(t["run"])}</th><th>{esc(t["before_result"])}</th>'
                     f'<th>{esc(t["after_result"])}</th><th>{esc(t["reason"])}</th></tr></thead><tbody>')
        counters = result.get("counter") or [[] for _ in c.get("checks", [])]
        for check, (status, note), shown, before, counter in ((c["checks"][i], result["checks"][i], result["falsified"][i],
                                                                result["before"][i], counters[i]) for i in tests):
            # A proof check is "falsified" once a usable counterexample shows it failing, even
            # while an unstable head run keeps it from ok.
            tag = t["proof"] if shown else t["proof_needed"]
            proof = f' <span class="note">· {esc(tag)}</span>' if check.get("proof") else ""
            parts.append(f'<tr><td><code>{esc(check["test"])}</code>{proof}</td><td>{esc(check["level"])}</td>'
                         f'<td>{run_link(check["run"], run_ids)}</td>'
                         f'<td>{" ".join(f"{run_link(rid, run_ids)} {chip(st)}" for rid, st in before) or esc(t["none"])}</td>'
                         f'<td>{chip(status)}</td><td class="note">{esc(note)}</td></tr>')
            if check.get("proof"):
                parts.append(why_red(counter, arts, broken, t))
        parts.append("</tbody></table></div>")
    for check, (status, note), details in zip(c.get("checks", []), result["checks"], result["perf"]):
        if check["level"] != PERF_LEVEL:
            continue
        parts.append(f'<h4>{esc(t["perf"])} · {run_link(check["run"], run_ids)} {chip(status)}</h4>')
        # A metric whose regression one machine's runs prove compares only those; its note names them.
        runs = [list(dict.fromkeys(r for d in details for r in d[key])) for key in ("base_runs", "head_runs")]
        if details:
            parts.append(f'<p class="note">{esc(t["before_result"])}: '
                         + " ".join(run_link(r, run_ids) for r in runs[0]) + f' · {esc(t["after_result"])}: '
                         + " ".join(run_link(r, run_ids) for r in runs[1]) + "</p>" + perf_table(details, t))
        else:
            parts.append(f'<p class="note">{esc(note)}</p>')
    if by_level(c, result):
        parts.append(f'<h4>{esc(t["observations"])}</h4>')
    videos = []
    cited_here = {check["test"] for check in c.get("checks", []) if check["level"] in AUTOMATED_LEVELS}
    # Each level's before pictures sit beside its after pictures, so the change reads at a glance.
    for level, pairs in by_level(c, result):
        panes = output_panes(pairs, texts or {}, t) if level == "output" else {}
        status, note = result["levels"].get(level, ("missing", ""))
        parts.append(f'<div class="compare"><div class="cmp-head"><strong>{esc(level)}</strong> {chip(status)}'
                     f'<span class="note">{esc(note)}</span></div>')
        for state in STATES:
            cards = [observation_card(obs, st, nt, arts, broken, videos, t,
                                      panes.get((obs.get("state", "after"), obs["artifact"])), assessor,
                                      produced, cited_here)
                     for obs, (st, nt) in pairs if obs.get("state", "after") == state]
            parts.append(f'<div class="cmp-col {state}"><span class="state {state}">{esc(t[state])}</span>'
                         + ("".join(cards) or f'<p class="cmp-none">{esc(t["no_capture"])}</p>') + "</div>")
        parts.append("</div>")
    cited = {obs["artifact"] for obs in c.get("observations", [])}
    for video_id in videos:
        parts.append(filmstrip(arts[video_id], arts, broken, cited, t,
                               (tracks or {}).get(video_id, ("", None, False)), captions_lang))
    parts.append(f'<p class="return-link"><a href="#criteria">↑ {esc(t["back_criteria"])}</a></p></section>')
    return "".join(parts)


def why_red(counter, arts, broken, t):
    """A proof check's counterexamples, each with the status and message its JUnit recorded, so a
    reader can judge whether the test failed for the right cause. Display only: no level changes."""
    if not counter:
        return f'<tr class="why-red"><td colspan="6"><span class="note">{esc(t["why_red_none"])}</span></td></tr>'
    items = []
    for entry in counter:
        diff = arts.get(entry.get("mutation")) if entry.get("mutation") not in broken else None
        flags = []
        if entry["status"] == "error":
            flags.append(f'<span class="why-warn">{esc(t["why_error"])}</span>')
        if entry.get("tampered"):
            flags.append(f'<span class="why-warn">{esc(t["why_tampered"])}</span>')
        message = (f'<pre class="why-msg">{esc(entry["message"])}</pre>' if entry.get("message")
                   else f'<span class="note">{esc(t["why_no_message"])}</span>')
        items.append(f'<li><code>{esc(entry["run"])}</code> {esc(entry["label"])} {chip(entry["status"])}'
                     + (f' · {link(diff, "mutation.diff")}' if entry.get("mutation") else "")
                     + message + "".join(flags) + "</li>")
    return (f'<tr class="why-red"><td colspan="6"><details><summary>{esc(t["why_red"])} '
            f'<span class="count">{len(counter)}</span></summary><ul>{"".join(items)}</ul>'
            f'<p class="note">{esc(t["why_note"])}</p></details></td></tr>')


STATES = ("before", "after")


def by_level(c, result):
    """The criterion's observations with their results, grouped by level in LEVELS order. Every
    observed level it requires has a group, an empty one included: a pair with nothing cited is
    the gap the comparison exists to show (a NotApplicable criterion requires nothing)."""
    groups = ({} if result["computed"] == "NotApplicable" else
              {level: [] for level in c.get("levels", []) if level in OBSERVED_LEVELS})
    for obs, outcome in zip(c.get("observations", []), result["observations"]):
        groups.setdefault(obs["level"], []).append((obs, outcome))
    return sorted(groups.items(), key=lambda item: LEVELS.index(item[0]))


def reviewer_kind(obs, assessor):
    """Who reviewed an observation, as far as the record can tell: "self" when it names no one or the
    assessor, "other" when it declares someone else, "unknown" when no assessor was recorded to compare
    with. Both names are declared text, so this is shown and counted, never part of a verdict."""
    reviewer, assessor = (obs.get("reviewer") or "").strip(), (assessor or "").strip()
    if not reviewer or reviewer == assessor:
        return "self"
    return "other" if assessor else "unknown"


def disagreements(c, assessor, t):
    """Pictures two reviewers judged differently (one match, one mismatch) for the same level and state:
    shown for a human to settle, never resolved by counting reviewers."""
    groups = {}
    for obs in c.get("observations", []):
        groups.setdefault((obs["artifact"], obs["level"], obs.get("state", "after")), []).append(obs)
    lines = []
    for (art, level, state), seen in groups.items():
        if len({o["matches"] for o in seen}) < 2:
            continue
        views = " · ".join(
            f'{t["rv_self"] if reviewer_kind(o, assessor) == "self" else (o.get("reviewer") or "").strip()}: '
            f'{t["matches"] if o["matches"] else t["mismatch"]}' for o in seen)
        lines.append(f'<span class="disagree">{esc(t["disagree"].format(art=art, level=level, state=t[state]))} — {esc(views)}</span>')
    return "".join(lines)


def observation_card(obs, status, note, arts, broken, videos, t, pane=None, assessor="", produced=None, cited_tests=()):
    """One cited picture (or, for output, text) above what was expected and seen in it; its level and
    state are the column's."""
    reviewer = reviewer_kind(obs, assessor)
    art = arts.get(obs["artifact"])
    source = arts.get(art.get("derived_from", "")) if art else None
    source = source if source and source["kind"] == "video" and source["id"] not in broken else None
    # Only images have a preview and a viewer; anything else cited is a plain link.
    if pane:
        figure = (f'<figure>{pane}<figcaption>{link(art, art["id"])} · {esc(art["kind"])} · '
                  f'sha256:{esc(art["sha256"][:12])}</figcaption></figure>')
    elif art and art["id"] not in broken and art["kind"] in IMAGE_KINDS:
        figure = media(art, t, source, produced=produced)
    else:
        usable = art if art and art["id"] not in broken else None
        figure = f'<p class="note">{link(usable, obs["artifact"])}</p>'
    if source and source["id"] not in videos:
        videos.append(source["id"])
    verdict = t["matches"] if obs["matches"] else t["mismatch"]
    state = obs.get("state", "after")
    entries = (produced or {}).get(obs["artifact"], []) if art else []
    if entries and not any(sel in cited_tests for e in entries for sel in e["selectors"]):
        # A picture another test took may still show the behaviour, but a reader should know.
        figure += f'<p class="note alert">{esc(t["test_not_cited"])}</p>'

    return (f'<div class="obs {esc(state)}{"" if obs["matches"] else " mismatch"}">{figure}<dl>'
            f'<dt>{esc(t["expected"])}</dt><dd>{esc(obs["expected"])}</dd>'
            f'<dt>{esc(t["observed"])}</dt><dd>{esc(obs["observed"])}</dd>'
            f'<dt>{esc(t["status"])}</dt><dd><span class="{"ok" if obs["matches"] else "failed"}">{esc(verdict)}</span> '
            f'{chip(status)}</dd>'
            + f'<dt>{esc(t["reviewer"])}</dt><dd>{esc(obs.get("reviewer") or "—")}'
            f'<span class="rv rv-{reviewer}">{esc(t["rv_" + reviewer])}</span></dd>'
            + f'<dt>{esc(t["reason"])}</dt><dd class="note">{esc(note)}</dd></dl></div>')


IMAGE_DIFF_CACHE_BYTES = 16 * 1024 * 1024


def _image_diff_size(value):
    """Conservatively count retained data, including repeated references and container overhead."""
    size = sys.getsizeof(value)
    if isinstance(value, dict):
        size += sum(_image_diff_size(k) + _image_diff_size(v) for k, v in value.items())
    elif isinstance(value, (tuple, list)):
        size += sum(_image_diff_size(item) for item in value)
    return size


class _ImageDiffCache:
    """Bounded presentation data for one comparison section, never shared between renders."""
    def __init__(self, limit=None):
        self.limit = IMAGE_DIFF_CACHE_BYTES if limit is None else limit
        self.entries = {}
        self.bytes = 0

    def get(self, key):
        entry = self.entries.get(key)
        return entry[0] if entry is not None else None

    def put(self, key, value):
        # The accounting tuple covers the stored key, value and size, with a
        # little extra tuple overhead. The table's allocation is counted below.
        size = _image_diff_size((key, value, 0))
        if size + sys.getsizeof({key: None}) > self.limit:
            return
        self.entries[key] = (value, size)
        self.bytes += size
        while self.entries and self.bytes + sys.getsizeof(self.entries) > self.limit:
            self.bytes -= self.entries.pop(next(iter(self.entries)))[1]
        if not self.entries:
            self.entries.clear()  # Release the emptied table's allocation too.


def pixel_diff(out, pair_id, before, after, t, fit, cache=None):
    """Where the after picture differs from the before one, derived from the two hashed files at render
    time and never recorded: a note with the changed share and box, the numbered regions as marks to
    lay over each picture and as a list, and the Difference view, a composite (imagediff.py) sized by
    `fit` that opens in its viewer. Only the note when there is nothing to draw."""
    import imagediff
    from vrecord import safe_artifact_path
    old, new = safe_artifact_path(out, before["path"]), safe_artifact_path(out, after["path"])
    key = (str(old), str(new))
    prepared = cache.get(key) if cache is not None else None
    if prepared is None:
        result = imagediff.compare(old, new)
        image = imagediff.composite(old, new, result) if result["status"] == "changed" else None
        src = "data:image/png;base64," + base64.b64encode(image).decode() if image is not None else None
        prepared = (result, src)
        if cache is not None:
            cache.put(key, prepared)
    result, src = prepared
    status = result["status"]
    found = {"note": "", "marks": "", "regions": "", "view": "", "viewer": ""}
    if status == "identical":
        return {**found, "note": f'<p class="diff-note weak">{esc(t["diff_same"])}</p>'}
    if status == "resized":
        sizes = {k: "×".join(map(str, result[f"{k}_size"])) for k in ("before", "after")}
        return {**found, "note": f'<p class="diff-note">{esc(t["diff_resized"].format(**sizes))}</p>'}
    if status == "unsupported":
        return {**found, "note": f'<p class="diff-note">{esc(t["diff_unsupported"].format(reason=result["reason"]))}</p>'}
    x, y, w, h = result["box"]
    share = result["changed"] / result["total"]
    summary = t["diff_changed"].format(share=f"{share:.2%}", x=x, y=y, w=w, h=h)
    found["note"] = f'<p class="diff-note">{esc(summary)}</p>'
    found["marks"] = region_marks(result["regions"], *result["size"])
    found["regions"] = (f'<ol class="regions" aria-label="{esc(t["regions"])}">' + "".join(
        f'<li><b>{i}</b>{esc(t["region"].format(x=rx, y=ry, w=rw, h=rh, n=n))}</li>'
        for i, (rx, ry, rw, rh, n) in enumerate(result["regions"], 1))
        + (f'<li class="note">{esc(counted(t, "unmarked", result["unmarked"]))}</li>' if result["unmarked"] else "")
        + "</ol>")
    if src is None:
        found["view"] = f'<div class="mix"><p class="cmp-none">{esc(t["diff_large"])}</p></div>'
        return found
    lb = f"lb-diff-{pair_id}"
    caption = f'{esc(before["id"])} → {esc(after["id"])} · {esc(summary)}'
    found["view"] = (f'<div class="mix"><span class="shot" style="{fit}"><a href="#{esc(lb)}"><img class="checker" '
                     f'loading="lazy" src="{src}" alt="{esc(t["diff_alt"])}"></a>{found["marks"]}</span>'
                     f'<p class="legend"><i aria-hidden="true"></i>{esc(t["diff_legend"])}</p></div>')
    found["viewer"] = (f'<div class="lb" id="{esc(lb)}" role="dialog" aria-modal="true" aria-label="{esc(t["diff"])}"><img src="{src}" alt="{esc(t["diff_alt"])}"><p>{caption}</p>'
                       f'<p class="lb-actions"><a href="#close">{esc(t["close"])}</a></p></div>')
    return found


def region_marks(regions, width, height):
    """A numbered box over each changed region, placed in percent of the picture so it lands on the
    region at any displayed size; the list beside the pictures carries the same numbers as text."""
    return ('<span class="marks" aria-hidden="true">' + "".join(
        f'<span class="rg" style="left:{100 * x / width:.3f}%;top:{100 * y / height:.3f}%;'
        f'width:{100 * w / width:.3f}%;height:{100 * h / height:.3f}%"><b>{i}</b></span>'
        for i, (x, y, w, h, _) in enumerate(regions, 1)) + "</span>")


def picture_size(art):
    return f'{art["width"]}×{art["height"]} px · ' if art.get("width") and art.get("height") else ""


def fit(*pictures, shape=True):
    """The style of a box with the larger picture's shape, as wide as it may be without passing 62% of
    the window's height; a picture fitted into it fills it, so marks in percent land on its pixels.
    Without `shape`, only the width: a row above the box that lines up with it."""
    sizes = [(a.get("width"), a.get("height")) for a in pictures]
    w, h = max(sizes, key=lambda s: (s[0] or 0) * (s[1] or 0))
    w, h = (w, h) if w and h else (4, 3)
    width = f'width:min(100%,calc(62vh*{w / h:.4f}))'
    return f'aspect-ratio:{w}/{h};{width}' if shape else width


def image_compare(pair_id, cells, pictures, stage, diff, t):
    """A before and an after picture compared the way a code host shows a changed image: 2-up (the
    pictures side by side, the default), Swipe (the after picture revealed over the before one up to a
    handle), Onion skin (the after picture faded over the before one) and, when pixels changed,
    Difference, each with the changed regions boxed and numbered (a switch hides the boxes). The
    modes are radio buttons, so they switch without script; the script only moves the swipe handle
    and the opacity, which otherwise stay at half. Pictures of different sizes share one stage."""
    before, after = pictures["before"], pictures["after"]
    modes = [("2up", t["mode_2up"]), ("swipe", t["mode_swipe"]), ("onion", t["mode_onion"])] + (
        [("diff", t["diff"])] if diff["view"] else [])
    name = f"m-{pair_id}"
    radios = "".join(f'<input type="radio" class="m-{m}" name="{esc(name)}" id="{esc(name)}-{m}"'
                     f'{" checked" if m == "2up" else ""}>' for m, _ in modes)
    toggle = ""
    if diff["marks"]:
        radios += f'<input type="checkbox" class="m-marks" id="{esc(name)}-marks" checked>'
        toggle = f'<label class="toggle" for="{esc(name)}-marks">{esc(t["show_marks"])}</label>'
    tabs = (f'<div class="idiff-bar"><div class="tabs" role="group" aria-label="{esc(t["modes"])}">'
            + "".join(f'<label class="l-{m}" for="{esc(name)}-{m}">{esc(label)}</label>' for m, label in modes)
            + f'</div>{toggle}{diff["note"]}{diff["regions"]}</div>')

    # Which side is before and which after is said above the stage, never over the pictures and their marks.
    head = (f'<p class="stage-head" style="{fit(before, after, shape=False)}"><span class="state before">{esc(t["before"])}</span>'
            f'<span class="state after">{esc(t["after"])}</span></p>')

    def layers(extra):
        return (f'{head}<div class="stage checker" style="{stage}"><img src="{href(before)}" alt="{esc(before["id"])}">'
                f'<img class="top-img" src="{href(after)}" alt="{esc(after["id"])}">{diff["marks"]}{extra}</div>')
    swipe = layers(f'<span class="handle" aria-hidden="true"></span><input class="js-only" type="range" min="0" max="100" '
                   f'value="50" data-mix="swipe" aria-label="{esc(t["swipe_pos"])}">')
    onion = (layers("") + f'<p class="slider js-only"><span>{esc(t["before"])}</span><input type="range" min="0" max="100" '
             f'value="50" data-mix="onion" aria-label="{esc(t["onion_op"])}"><span>{esc(t["after"])}</span></p>')
    return (f'<div class="idiff">{radios}{tabs}'
            f'<div class="view v-2up pair-body">{"".join(cells)}</div>'
            f'<div class="view v-swipe"><div class="mix">{swipe}</div></div>'
            f'<div class="view v-onion"><div class="mix">{onion}</div></div>'
            + (f'<div class="view v-diff">{diff["view"]}</div>' if diff["view"] else "") + f'</div>{diff["viewer"]}')


def representative(shown, displayable):
    """The observation one side of a pair is shown by: a mismatch when the side has one, so a failing
    side never reads as matched, and one that can be displayed before one that cannot. The dashboard
    and the client summary choose alike."""
    return min(shown, key=lambda o: (o["matches"], not displayable(o))) if shown else None


def comparison(record, evaluation, arts, broken, t, texts=None, out=None, produced=None):
    """Every criterion's before and after pictures, one pair per level, so the whole change is seen at
    once; each image pair can be switched between 2-up, swipe, onion skin and its pixel difference,
    with the regions that changed boxed and numbered."""
    pairs = []
    differences = _ImageDiffCache()

    def displayable(o):
        return bool(arts.get(o["artifact"]) and o["artifact"] not in broken
                    and (arts[o["artifact"]]["kind"] in IMAGE_KINDS or o["artifact"] in (texts or {})))
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        for check, (status, _), details in zip(c.get("checks", []), result["checks"], result["perf"]):
            # A perf check's pair is its numbers: the base median beside the head median.
            for d in details:
                cells = [f'<div><span class="state {state}">{esc(t[state])}</span><p class="num">'
                         f'{esc(metric_value(d["metric"], d.get(f"{key}_median")))}<br><small>{esc(t["median"])} · '
                         f'n={len(d[key])}</small></p></div>' for state, key in (("before", "base"), ("after", "head"))]
                change = " " + change_percent(d["change"]) if d.get("change") is not None else ""
                pairs.append(f'<div class="pair v-{esc(result["effective"])}"><div class="pair-head">'
                             f'<a href="#{esc(c["id"])}">{esc(c["id"])}</a><span class="lvl">perf · {esc(d["metric"])}'
                             f'{esc(change)}</span>{chip(d["status"])}<span class="stmt" title="{esc(c.get("statement", ""))}">'
                             f'{esc(c.get("statement", ""))}</span></div><div class="pair-body">{"".join(cells)}</div></div>')
        for level, items in by_level(c, result):
            panes = output_panes(items, texts or {}, t, limit=12) if level == "output" else {}
            chosen, pictures = {}, {}
            for state in STATES:
                shown = [obs for obs, _ in items if obs.get("state", "after") == state]
                obs = representative(shown, displayable)
                art = arts.get(obs["artifact"]) if obs and obs["artifact"] not in broken else None
                chosen[state] = (shown, obs, art)
                if art and art["kind"] in IMAGE_KINDS:
                    pictures[state] = art
            # A pair of pictures is compared first, so each picture in it can carry the changed regions.
            wide = bool(out) and len(pictures) == 2
            stage = fit(pictures["before"], pictures["after"]) if wide else ""
            diff = pixel_diff(out, f'{c["id"]}-{level}', pictures["before"], pictures["after"], t, stage,
                              differences) if wide else None
            cells = []
            for state in STATES:
                shown, obs, art = chosen[state]
                if obs is None:
                    body = f'<p class="cmp-none">{esc(t["no_capture"])}</p>'
                else:
                    pane = panes.get((state, obs["artifact"]))
                    picture = (f'<a href="#lb-{esc(art["id"])}"><img loading="lazy" src="{href(art)}" alt="{esc(art["id"])}"></a>'
                               if art and art["kind"] in IMAGE_KINDS else "")
                    if picture and wide:
                        picture = f'<span class="shot" style="{fit(art)}">{picture}{diff["marks"]}</span>'
                    body = pane or picture or f'<p class="cmp-none">{link(art, obs["artifact"])}</p>'
                    mark = '<span class="ok">✓</span>' if obs["matches"] else '<span class="failed">✕</span>'
                    hidden = len(shown) - 1
                    failing = sum(not o["matches"] for o in shown if o is not obs)
                    more = (f' +{hidden}' + (f' · <span class="failed">✕ {failing}</span>' if failing else "")
                            if hidden else "")
                    if picture:
                        body += f'<p class="dims">{esc(picture_size(art))}{esc(human_bytes(art["bytes"]))}</p>'
                    body += f'<p class="mark">{mark} {esc(obs["observed"])}<span class="note">{more}</span></p>'
                cells.append(f'<div class="{state}"><span class="state {state}">{esc(t[state])}</span>{body}</div>')
            status = result["levels"].get(level, ("missing", ""))[0]
            # Like for like: when both pictures name the test that attached them, they should share one.
            takers = [{e["test"] for e in (produced or {}).get(pictures[state]["id"], [])}
                      for state in STATES if state in pictures]
            unlike = (f'<p class="note alert pair-note">{esc(t["pair_tests_differ"])}</p>'
                      if len(takers) == 2 and all(takers) and not takers[0] & takers[1] else "")
            pairs.append(f'<div class="pair{" wide" if wide else ""} v-{esc(result["effective"])}"><div class="pair-head">'
                         f'<a href="#{esc(c["id"])}">{esc(c["id"])}</a><span class="lvl">{esc(level)}</span>{chip(status)}'
                         f'<span class="stmt" title="{esc(c.get("statement", ""))}">{esc(c.get("statement", ""))}</span></div>'
                         + unlike + (image_compare(f'{c["id"]}-{level}', cells, pictures, stage, diff, t) if wide else
                            f'<div class="pair-body">{"".join(cells)}</div>') + "</div>")
    if not pairs:
        return ""
    return (f'<h2 id="compare">{esc(t["compare"])} <span class="count">{len(pairs)}</span></h2>'
            f'<div class="pairs">{"".join(pairs)}</div>')


def captions_track(captions, t, lang):
    """The video's captions (narrate.py, from the record) as a track inlined in the page. LANG is the
    record's language, which the captions are written in, not the page's."""
    if not captions:
        return ""
    src = "data:text/vtt;base64," + base64.b64encode(captions.encode("utf-8")).decode()
    return f'<track kind="captions" default srclang="{esc(lang)}" label="{esc(t["captions"])}" src="{src}">'


def video_tracks(record, arts, broken):
    """Per video: its captions built from the record now, and its newest intact narration with whether
    that narration still speaks those captions."""
    import narrate
    videos, narrations = [], {}
    for artifact in arts.values():
        if artifact["kind"] == "video":
            videos.append(artifact)
        elif artifact["kind"] == "narration" and artifact["id"] not in broken:
            narrations[artifact.get("derived_from")] = artifact
    lined_by_video = narrate.cue_lines_for_videos(record, (v["id"] for v in videos), broken)
    tracks = {}
    for video in videos:
        lined = lined_by_video[video["id"]]
        captions = narrate.player_captions(lined) if lined else ""
        narration = narrations.get(video["id"])
        said = narrate.webvtt((start, end, " / ".join(lines)) for start, end, lines in lined) if lined else ""
        current = bool(narration and said and narration.get("cues_sha256") == narrate.cues_digest(said))
        tracks[video["id"]] = (captions, narration, current)
    return tracks


def filmstrip(video, arts, broken, cited, t, track=("", None, False), captions_lang="ja"):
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
    captions, narration, current = track
    subtitles = captions_track(captions, t, captions_lang)
    parts = [f'<h4>{esc(t["video"])} {esc(video["id"])}</h4><div class="players"><div class="player">'
             f'<video controls preload="metadata"{poster} src="{href(video)}">{subtitles}</video>'
             f'<p class="note">sha256:{esc(video["sha256"][:12])} · {esc(human_bytes(video["bytes"]))}'
             + (f' · {frames[-1]["video_duration_s"]:g}s' if frames and frames[-1].get("video_duration_s") else "")
             + "</p></div>"]
    if narration:
        # Out of date, the current captions would not match what it says: it shows its speech alone.
        parts.append(f'<div class="player"><p class="note"><strong>{esc(t["narration"])}</strong> '
                     f'{link(narration, narration["id"])}' + (f' · {esc(narration["voice"])}' if narration.get("voice") else "")
                     + f'</p><video controls preload="metadata"{poster} src="{href(narration)}">{subtitles if current else ""}</video>'
                     + ("" if current else f'<p class="note weak">{esc(t["narration_stale"])}</p>') + "</div>")
    parts.append("</div>")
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


def demo_section(out, record, results, evaluation, broken, t):
    """The full happy-path demo: the demo run's continuous recording with its subtitles, a jump per use case."""
    import scenarios
    from vrecord import safe_artifact_path
    run, problems, fresh, latest = scenarios.demo_status(out, record, results, evaluation, broken)
    movie = fresh or latest
    parts = [f'<section class="card uc-demo" id="demo"><h3>{esc(t["demo"])}</h3><p class="note">{esc(t["demo_scope"])}</p>']
    if run is None or problems:
        parts.append(f'<p class="note weak">{esc(t["demo_blocked"])}</p>'
                     + ("<ul>" + "".join(f"<li>{esc(p)}</li>" for p in problems) + "</ul>" if problems else ""))
    if movie is None or movie["id"] in broken:
        if run is not None and not problems:
            parts.append(f'<p class="note weak">{esc(t["demo_none"])}</p>')
        return "".join(parts) + "</section>"
    if not fresh:
        parts.append(f'<p class="note weak">{esc(t["demo_stale"])}</p>')
    arts = {a["id"]: a for a in record["artifacts"]}
    track = arts.get(movie.get("captions"))
    captions = (safe_artifact_path(out, track["path"]).read_text(encoding="utf-8")
                if track and track["id"] not in broken else "")
    parts.append(f'<video controls preload="metadata" tabindex="0" aria-label="{esc(t["demo"])}" src="{href(movie)}">'
                 f'{captions_track(captions, t, record["meta"].get("lang", "ja"))}</video>')
    parts.append(f'<p class="note video-hint">{esc(t["video_hint"])}</p>')
    titles = {plan["id"]: plan["title"] for plan in record.get("use_cases", [])}
    jumps = [f'<a href="{href(movie)}#t={media_time(c["start_s"])}"><b>{esc(c["use_case"])}</b>'
             f'<span>{esc(titles.get(c["use_case"], c["use_case"]))}</span></a>'
             for c in movie.get("chapters", [])] if fresh else []
    if jumps:
        parts.append(f'<h4 id="demo-chapters">{esc(t["demo_chapters"])}</h4>'
                     f'<div class="video-chapters" role="group" aria-labelledby="demo-chapters">{"".join(jumps)}</div>')
    files = [f'<span>{esc(t["video"])}: {link(movie, movie["id"])}</span>']
    if captions:
        files.append(f'<span>{esc(t["captions"])}: {link(track, track["id"] + " (WebVTT)")}</span>')
    parts.append(f'<div class="media-meta">{"".join(files)}<code>sha256:{esc(movie["sha256"][:12])}</code></div></section>')
    return "".join(parts)


def flow_section(plan, result, arts, broken, t, screenshot_href=None, standalone=False):
    """Keep each recorded device's before/after diagrams together, with an optional display switch."""
    import scenarios
    parts = [f'<details class="uc-flow" open><summary>{esc(t["flow"])}</summary><p class="note">{esc(t["flow_scope"])}</p>']
    attempts = result.get("attempts", [])
    devices = scenarios.flow_devices(attempts)
    if not devices:
        return "".join(parts) + f'<p class="note weak">{esc(t["flow_none"])}</p></details>'
    grouped = devices != [None]
    if not grouped:
        parts.append(f'<p class="note">{esc(t["flow_unspecified"])}</p>')
    if grouped:
        parts.append('<div class="flow-devices">')
        if len(devices) > 1:
            parts.append(f'<div class="flow-device-controls flow-tools js-only" role="group" '
                         f'aria-label="{esc(t["flow_device"])}">')
            for index, device in enumerate(devices):
                key = device or "unspecified"
                parts.append(f'<button type="button" class="btn" data-flow-device="{key}" '
                             f'aria-controls="flow-{esc(plan["id"])}-{key}" '
                             f'aria-pressed="{"true" if index == 0 else "false"}">{esc(t["flow_" + key])}</button>')
            parts.append('</div>')
    for device in devices:
        key = device or "unspecified"
        prefix = f'{plan["id"]}-{key}' if grouped else plan["id"]
        label = t["flow_" + key] if grouped else None
        chosen = {state: scenarios.flow_attempt(attempts, run_label, device)
                  for state, run_label in (("before", "base"), ("after", "head"))}
        if grouped:
            parts.append(f'<section class="flow-device-panel" id="flow-{esc(prefix)}" '
                         f'data-flow-device-panel="{key}" aria-labelledby="flow-{esc(prefix)}-label">'
                         f'<h4 id="flow-{esc(prefix)}-label">{esc(label)}</h4>')
        parts.append(flow_pattern(plan, chosen, arts, broken, t, screenshot_href, standalone,
                                  device=device, prefix=prefix, device_label=label))
        if grouped:
            parts.append('</section>')
    if grouped:
        parts.append('</div>')
    return "".join(parts) + '</details>'


def flow_pattern(plan, chosen, arts, broken, t, screenshot_href=None, standalone=False,
                 device=None, prefix=None, device_label=None):
    """Render one device only; another device's attempt never supplies a missing state."""
    import flow
    prefix = plan["id"] if prefix is None else prefix
    parts = []
    if not any(chosen.values()):
        return f'<p class="note weak">{esc(t["flow_none"])}</p>'
    graphs = {state: flow.graph(a["manifest"]["steps"]) if a else None for state, a in chosen.items()}
    changes = flow.compare(graphs["before"], graphs["after"])
    labels = {"connection": t["flow_connection"], "missing": t["flow_image_unavailable"] if standalone else t["uc_missing"], "added": t["flow_added"],
              "removed": t["flow_removed"], "violation": t["flow_rule_violated"]}
    rules = plan.get("rules", [])
    results = {state: {rule["id"]: flow.check_rule(a["manifest"]["steps"], rule) for rule in rules} if a else {}
               for state, a in chosen.items()}

    def screenshot(aid):
        if aid not in arts or aid in broken:
            return None
        return screenshot_href(aid) if screenshot_href is not None else href(arts[aid])
    titles = {state: {(s["system"], s["screen"]): s["title"] for s in a["manifest"]["steps"]} if a else {}
              for state, a in chosen.items()}
    systems = {system["id"]: system["name"] for system in plan["systems"]}

    def name(node_key, state):
        return f'[{systems.get(node_key[0], node_key[0])}] {titles[state].get(node_key, node_key[1])}'
    if changes:
        items = [*(f'{t["flow_added"]}: {name(n["key"], "after")}' for n in changes["nodes"]["added"]),
                 *(f'{t["flow_removed"]}: {name(n["key"], "before")}' for n in changes["nodes"]["removed"]),
                 *(f'{t["flow_added"]}: {name(e["from"], "after")} → {name(e["to"], "after")} '
                   f'{flow.action_text(e["action"])}' for e in changes["edges"]["added"]),
                 *(f'{t["flow_removed"]}: {name(e["from"], "before")} → {name(e["to"], "before")} '
                   f'{flow.action_text(e["action"])}' for e in changes["edges"]["removed"])]
        parts.append(f'<h4>{esc(t["flow_changes"])}</h4>' + ('<ul class="flow-changes">' + "".join(
            f'<li>{esc(item)}</li>' for item in items) + '</ul>' if items else f'<p class="note">{esc(t["flow_same"])}</p>'))
    if rules:
        def result(state, rule):
            found = results[state].get(rule["id"])
            if found is None:
                return esc(t["flow_no_state"])
            if found["violated"]:
                return esc(t["flow_rule_violated"] + " " + "–".join(f"#{n}" for n in (found["path"][0], found["path"][-1])))
            return esc(t["flow_rule_held"] if found["exercised"] else t["flow_rule_unexercised"])

        def screen_name(screen):
            return f'[{systems.get(screen["system"], screen["system"])}] {screen["screen"]}'
        rows = []
        for rule in rules:
            status = flow.rule_status(results["before"].get(rule["id"]), results["after"].get(rule["id"]))
            condition = " · ".join(filter(None, [
                f'{t["flow_rule_never"]}: {screen_name(rule["screen"])}',
                rule.get("after") and f'{t["flow_rule_after"]}: {screen_name(rule["after"])}',
                rule.get("unless") and f'{t["flow_rule_unless"]}: {screen_name(rule["unless"])}']))
            rows.append(f'<tr class="flow-rule-{status}"><td>{esc(rule["id"])}</td><td>{esc(rule["description"])}'
                        f'<br><span class="note">{esc(condition)}</span></td><td>{result("before", rule)}</td>'
                        f'<td>{result("after", rule)}</td><td><b>{esc(t["flow_rule_" + status])}</b></td></tr>')
        parts.append(f'<h4>{esc(t["flow_rules"])}</h4><p class="note">{esc(t["flow_rules_scope"])}</p>'
                     f'<div class="wrap"><table class="flow-rules"><thead><tr><th>ID</th><th>{esc(t["flow_rule"])}</th>'
                     f'<th>{esc(t["before"])}</th><th>{esc(t["after"])}</th><th>{esc(t["flow_rule_status"])}</th></tr></thead>'
                     f'<tbody>{"".join(rows)}</tbody></table></div>')
    for state in ("before", "after"):
        attempt = chosen[state]
        figure = esc(f'flow-figure-{prefix}-{state}')
        anchor = f' id="{figure}"' if standalone else ""
        parts.append(f'<figure class="flow"{anchor}><figcaption><b>{esc(t[state])}</b>')
        if attempt is None:
            parts.append(f' · {esc(t["flow_no_state"])}</figcaption></figure>')
            continue
        run = attempt["run"]
        steps = attempt["manifest"]["steps"]
        run_label = esc(run["id"]) if standalone else f'<a href="#{esc(run["id"])}">{esc(run["id"])}</a>'
        save = (f'<p class="flow-tools js-only"><button type="button" class="btn" '
                f'data-flow-save="{esc(f"screen-transition-{prefix}-{state}.svg")}">{esc(t["flow_save"])}</button></p>'
                if standalone else
                f'<p class="flow-tools"><a href="{FLOW_PAGE}#{figure}" target="_blank" rel="noopener">{esc(t["flow_save_open"])}</a></p>')
        parts.append(f' · {run_label} · {chip(attempt["status"])} · '
                     f'{esc(counted(t, "flow_count", len(steps)))}</figcaption>{save}'
                     f'<div class="flow-scroll" tabindex="0">'
                     + flow.svg(graphs[state], plan["systems"], screenshot,
                                {**labels, "title": " · ".join(filter(None, [t["flow"], plan["id"], device_label,
                                                                              t[state], run["id"]]))},
                                f'flow-{prefix}-{state}', link_screenshots=not standalone, device=device,
                                violations=[(rid, r["path"]) for rid, r in results[state].items() if r["violated"]])
                     + '</div>')
        if attempt.get("flow_problems"):
            parts.append('<ul class="note weak">' + "".join(f'<li>{esc(p)}</li>' for p in attempt["flow_problems"]) + '</ul>')
        rows = []
        for index, step in enumerate(steps, 1):
            following = steps[index] if index < len(steps) else None
            shot = step.get("screenshot")
            rows.append(f'<tr><td>#{index}</td><td>{esc(systems.get(step["system"], step["system"]))}</td>'
                        f'<td>{link(arts.get(shot), step["title"]) if not standalone and shot and screenshot(shot) else esc(step["title"])}</td>'
                        f'<td>{esc(flow.action_text(step.get("action")))}</td>'
                        f'<td>{esc(name(flow.key(following), state)) if following else ""}</td>'
                        f'<td>{esc(step.get("checkpoint", ""))}</td></tr>')
        parts.append(f'<details{" open" if standalone else ""}><summary>{esc(t["flow_steps"])}</summary><div class="wrap"><table class="flow-steps">'
                     f'<thead><tr><th>#</th><th>{esc(t["uc_system"])}</th><th>{esc(t["flow_screen"])}</th>'
                     f'<th>{esc(t["flow_action"])}</th><th>{esc(t["flow_next"])}</th><th>{esc(t["uc_checkpoints"])}</th></tr></thead>'
                     f'<tbody>{"".join(rows)}</tbody></table></div></details></figure>')
    parts.append(statechart_block(plan, chosen, t, prefix=prefix, device_label=device_label, standalone=standalone))
    parts.append(dataflow_block(plan, chosen, t, prefix=prefix, device_label=device_label))
    return "".join(parts)


def statechart_block(plan, chosen, t, prefix=None, device_label=None, standalone=False):
    """Before and after statecharts of the same recorded steps, with rule marks, bug paths and Mermaid source."""
    import statechart
    prefix = plan["id"] if prefix is None else prefix
    systems = {system["id"]: system["name"] for system in plan["systems"]}
    marks = {"breaks": t["statechart_breaks"], "mayBreak": t["statechart_may_break"]}
    parts = [f'<h4>{esc(t["statechart"])}</h4><p class="note">{esc(t["statechart_scope"])}</p>']
    for state in ("before", "after"):
        attempt = chosen[state]
        if attempt is None:
            continue
        steps = attempt["manifest"]["steps"]
        diagram = statechart.chart(steps, plan.get("rules", []))
        title = " · ".join(filter(None, [t["statechart"], plan["id"], device_label, t[state], attempt["run"]["id"]]))
        parts.append(f'<figure class="flow"><figcaption><b>{esc(t[state])}</b> · {esc(attempt["run"]["id"])}</figcaption>'
                     f'<div class="flow-scroll" tabindex="0">'
                     + statechart.svg(diagram, plan["systems"], {"title": title, "breaks": t["statechart_breaks"]},
                                      f'statechart-{prefix}-{state}') + '</div>')
        found = statechart.legend(diagram)
        if found or plan.get("rules"):
            items = [f'<li class="{mark}"><b>{esc(marks[mark])}</b>: {esc(", ".join(found[mark]))}</li>'
                     for mark in ("breaks", "mayBreak") if mark in found]
            if any(node["lead"] for node in diagram["nodes"]):
                items.append(f'<li class="bugPath"><b>{esc(t["statechart_bug_path"])}</b></li>')
            parts.append(f'<p class="note">{esc(t["statechart_legend"])}</p><ul class="sc-legend">{"".join(items)}</ul>'
                         if items else f'<p class="note">{esc(t["statechart_no_break"])}</p>')
        if diagram["paths"]:
            def where(number):
                step = steps[number - 1]
                return f'#{number} [{systems.get(step["system"], step["system"])}] {step["title"]}'

            def arrow(number):
                action = steps[number - 1].get("action")
                return f' —{action["label"]}→ ' if action else " → "
            paths = []
            for found_path in diagram["paths"]:
                path = found_path["path"]
                text = "".join(where(n) + (arrow(n) if n != path[-1] else "") for n in path)
                paths.append(f'<li><b>{esc(found_path["rule"]["id"])}</b> {esc(found_path["rule"]["description"])}'
                             f'<br><span class="note">{esc(text)}</span></li>')
            parts.append(f'<p class="note">{esc(t["statechart_paths"])}</p><ol class="sc-paths">{"".join(paths)}</ol>')
        parts.append(f'<details{" open" if standalone else ""}><summary>{esc(t["statechart_source"])}</summary>'
                     f'<pre class="sc-source" tabindex="0">{esc(statechart.mermaid(diagram, plan["systems"], title))}</pre></details></figure>')
    return "".join(parts)


def flow_image_data(out, arts, broken, omitted=None):
    """Resolve only intact raster evidence to portable data URLs, once per render.

    Recheck the bytes we actually embed: an evidence file may have changed since
    evaluation. Never embed SVG/HTML or follow a symlink outside the output.
    """
    from vrecord import safe_artifact_path
    cache = {}
    remaining = MAX_FLOW_EMBED_BYTES
    omitted = set() if omitted is None else omitted

    def resolve(aid):
        nonlocal remaining
        if aid in cache:
            value = cache[aid]
            if value is not None:
                if len(value) > remaining:
                    omitted.add(aid)
                    return None
                remaining -= len(value)
            return value
        art = arts.get(aid)
        if not art or aid in broken or art.get("kind") not in IMAGE_KINDS:
            cache[aid] = None
            return None
        # A single image and the final HTML both have bounded memory use. Reserve
        # for base64 before reading, even if many large or repeated images occur.
        size = art.get("bytes", 0)
        if size > MAX_FLOW_IMAGE_BYTES or 4 * ((size + 2) // 3) + 23 > remaining:
            omitted.add(aid)
            cache[aid] = None
            return None
        cache[aid] = None
        try:
            path = safe_artifact_path(out, art["path"])
            with path.open("rb") as source:
                data = source.read(MAX_FLOW_IMAGE_BYTES + 1)
        except (OSError, RecordError, RuntimeError):
            return None
        if len(data) != art.get("bytes") or hashlib.sha256(data).hexdigest() != art.get("sha256"):
            return None
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif data.startswith(b"\xff\xd8\xff"):
            mime = "image/jpeg"
        elif data.startswith((b"GIF87a", b"GIF89a")):
            mime = "image/gif"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            mime = "image/webp"
        else:
            return None
        cache[aid] = "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")
        remaining -= len(cache[aid])
        return cache[aid]

    return resolve


def export_flow_report(out, record, results, arts, broken, t, digest, lang):
    """A standalone, printable copy of every use case's recorded screen transitions."""
    meta = record["meta"]
    parts = [f'<!doctype html><html lang="{esc(lang)}" data-theme="light"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; '
             f'style-src \'unsafe-inline\'; script-src \'sha256-{FLOW_REPORT_SCRIPT_HASH}\'; '
             'base-uri \'none\'; form-action \'none\'">',
             f'<meta name="feature-verify-source" content="sha256:{digest}">',
             f'<title>{esc(t["flow_report"])} · {esc(meta.get("feature", ""))}</title>',
             f'<style>{FLOW_REPORT_CSS}</style></head><body class="flow-report"><main>',
             f'<header class="masthead"><h1>{esc(t["flow_report"])}</h1></header><dl class="flow-source">']
    for key in ("feature", "head", "base"):
        parts.append(f'<dt>{esc(t[key])}</dt><dd>{esc(meta.get(key, ""))}</dd>')
    parts.append('</dl><div class="flow-tools js-only">'
                 f'<button type="button" class="btn" data-act="print">{esc(t["flow_print"])}</button></div>'
                 f'<p class="note flow-print-note">{esc(t["flow_print_note"])}</p>')
    warning_position = len(parts)
    parts.append("")
    plans = record.get("use_cases", [])
    if plans:
        parts.append('<ul class="flow-contents">' + "".join(
            f'<li><a href="#{esc(plan["id"])}">{esc(plan["id"])} · {esc(plan["title"])}</a></li>'
            for plan in plans) + '</ul>')
    else:
        parts.append(f'<p class="note">{esc(t["flow_none"])}</p>')
    omitted = set()
    screenshot = flow_image_data(out, arts, broken, omitted)
    for plan in plans:
        result = results[plan["id"]]
        parts.append(f'<section class="card use-case" id="{esc(plan["id"])}">'
                     f'<h2>{esc(plan["id"])} · {esc(plan["title"])} {chip(result["status"])}</h2>')
        if result.get("problems"):
            parts.append('<ul class="note weak">' + "".join(f'<li>{esc(p)}</li>' for p in result["problems"]) + '</ul>')
        if result.get("before_gaps"):
            parts.append(f'<h3>{esc(t["uc_before_gap"])}</h3><ul class="note weak">'
                         + "".join(f'<li>{esc(p)}</li>' for p in result["before_gaps"]) + '</ul>')
        parts.append(flow_section(plan, result, arts, broken, t, screenshot_href=screenshot, standalone=True))
        parts.append('</section>')
    if omitted:
        parts[warning_position] = f'<p class="note weak flow-export-warning">{esc(t["flow_export_limited"])}</p>'
    parts.append(f'<footer class="note">{esc(t["rendered"])} {RECORD} sha256:{esc(digest)}</footer></main>'
                 f'<script>{FLOW_REPORT_SCRIPT}</script></body></html>\n')
    return "".join(parts)


def dataflow_block(plan, chosen, t, prefix=None, device_label=None):
    """Hand-overs between systems before and after, from the same recorded steps."""
    import flow
    prefix = plan["id"] if prefix is None else prefix
    graphs = {state: flow.dataflow(a["manifest"]["steps"]) if a else None for state, a in chosen.items()}
    changes = flow.compare(graphs["before"], graphs["after"])
    names = {system["id"]: system["name"] for system in plan["systems"]}
    parts = [f'<h4>{esc(t["dataflow"])}</h4><p class="note">{esc(t["dataflow_scope"])}</p>']
    if not any(g and g["edges"] for g in graphs.values()):
        parts.append(f'<p class="note">{esc(t["dataflow_none"])}</p>')
    elif changes:
        items = [f'{t["flow_" + change]}: {names.get(e["from"], e["from"])} → {names.get(e["to"], e["to"])} '
                 f'{flow.action_text(e["action"])}' for change in ("added", "removed") for e in changes["edges"][change]]
        parts.append('<ul class="flow-changes">' + "".join(f'<li>{esc(i)}</li>' for i in items) + '</ul>' if items
                     else f'<p class="note">{esc(t["dataflow_same"])}</p>')
    labels = {"added": t["flow_added"], "removed": t["flow_removed"]}
    for state in ("before", "after"):
        if graphs[state] is None:
            continue
        parts.append(f'<figure class="flow"><figcaption><b>{esc(t[state])}</b> · {esc(chosen[state]["run"]["id"])}</figcaption>'
                     f'<div class="flow-scroll" tabindex="0">'
                     + flow.dataflow_svg(graphs[state], plan["systems"],
                                         {**labels, "title": " · ".join(filter(None, [t["dataflow"], plan["id"],
                                                                                       device_label, t[state]]))},
                                         f'dataflow-{prefix}-{state}') + '</div></figure>')
    return "".join(parts)


def schema_section(out, record, broken, gate, t, snapshots=None):
    """ER diagrams of each captured database schema, before and after, with every structural change listed."""
    import erd
    found, _ = erd.snapshots(out, record, broken) if snapshots is None else snapshots
    if not found:
        return ""
    parts = [f'<h2 id="schema">{esc(t["schema"])} <span class="count">{len(found)}</span></h2>',
             f'<p class="note">{esc(t["schema_scope"])}</p>']
    problems = [v for v in gate if "schema snapshot" in v]
    if problems:
        parts.append('<ul class="note weak">' + "".join(f'<li>{esc(p)}</li>' for p in problems) + '</ul>')
    for system, states in sorted(found.items()):
        before, after = (states.get(state, {}).get("schema") for state in ("before", "after"))
        diff = erd.compare(before, after) if before and after else erd.compare(None, None)
        names = erd.focus(before, after, diff)
        place, width, height = erd.layout(before, after, names)
        parts.append(f'<section class="card schema" id="schema-{esc(system)}"><h3>{esc(system)}</h3>')
        if before and after:
            counts = {change: sum(item[0] == change for item in diff["items"]) for change in ("added", "removed", "changed")}
            parts.append(f'<h4>{esc(t["schema_changes"])}</h4>')
            if diff["items"]:
                parts.append('<p class="note">' + " · ".join(f'{esc(t["flow_" + c] if c != "changed" else t["schema_changed"])} '
                                                             f'{n}' for c, n in counts.items()) + '</p><ul class="flow-changes">'
                             + "".join(f'<li class="{esc(change)}"><b>{esc(t["flow_" + change] if change != "changed" else t["schema_changed"])}</b> '
                                       f'{esc(text)}</li>' for change, text in diff["items"]) + '</ul>')
            else:
                parts.append(f'<p class="note">{esc(t["schema_same"])}</p>')
            total = len({tb["name"] for s in (before, after) for tb in s["tables"]})
            if len(names) < total:
                parts.append(f'<p class="note">{esc(counted(t, "schema_focus", len(names)))} / {total}</p>')
        labels = {"added": t["flow_added"], "removed": t["flow_removed"], "changed": t["schema_changed"]}
        for state in ("before", "after"):
            entry = states.get(state)
            if not entry:
                parts.append(f'<figure class="flow"><figcaption><b>{esc(t[state])}</b> · {esc(t["schema_missing"])}</figcaption></figure>')
                continue
            art = entry["artifact"]
            parts.append(f'<figure class="flow"><figcaption><b>{esc(t[state])}</b> · <a href="#{esc(entry["run"]["id"])}">'
                         f'{esc(entry["run"]["id"])}</a> · {link(art, art["id"])} · sha256:{esc(art["sha256"][:12])}</figcaption>'
                         f'<div class="flow-scroll" tabindex="0">'
                         + erd.svg(entry["schema"], state, diff, place, (width, height),
                                   {**labels, "title": f'{t["schema"]} · {system} · {t[state]}'}, f'erd-{system}-{state}')
                         + '</div></figure>')
        parts.append("</section>")
    return "".join(parts)


def before_after_section(out, record, plan, result, evaluation, broken, t):
    """One use case's before/after movie with a jump per checkpoint, once there is a pair of attempts to compare."""
    import scenarios
    pair, fresh, latest = scenarios.before_after_status(out, record, plan, result, evaluation, broken)
    movie = fresh or latest
    if not pair and not movie:
        return ""
    title = f'{t["uc_compare"]} · {plan["id"]}'
    if movie is None or movie["id"] in broken:
        return f'<h4>{esc(title)}</h4><p class="note weak">{esc(t["uc_compare_none"])}</p>'
    descriptions = {checkpoint["id"]: checkpoint["description"] for checkpoint in plan["checkpoints"]}
    jumps = "".join(f'<a href="{href(movie)}#t={media_time(chapter["start_s"])}"><b>{esc(chapter["checkpoint"])}</b>'
                    f'<span>{esc(descriptions[chapter["checkpoint"]])}</span></a>' for chapter in fresh["chapters"]) if fresh else ""
    return (f'<div class="uc-compare"><h4>{esc(title)}</h4><p class="note">{esc(t["uc_compare_scope"])}</p>'
            + ("" if fresh else f'<p class="note weak">{esc(t["uc_stale"])}</p>')
            + f'<video controls preload="metadata" tabindex="0" aria-label="{esc(title)}" src="{href(movie)}"></video>'
            + (f'<div class="video-chapters" role="group" aria-label="{esc(title)}">{jumps}</div>' if jumps else "")
            + f'<p class="note">{link(movie, movie["id"])} · {esc(" → ".join(movie["runs"]))} · sha256:{esc(movie["sha256"][:12])}</p></div>')


def use_cases_section(out, record, results, evaluation, arts, broken, t):
    """One review path per use case, retaining every head/base attempt and all gaps."""
    if not record.get("use_cases"):
        return ""
    import scenarios
    parts = [f'<h2 id="use-cases">{esc(t["use_cases"])} <span class="count">{len(record["use_cases"])}</span></h2>',
             f'<p class="note">{esc(t["uc_scope"])}</p>',
             '<div class="flow-tools">'
             f'<a class="btn" href="{FLOW_PAGE}" download="{FLOW_PAGE}">{esc(t["flow_export"])}</a>'
             f'<a class="btn" href="{FLOW_PAGE}#print" target="_blank" rel="noopener">{esc(t["flow_print"])}</a></div>'
             f'<p class="note">{esc(t["flow_export_note"])}</p>',
             demo_section(out, record, results, evaluation, broken, t)]
    for plan in record["use_cases"]:
        result = results[plan["id"]]
        parts.append(f'<section class="card use-case" id="{esc(plan["id"])}">'
                     f'<h3>{esc(plan["id"])} · {esc(plan["title"])} {chip(result["status"])}</h3>')
        parts.append('<p>' + " · ".join(f'<a href="#{esc(cid)}">{esc(cid)}</a>' for cid in plan["criteria"]) + '</p>')
        if result.get("problems"):
            parts.append('<ul class="note">' + "".join(f'<li>{esc(problem)}</li>' for problem in result["problems"]) + '</ul>')
        if result.get("before_gaps"):
            parts.append(f'<details><summary>{esc(t["uc_before_gap"])}</summary><ul>'
                         + "".join(f'<li>{esc(problem)}</li>' for problem in result["before_gaps"]) + '</ul></details>')
        systems = {system["id"]: system for system in plan["systems"]}
        parts.append(before_after_section(out, record, plan, result, evaluation, broken, t))
        parts.append(f'<p class="flow-tools"><a href="{FLOW_PAGE}#{esc(plan["id"])}" '
                     f'target="_blank" rel="noopener">{esc(t["flow_open"])}</a></p>')
        parts.append(flow_section(plan, result, arts, broken, t))
        if not result.get("attempts"):
            parts.append(f'<p class="note">{esc(t["uc_no_runs"])}</p>')
        for attempt in result.get("attempts", []):
            run = attempt["run"]
            manifest = attempt.get("manifest") or {}
            state = "before" if run["label"] == "base" else "after"
            attempt_label = t["uc_mutant"] if run["label"] == "mutant" else t[state]
            correlation = manifest.get("correlation_id", t["uc_missing"])
            digest = scenarios.use_case_input_digest(out, record, plan, run, evaluation, broken)
            movies = [artifact for artifact in record["artifacts"] if artifact["kind"] == "review_video"
                      and artifact.get("use_case") == plan["id"] and artifact.get("run") == run["id"]]
            fresh = [movie for movie in movies
                     if scenarios.review_video_problem(movie, plan, attempt, arts, broken, digest) is None]
            movie = fresh[-1] if fresh else movies[-1] if movies else None
            current = bool(movie and movie in fresh)
            player_id = f'review-{plan["id"]}-{run["id"]}-{movie["id"]}' if movie else None
            parts.append(f'<details class="uc-attempt" open><summary><a href="#{esc(run["id"])}">{esc(run["id"])}</a>'
                         f' · {esc(attempt_label)} · {chip(attempt["status"])} · {esc(correlation)}</summary>'
                         f'<p class="note">{esc(t["uc_correlation"])}: {esc(correlation)} · '
                         f'{esc(t["commit"])}: {esc(run.get("commit", t["uc_missing"]))}</p>')
            if movie and movie["id"] not in broken:
                parts.append(f'<div class="uc-movie"><h4>{esc(t["uc_movie"])}</h4>'
                             + ('' if current else f'<p class="note weak">{esc(t["uc_stale"])}</p>')
                             + f'<video id="{esc(player_id)}" controls preload="metadata" tabindex="0" '
                             f'aria-label="{esc(t["uc_movie"])} · {esc(plan["id"])} · {esc(attempt_label)} · {esc(run["id"])}" '
                             f'src="{href(movie)}"></video>'
                             f'<p class="note">{link(movie, movie["id"])} · sha256:{esc(movie["sha256"][:12])}</p></div>')
            else:
                parts.append(f'<p class="note weak">{esc(t["uc_no_movie"])}</p>')
            if attempt.get("problems"):
                parts.append('<ul class="note">' + ''.join(f'<li>{esc(problem)}</li>' for problem in attempt["problems"]) + '</ul>')
            actuals = {item["id"]: item for item in manifest.get("checkpoints", [])}
            evaluated = {item["id"]: item for item in attempt.get("checkpoints", [])}
            # Shape/range validation happens on record load. A mismatched chapter list
            # must not offer misleading jumps even while the gate reports the defect.
            chapter_list = movie.get("chapters", []) if current else []
            chapters = ({item["checkpoint"]: item for item in chapter_list}
                        if [item["checkpoint"] for item in chapter_list] == [cp["id"] for cp in plan["checkpoints"]]
                        else {})
            parts.append(f'<h4>{esc(t["uc_checkpoints"])}</h4><ol class="uc-checkpoints">')
            for checkpoint in plan["checkpoints"]:
                cid = checkpoint["id"]
                actual, item = actuals.get(cid, {}), evaluated.get(cid, {})
                system = systems[checkpoint["system"]]
                parts.append(f'<li class="uc-checkpoint"><strong>{esc(cid)} · {esc(checkpoint["description"])}</strong> '
                             f'{chip(item.get("status", "missing"))}'
                             f'<p class="note">{esc(t["uc_system"])}: {esc(system["id"])} / {esc(system["name"])} '
                             f'({esc(system["kind"])}) · <a href="#{esc(checkpoint["criterion"])}">{esc(checkpoint["criterion"])}</a>'
                             f'<br>{esc(t["test"])}: {esc(checkpoint["test"])}<br>{esc(t["uc_correlation"])}: '
                             f'{esc(actual.get("correlation_id", t["uc_missing"]))}</p>')
                expected = json.dumps(checkpoint["expected"][state], ensure_ascii=False, sort_keys=True, indent=2)
                observed = json.dumps(actual["actual"], ensure_ascii=False, sort_keys=True, indent=2) if "actual" in actual else t["uc_missing"]
                parts.append(f'<div class="uc-values"><div><b>{esc(t["expected"])}</b><pre>{esc(expected)}</pre></div>'
                             f'<div><b>{esc(t["uc_actual"])}</b><pre>{esc(observed)}</pre></div></div>')
                links = []
                if cid in chapters:
                    start = media_time(chapters[cid]["start_s"])
                    links.append(f'<a href="{href(movie)}#t={start}" data-review-player="{esc(player_id)}" '
                                 f'data-review-start="{start}" aria-controls="{esc(player_id)}" '
                                 f'aria-label="{esc(t["uc_jump"])}: {esc(cid)} · {esc(attempt_label)} · {esc(run["id"])}">'
                                 f'{esc(t["uc_jump"])}</a>')
                video = actual.get("video", {})
                if video.get("artifact") in arts and video["artifact"] not in broken:
                    source = arts[video["artifact"]]
                    start, end = media_time(video["start_s"]), media_time(video["end_s"])
                    links.append(f'<a href="{href(source)}#t={start},{end}">{esc(t["uc_raw"])} '
                                 f'{esc(source["id"])} · {start}–{end}s</a>')
                links.extend(link(arts[aid], aid) for aid in actual.get("evidence", []) if aid in arts and aid not in broken)
                if links:
                    parts.append(f'<p class="note">{esc(t["uc_sources"])}: ' + ' · '.join(links) + '</p>')
                if item.get("problems"):
                    parts.append('<ul class="note">' + ''.join(f'<li>{esc(problem)}</li>' for problem in item["problems"]) + '</ul>')
                parts.append('</li>')
            parts.append('</ol></details>')
        parts.append('</section>')
    return ''.join(parts)


def evidence_index(record, arts, broken, cited_arts, t, produced=None):
    # Preserve artifact/citation order while looking up each parent's derived evidence once.
    derived_citations = {}
    for art in record["artifacts"]:
        parent = art.get("derived_from")
        if parent:
            derived_citations.setdefault(parent, []).extend((cid, art["id"]) for cid in cited_arts.get(art["id"], []))
    kinds = sorted({a["kind"] for a in record["artifacts"]})
    if not record["artifacts"]:
        return (f'<h2 id="evidence">{esc(t["index"])} <span class="count">0</span></h2>'
                f'<p class="empty-state">{esc(t["evidence_empty"])}</p>')
    headers = ["ID", t["preview"], t["kind"], t["run"], t["size"], t["dims"],
               t["time"], t["origin"], "SHA-256", t["cited"], t["status"]]
    parts = [f'<h2 id="evidence">{esc(t["index"])} <span class="count">{len(record["artifacts"])}</span></h2>',
             f'<div class="toolbar js-only"><select data-ef="kind" aria-label="{esc(t["kind"])}">'
             f'<option value="">{esc(t["kind_all"])}</option>'
             + "".join(f'<option value="{esc(k)}">{esc(k)}</option>' for k in kinds) + "</select>"
             f'<label><input type="checkbox" data-ef="uncited"> {esc(t["uncited_only"])}</label>'
             f'<label><input type="checkbox" data-ef="broken"> {esc(t["broken_only"])}</label>'
             f'<label class="search-field" for="evidence-search">{esc(t["evidence_search_label"])}'
             f'<input id="evidence-search" type="search" data-ef="q" placeholder="{esc(t["ev_search"])}" aria-describedby="evidence-count"></label>'
             f'<button type="button" class="btn" data-act="reset-evidence">{esc(t["reset"])}</button></div>',
             sort_picker("evidence", headers, t),
             filter_status("evidence", len(record["artifacts"]), t),
             f'<div class="wrap" tabindex="0" role="region" aria-labelledby="evidence"><table class="sortable responsive-table evidence-table" data-table="evidence" role="table">'
             f'<caption class="sr-only">{esc(t["index"])}</caption><thead><tr><th scope="col">ID</th><th scope="col">{esc(t["preview"])}</th>'
             f'<th scope="col">{esc(t["kind"])}</th><th scope="col">{esc(t["run"])}</th><th scope="col">{esc(t["size"])}</th><th scope="col">{esc(t["dims"])}</th>'
             f'<th scope="col">{esc(t["time"])}</th><th scope="col">{esc(t["origin"])}</th><th scope="col">SHA-256</th><th scope="col">{esc(t["cited"])}</th>'
             f'<th scope="col">{esc(t["status"])}</th></tr></thead><tbody>']
    for art in record["artifacts"]:
        intact = art["id"] not in broken
        thumb = (f'<a href="#lb-{esc(art["id"])}"><img class="thumb" loading="lazy" src="{href(art)}" alt="{esc(art["id"])}"></a>'
                 if intact and art["kind"] in IMAGE_KINDS else "")
        cited = cited_arts.get(art["id"], [])
        # A video is reviewed through its keyframes; credit it with the criteria citing them.
        via = derived_citations.get(art["id"], [])
        uncited = False
        if cited or via:
            cited_cell = " ".join([f'<a href="#{esc(cid)}">{esc(cid)}</a>' for cid in dict.fromkeys(cited)]
                                  + [f'<a href="#{esc(cid)}">{esc(cid)}</a> <span class="note">({esc(t["via"])} '
                                     f'{esc(frame)})</span>' for cid, frame in dict.fromkeys(via)])
        elif art["kind"] in ("screenshot", "keyframe", "video"):
            uncited = True
            cited_cell = f'<span class="note">{esc(t["uncited"])}</span>'
        else:
            cited_cell = ""
        dims = f'{art["width"]}×{art["height"]}' if art.get("width") else ""
        # Capture copies logs, JUnit and frames through a temporary directory; only these names mean something.
        if art.get("derived_from"):
            origin = f'← {art["derived_from"]}'
        else:
            origin = art.get("origin") or (art.get("source", "") if art.get("manual") else "")
        parts.append(f'<tr data-kind="{esc(art["kind"])}" data-uncited="{int(uncited)}" data-broken="{int(not intact)}" id="{esc(art["id"])}">'
                     f'<td data-label="ID"><a href="{href(art)}">{esc(art["id"])}</a></td>'
                     f'<td data-label="{esc(t["preview"])}" class="{"span-wide" if thumb else ""}">{thumb or "—"}</td>'
                     f'<td data-label="{esc(t["kind"])}" class="nw">{esc(art["kind"])}</td>'
                     f'<td data-label="{esc(t["run"])}" class="nw">{esc(art.get("run", t["manual"] if art.get("manual") else "")) or "—"}</td>'
                     f'<td data-label="{esc(t["size"])}" class="nw" data-sort="{art["bytes"]}">{esc(human_bytes(art["bytes"]))}</td><td data-label="{esc(t["dims"])}">{dims or "—"}</td>'
                     f'<td data-label="{esc(t["time"])}">{esc(when(art, t)) or "—"}</td>'
                     f'<td data-label="{esc(t["origin"])}" class="note span-wide" title="{esc(origin)}">{esc(origin) or "—"}'
                     + (f'<br>{esc(t["note"])}: {esc(art["note"])}' if art.get("note") else "")
                     + (producers(produced[art["id"]], t) if produced and produced.get(art["id"]) else "") + "</td>"
                     f'<td data-label="SHA-256" class="span-wide"><code title="{esc(art["sha256"])}">{esc(art["sha256"][:12])}</code>'
                     f'<details class="digest"><summary>{esc(t["full_digest"])}</summary><code>{esc(art["sha256"])}</code>{copy_button(art["sha256"], t)}</details></td>'
                     f'<td data-label="{esc(t["cited"])}" class="span-wide">{cited_cell or "—"}</td>'
                     f'<td data-label="{esc(t["status"])}" class="{"" if intact else "span-wide"}">{chip("ok") if intact else chip("failed")}'
                     + ("" if intact else f' <span class="note">{esc(broken[art["id"]])}</span>') + "</td></tr>")
    parts.append(f'</tbody></table></div><p class="empty js-only" role="status" data-empty="evidence" data-label="{esc(t["no_match"])}"></p>')
    return "".join(parts)


def runs_section(record, arts, broken, invalid, cited_tests, t, produced=None):
    if not record["runs"]:
        return (f'<h2 id="runs">{esc(t["runs"])} <span class="count">0</span></h2>'
                f'<p class="empty-state">{esc(t["runs_empty"])}</p>')
    parts = [f'<h2 id="runs">{esc(t["runs"])} <span class="count">{len(record["runs"])}</span></h2>'
             f'<div class="wrap" tabindex="0" role="region" aria-labelledby="runs"><table class="runs responsive-table" role="table">'
             f'<caption class="sr-only">{esc(t["runs"])}</caption><thead><tr><th scope="col">ID</th>'
             f'<th scope="col">{esc(t["level"])}</th><th scope="col">{esc(t["label"])}</th><th scope="col">{esc(t["commit"])}</th><th scope="col">{esc(t["exit"])}</th>'
             f'<th scope="col">{esc(t["tests"])}</th><th scope="col">{esc(t["duration"])}</th><th scope="col">{esc(t["log"])}</th>'
             f'<th scope="col">{esc(t["problem"])}</th></tr></thead><tbody>']
    for run in record["runs"]:
        j = run.get("junit")
        results = (esc(t["junit"].format(passed=j["passed"], tests=j["tests"], failing=j["failures"] + j["errors"] + j.get("flaky", 0),
                                         skipped=j["skipped"])) + case_bar(j) if j else
                   esc(t["timed"].format(n=len(run["samples"]), wall=metric_value(
                       "wall_s", statistics.median(s["wall_s"] for s in run["samples"]))))
                   if run.get("samples") else esc(run.get("junit_problem", "—")))
        log = arts.get(run.get("log"))
        log_cell = f'<a href="{href(log)}">{esc(log["id"])}</a>' if log and log["id"] not in broken else "—"
        def usable(art_id):
            # A missing or altered copy is not linked: its index row says what is wrong with it.
            return arts.get(art_id) if art_id not in broken else None
        overlays = "".join(f'<br><span class="note">{esc(t["overlay"])} {link(usable(run.get("overlay_artifact")), Path(o).name)} '
                           f'sha256:{esc(str((run.get("overlay_sha256") or {}).get(o, ""))[:12])}</span>'
                           for o in run.get("overlay", []))
        for key in ("demo_spec", "video_spec"):
            overlays += "".join(f'<br><span class="note">{esc(t[key])} {link(usable(a), Path(o).name)} '
                                f'sha256:{esc(str((run.get(f"{key}_sha256") or {}).get(o, ""))[:12])}</span>'
                                for o, a in zip(run.get(key, []), run.get(f"{key}_artifacts", [])))
        if run.get("mutation"):
            overlays += f'<br><span class="note">{link(usable(run["mutation"]), "mutation.diff")}</span>'
        if run.get("dirty_reason"):
            overlays += f'<br><span class="note">{esc(run["dirty_reason"])}</span>'
        # A base or mutant run is a counterexample: changed on purpose, so "dirty" is expected there.
        state = (t["counter"] if run["label"] != "head" else t["dirty"]) if run.get("dirty") else ""
        problem = invalid.get(run["id"], "")
        parts.append(f'<tr id="{esc(run["id"])}"><td data-label="ID" class="nw">{esc(run["id"])}</td><td data-label="{esc(t["level"])}">{esc(run["level"])}</td>'
                     f'<td data-label="{esc(t["label"])}" class="nw">{esc(run["label"])}</td><td data-label="{esc(t["commit"])}" class="span-wide"><code>{esc(run["commit"][:12])}</code>'
                     + (f' ({esc(state)})' if state else "") + overlays + "</td>"
                     f'<td data-label="{esc(t["exit"])}">{esc("—" if run.get("exit_code") is None else run["exit_code"])}</td><td data-label="{esc(t["tests"])}" class="span-wide">{results}</td>'
                     f'<td data-label="{esc(t["duration"])}" data-sort="{esc(run.get("duration_s") if run.get("duration_s") is not None else "")}">'
                     f'{esc(run.get("duration_s"))}</td>'
                     f'<td data-label="{esc(t["log"])}" class="nw">{log_cell}</td><td data-label="{esc(t["problem"])}" class="note span-wide">'
                     + (f'<span class="chip failed">✕</span> {esc(problem)}' if problem else "—") + "</td></tr>")
        parts.append(f'<tr class="detail"><td colspan="9">{run_details(run, arts, broken, cited_tests, t, produced)}</td></tr>')
    parts.append("</tbody></table></div>")
    return "".join(parts)


def case_bar(junit):
    """Passed, failing and skipped cases as one proportional bar; the text beside it has the counts."""
    failing = junit["failures"] + junit["errors"] + junit.get("flaky", 0)
    shares = [("passed", junit["passed"]), ("failed", failing), ("skipped", junit["skipped"])]
    total = sum(n for _, n in shares)
    if not total:
        return ""
    return ('<span class="cases" aria-hidden="true">' + "".join(
        f'<span class="{k}" style="width:{100 * n / total:.2f}%"></span>' for k, n in shares if n) + "</span>")


def run_details(run, arts, broken, cited_tests, t, produced=None):
    """The run's command, capture problems, JUnit cases and screenshots, folded under its table row."""
    parts = []
    cases = (run.get("junit") or {}).get("cases", [])
    problems = run.get("capture_problems", []) + ([run["checkout_problem"]] if run.get("checkout_problem") else [])
    command = " ".join(shlex.quote(arg) for arg in run.get("command", []))
    cited_here = {test: (order, ids) for order, ((rid, test), ids) in enumerate(cited_tests.items())
                  if rid == run["id"]}
    # As case_bar counts them: a skipped case is neither a pass nor a failure.
    failing = sum(c["status"] not in ("passed", "skipped") for c in cases)
    parts.append(f'<details{" open" if run.get("label") == "head" and failing else ""}>'
                 f'<summary>{esc(t["cases"])} {len(cases)}'
                 + (f' · <span class="failed">✕ {failing}</span>' if failing else "")
                 + (f' · {esc(t["problems"])} {len(problems)}' if problems else "") + "</summary>"
                 f'<p class="note">{esc(t["command"])}: <code class="cmd">{esc(command)}</code>{copy_button(command, t)}<br>'
                 f'{esc(t["cwd"])}: <code class="cmd">{esc(run.get("cwd", ""))}</code></p>')
    if problems:
        parts.append("<ul>" + "".join(f'<li class="note">{esc(p)}</li>' for p in problems) + "</ul>")
    if cases:
        parts.append('<div class="wrap"><table><tbody>')
        # One chip per validated case status (at most five), not two escapes per case.
        chips = {}
        for case in cases:
            # Generate the evaluator's bounded set of spellings once per case, then restore
            # citation order. One case can share spellings, and one selector can cite many cases.
            matches = sorted((cited_here[test] for test in set(case_selectors(case)) if test in cited_here),
                             key=lambda match: match[0]) if cited_here else []
            ids = [cid for _, owners in matches for cid in owners]
            name = f'{case.get("classname", "")}::{case["name"]}' if case.get("classname") else case["name"]
            if case.get("project"):
                name = f'{case["project"]}::{name}'
            links = " ".join(f'<a href="#{esc(cid)}">{esc(cid)}</a>' for cid in dict.fromkeys(ids)) if ids else ""
            # The failure message lets a reader judge a counterexample's reason (falsification.md).
            message = (f'<br><span class="note">{esc(case["message"])}</span>'
                       if case.get("message") and case["status"] != "passed" else "")
            status = case["status"]
            status_chip = chips.get(status)
            if status_chip is None:
                status_chip = chips[status] = chip(status)
            parts.append(f'<tr class="{"cited" if ids else ""}"><td>{status_chip}</td>'
                         f'<td><code>{esc(name)}</code>{message}</td><td>{links}</td></tr>')
        parts.append("</tbody></table></div>")
    media_ids = [a for a in run.get("artifacts", []) if a in arts and a not in broken
                 and arts[a]["kind"] == "screenshot"]
    if media_ids:
        parts.append('<div class="strip">' + "".join(media(arts[a], t, produced=produced) for a in media_ids) + "</div>")
    parts.append("</details>")
    return "".join(parts)


def run_link(run_id, run_ids):
    """A link to the run's row, or the bare ID when the record has no such run."""
    return f'<a href="#{esc(run_id)}">{esc(run_id)}</a>' if run_id in run_ids else f"<code>{esc(run_id)}</code>"


def level_gaps(result):
    """(level, its Outcome) for each required level that is not ok. Empty when the declared verdict is the
    more cautious one: then the rationale is the reason, not the evidence."""
    if result["effective"] != result["computed"] or result["computed"] == "NotApplicable":
        return []
    return [(lvl, outcome) for lvl, outcome in result["levels"].items() if outcome.status != "ok"]


def use_case_reasons(c, result, t):
    """Each use-case problem that holds the criterion back, whatever its own levels say."""
    gap = use_case_gap(c["id"], result)
    if gap == "uncovered":
        return [t["no_use_case"]]
    return [f"{uid}: {problem}" for uid, use_case in result["use_cases"].items() if use_case["status"] != "Verified"
            for problem in use_case.get("problems") or [use_case["status"]]] if gap else []


def next_moves(c, result, t):
    """The attention list's reason for one criterion: per level that falls short, what is wrong and
    what to do next in the reader's language, then the evaluator's note itself, folded."""
    moves = []
    for lvl, outcome in level_gaps(result):
        what, step, command = t["causes"][outcome.cause]
        moves.append(f'<span class="move"><strong>{esc(lvl)}</strong> {chip(outcome.status)} {esc(what)}'
                     f'<span class="next">{esc(t["next"])}: {esc(step)}'
                     + (f'<code class="cmd">{esc(command)}</code>' if command else "") + "</span></span>")
    if (result["effective"] == result["computed"] and result["computed"] not in ("Verified", "NotApplicable")
            and use_case_gap(c["id"], result)):
        moves.append(f'<span class="move"><strong>{esc(t["use_cases"])}</strong>'
                     f'<span class="next">{esc(t["next"])}: {esc(t["review_use_cases"])}</span></span>')
    note = verdict_reason(c, result)
    if not moves:
        steps = criterion_steps(c, result, t)
        return (f'<span class="note">{esc(verdict_reason(c, result, t))}</span>'
                + (f'<span class="next">{esc(t["next"])}: {esc(" ".join(steps))}</span>' if steps else ""))
    return "".join(moves) + (f'<details class="raw"><summary>{esc(t["note_detail"])}</summary>'
                             f'<span class="note">{esc(note)}</span></details>')


def criterion_steps(c, result, t):
    """Actions implied by the effective verdict, including gaps outside individual levels."""
    if result["effective"] in ("Verified", "NotApplicable"):
        return []
    if result["effective"] != result["computed"]:
        return [t["review_declaration"]]
    steps = [t["causes"][outcome.cause][1] for _, outcome in level_gaps(result)]
    if use_case_gap(c["id"], result):
        steps.append(t["review_use_cases"])
    if not steps:
        steps.append(t["plan_levels"])      # without levels or use cases, nothing has been asked of the evidence
    return list(dict.fromkeys(steps))


def verdict_reason(c, result, t=None):
    """Why a criterion is not Verified: its rationale when declared out of scope or more cautious than
    the evidence, else its evidence gaps."""
    t = t or TEXT["en"]
    if result["computed"] == "NotApplicable":
        return c.get("rationale", "") or t["no_rationale"]
    if result["effective"] != result["computed"]:
        return (t["declared_reason"].format(effective=result["effective"], computed=result["computed"])
                + (f'; {c["rationale"]}' if c.get("rationale") else ""))
    if result["computed"] == "Verified":
        return ""   # every required level is ok: nothing to explain
    reasons = [f"{lvl}: {outcome.note}" for lvl, outcome in level_gaps(result)] + use_case_reasons(c, result, t)
    return "; ".join(reasons) or t["no_levels"]


def readable_reason(c, result, t):
    """Localized level causes without dropping independent use-case gaps or cautious verdicts."""
    if result["computed"] in ("Verified", "NotApplicable") or result["effective"] != result["computed"]:
        return verdict_reason(c, result, t) or t["verified_reason"]
    reasons = ([f'{lvl}: {t["causes"][outcome.cause][0]}' for lvl, outcome in level_gaps(result)]
               + use_case_reasons(c, result, t))
    return "; ".join(reasons) or verdict_reason(c, result, t)


def verdict_tally(evaluation):
    tally = {v: 0 for v in VERDICTS}
    for result in evaluation.values():
        tally[result["effective"]] += 1
    return tally


def summary_lines(record, evaluation, t=None, broken=None, gate=None):
    t = t or TEXT["en"]
    tally = verdict_tally(evaluation)
    counts = " · ".join(f"{verdict} {count}" for verdict, count in tally.items() if count) or t["empty"]
    meta = record.get("meta", {})
    heading = f'{t["feature"]}: {meta["feature"]} · ' if meta.get("feature") else ""
    if gate is not None:
        tone, _ = conclusion(tally, broken or {}, gate)
        heading = f'{t[tone]} · ' + heading
    lines = [one_line(heading + counts)]
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        if result["effective"] == "Verified":
            continue
        steps = criterion_steps(c, result, t)
        requirement = f'{c["statement"]} — ' if c.get("statement") else ""
        lines.append(one_line(f"{c['id']} {result['effective']}: {requirement}{verdict_reason(c, result, t)}"
                              + (f' → {t["cli_next"]}: {"; ".join(steps)}' if steps else "")))
    if gate is not None:
        lines.append(one_line(f'{t["md_gate"]}: ' + (counted(t, "gate_n", len(gate)) if gate else t["gate_ok"])))
    return lines


def deliverable_lines(out, record, t, broken=None, invalid=None):
    """Always name all five deliverables, without presenting stale demos as current.

    Artifact paths come from the validated record; the demo's status is shared
    with the gate. Keep spaces in paths intact and escape terminal controls.
    """
    from scenarios import demo_status

    out = Path(out).resolve()
    if broken is None or invalid is None:
        _, found_broken, found_invalid = evaluate_all(out, record)
        broken = found_broken if broken is None else broken
        invalid = found_invalid if invalid is None else invalid

    def path_text(path):
        # one_line() collapses whitespace and would change real filenames.
        escaped = str(path).translate({code: ascii(chr(code))[1:-1] for code in PRINTED_CONTROLS})
        return escaped.encode("utf-8", "backslashreplace").decode("utf-8")

    specification, _, report, _ = TEST_DOCS
    lines = [f'{t["deliverables"]}:',
             f'{t["dashboard_path"]}: {path_text(out / "dashboard.html")}',
             f'{t["summary_path"]}: {path_text(out / "summary.html")}',
             f'{t["specification_path"]}: {path_text(out / specification)}',
             f'{t["report_path"]}: {path_text(out / report)}']
    run, problems, fresh, latest = demo_status(out, record, broken=broken, invalid=invalid)
    movie = fresh or latest
    if movie is None:
        detail = t["demo_none"] if run is not None and not problems else t["demo_missing"]
    else:
        detail = path_text(out / movie["path"])
        if movie["id"] in broken:
            detail += f' ({t["demo_unavailable"]} {one_line(broken[movie["id"]])})'
        elif not fresh:
            detail += f' ({t["demo_stale"]})'
        if not fresh and (run is None or problems):
            detail += f' {t["demo_blocked"]}'
    if problems:
        detail += " " + one_line("; ".join(problems))
    lines.append(f'{t["demo_path"]}: {detail}')
    return lines


def conclusion(tally, broken, gate):
    """The page's answer to "is there a problem?": bad when a criterion failed or evidence changed,
    warn when something is unverified or the gate objects, neutral when every criterion is out of
    scope, good otherwise. Returns the tone and the message keys with their counts."""
    total = sum(tally.values())
    unverified = tally["Partial"] + tally["Unverified"]
    applicable = total - tally["NotApplicable"]
    if tally["Failed"] or broken:
        tone = "bad"
        lines = [("bad_failed", tally["Failed"]), ("bad_broken", len(broken)), ("open_body", unverified)]
    elif not total:
        tone, lines = "warn", [("empty", 0)]
    elif unverified or gate:
        tone, lines = "warn", [("open_body", unverified)] + ([("no_failure", 0)] if unverified else [])
    elif not applicable:
        tone, lines = "neutral", [("na_body", total)]
    else:
        tone, lines = "good", [("good_body", applicable)]
    lines = [(k, n) for k, n in lines if n or k in ("empty", "no_failure", "good_body")]
    if gate:
        lines.append(("gate_body", len(gate)))
    return tone, lines


def meter(part, whole):
    """A thin share bar under a KPI figure; the figure above it carries the value for screen readers."""
    share = 100 * part / whole if whole else 0
    return f'<span class="meter" aria-hidden="true"><span style="width:{share:.2f}%"></span></span>'


def hero(record, evaluation, tally, broken, invalid, gate, t, change=""):
    tone, lines = conclusion(tally, broken, gate)
    total = sum(tally.values())
    applicable = total - tally["NotApplicable"]
    lead = ("" if t is TEXT["ja"] else " ").join(counted(t, k, n) for k, n in lines)
    if tone == "good" and tally["NotApplicable"]:
        lead = lead.rstrip("。.") + t["na_note"].format(n=tally["NotApplicable"]) + ("。" if lead.endswith("。") else ".")
    intact = len(record["artifacts"]) - len(broken)
    counting = len(record["runs"]) - len(invalid)
    meta = record["meta"]
    observations = [obs for c in record["criteria"] for obs in c.get("observations", [])]
    others = sum(reviewer_kind(obs, meta.get("assessor")) == "other" for obs in observations)
    # Red means what it means everywhere else on the page, a failure or changed evidence; a gap is amber.
    kpis = [(t["kpi_verified"], f'{tally["Verified"]}<small> / {applicable}</small>' + meter(tally["Verified"], applicable),
             "cool" if tally["Verified"] < applicable else ""),
            (t["kpi_evidence"], f'{intact}<small> / {len(record["artifacts"])}</small>' + meter(intact, len(record["artifacts"])),
             "hot" if broken else ""),
            (t["kpi_runs"], f'{counting}<small> / {len(record["runs"])}</small>' + meter(counting, len(record["runs"])),
             "cool" if invalid else ""),
            # Declared names, not evidence: no tone, so it never reads as a pass or a failure.
            (t["kpi_reviewers"], f'{others}<small> / {len(observations)}</small>', ""),
            (t["gate"], esc(counted(t, "gate_n", len(gate)) if gate else t["gate_ok"]), "cool" if gate else "")]
    parts = [f'<section class="hero {tone}{" compact" if change else ""}" id="overview" aria-labelledby="verdict"><div class="hero-main masthead">'
             f'<div class="hero-icon" aria-hidden="true">{ICON[tone]}</div><div>'
             f'<p class="feature-name">{esc(meta.get("feature", ""))}</p>'
             f'<p class="eyebrow">{esc(t["conclusion"])}</p><h1 id="verdict">{esc(t[tone])}</h1>'
             f'<p class="lead">{esc(lead + change_view.caveat(change, "ja" if t is TEXT["ja"] else "en"))}</p></div></div>', change,
             '<p class="report-links">'
             + (f'<a class="btn primary" href="#attention">{esc(t["review_attention"])}</a>'
                if gate or any(e["effective"] not in ("Verified", "NotApplicable") for e in evaluation.values())
                else f'<a class="btn primary" href="#criteria">{esc(t["review_criteria"])}</a>')
             + f'<a class="btn" href="summary.html">{esc(t["client_summary"])}</a></p>',
             '<div class="kpis">' + "".join(
                 f'<dl class="kpi{" " + mood if mood else ""}"><dt>{esc(label)}</dt><dd>{value}</dd></dl>'
                 for label, value, mood in kpis) + "</div>"]
    if total:
        parts.append('<div class="bar" role="img" aria-label="' + esc(", ".join(
            f"{v} {n}" for v, n in tally.items() if n)) + '">' + "".join(
            f'<span class="{v}" style="width:{100 * n / total:.2f}%"></span>' for v, n in tally.items() if n) + "</div>")
    # These chips are also the verdict filter of the criteria below, so the counts are shown once.
    parts.append(f'<p class="tally" role="group" aria-label="{esc(t["verdicts_label"])}">' + "".join(
        f'<a href="#criteria" class="{esc(v)}" data-vf="{esc(v)}">{esc(t["tally"].format(verdict=v, count=n, total=total))}</a>'
        for v, n in tally.items() if n) + "</p>")
    parts.append(f'<p class="scope">{esc(t["report_scope"])}</p>'
                 f'<p class="meta">{esc(t["head"])}: <code title="{esc(meta["head"])}">{esc(meta["head"][:12])}</code>{copy_button(meta["head"], t)}'
                 + (f' · {esc(t["base"])}: <code title="{esc(meta["base"])}">{esc(meta["base"][:12])}</code>' if meta.get("base") else "")
                 + (f' · {esc(t["assessor"])}: {esc(meta["assessor"])}' if meta.get("assessor") else "")
                 + (f' · {esc(t["created"])}: {esc(meta["created"])}' if meta.get("created") else "") + "</p></section>")
    # What a reader must look at, most urgent first; nothing when the conclusion is good.
    pending = sorted((c for c in record["criteria"] if evaluation[c["id"]]["effective"] not in ("Verified", "NotApplicable")),
                     key=lambda c: SEVERITY[evaluation[c["id"]]["effective"]])
    if pending or gate:
        items = [f'<li><a href="#{esc(c["id"])}" class="nw">{esc(c["id"])}</a> {chip(evaluation[c["id"]]["effective"])}'
                 f'<span class="what">{esc(c.get("statement", ""))}'
                 f'{next_moves(c, evaluation[c["id"]], t)}{disagreements(c, meta.get("assessor"), t)}</span></li>'
                 for c in pending]
        items += [f'<li><span class="vio">{esc(t["violation"])}</span><span class="what">{esc(v)}</span></li>' for v in gate]
        parts.append(f'<section class="attention {tone}" id="attention"><h2>{esc(t["attention"])} '
                     f'<span class="count">{len(pending) + len(gate)}</span></h2>'
                     + (f'<p class="note">{esc(t["gate_note"])}</p>' if gate else "")
                     + "<ol>" + "".join(items) + "</ol></section>")
    return tone, "".join(parts)


def recheck(record, arts, broken, cited_arts, digest, t):
    """How a reader re-checks the page without trusting whoever made it: the gate, the record's digest
    and one evidence file's, with what a hash does not prove. Folded, so the conclusion stays first."""
    # The example file is one a criterion cites, a picture when there is one: what a reader doubts first.
    intact = [a for a in record["artifacts"] if a["id"] not in broken]
    sample = next((a for a in intact if a["id"] in cited_arts and a["kind"] in IMAGE_KINDS),
                  next((a for a in intact if a["id"] in cited_arts), intact[0] if intact else None))
    steps = [(t["recheck_gate"], "python3 <skill>/scripts/contract_check.py ."),
             (t["recheck_record"].format(sha=digest), f"shasum -a 256 {RECORD}")]
    if sample:
        from validation import artifact_path
        steps.append((t["recheck_file"].format(id=sample["id"], sha=sample["sha256"]),
                      "shasum -a 256 " + shlex.quote(artifact_path(sample["path"]).as_posix())))
    return (f'<section class="card recheck" id="recheck"><details><summary>{esc(t["recheck"])}</summary>'
            f'<p class="note">{esc(t["recheck_lead"])}</p><ol>'
            + "".join(f'<li>{esc(what)}<br><code class="cmd">{esc(command)}</code>{copy_button(command, t)}</li>'
                      for what, command in steps)
            + f'</ol><p class="note">{esc(t["recheck_limit"])}</p></details></section>')


def lineage(record, evaluation, t):
    """Where this verification came from: the output directory it replaces (record.py init --previous),
    whether that record is still the one pinned, and how each criterion's verdict moved. Display only:
    nothing of the earlier directory counts here."""
    previous = record["meta"].get("previous")
    if not previous:
        return ""
    path = Path(previous["path"]) / RECORD
    try:
        same = hashlib.sha256(path.read_bytes()).hexdigest() == previous["sha256"]
        state = t["prev_same"] if same else t["prev_changed"]
        mood = "" if same else " changed"
    except OSError:
        state, mood = t["prev_gone"], " gone"
    before = previous["verdicts"]
    now = {cid: result["effective"] for cid, result in evaluation.items()}
    moved = [f'<li><a href="#{esc(cid)}">{esc(cid)}</a> {chip(before[cid])} → {chip(now[cid])}</li>'
             for cid in now if cid in before and before[cid] != now[cid]]
    added = [cid for cid in now if cid not in before]
    dropped = [cid for cid in before if cid not in now]
    kept = [cid for cid in now if cid in before and before[cid] == now[cid]]
    lines = moved + ([f'<li>{esc(t["prev_kept"].format(ids=", ".join(kept)))}</li>'] if kept else [])
    lines += [f'<li>{esc(t["prev_new"].format(ids=", ".join(added)))}</li>'] if added else []
    lines += [f'<li>{esc(t["prev_dropped"].format(ids=", ".join(dropped)))}</li>'] if dropped else []
    return (f'<section class="card lineage{mood}" id="lineage"><h2>{esc(t["prev_title"])}</h2>'
            f'<p class="note">{esc(t["prev_record"])} <code title="{esc(previous["path"])}">{esc(Path(previous["path"]).name)}</code> '
            f'SHA-256 <code>{esc(previous["sha256"][:12])}</code> · {esc(state)} · head '
            f'<code>{esc(previous["head"][:12])}</code> → <code>{esc(record["meta"]["head"][:12])}</code></p>'
            f'<ul>{"".join(lines)}</ul><p class="note">{esc(t["prev_note"])}</p></section>')


def profile_section(record, t):
    """What the diff profile (record.py init --profile auto) required and waived, and the files it classified."""
    profile = record["meta"].get("profile")
    if not profile:
        return ""
    waived = [name for name in diff_profile.requirements({"app"}) if name not in profile["requires"]]
    surfaces = {}
    for path, surface in profile["files"]:
        surfaces.setdefault(surface, []).append(path)
    files = "".join(f'<li>{esc(t["prof_surface"][surface])} ({len(paths)}): '
                    + ", ".join(f"<code>{esc(path)}</code>" for path in paths) + "</li>"
                    for surface, paths in surfaces.items())
    return (f'<section class="card lineage" id="profile"><h2>{esc(t["prof_title"])}</h2>'
            + (f'<p class="note">{esc(t["prof_waived"])}: {esc(", ".join(t["prof_req"][name] for name in waived))}</p>'
               if waived else "")
            + f'<p class="note">{esc(t["prof_files"])}</p><ul>{files}</ul><p class="note">{esc(t["prof_note"])}</p></section>')


def action_lists(record, t):
    """Decisions, limitations and next steps: what a reader acts on, so they follow the conclusion
    instead of trailing the evidence they are drawn from."""
    compact = not any(record.get(key) for key in ("decisions", "limitations", "next_steps"))
    parts = [f'<section class="actions"><h2>{esc(t["actions"])}</h2>'
             f'<div class="lists{" compact" if compact else ""}">']
    for section in ("decisions", "limitations", "next_steps"):
        items = record.get(section, [])
        parts.append(f'<section id="{section}"><h3>{esc(t[section])} <span class="count">{len(items)}</span></h3>'
                     + ("<ul>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>" if items
                        else f'<p class="note">{esc(t["not_recorded"])}</p>') + "</section>")
    return "".join(parts) + "</div></section>"


def filter_status(kind, total, t):
    return (f'<p class="filter-count js-only" id="{kind}-count" role="status" aria-live="polite" aria-atomic="true" '
            f'data-count="{kind}" data-label="{esc(t["showing"])}">'
            f'{esc(t["showing"].format(shown=total, total=total))}</p>')


def sort_picker(kind, headers, t):
    """A native control keeps every sort available when the table becomes cards."""
    options = [f'<option value="">{esc(t["sort_default"])}</option>']
    for index, label in enumerate(headers):
        for direction in ("asc", "desc"):
            options.append(f'<option value="{index}:{direction}">'
                           f'{esc(t["sort_" + direction].format(label=label))}</option>')
    return (f'<label class="sort-field js-only" for="{kind}-sort">{esc(t["sort_by"])}'
            f'<select id="{kind}-sort" data-sort-table="{kind}" '
            f'aria-label="{esc(t["sort_by"])}: {esc(t["criteria"] if kind == "criteria" else t["index"])}">'
            + "".join(options) + '</select></label>')


def criteria_matrix(record, evaluation, tally, t):
    # Only levels some criterion requires get a column, and the reason sits under the criterion,
    # so a verdict and why it holds stay in one view at desktop widths.
    used = [lvl for lvl in LEVELS if any(lvl in r["levels"] for r in evaluation.values())]
    if not record["criteria"]:
        return (f'<h2 id="criteria">{esc(t["criteria"])} <span class="count">0</span></h2>'
                f'<p class="empty-state">{esc(t["criteria_empty"])}</p>')
    headers = ["ID", t["effective"], *used]
    parts = [f'<h2 id="criteria">{esc(t["criteria"])} <span class="count">{len(record["criteria"])}</span></h2>',
             f'<details class="reading-guide"><summary>{esc(t["reading_guide"])}</summary>'
             + "".join(f'<p class="note">{esc(t[key])}</p>' for key in ("verdict_legend", "level_legend", "gate_legend")) + "</details>",
             f'<div class="toolbar js-only"><div class="seg" role="group" aria-label="{esc(t["verdicts_label"])}">'
             f'<button type="button" class="btn" data-vf="all" aria-pressed="true">{esc(t["all"])}</button>'
             f'<button type="button" class="btn" data-vf="issues" aria-pressed="false">{esc(t["issues"])}</button></div>'
             f'<label class="search-field" for="criteria-search">{esc(t["search_label"])}'
             f'<input id="criteria-search" type="search" data-search="criteria" placeholder="{esc(t["search"])}" aria-describedby="criteria-count"></label>'
             f'<button type="button" class="btn" data-act="reset-criteria">{esc(t["reset"])}</button></div>',
             sort_picker("criteria", headers, t),
             filter_status("criteria", len(record["criteria"]), t),
             f'<p class="view-memory js-only" data-view-memory hidden>{esc(t["view_saved"])}</p>',
             f'<div class="wrap" tabindex="0" role="region" aria-labelledby="criteria"><table class="sortable responsive-table" data-table="criteria" role="table">'
             f'<caption class="sr-only">{esc(t["criteria_caption"])}</caption><thead><tr><th scope="col">ID</th><th scope="col">{esc(t["effective"])}</th>'
             + "".join(f'<th scope="col">{esc(lvl)}</th>' for lvl in used) + '</tr></thead><tbody>']
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        cells = "".join(
            f'<td data-label="{esc(lvl)}" class="lv lv-{esc(result["levels"][lvl][0])}" title="{esc(result["levels"][lvl][1])}">'
            f'{chip(result["levels"][lvl][0])}</td>'
            if lvl in result["levels"] else f'<td data-label="{esc(lvl)}" class="lv lv-none">–</td>' for lvl in used)
        reason = verdict_reason(c, result)
        declared = c.get("verdict")
        differs = ("" if declared == result["computed"] else
                   f'<span class="sub nw">{esc(t["declared"])} {esc(declared or "—")} · '
                   f'{esc(t["computed"])} {esc(result["computed"])}</span>')
        text = " ".join((c["id"], c.get("statement", ""), reason)).lower()
        parts.append(f'<tr data-cid="{esc(c["id"])}" data-verdict="{esc(result["effective"])}" data-text="{esc(text)}">'
                     f'<td data-label="ID"><a href="#{esc(c["id"])}">{esc(c["id"])}</a><span class="sub">{esc(c.get("statement", ""))}</span>'
                     + (f'<span class="why">{esc(t["reason"])}: {esc(reason)}</span>' if reason else "")
                     + f'</td><td data-label="{esc(t["effective"])}" data-sort="{SEVERITY[result["effective"]]}">{chip(result["effective"])}{differs}</td>{cells}</tr>')
    parts.append(f'</tbody></table></div><p class="empty js-only" role="status" data-empty="criteria" data-label="{esc(t["no_match"])}"></p>')
    return "".join(parts)


def md_cell(value):
    """Literal record text in a Markdown heading, table cell or list item, kept on one line."""
    # Escape HTML first so tags and existing entities remain text. Leave the generated entity
    # delimiters alone, and escape Markdown syntax including heading closers and inline links.
    return html.escape(one_line(str(value)), quote=False).translate(
        str.maketrans({char: "\\" + char for char in "\\`*_{}[]()#+-.!|~"}))


def pr_markdown(record, evaluation, gate, digest, t, broken=None):
    """The verification as Markdown for a pull request: the scope (feature, head, base), the verdicts,
    every requirement and its effective verdict, reasons and next actions, the gate as of rendering,
    the record's SHA-256 with how to check it, and the scope sentence. No generated local paths."""
    meta = record["meta"]
    tally = verdict_tally(evaluation)
    tone, messages = conclusion(tally, broken or {}, gate)
    lead = ("" if t is TEXT["ja"] else " ").join(counted(t, key, n) for key, n in messages)
    lines = [f'### {t["md_title"]}: {md_cell(meta.get("feature", ""))}', "",
             f'**{t["conclusion"]}: {t[tone]}** — {lead}', "",
             f'- {t["head"]}: `{meta["head"][:12]}`' + (f' · {t["base"]}: `{meta["base"][:12]}`' if meta.get("base") else ""),
             f'- {t["summary"]}: ' + (" · ".join(f"{v} {n}" for v, n in tally.items() if n) or t["empty"]),
             f'- {t["md_gate"]}: ' + (counted(t, "gate_n", len(gate)) if gate else t["gate_ok"])]
    if record["criteria"]:
        lines += ["", f'| ID | {t["statement"]} | {t["effective"]} | {t["reason"]} | {t["next"]} |', "|---|---|---|---|---|"]
        for c in sorted(record["criteria"], key=lambda c: SEVERITY[evaluation[c["id"]]["effective"]]):
            result = evaluation[c["id"]]
            cells = (c.get("statement", ""), result["effective"], readable_reason(c, result, t),
                     "; ".join(criterion_steps(c, result, t)) or "—")
            # Keep stable IDs searchable in the Markdown source as well as the rendered table.
            cid = md_cell(c["id"]).replace("\\-", "-")
            lines.append(f"| {cid} | " + " | ".join(md_cell(cell) for cell in cells) + " |")
    for section in ("decisions", "limitations", "next_steps"):
        if record.get(section):
            lines += ["", f'#### {t[section]}', ""] + [f'- {md_cell(item)}' for item in record[section]]
    if gate:
        lines += ["", f'<details><summary>{t["md_violations"]}</summary>', ""]
        lines += [f"- {md_cell(v)}" for v in gate] + ["", "</details>"]
    lines += ["", f'{t["md_check"]} `{digest}`', "", "```sh", f"shasum -a 256 {RECORD}",
              "python3 <skill>/scripts/contract_check.py .", "```", "", f'> {t["md_scope"].format(head=meta["head"][:12])}']
    return "\n".join(lines)


def render_locked(out, lang, markdown=False):
    from testdocs import PAGES, TEXT as DOC_TEXT, render_test_documents

    record = load(out)
    lang = lang or record["meta"].get("lang", "ja")
    t = TEXT[lang]
    # Keep the scenario results for the page before applying their criterion ceilings.
    # Re-evaluating them would reread every manifest and checkpoint attachment.
    evaluation, broken, invalid = evaluate_all(out, record, include_use_cases=False)
    use_case_results = {}
    if record.get("use_cases") or record["meta"].get("require_use_cases"):
        from scenarios import apply_use_case_ceilings, evaluate_use_cases
        use_case_results = evaluate_use_cases(out, record, evaluation=evaluation, broken=broken, invalid=invalid)
        apply_use_case_ceilings(record, evaluation, use_case_results)
    # These parsed snapshots belong only to this render; the next invocation checks
    # the files again, including their hashes, even if size and mtime are unchanged.
    import erd
    snapshots = erd.snapshots(out, record, broken)
    schemas = snapshots[0]
    gate = list(record_violations(record, evaluation, broken, use_case_evaluation=use_case_results, out=out,
                                  schema_snapshots=snapshots))
    # No check counts a dirty head run, but evaluate_all's run problems do not name it: the page does.
    uncounted = {**{run["id"]: t["dirty_run"].format(id=run["id"]) for run in record["runs"]
                    if run["label"] == "head" and run.get("dirty")}, **invalid}
    arts = {a["id"]: a for a in record["artifacts"]}
    meta = record["meta"]
    digest = hashlib.sha256((out / RECORD).read_bytes()).hexdigest()
    cited_arts, cited_tests = citations(record)
    tally = verdict_tally(evaluation)
    change, changes = change_view.panel(out, record, evaluation, broken, lang, use_case_results)
    tone, top = hero(record, evaluation, tally, broken, uncounted, gate, t, change)
    texts = read_texts(out, record, broken)
    produced = produced_by(record, invalid, broken)
    overview = comparison(record, evaluation, arts, broken, t, texts, out, produced)
    pending = sum(r["effective"] not in ("Verified", "NotApplicable") for r in evaluation.values()) + len(gate)
    sections = [("overview", t["overview"], None), ("attention", t["attention"], pending or None),
                ("test-documents", t["test_documents"], None),
                ("recheck", t["recheck"], None),
                *((k, t[k], len(record.get(k, []))) for k in ("decisions", "limitations", "next_steps")),
                *(([("use-cases", t["use_cases"], len(record["use_cases"]))]) if record.get("use_cases") else []),
                *(([("schema", t["schema"], len(schemas))]) if schemas else []),
                ("criteria", t["criteria"], len(record["criteria"])), ("compare", t["compare"], overview.count('<div class="pair ')),
                ("details", t["details"], len(record["criteria"])), ("evidence", t["index"], len(record["artifacts"])),
                ("runs", t["runs"], len(record["runs"]))]
    sections = [s for s in sections if s[0] not in ("attention", "compare", "details") or s[2]]
    # The sidebar: every section with its count, then every criterion by verdict, followed as the page scrolls.
    jump = (f'<div class="mobile-jump js-only"><label for="report-jump">{esc(t["jump_to"])}</label>'
            '<select id="report-jump" data-jump><option value="">—</option>'
            f'<optgroup label="{esc(t["sections"])}">'
            + "".join(f'<option value="{esc(sid)}">{esc(label)}'
                      + ("" if n is None else f' ({n})') + '</option>' for sid, label, n in sections)
            + '</optgroup>'
            + (f'<optgroup label="{esc(t["criteria"])}">'
               + "".join(f'<option value="{esc(c["id"])}">{esc(c["id"])} · {esc(c.get("statement", ""))}</option>'
                         for c in record["criteria"]) + '</optgroup>' if record["criteria"] else "")
            + f'</select><button type="button" class="btn" data-act="jump" disabled>{esc(t["jump_action"])}</button></div>')
    side = (f'<aside class="side">{jump}<nav aria-label="{esc(t["sections"])}"><p class="side-label">{esc(t["sections"])}</p>'
            + "".join(f'<a href="#{sid}"><span>{esc(label)}</span>'
                      + ("" if n is None else f'<span class="count">{n}</span>') + "</a>" for sid, label, n in sections)
            + (f'<p class="side-label">{esc(t["criteria"])}</p>' if record["criteria"] else "")
            + "".join(f'<a class="cl" href="#{esc(c["id"])}" title="{esc(c.get("statement", ""))}" '
                      f'aria-label="{esc(c["id"])}: {esc(c.get("statement", ""))}">'
                      f'<span class="vdot v-{esc(evaluation[c["id"]]["effective"])}" aria-hidden="true"></span>'
                      f'<span>{esc(c["id"])}</span></a>' for c in record["criteria"])
            + "</nav></aside>")

    parts = [f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
             f'img-src \'self\' data:; media-src \'self\' data:; style-src \'unsafe-inline\'; script-src \'sha256-{SCRIPT_HASH}\'; '
             'base-uri \'none\'; form-action \'none\'">',
             f'<meta name="feature-verify-source" content="sha256:{digest}">',
             f"<title>{esc(t[tone])} · {esc(meta.get('feature', '') or t['title'])}</title><style>{CSS}{change_view.CSS}</style></head><body>",
             f'<a class="skip-link" href="#report-main">{esc(t["skip"])}</a>',
             f'<header class="top {tone}"><div class="top-in"><a class="brand" href="#overview">'
             f'<span class="logo" aria-hidden="true">{ICON[tone]}</span><span class="brand-t"><b>{esc(t["title"])}</b>'
             f'<span>{esc(meta.get("feature", ""))}</span></span></a>'
             f'<div class="tools js-only"><button type="button" class="btn" data-act="expand">{esc(t["expand"])}</button>'
             f'<button type="button" class="btn" data-act="collapse">{esc(t["collapse"])}</button>'
             f'<button type="button" class="btn" data-act="theme" data-label-auto="{esc(t["theme_auto"])}" '
             f'data-label-light="{esc(t["theme_light"])}" data-label-dark="{esc(t["theme_dark"])}">{esc(t["theme_auto"])}</button>'
             f'<button type="button" class="btn" data-act="print">{esc(t["print"])}</button></div></div></header>'
             f'<div class="shell">{side}<main id="report-main" tabindex="-1">',
             top, changes, f'<section class="doc-shelf"><h2 id="test-documents">{esc(t["test_documents"])}</h2><ul>'
             + "".join(f'<li><a class="{Path(name).stem}" href="{name}">{esc(DOC_TEXT[lang]["doc_titles"][name])}</a></li>'
                       for name in PAGES) + '</ul></section>',
             lineage(record, evaluation, t), profile_section(record, t), recheck(record, arts, broken, cited_arts, digest, t), action_lists(record, t),
             use_cases_section(out, record, use_case_results, evaluation, arts, broken, t),
             schema_section(out, record, broken, gate, t, snapshots=snapshots),
             criteria_matrix(record, evaluation, tally, t), overview]
    run_ids = {run["id"] for run in record["runs"]}
    if record["criteria"]:
        parts.append(f'<h2 id="details">{esc(t["details"])} <span class="count">{len(record["criteria"])}</span></h2>')
    tracks = video_tracks(record, arts, broken)
    parts.extend(criterion_section(c, evaluation[c["id"]], arts, broken, t, run_ids, texts, tracks,
                                   record["meta"].get("lang", "ja"), meta.get("assessor", ""), produced)
                 for c in record["criteria"])
    parts.append(evidence_index(record, arts, broken, cited_arts, t, produced))
    parts.append(runs_section(record, arts, broken, uncounted, cited_tests, t, produced))
    parts.append(f'<footer class="note">{esc(t["rendered"])} {RECORD} sha256:{digest}{copy_button(digest, t)}</footer></main></div>'
                 f'<button type="button" class="btn to-top js-only" data-act="top" hidden>↑ {esc(t["top"])}</button>'
                 '<p class="sr-only" role="status" data-live></p>')
    images = [art for art in record["artifacts"] if art["kind"] in IMAGE_KINDS and art["id"] not in broken]
    parts.extend(lightbox(art, t, f"{i} / {len(images)}") for i, art in enumerate(images, 1))
    parts.append(f"<script>{SCRIPT}</script></body></html>\n")
    atomic_write(out / FLOW_PAGE, export_flow_report(out, record, use_case_results, arts, broken, t, digest, lang))
    atomic_write(out / "dashboard.html", "".join(parts))
    from summary import render_summary
    from progress import refresh
    # Redirect generation notices together: --markdown stdout is a reusable document.
    with redirect_stdout(sys.stderr if markdown else sys.stdout):
        print(one_line(f"rendered {out / 'dashboard.html'}"))
        print(one_line(f"rendered {out / FLOW_PAGE}"))
        render_summary(out, record, evaluation, broken, gate, digest, lang, use_case_results)
        render_test_documents(out, record, evaluation, broken, invalid, gate, use_case_results, digest, lang)
    refresh(out, record)
    if markdown:
        print(pr_markdown(record, evaluation, gate, digest, t, broken))
    else:
        for line in summary_lines(record, evaluation, t, broken, gate):
            print(line)
        for uid, result in use_case_results.items():
            print(one_line(f'{uid} {result["status"]}: ' + '; '.join(result.get("problems", []))))
    for line in deliverable_lines(out, record, t, broken, invalid):
        print(line, file=sys.stderr if markdown else sys.stdout)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--lang", choices=("ja", "en"))
    parser.add_argument("--markdown", action="store_true",
                        help="print a Markdown summary to paste into a pull request instead of the chat lines")
    args = parser.parse_args(argv)
    try:
        render(args.out, args.lang, args.markdown)
    except RecordError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
