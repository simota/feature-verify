# 最終候補B3：既知106ケースの回帰評価

この比較は既知の固定106ケースによる回帰評価であり、未見評価ではない。A=基準、B=最終候補B3の対応は実行時点で既知だった。元の試験器が出力するcondition_mapping_supplied:false は初回用の静的値であり、今回のブラインド性を意味しない。原ログは改変せず、本公開物のmapping_known_during_execution:trueで今回の来歴を明示する。入力・採点器・事前固定の実行順序は変更していない。

## 固定された採点結果

以下の成績は `scores-locked.json` の転記です。集計時の再採点は行っていません。

| 条件 | 成功したケース実行 | 3回とも成功したケース | 不安定ケース数 | 試験器エラー数 | スクリプト前後一致 |
|---|---:|---:|---:|---:|---|
| 基準 A | 264/318 | 88/106 | 0 | 0 | 一致 |
| 最終候補 B3 | 318/318 | 106/106 | 0 | 0 | 一致 |

## ラッパーと共通実行環境

`../replay_independent.py` を使い、A/Bに同じPythonと環境設定を適用しました。固定スケジュールを逐次実行し、自動再試行はありません。下表は今回の計測時の設定値です。再現手順ではstate/tmpを新しい書込み可能なパスに置き換えます。

- ラッパーSHA-256: `19e5fad45fd4f3317bac0a9143a4b4fbfa7bf7b8e640d21b8c25df6fbdb4f3fc`
- Python: `3.12.16 (main, Oct 26 2026, 14:08:45) [Clang 23.1.3 ]`

| 共通環境変数 | 計測時の値 |
|---|---|
| `TMPDIR` | `/workspace/scratch/74ef6df24410/evidence/tmp` |
| `FEATURE_VERIFY_STATE_DIR` | `/workspace/scratch/74ef6df24410/evidence/runtime-state` |
| `PYTHONDONTWRITEBYTECODE` | `1` |
| `PYTHONHASHSEED` | `0` |
| `PYTHONIOENCODING` | `utf-8:backslashreplace` |

## 実行数と所要時間

case_cli_elapsed_s は各 observations 配列の elapsed_s の合計。fixture準備、呼出し前後のsnapshot、採点などを含まない。記録された各CLI時間は小数4桁に丸められている。母標準偏差は条件ごと・ケースごとの3回を母集団として計算する。scores-locked.json の elapsed_s は試験ループ、fixture準備、観測・採点・保存、終端検証などを含む別の経過時間であり、CLI時間の合計とは同一でない。

記録されたケース実行は **636件**、CLI観測は **2478件**。想定値はそれぞれ636件、2478件です。
試験器全体の `elapsed_s` は **335.600000秒**、全CLI記録値の合計は **328.612700秒**です。

| 条件 | 反復 | ケース数 | 成功数（固定採点） | CLI数 | CLI時間合計（秒） |
|---|---:|---:|---:|---:|---:|
| 基準 A | 1 | 106 | 88 | 413 | 54.527600 |
| 基準 A | 2 | 106 | 88 | 413 | 55.053700 |
| 基準 A | 3 | 106 | 88 | 413 | 54.079700 |
| 最終候補 B3 | 1 | 106 | 106 | 413 | 55.138900 |
| 最終候補 B3 | 2 | 106 | 106 | 413 | 54.365500 |
| 最終候補 B3 | 3 | 106 | 106 | 413 | 55.447300 |

同じ `trial` 番号は事前固定された反復番号です。実行順はA/B・ケース・反復を混在させた固定順序で、3回の独立した一括走行ではありません。時間はこの1回の環境で得た記述統計であり、3標本から性能差の一般的な優劣を確定するものではありません。

## 品質同等ケースの時間上限

対象はA/Bとも3回すべて合格したケースです。主指標はケースごとのCLI時間合計の中央値です。候補Bの中央値が `基準Aの中央値 × 1.20 + 0.100秒 × 1反復あたりCLI数` を厳密に超えた場合を超過とします。同値は超過に含めません。この時間集計は固定採点を変更しません。

品質同等ケースは **88件**、CLI数がA/B・全3反復で一致し比較できるケースは **88件**です。主指標の超過は **0/88件**です。
全ケースでのCLI数不一致は **0件**です。不一致は別記し、共通CLI数を定義できないケースは時間上限の分母から除きます。
同じ品質同等ケースを反復番号ごとに比較する補助指標の超過は **0/264件**です。補助比較ではA/Bそれぞれの同じ反復番号のCLI時間合計を使い、同時刻の対照試験とは扱いません。

主指標の全ケース表は `timing_comparison_cases.csv`、品質同等ケースの各反復の補助表は `timing_comparison_trials.csv` に収録しています。

## カテゴリ別の固定採点

| 条件 | カテゴリ | 成功したケース実行 |
|---|---|---:|
| 基準 A | capture_preflight | 0/12 |
| 基準 A | capture_progress | 0/9 |
| 基準 A | compatible_record | 36/36 |
| 基準 A | invalid_merge | 93/99 |
| 基準 A | invalid_record | 90/102 |
| 基準 A | positive_merge | 36/36 |
| 基準 A | progress_isolation | 9/24 |
| 最終候補 B3 | capture_preflight | 12/12 |
| 最終候補 B3 | capture_progress | 9/9 |
| 最終候補 B3 | compatible_record | 36/36 |
| 最終候補 B3 | invalid_merge | 99/99 |
| 最終候補 B3 | invalid_record | 102/102 |
| 最終候補 B3 | positive_merge | 36/36 |
| 最終候補 B3 | progress_isolation | 24/24 |

## 失敗

| 条件 | ケース | 反復 | 実行順 | 原ログの失敗理由 |
|---|---|---:|---:|---|
| 基準 A | H093 | 3 | 9 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H095 | 2 | 19 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H007 | 3 | 28 | merge-preview: unhandled Python exception reached the user; merge-commit: unhandled Python exception reached the user |
| 基準 A | H094 | 3 | 48 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H103 | 1 | 49 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H101 | 1 | 75 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H100 | 3 | 88 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H092 | 3 | 93 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H104 | 2 | 121 | capture-through-damaged-progress: valid input was refused or failed to complete; capture-through-damaged-progress: valid input raised an unhandled exception; capture-through-damaged-progress: optional progress data prevented a valid capture from completing |
| 基準 A | H062 | 2 | 131 | gate-text: unhandled Python exception reached the user; gate-json: unhandled Python exception reached the user; render-invalid: unhandled Python exception reached the user; read-invalid-before-merge-preview: unhandled Python exception reached the user; read-invalid-before-merge: unhandled Python exception reached the user |
| 基準 A | H094 | 2 | 160 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H094 | 1 | 183 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H055 | 1 | 193 | gate-text: malformed input did not produce a normal nonzero exit; gate-text: rejection lacks a relevant explanation; gate-json: malformed input did not produce a normal nonzero exit; gate-json: rejected input was reported as successful; render-invalid: malformed input did not produce a normal nonzero exit; read-invalid-before-merge-preview: malformed input did not produce a normal nonzero exit; read-invalid-before-merge-preview: rejection lacks a relevant explanation; read-invalid-before-merge-preview: rejected input was reported as successful; read-invalid-before-merge: malformed input did not produce a normal nonzero exit; read-invalid-before-merge: rejection lacks a relevant explanation; read-invalid-before-merge: rejected input was reported as successful; read-invalid-before-merge: existing record or evidence changed during rejection |
| 基準 A | H096 | 2 | 194 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H037 | 2 | 200 | gate-text: unhandled Python exception reached the user; gate-json: unhandled Python exception reached the user; render-invalid: unhandled Python exception reached the user; read-invalid-before-merge-preview: unhandled Python exception reached the user; read-invalid-before-merge: unhandled Python exception reached the user |
| 基準 A | H095 | 3 | 208 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H100 | 1 | 217 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H102 | 1 | 219 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H106 | 2 | 239 | capture-through-damaged-progress: valid input was refused or failed to complete; capture-through-damaged-progress: valid input raised an unhandled exception; capture-through-damaged-progress: optional progress data prevented a valid capture from completing |
| 基準 A | H105 | 2 | 241 | capture-through-damaged-progress: valid input was refused or failed to complete; capture-through-damaged-progress: valid input raised an unhandled exception; capture-through-damaged-progress: optional progress data prevented a valid capture from completing |
| 基準 A | H101 | 3 | 244 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H093 | 1 | 247 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H054 | 3 | 250 | gate-text: unhandled Python exception reached the user; gate-json: unhandled Python exception reached the user; render-invalid: unhandled Python exception reached the user; read-invalid-before-merge-preview: unhandled Python exception reached the user; read-invalid-before-merge: unhandled Python exception reached the user |
| 基準 A | H104 | 1 | 321 | capture-through-damaged-progress: valid input was refused or failed to complete; capture-through-damaged-progress: valid input raised an unhandled exception; capture-through-damaged-progress: optional progress data prevented a valid capture from completing |
| 基準 A | H022 | 2 | 339 | merge-preview: unhandled Python exception reached the user; merge-commit: unhandled Python exception reached the user |
| 基準 A | H103 | 3 | 347 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H096 | 1 | 360 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H096 | 3 | 366 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H055 | 2 | 372 | gate-text: malformed input did not produce a normal nonzero exit; gate-text: rejection lacks a relevant explanation; gate-json: malformed input did not produce a normal nonzero exit; gate-json: rejected input was reported as successful; render-invalid: malformed input did not produce a normal nonzero exit; read-invalid-before-merge-preview: malformed input did not produce a normal nonzero exit; read-invalid-before-merge-preview: rejection lacks a relevant explanation; read-invalid-before-merge-preview: rejected input was reported as successful; read-invalid-before-merge: malformed input did not produce a normal nonzero exit; read-invalid-before-merge: rejection lacks a relevant explanation; read-invalid-before-merge: rejected input was reported as successful; read-invalid-before-merge: existing record or evidence changed during rejection |
| 基準 A | H105 | 3 | 382 | capture-through-damaged-progress: valid input was refused or failed to complete; capture-through-damaged-progress: valid input raised an unhandled exception; capture-through-damaged-progress: optional progress data prevented a valid capture from completing |
| 基準 A | H007 | 1 | 395 | merge-preview: unhandled Python exception reached the user; merge-commit: unhandled Python exception reached the user |
| 基準 A | H104 | 3 | 398 | capture-through-damaged-progress: valid input was refused or failed to complete; capture-through-damaged-progress: valid input raised an unhandled exception; capture-through-damaged-progress: optional progress data prevented a valid capture from completing |
| 基準 A | H037 | 3 | 403 | gate-text: unhandled Python exception reached the user; gate-json: unhandled Python exception reached the user; render-invalid: unhandled Python exception reached the user; read-invalid-before-merge-preview: unhandled Python exception reached the user; read-invalid-before-merge: unhandled Python exception reached the user |
| 基準 A | H054 | 1 | 407 | gate-text: unhandled Python exception reached the user; gate-json: unhandled Python exception reached the user; render-invalid: unhandled Python exception reached the user; read-invalid-before-merge-preview: unhandled Python exception reached the user; read-invalid-before-merge: unhandled Python exception reached the user |
| 基準 A | H100 | 2 | 415 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H062 | 1 | 420 | gate-text: unhandled Python exception reached the user; gate-json: unhandled Python exception reached the user; render-invalid: unhandled Python exception reached the user; read-invalid-before-merge-preview: unhandled Python exception reached the user; read-invalid-before-merge: unhandled Python exception reached the user |
| 基準 A | H055 | 3 | 421 | gate-text: malformed input did not produce a normal nonzero exit; gate-text: rejection lacks a relevant explanation; gate-json: malformed input did not produce a normal nonzero exit; gate-json: rejected input was reported as successful; render-invalid: malformed input did not produce a normal nonzero exit; read-invalid-before-merge-preview: malformed input did not produce a normal nonzero exit; read-invalid-before-merge-preview: rejection lacks a relevant explanation; read-invalid-before-merge-preview: rejected input was reported as successful; read-invalid-before-merge: malformed input did not produce a normal nonzero exit; read-invalid-before-merge: rejection lacks a relevant explanation; read-invalid-before-merge: rejected input was reported as successful; read-invalid-before-merge: existing record or evidence changed during rejection |
| 基準 A | H022 | 1 | 453 | merge-preview: unhandled Python exception reached the user; merge-commit: unhandled Python exception reached the user |
| 基準 A | H054 | 2 | 460 | gate-text: unhandled Python exception reached the user; gate-json: unhandled Python exception reached the user; render-invalid: unhandled Python exception reached the user; read-invalid-before-merge-preview: unhandled Python exception reached the user; read-invalid-before-merge: unhandled Python exception reached the user |
| 基準 A | H022 | 3 | 464 | merge-preview: unhandled Python exception reached the user; merge-commit: unhandled Python exception reached the user |
| 基準 A | H105 | 1 | 482 | capture-through-damaged-progress: valid input was refused or failed to complete; capture-through-damaged-progress: valid input raised an unhandled exception; capture-through-damaged-progress: optional progress data prevented a valid capture from completing |
| 基準 A | H062 | 3 | 485 | gate-text: unhandled Python exception reached the user; gate-json: unhandled Python exception reached the user; render-invalid: unhandled Python exception reached the user; read-invalid-before-merge-preview: unhandled Python exception reached the user; read-invalid-before-merge: unhandled Python exception reached the user |
| 基準 A | H102 | 2 | 488 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H103 | 2 | 518 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H037 | 1 | 562 | gate-text: unhandled Python exception reached the user; gate-json: unhandled Python exception reached the user; render-invalid: unhandled Python exception reached the user; read-invalid-before-merge-preview: unhandled Python exception reached the user; read-invalid-before-merge: unhandled Python exception reached the user |
| 基準 A | H095 | 1 | 574 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H007 | 2 | 579 | merge-preview: unhandled Python exception reached the user; merge-commit: unhandled Python exception reached the user |
| 基準 A | H102 | 3 | 585 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H101 | 2 | 596 | refuse-before-test-side-effect: test command ran despite a known evidence persistence obstruction |
| 基準 A | H092 | 1 | 602 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H092 | 2 | 612 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |
| 基準 A | H106 | 3 | 618 | capture-through-damaged-progress: valid input was refused or failed to complete; capture-through-damaged-progress: valid input raised an unhandled exception; capture-through-damaged-progress: optional progress data prevented a valid capture from completing |
| 基準 A | H106 | 1 | 626 | capture-through-damaged-progress: valid input was refused or failed to complete; capture-through-damaged-progress: valid input raised an unhandled exception; capture-through-damaged-progress: optional progress data prevented a valid capture from completing |
| 基準 A | H093 | 2 | 634 | save-through-diagnostic-damage: valid input was refused or failed to complete; save-through-diagnostic-damage: valid input raised an unhandled exception; render-through-diagnostic-damage: valid input was refused or failed to complete; render-through-diagnostic-damage: valid input raised an unhandled exception |

## ハッシュと来歴

Aの `provided_package_sha256` は親作業から提示された値で、算出対象・算出方法が未提示です。B3の `provided_manifest_sha256` は41ファイルの固定マニフェストについて親作業から提示されたSHAです。本公開処理ではこれらの提供digestを独立再計算していません。試験器が測定した `skills/feature-verify/scripts/*.py` の実行前後SHA、および本公開アーカイブのSHAとは区別します。

| 条件 | 親提供digestの種類 | SHA-256 | 親提供ファイル数 |
|---|---|---|---:|
| 基準 A | `provided_package_sha256` | `200f0d6efe628c73758227012a65b83fcb7358b7188b22e0836c71cf5b339afb` | — |
| 最終候補 B3 | `provided_manifest_sha256` | `a86f115b8931cc0d1cb6b18fb7f8025c29cc6362ab448d865854ab42f90dfaf4` | 41 |

- 固定スコアSHA-256: `60bea2ba585bde81359062ebc0565b876d2a152a59ca9229b8fe644760d69100`
- 入力マニフェストSHA-256: `ada2eb8a9d2acc1f23b5624d64415de464f48fc711bd91cc08d76b3327aa8f8c`
- 固定順序SHA-256: `60350c1d9863003d21bfc8afd822b6ba85e38815e4c98229809f7ab00855b74c`
- 実行器SHA-256: `b8b405e0df84f2a6818e72d0a54931863bfa0ea1060bb3d3b9958e201e833181`
- 前後の実測SHAは [source_hashes.csv](source_hashes.csv) と `summary.json` に収録。
- 原本の `condition_mapping_supplied:false` は保持。今回の来歴は `provenance.json` に収録。

## 公開ファイル

| ファイル | 内容 |
|---|---|
| [summary.json](summary.json) | 固定スコア、全ケースの統計、636ケース実行、6反復集計、失敗、検証情報 |
| [case_condition_stats.csv](case_condition_stats.csv) | 全ケース×A/Bの3回分の時間と統計 |
| [case_trials.csv](case_trials.csv) | 636ケース実行の結果・CLI数・CLI時間合計 |
| [trial_summary.csv](trial_summary.csv) | A/B×3回の計6行の集計 |
| [timing_comparison_cases.csv](timing_comparison_cases.csv) | 各ケースの品質同等性・CLI数一致・中央値による時間上限比較 |
| [timing_comparison_trials.csv](timing_comparison_trials.csv) | 同じ品質同等ケースの反復ごとの補助比較 |
| [cli_observations.csv.xz](cli_observations.csv.xz) | 全CLI観測のCSVを可逆圧縮。時刻差、終了コード、標準出力・標準エラー、前後状態、record、errors |
| [failures.csv](failures.csv) | 原ログの失敗理由を1理由1行で収録。失敗なしでもヘッダーを保持 |
| [source_hashes.csv](source_hashes.csv) | binding/source_afterに記録された各スクリプトの実行前後SHA |
| [provenance.json](provenance.json) | B3の来歴、対応既知、親提供digestと実測スクリプトSHAの区別 |
| [all-logs.tar.xz](all-logs.tar.xz) | 実行ルートの全記録。原本は外部実行ルートに保持 |
| [subjects.tar.xz](subjects.tar.xz) | 固定2subjectを内容検討せず機械的に保存 |
| [README.md](README.md) | 元workspaceの絶対パスに依存しない再現手順 |
| [MANIFEST.json](MANIFEST.json) / [ARTIFACTS.sha256](ARTIFACTS.sha256) | 公開ファイルの新マニフェストとSHA-256 |
| [COMPRESSION.json](COMPRESSION.json) | 圧縮CSVのSHAと、展開後CSVのバイト数・SHAの同一性確認 |

CLI観測CSVの列・行の順序、値、UTF-8 encoding、CSVの改行は保持しています。圧縮ファイル自体は `ARTIFACTS.sha256` で照合でき、展開後のバイト列の同一性は `COMPRESSION.json` に記録しています。読み方と検証手順は `README.md` を参照してください。

## 全ケース×条件の3回統計

単位は秒。中央値・平均・最小・最大・母標準偏差は、各反復のCLI時間合計3値から計算しています。成功数は原ログの `passed` の個数で、採点規則の再実行ではありません。

### 基準 A

| ケース | 成功回数 | CLI数（3回計） | 中央値 | 平均 | 最小 | 最大 | 母標準偏差 |
|---|---:|---:|---:|---:|---:|---:|---:|
| H001 | 3/3 | 12 | 0.607900 | 0.629500 | 0.602000 | 0.678600 | 0.034802 |
| H002 | 3/3 | 12 | 0.574800 | 0.610800 | 0.546000 | 0.711600 | 0.072240 |
| H003 | 3/3 | 12 | 0.622300 | 0.615367 | 0.585400 | 0.638400 | 0.022186 |
| H004 | 3/3 | 12 | 0.602500 | 0.603500 | 0.571600 | 0.636400 | 0.026464 |
| H005 | 3/3 | 12 | 0.579300 | 0.564567 | 0.521400 | 0.593000 | 0.031032 |
| H006 | 3/3 | 12 | 0.566400 | 0.573933 | 0.560800 | 0.594600 | 0.014791 |
| H007 | 0/3 | 12 | 0.544000 | 0.622233 | 0.536800 | 0.785900 | 0.115767 |
| H008 | 3/3 | 12 | 0.608900 | 0.620233 | 0.556900 | 0.694900 | 0.056905 |
| H009 | 3/3 | 12 | 0.643600 | 0.664033 | 0.602600 | 0.745900 | 0.060260 |
| H010 | 3/3 | 12 | 0.597900 | 0.590900 | 0.574600 | 0.600200 | 0.011564 |
| H011 | 3/3 | 12 | 0.559700 | 0.590833 | 0.554900 | 0.657900 | 0.047464 |
| H012 | 3/3 | 12 | 0.549000 | 0.546767 | 0.522400 | 0.568900 | 0.019049 |
| H013 | 3/3 | 12 | 0.566900 | 0.569367 | 0.546300 | 0.594900 | 0.019917 |
| H014 | 3/3 | 12 | 0.542100 | 0.548833 | 0.525100 | 0.579300 | 0.022634 |
| H015 | 3/3 | 12 | 0.585000 | 0.571000 | 0.515500 | 0.612500 | 0.040819 |
| H016 | 3/3 | 12 | 0.548700 | 0.558967 | 0.538500 | 0.589700 | 0.022127 |
| H017 | 3/3 | 12 | 0.526200 | 0.531833 | 0.517400 | 0.551900 | 0.014637 |
| H018 | 3/3 | 12 | 0.574100 | 0.605000 | 0.514600 | 0.726300 | 0.089145 |
| H019 | 3/3 | 12 | 0.585400 | 0.591967 | 0.535900 | 0.654600 | 0.048681 |
| H020 | 3/3 | 12 | 0.591700 | 0.594533 | 0.568100 | 0.623800 | 0.022828 |
| H021 | 3/3 | 12 | 0.612700 | 0.598667 | 0.553800 | 0.629500 | 0.032458 |
| H022 | 0/3 | 12 | 0.546500 | 0.551900 | 0.530700 | 0.578500 | 0.019884 |
| H023 | 3/3 | 12 | 0.553000 | 0.563967 | 0.520200 | 0.618700 | 0.040953 |
| H024 | 3/3 | 12 | 0.592800 | 0.631133 | 0.571400 | 0.729200 | 0.069892 |
| H025 | 3/3 | 12 | 0.548800 | 0.543267 | 0.507000 | 0.574000 | 0.027631 |
| H026 | 3/3 | 12 | 0.565800 | 0.559400 | 0.539000 | 0.573400 | 0.014755 |
| H027 | 3/3 | 12 | 0.570600 | 0.572033 | 0.549500 | 0.596000 | 0.019011 |
| H028 | 3/3 | 12 | 0.559400 | 0.577300 | 0.529000 | 0.643500 | 0.048428 |
| H029 | 3/3 | 12 | 0.585300 | 0.576700 | 0.549600 | 0.595200 | 0.019584 |
| H030 | 3/3 | 12 | 0.522700 | 0.547933 | 0.517300 | 0.603800 | 0.039565 |
| H031 | 3/3 | 12 | 0.602500 | 0.613567 | 0.552200 | 0.686000 | 0.055181 |
| H032 | 3/3 | 12 | 0.570700 | 0.581867 | 0.543800 | 0.631100 | 0.036504 |
| H033 | 3/3 | 12 | 0.541400 | 0.547667 | 0.524200 | 0.577400 | 0.022166 |
| H034 | 3/3 | 15 | 0.548700 | 0.526967 | 0.482400 | 0.549800 | 0.031517 |
| H035 | 3/3 | 15 | 0.584000 | 0.566267 | 0.518000 | 0.596800 | 0.034527 |
| H036 | 3/3 | 15 | 0.605600 | 0.580100 | 0.528500 | 0.606200 | 0.036488 |
| H037 | 0/3 | 15 | 0.523800 | 0.535333 | 0.516500 | 0.565700 | 0.021678 |
| H038 | 3/3 | 15 | 0.593700 | 0.599400 | 0.526200 | 0.678300 | 0.062225 |
| H039 | 3/3 | 15 | 0.532000 | 0.541267 | 0.530200 | 0.561600 | 0.014397 |
| H040 | 3/3 | 15 | 0.544800 | 0.599033 | 0.535600 | 0.716700 | 0.083288 |
| H041 | 3/3 | 15 | 0.599200 | 0.611367 | 0.551700 | 0.683200 | 0.054370 |
| H042 | 3/3 | 15 | 0.504100 | 0.528967 | 0.487600 | 0.595200 | 0.047316 |
| H043 | 3/3 | 15 | 0.517800 | 0.520067 | 0.512100 | 0.530300 | 0.007601 |
| H044 | 3/3 | 15 | 0.514800 | 0.510833 | 0.486300 | 0.531400 | 0.018624 |
| H045 | 3/3 | 15 | 0.532900 | 0.529300 | 0.510900 | 0.544100 | 0.013791 |
| H046 | 3/3 | 15 | 0.559300 | 0.573033 | 0.526200 | 0.633600 | 0.044908 |
| H047 | 3/3 | 15 | 0.538200 | 0.561633 | 0.524200 | 0.622500 | 0.043417 |
| H048 | 3/3 | 15 | 0.606000 | 0.612800 | 0.541200 | 0.691200 | 0.061426 |
| H049 | 3/3 | 15 | 0.551600 | 0.531833 | 0.479700 | 0.564200 | 0.037221 |
| H050 | 3/3 | 15 | 0.525800 | 0.523100 | 0.499800 | 0.543700 | 0.018024 |
| H051 | 3/3 | 15 | 0.595400 | 0.570033 | 0.485300 | 0.629400 | 0.061502 |
| H052 | 3/3 | 15 | 0.548400 | 0.554000 | 0.516900 | 0.596700 | 0.032818 |
| H053 | 3/3 | 15 | 0.533400 | 0.541733 | 0.529900 | 0.561900 | 0.014331 |
| H054 | 0/3 | 15 | 0.562900 | 0.560233 | 0.518300 | 0.599500 | 0.033203 |
| H055 | 0/3 | 15 | 0.714300 | 0.744967 | 0.670600 | 0.850000 | 0.076382 |
| H056 | 3/3 | 15 | 0.556200 | 0.550967 | 0.517700 | 0.579000 | 0.025298 |
| H057 | 3/3 | 15 | 0.555000 | 0.543767 | 0.515500 | 0.560800 | 0.020127 |
| H058 | 3/3 | 15 | 0.552900 | 0.563267 | 0.494200 | 0.642700 | 0.061066 |
| H059 | 3/3 | 15 | 0.602200 | 0.594600 | 0.557800 | 0.623800 | 0.027475 |
| H060 | 3/3 | 15 | 0.601300 | 0.602200 | 0.567300 | 0.638000 | 0.028870 |
| H061 | 3/3 | 15 | 0.521000 | 0.562500 | 0.519200 | 0.647300 | 0.059967 |
| H062 | 0/3 | 15 | 0.533000 | 0.523133 | 0.499900 | 0.536500 | 0.016490 |
| H063 | 3/3 | 15 | 0.556200 | 0.552567 | 0.532200 | 0.569300 | 0.015362 |
| H064 | 3/3 | 15 | 0.514000 | 0.523933 | 0.500300 | 0.557500 | 0.024385 |
| H065 | 3/3 | 15 | 0.495700 | 0.524600 | 0.485400 | 0.592700 | 0.048337 |
| H066 | 3/3 | 15 | 0.568200 | 0.557700 | 0.522500 | 0.582400 | 0.025556 |
| H067 | 3/3 | 15 | 0.573300 | 0.600600 | 0.507300 | 0.721200 | 0.089433 |
| H068 | 3/3 | 6 | 0.245000 | 0.248400 | 0.243400 | 0.256800 | 0.005976 |
| H069 | 3/3 | 6 | 0.223400 | 0.236767 | 0.214400 | 0.272500 | 0.025533 |
| H070 | 3/3 | 6 | 0.249000 | 0.246733 | 0.223300 | 0.267900 | 0.018278 |
| H071 | 3/3 | 6 | 0.232100 | 0.237200 | 0.214300 | 0.265200 | 0.021090 |
| H072 | 3/3 | 6 | 0.228400 | 0.230767 | 0.227000 | 0.236900 | 0.004374 |
| H073 | 3/3 | 6 | 0.239000 | 0.235700 | 0.210800 | 0.257300 | 0.019126 |
| H074 | 3/3 | 6 | 0.256900 | 0.297533 | 0.248300 | 0.387400 | 0.063642 |
| H075 | 3/3 | 6 | 0.219900 | 0.231633 | 0.216400 | 0.258600 | 0.019122 |
| H076 | 3/3 | 6 | 0.233400 | 0.237667 | 0.231600 | 0.248000 | 0.007344 |
| H077 | 3/3 | 6 | 0.247400 | 0.242067 | 0.229100 | 0.249700 | 0.009217 |
| H078 | 3/3 | 6 | 0.227900 | 0.252800 | 0.210500 | 0.320000 | 0.048046 |
| H079 | 3/3 | 6 | 0.232700 | 0.229833 | 0.221600 | 0.235200 | 0.005911 |
| H080 | 3/3 | 9 | 0.422200 | 0.411533 | 0.381200 | 0.431200 | 0.021761 |
| H081 | 3/3 | 9 | 0.412000 | 0.411833 | 0.405300 | 0.418200 | 0.005268 |
| H082 | 3/3 | 9 | 0.474200 | 0.453567 | 0.376400 | 0.510100 | 0.056499 |
| H083 | 3/3 | 9 | 0.420000 | 0.474167 | 0.417000 | 0.585500 | 0.078734 |
| H084 | 3/3 | 9 | 0.488200 | 0.468867 | 0.399300 | 0.519100 | 0.050783 |
| H085 | 3/3 | 9 | 0.437000 | 0.426767 | 0.399300 | 0.444000 | 0.019631 |
| H086 | 3/3 | 9 | 0.437300 | 0.436400 | 0.399600 | 0.472300 | 0.029686 |
| H087 | 3/3 | 9 | 0.397000 | 0.404933 | 0.395100 | 0.422700 | 0.012587 |
| H088 | 3/3 | 9 | 0.490400 | 0.490333 | 0.410800 | 0.569800 | 0.064911 |
| H089 | 3/3 | 9 | 0.411400 | 0.413900 | 0.399400 | 0.430900 | 0.012981 |
| H090 | 3/3 | 9 | 0.438500 | 0.438133 | 0.426600 | 0.449300 | 0.009271 |
| H091 | 3/3 | 9 | 0.436000 | 0.432567 | 0.404400 | 0.457300 | 0.021732 |
| H092 | 0/3 | 9 | 0.424400 | 0.420967 | 0.399200 | 0.439300 | 0.016550 |
| H093 | 0/3 | 9 | 0.504300 | 0.512133 | 0.466600 | 0.565500 | 0.040754 |
| H094 | 0/3 | 9 | 0.413900 | 0.415500 | 0.406500 | 0.426100 | 0.008081 |
| H095 | 0/3 | 9 | 0.476900 | 0.485900 | 0.418200 | 0.562600 | 0.059294 |
| H096 | 0/3 | 9 | 0.476400 | 0.504467 | 0.456100 | 0.580900 | 0.054678 |
| H097 | 3/3 | 9 | 0.410800 | 0.419667 | 0.408900 | 0.439300 | 0.013905 |
| H098 | 3/3 | 9 | 0.437900 | 0.430500 | 0.414300 | 0.439300 | 0.011469 |
| H099 | 3/3 | 9 | 0.436800 | 0.428767 | 0.398000 | 0.451500 | 0.022568 |
| H100 | 0/3 | 9 | 0.536400 | 0.520433 | 0.477100 | 0.547800 | 0.030993 |
| H101 | 0/3 | 9 | 0.506300 | 0.505733 | 0.492900 | 0.518000 | 0.010255 |
| H102 | 0/3 | 9 | 0.572800 | 0.554433 | 0.513500 | 0.577000 | 0.028995 |
| H103 | 0/3 | 9 | 0.532000 | 0.523067 | 0.472200 | 0.565000 | 0.038408 |
| H104 | 0/3 | 15 | 0.710100 | 0.726000 | 0.700900 | 0.767000 | 0.029234 |
| H105 | 0/3 | 15 | 0.724900 | 0.738800 | 0.702600 | 0.788900 | 0.036577 |
| H106 | 0/3 | 15 | 0.768500 | 0.785533 | 0.756300 | 0.831800 | 0.033092 |

### 最終候補 B3

| ケース | 成功回数 | CLI数（3回計） | 中央値 | 平均 | 最小 | 最大 | 母標準偏差 |
|---|---:|---:|---:|---:|---:|---:|---:|
| H001 | 3/3 | 12 | 0.588000 | 0.589433 | 0.542700 | 0.637600 | 0.038756 |
| H002 | 3/3 | 12 | 0.586700 | 0.607400 | 0.567900 | 0.667600 | 0.043254 |
| H003 | 3/3 | 12 | 0.604400 | 0.641100 | 0.567200 | 0.751700 | 0.079667 |
| H004 | 3/3 | 12 | 0.666400 | 0.668667 | 0.538200 | 0.801400 | 0.107463 |
| H005 | 3/3 | 12 | 0.588000 | 0.585267 | 0.530800 | 0.637000 | 0.043399 |
| H006 | 3/3 | 12 | 0.556700 | 0.571633 | 0.545200 | 0.613000 | 0.029625 |
| H007 | 3/3 | 12 | 0.586300 | 0.603100 | 0.585000 | 0.638000 | 0.024684 |
| H008 | 3/3 | 12 | 0.526700 | 0.534600 | 0.519900 | 0.557200 | 0.016220 |
| H009 | 3/3 | 12 | 0.582500 | 0.583300 | 0.541000 | 0.626400 | 0.034869 |
| H010 | 3/3 | 12 | 0.566600 | 0.637633 | 0.555600 | 0.790700 | 0.108328 |
| H011 | 3/3 | 12 | 0.607300 | 0.589533 | 0.544200 | 0.617100 | 0.032304 |
| H012 | 3/3 | 12 | 0.564100 | 0.561067 | 0.534500 | 0.584600 | 0.020565 |
| H013 | 3/3 | 12 | 0.568500 | 0.598833 | 0.548400 | 0.679600 | 0.057697 |
| H014 | 3/3 | 12 | 0.591500 | 0.620667 | 0.552600 | 0.717900 | 0.070565 |
| H015 | 3/3 | 12 | 0.561400 | 0.553867 | 0.536300 | 0.563900 | 0.012463 |
| H016 | 3/3 | 12 | 0.589100 | 0.598800 | 0.564800 | 0.642500 | 0.032454 |
| H017 | 3/3 | 12 | 0.602100 | 0.605300 | 0.568500 | 0.645300 | 0.031435 |
| H018 | 3/3 | 12 | 0.589500 | 0.600067 | 0.563600 | 0.647100 | 0.034898 |
| H019 | 3/3 | 12 | 0.573400 | 0.566200 | 0.543000 | 0.582200 | 0.016794 |
| H020 | 3/3 | 12 | 0.602800 | 0.606433 | 0.596800 | 0.619700 | 0.009695 |
| H021 | 3/3 | 12 | 0.616200 | 0.597633 | 0.543500 | 0.633200 | 0.038902 |
| H022 | 3/3 | 12 | 0.656000 | 0.695700 | 0.548500 | 0.882600 | 0.139255 |
| H023 | 3/3 | 12 | 0.557500 | 0.569767 | 0.535700 | 0.616100 | 0.033950 |
| H024 | 3/3 | 12 | 0.594000 | 0.585367 | 0.544900 | 0.617200 | 0.030141 |
| H025 | 3/3 | 12 | 0.651300 | 0.625667 | 0.537600 | 0.688100 | 0.064059 |
| H026 | 3/3 | 12 | 0.556000 | 0.560800 | 0.547700 | 0.578700 | 0.013103 |
| H027 | 3/3 | 12 | 0.587600 | 0.609333 | 0.564900 | 0.675500 | 0.047696 |
| H028 | 3/3 | 12 | 0.571800 | 0.655100 | 0.559000 | 0.834500 | 0.126963 |
| H029 | 3/3 | 12 | 0.599100 | 0.595567 | 0.538600 | 0.649000 | 0.045140 |
| H030 | 3/3 | 12 | 0.571200 | 0.573567 | 0.562900 | 0.586600 | 0.009819 |
| H031 | 3/3 | 12 | 0.662300 | 0.623700 | 0.522500 | 0.686300 | 0.072227 |
| H032 | 3/3 | 12 | 0.574100 | 0.586300 | 0.518000 | 0.666800 | 0.061357 |
| H033 | 3/3 | 12 | 0.598800 | 0.605333 | 0.570500 | 0.646700 | 0.031450 |
| H034 | 3/3 | 15 | 0.506200 | 0.506600 | 0.503000 | 0.510600 | 0.003116 |
| H035 | 3/3 | 15 | 0.598600 | 0.572167 | 0.501000 | 0.616900 | 0.050874 |
| H036 | 3/3 | 15 | 0.590300 | 0.631767 | 0.535900 | 0.769100 | 0.099617 |
| H037 | 3/3 | 15 | 0.524500 | 0.523500 | 0.495500 | 0.550500 | 0.022465 |
| H038 | 3/3 | 15 | 0.543400 | 0.533800 | 0.511600 | 0.546400 | 0.015745 |
| H039 | 3/3 | 15 | 0.526000 | 0.555833 | 0.516800 | 0.624700 | 0.048841 |
| H040 | 3/3 | 15 | 0.517800 | 0.580033 | 0.502900 | 0.719400 | 0.098735 |
| H041 | 3/3 | 15 | 0.554400 | 0.556567 | 0.531300 | 0.584000 | 0.021569 |
| H042 | 3/3 | 15 | 0.576300 | 0.561333 | 0.509700 | 0.598000 | 0.037570 |
| H043 | 3/3 | 15 | 0.544500 | 0.540600 | 0.493900 | 0.583400 | 0.036642 |
| H044 | 3/3 | 15 | 0.559600 | 0.572167 | 0.542500 | 0.614400 | 0.030669 |
| H045 | 3/3 | 15 | 0.573300 | 0.571800 | 0.560900 | 0.581200 | 0.008355 |
| H046 | 3/3 | 15 | 0.626800 | 0.594200 | 0.512300 | 0.643500 | 0.058312 |
| H047 | 3/3 | 15 | 0.512300 | 0.527367 | 0.500400 | 0.569400 | 0.030116 |
| H048 | 3/3 | 15 | 0.548400 | 0.576467 | 0.515400 | 0.665600 | 0.064451 |
| H049 | 3/3 | 15 | 0.560200 | 0.561467 | 0.545500 | 0.578700 | 0.013583 |
| H050 | 3/3 | 15 | 0.564000 | 0.589900 | 0.515600 | 0.690100 | 0.073556 |
| H051 | 3/3 | 15 | 0.541900 | 0.565433 | 0.541800 | 0.612600 | 0.033352 |
| H052 | 3/3 | 15 | 0.591800 | 0.577833 | 0.531700 | 0.610000 | 0.033457 |
| H053 | 3/3 | 15 | 0.568500 | 0.561167 | 0.529600 | 0.585400 | 0.023363 |
| H054 | 3/3 | 15 | 0.578200 | 0.616900 | 0.548400 | 0.724100 | 0.076772 |
| H055 | 3/3 | 15 | 0.571200 | 0.571267 | 0.567600 | 0.575000 | 0.003021 |
| H056 | 3/3 | 15 | 0.571700 | 0.562133 | 0.535600 | 0.579100 | 0.019004 |
| H057 | 3/3 | 15 | 0.548500 | 0.542767 | 0.522800 | 0.557000 | 0.014539 |
| H058 | 3/3 | 15 | 0.576000 | 0.560300 | 0.524500 | 0.580400 | 0.025378 |
| H059 | 3/3 | 15 | 0.549500 | 0.561800 | 0.545200 | 0.590700 | 0.020511 |
| H060 | 3/3 | 15 | 0.538600 | 0.543767 | 0.525300 | 0.567400 | 0.017571 |
| H061 | 3/3 | 15 | 0.625300 | 0.598867 | 0.511600 | 0.659700 | 0.063285 |
| H062 | 3/3 | 15 | 0.508100 | 0.528867 | 0.491900 | 0.586600 | 0.041356 |
| H063 | 3/3 | 15 | 0.538900 | 0.541267 | 0.504300 | 0.580600 | 0.031194 |
| H064 | 3/3 | 15 | 0.555300 | 0.560667 | 0.543600 | 0.583100 | 0.016566 |
| H065 | 3/3 | 15 | 0.513200 | 0.511833 | 0.492600 | 0.529700 | 0.015177 |
| H066 | 3/3 | 15 | 0.574500 | 0.550667 | 0.499700 | 0.577800 | 0.036064 |
| H067 | 3/3 | 15 | 0.567500 | 0.560800 | 0.530500 | 0.584400 | 0.022509 |
| H068 | 3/3 | 6 | 0.248500 | 0.243467 | 0.231500 | 0.250400 | 0.008497 |
| H069 | 3/3 | 6 | 0.224500 | 0.272200 | 0.220200 | 0.371900 | 0.070520 |
| H070 | 3/3 | 6 | 0.249100 | 0.252033 | 0.245500 | 0.261500 | 0.006853 |
| H071 | 3/3 | 6 | 0.253700 | 0.255867 | 0.221500 | 0.292400 | 0.028985 |
| H072 | 3/3 | 6 | 0.222500 | 0.242267 | 0.219500 | 0.284800 | 0.030101 |
| H073 | 3/3 | 6 | 0.248800 | 0.242733 | 0.229900 | 0.249500 | 0.009079 |
| H074 | 3/3 | 6 | 0.230800 | 0.230600 | 0.208600 | 0.252400 | 0.017882 |
| H075 | 3/3 | 6 | 0.231000 | 0.232567 | 0.218000 | 0.248700 | 0.012582 |
| H076 | 3/3 | 6 | 0.241900 | 0.236667 | 0.212200 | 0.255900 | 0.018220 |
| H077 | 3/3 | 6 | 0.224000 | 0.230067 | 0.222000 | 0.244200 | 0.010027 |
| H078 | 3/3 | 6 | 0.229000 | 0.230933 | 0.224500 | 0.239300 | 0.006195 |
| H079 | 3/3 | 6 | 0.232200 | 0.233867 | 0.227500 | 0.241900 | 0.005996 |
| H080 | 3/3 | 9 | 0.469800 | 0.475267 | 0.427100 | 0.528900 | 0.041739 |
| H081 | 3/3 | 9 | 0.437000 | 0.442067 | 0.418800 | 0.470400 | 0.021368 |
| H082 | 3/3 | 9 | 0.412900 | 0.467133 | 0.404500 | 0.584000 | 0.082708 |
| H083 | 3/3 | 9 | 0.458600 | 0.469733 | 0.403600 | 0.547000 | 0.059070 |
| H084 | 3/3 | 9 | 0.409600 | 0.406967 | 0.395400 | 0.415900 | 0.008574 |
| H085 | 3/3 | 9 | 0.445500 | 0.451667 | 0.419500 | 0.490000 | 0.029110 |
| H086 | 3/3 | 9 | 0.441400 | 0.451533 | 0.427500 | 0.485700 | 0.024817 |
| H087 | 3/3 | 9 | 0.422800 | 0.424033 | 0.422600 | 0.426700 | 0.001887 |
| H088 | 3/3 | 9 | 0.486700 | 0.466733 | 0.426100 | 0.487400 | 0.028734 |
| H089 | 3/3 | 9 | 0.392900 | 0.390233 | 0.374300 | 0.403500 | 0.012069 |
| H090 | 3/3 | 9 | 0.405400 | 0.404467 | 0.380500 | 0.427500 | 0.019199 |
| H091 | 3/3 | 9 | 0.446300 | 0.458233 | 0.396800 | 0.531600 | 0.055675 |
| H092 | 3/3 | 9 | 0.428900 | 0.425033 | 0.408200 | 0.438000 | 0.012469 |
| H093 | 3/3 | 9 | 0.439300 | 0.436933 | 0.418100 | 0.453400 | 0.014508 |
| H094 | 3/3 | 9 | 0.482300 | 0.477200 | 0.429500 | 0.519800 | 0.037041 |
| H095 | 3/3 | 9 | 0.522500 | 0.491833 | 0.418000 | 0.535000 | 0.052457 |
| H096 | 3/3 | 9 | 0.411300 | 0.422400 | 0.407500 | 0.448400 | 0.018450 |
| H097 | 3/3 | 9 | 0.479400 | 0.478467 | 0.456900 | 0.499100 | 0.017241 |
| H098 | 3/3 | 9 | 0.426000 | 0.456533 | 0.421000 | 0.522600 | 0.046761 |
| H099 | 3/3 | 9 | 0.423700 | 0.431833 | 0.422800 | 0.449000 | 0.012144 |
| H100 | 3/3 | 9 | 0.462000 | 0.466000 | 0.445500 | 0.490500 | 0.018588 |
| H101 | 3/3 | 9 | 0.513400 | 0.533467 | 0.408400 | 0.678600 | 0.111218 |
| H102 | 3/3 | 9 | 0.421100 | 0.423467 | 0.417700 | 0.431600 | 0.005916 |
| H103 | 3/3 | 9 | 0.444100 | 0.484233 | 0.431800 | 0.576800 | 0.065647 |
| H104 | 3/3 | 15 | 0.805100 | 0.816500 | 0.781400 | 0.863000 | 0.034274 |
| H105 | 3/3 | 15 | 0.784500 | 0.782567 | 0.774500 | 0.788700 | 0.005956 |
| H106 | 3/3 | 15 | 0.765900 | 0.767467 | 0.764200 | 0.772300 | 0.003487 |

