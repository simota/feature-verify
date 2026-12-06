# 最終候補B2：既知106ケースの回帰評価

この比較は既知の固定106ケースによる回帰評価であり、未見評価ではない。A=基準、B=最終候補B2の対応は実行時点で既知だった。元の試験器が出力するcondition_mapping_supplied:false は初回用の静的値であり、今回のブラインド性を意味しない。原ログは改変せず、本公開物のmapping_known_during_execution:trueで今回の来歴を明示する。入力・採点器・事前固定の実行順序は変更していない。

## 固定された採点結果

以下の成績は `scores-locked.json` の転記です。集計時の再採点は行っていません。

| 条件 | 成功したケース実行 | 3回とも成功したケース | 不安定ケース数 | 試験器エラー数 | スクリプト前後一致 |
|---|---:|---:|---:|---:|---|
| 基準 A | 264/318 | 88/106 | 0 | 0 | 一致 |
| 最終候補 B2 | 318/318 | 106/106 | 0 | 0 | 一致 |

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
試験器全体の `elapsed_s` は **324.358000秒**、全CLI記録値の合計は **317.835800秒**です。

| 条件 | 反復 | ケース数 | 成功数（固定採点） | CLI数 | CLI時間合計（秒） |
|---|---:|---:|---:|---:|---:|
| 基準 A | 1 | 106 | 88 | 413 | 52.469300 |
| 基準 A | 2 | 106 | 88 | 413 | 52.557700 |
| 基準 A | 3 | 106 | 88 | 413 | 52.595200 |
| 最終候補 B2 | 1 | 106 | 106 | 413 | 53.313700 |
| 最終候補 B2 | 2 | 106 | 106 | 413 | 53.494700 |
| 最終候補 B2 | 3 | 106 | 106 | 413 | 53.405200 |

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
| 最終候補 B2 | capture_preflight | 12/12 |
| 最終候補 B2 | capture_progress | 9/9 |
| 最終候補 B2 | compatible_record | 36/36 |
| 最終候補 B2 | invalid_merge | 99/99 |
| 最終候補 B2 | invalid_record | 102/102 |
| 最終候補 B2 | positive_merge | 36/36 |
| 最終候補 B2 | progress_isolation | 24/24 |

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

`provided_package_sha256` は親作業から提示された値です。算出対象・算出方法が未提示のため、この公開処理では独立検証していません。試験器が測定した `skills/feature-verify/scripts/*.py` の実行前後SHA、および本公開アーカイブのSHAとは別物です。

| 条件 | provided_package_sha256 |
|---|---|
| 基準 A | `200f0d6efe628c73758227012a65b83fcb7358b7188b22e0836c71cf5b339afb` |
| 最終候補 B2 | `ecefc6af92a6f55328bef7cc31cac53e246eed309d2aa93712058eebb2468beb` |

- 固定スコアSHA-256: `6680d7351bb20922161534a78bae937edaa3d9767a7e937549fb4628d2238d0c`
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
| [provenance.json](provenance.json) | 今回の対応既知という来歴と提供パッケージSHAの定義上の限界 |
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
| H001 | 3/3 | 12 | 0.533900 | 0.550633 | 0.532500 | 0.585500 | 0.024661 |
| H002 | 3/3 | 12 | 0.578900 | 0.565767 | 0.537700 | 0.580700 | 0.019860 |
| H003 | 3/3 | 12 | 0.525700 | 0.520000 | 0.502300 | 0.532000 | 0.012777 |
| H004 | 3/3 | 12 | 0.536700 | 0.543267 | 0.528400 | 0.564700 | 0.015530 |
| H005 | 3/3 | 12 | 0.521800 | 0.534000 | 0.512300 | 0.567900 | 0.024283 |
| H006 | 3/3 | 12 | 0.616100 | 0.620900 | 0.600400 | 0.646200 | 0.019003 |
| H007 | 0/3 | 12 | 0.528600 | 0.529667 | 0.524100 | 0.536300 | 0.005037 |
| H008 | 3/3 | 12 | 0.551800 | 0.577567 | 0.529800 | 0.651100 | 0.052766 |
| H009 | 3/3 | 12 | 0.586200 | 0.581633 | 0.569700 | 0.589000 | 0.008515 |
| H010 | 3/3 | 12 | 0.566500 | 0.569900 | 0.527500 | 0.615700 | 0.036088 |
| H011 | 3/3 | 12 | 0.571800 | 0.561700 | 0.535100 | 0.578200 | 0.018990 |
| H012 | 3/3 | 12 | 0.553100 | 0.551800 | 0.527400 | 0.574900 | 0.019414 |
| H013 | 3/3 | 12 | 0.540100 | 0.543867 | 0.516300 | 0.575200 | 0.024193 |
| H014 | 3/3 | 12 | 0.547600 | 0.554767 | 0.542800 | 0.573900 | 0.013670 |
| H015 | 3/3 | 12 | 0.611400 | 0.587033 | 0.537500 | 0.612200 | 0.035027 |
| H016 | 3/3 | 12 | 0.580300 | 0.579400 | 0.565400 | 0.592500 | 0.011082 |
| H017 | 3/3 | 12 | 0.682800 | 0.654267 | 0.578600 | 0.701400 | 0.054041 |
| H018 | 3/3 | 12 | 0.580500 | 0.573100 | 0.523200 | 0.615600 | 0.038083 |
| H019 | 3/3 | 12 | 0.560500 | 0.566267 | 0.516600 | 0.621700 | 0.043100 |
| H020 | 3/3 | 12 | 0.547000 | 0.539900 | 0.510400 | 0.562300 | 0.021775 |
| H021 | 3/3 | 12 | 0.540600 | 0.539133 | 0.517800 | 0.559000 | 0.016852 |
| H022 | 0/3 | 12 | 0.577700 | 0.629933 | 0.557400 | 0.754700 | 0.088612 |
| H023 | 3/3 | 12 | 0.537500 | 0.535600 | 0.522800 | 0.546500 | 0.009768 |
| H024 | 3/3 | 12 | 0.554100 | 0.549967 | 0.540400 | 0.555400 | 0.006785 |
| H025 | 3/3 | 12 | 0.598800 | 0.578600 | 0.536800 | 0.600200 | 0.029563 |
| H026 | 3/3 | 12 | 0.537300 | 0.546400 | 0.536800 | 0.565100 | 0.013224 |
| H027 | 3/3 | 12 | 0.575600 | 0.597667 | 0.560900 | 0.656500 | 0.042032 |
| H028 | 3/3 | 12 | 0.555700 | 0.564833 | 0.535400 | 0.603400 | 0.028502 |
| H029 | 3/3 | 12 | 0.595900 | 0.578900 | 0.526500 | 0.614300 | 0.037806 |
| H030 | 3/3 | 12 | 0.561900 | 0.602167 | 0.518300 | 0.726300 | 0.089562 |
| H031 | 3/3 | 12 | 0.535700 | 0.564333 | 0.534800 | 0.622500 | 0.041132 |
| H032 | 3/3 | 12 | 0.562700 | 0.573733 | 0.560400 | 0.598100 | 0.017255 |
| H033 | 3/3 | 12 | 0.558300 | 0.541700 | 0.505500 | 0.561300 | 0.025627 |
| H034 | 3/3 | 15 | 0.519900 | 0.533667 | 0.514500 | 0.566600 | 0.023391 |
| H035 | 3/3 | 15 | 0.534500 | 0.533433 | 0.514900 | 0.550900 | 0.014716 |
| H036 | 3/3 | 15 | 0.496000 | 0.504033 | 0.492500 | 0.523600 | 0.013909 |
| H037 | 0/3 | 15 | 0.525500 | 0.534367 | 0.505500 | 0.572100 | 0.027903 |
| H038 | 3/3 | 15 | 0.531600 | 0.545133 | 0.495700 | 0.608100 | 0.046874 |
| H039 | 3/3 | 15 | 0.581300 | 0.570667 | 0.505300 | 0.625400 | 0.049604 |
| H040 | 3/3 | 15 | 0.519800 | 0.524267 | 0.513300 | 0.539700 | 0.011231 |
| H041 | 3/3 | 15 | 0.507800 | 0.515500 | 0.504400 | 0.534300 | 0.013366 |
| H042 | 3/3 | 15 | 0.501700 | 0.511967 | 0.487800 | 0.546400 | 0.025001 |
| H043 | 3/3 | 15 | 0.511200 | 0.506267 | 0.482000 | 0.525600 | 0.018138 |
| H044 | 3/3 | 15 | 0.521700 | 0.521733 | 0.515300 | 0.528200 | 0.005266 |
| H045 | 3/3 | 15 | 0.521200 | 0.529500 | 0.498000 | 0.569300 | 0.029694 |
| H046 | 3/3 | 15 | 0.558900 | 0.540233 | 0.493800 | 0.568000 | 0.033043 |
| H047 | 3/3 | 15 | 0.552100 | 0.533500 | 0.490800 | 0.557600 | 0.030277 |
| H048 | 3/3 | 15 | 0.574900 | 0.574200 | 0.540000 | 0.607700 | 0.027643 |
| H049 | 3/3 | 15 | 0.549700 | 0.549367 | 0.531600 | 0.566800 | 0.014372 |
| H050 | 3/3 | 15 | 0.509800 | 0.524133 | 0.505800 | 0.556800 | 0.023156 |
| H051 | 3/3 | 15 | 0.524600 | 0.528433 | 0.474200 | 0.586500 | 0.045926 |
| H052 | 3/3 | 15 | 0.504900 | 0.506300 | 0.500400 | 0.513600 | 0.005479 |
| H053 | 3/3 | 15 | 0.486200 | 0.488500 | 0.483100 | 0.496200 | 0.005590 |
| H054 | 0/3 | 15 | 0.541000 | 0.545367 | 0.509900 | 0.585200 | 0.030896 |
| H055 | 0/3 | 15 | 0.619700 | 0.628700 | 0.614700 | 0.651700 | 0.016391 |
| H056 | 3/3 | 15 | 0.682400 | 0.662367 | 0.537600 | 0.767100 | 0.094758 |
| H057 | 3/3 | 15 | 0.561400 | 0.548933 | 0.513500 | 0.571900 | 0.025419 |
| H058 | 3/3 | 15 | 0.540700 | 0.559867 | 0.540200 | 0.598700 | 0.027460 |
| H059 | 3/3 | 15 | 0.556100 | 0.573800 | 0.551100 | 0.614200 | 0.028640 |
| H060 | 3/3 | 15 | 0.501400 | 0.514967 | 0.487600 | 0.555900 | 0.029487 |
| H061 | 3/3 | 15 | 0.523300 | 0.537167 | 0.514800 | 0.573400 | 0.025855 |
| H062 | 0/3 | 15 | 0.602500 | 0.608033 | 0.528100 | 0.693500 | 0.067638 |
| H063 | 3/3 | 15 | 0.536600 | 0.544733 | 0.494500 | 0.603100 | 0.044707 |
| H064 | 3/3 | 15 | 0.508000 | 0.510200 | 0.487700 | 0.534900 | 0.019332 |
| H065 | 3/3 | 15 | 0.503300 | 0.504800 | 0.483700 | 0.527400 | 0.017872 |
| H066 | 3/3 | 15 | 0.501900 | 0.500867 | 0.492300 | 0.508400 | 0.006613 |
| H067 | 3/3 | 15 | 0.527300 | 0.521900 | 0.489000 | 0.549400 | 0.024952 |
| H068 | 3/3 | 6 | 0.234000 | 0.233867 | 0.232400 | 0.235200 | 0.001147 |
| H069 | 3/3 | 6 | 0.226900 | 0.241067 | 0.220800 | 0.275500 | 0.024475 |
| H070 | 3/3 | 6 | 0.262800 | 0.269833 | 0.236600 | 0.310100 | 0.030416 |
| H071 | 3/3 | 6 | 0.261300 | 0.275000 | 0.217800 | 0.345900 | 0.053186 |
| H072 | 3/3 | 6 | 0.224000 | 0.224500 | 0.222300 | 0.227200 | 0.002031 |
| H073 | 3/3 | 6 | 0.244100 | 0.238867 | 0.222900 | 0.249600 | 0.011511 |
| H074 | 3/3 | 6 | 0.226400 | 0.238033 | 0.217500 | 0.270200 | 0.023034 |
| H075 | 3/3 | 6 | 0.217200 | 0.227967 | 0.208400 | 0.258300 | 0.021748 |
| H076 | 3/3 | 6 | 0.237300 | 0.237733 | 0.227600 | 0.248300 | 0.008456 |
| H077 | 3/3 | 6 | 0.229500 | 0.223633 | 0.210000 | 0.231400 | 0.009671 |
| H078 | 3/3 | 6 | 0.244000 | 0.241533 | 0.233900 | 0.246700 | 0.005509 |
| H079 | 3/3 | 6 | 0.259400 | 0.261300 | 0.238400 | 0.286100 | 0.019520 |
| H080 | 3/3 | 9 | 0.402900 | 0.410233 | 0.387200 | 0.440600 | 0.022409 |
| H081 | 3/3 | 9 | 0.401600 | 0.398967 | 0.386900 | 0.408400 | 0.008973 |
| H082 | 3/3 | 9 | 0.419800 | 0.418500 | 0.413300 | 0.422400 | 0.003827 |
| H083 | 3/3 | 9 | 0.452200 | 0.431567 | 0.375700 | 0.466800 | 0.039951 |
| H084 | 3/3 | 9 | 0.409000 | 0.401933 | 0.386000 | 0.410800 | 0.011291 |
| H085 | 3/3 | 9 | 0.445900 | 0.429067 | 0.392300 | 0.449000 | 0.026029 |
| H086 | 3/3 | 9 | 0.401800 | 0.393700 | 0.371800 | 0.407500 | 0.015660 |
| H087 | 3/3 | 9 | 0.414400 | 0.412333 | 0.404900 | 0.417700 | 0.005426 |
| H088 | 3/3 | 9 | 0.418000 | 0.419667 | 0.409800 | 0.431200 | 0.008816 |
| H089 | 3/3 | 9 | 0.393500 | 0.392533 | 0.389500 | 0.394600 | 0.002191 |
| H090 | 3/3 | 9 | 0.412100 | 0.419800 | 0.407700 | 0.439600 | 0.014115 |
| H091 | 3/3 | 9 | 0.395600 | 0.394767 | 0.381500 | 0.407200 | 0.010509 |
| H092 | 0/3 | 9 | 0.427000 | 0.427767 | 0.402500 | 0.453800 | 0.020950 |
| H093 | 0/3 | 9 | 0.463000 | 0.447800 | 0.403300 | 0.477100 | 0.031988 |
| H094 | 0/3 | 9 | 0.426300 | 0.436533 | 0.413900 | 0.469400 | 0.023785 |
| H095 | 0/3 | 9 | 0.436700 | 0.441300 | 0.434600 | 0.452600 | 0.008036 |
| H096 | 0/3 | 9 | 0.403600 | 0.409633 | 0.386300 | 0.439000 | 0.021934 |
| H097 | 3/3 | 9 | 0.463800 | 0.470200 | 0.398700 | 0.548100 | 0.061160 |
| H098 | 3/3 | 9 | 0.428700 | 0.422300 | 0.391400 | 0.446800 | 0.023065 |
| H099 | 3/3 | 9 | 0.434700 | 0.453867 | 0.392000 | 0.534900 | 0.059892 |
| H100 | 0/3 | 9 | 0.504500 | 0.506100 | 0.500700 | 0.513100 | 0.005187 |
| H101 | 0/3 | 9 | 0.498600 | 0.500133 | 0.493400 | 0.508400 | 0.006219 |
| H102 | 0/3 | 9 | 0.490500 | 0.516433 | 0.471400 | 0.587400 | 0.050783 |
| H103 | 0/3 | 9 | 0.513000 | 0.514967 | 0.509800 | 0.522100 | 0.005210 |
| H104 | 0/3 | 15 | 0.744700 | 0.725933 | 0.669300 | 0.763800 | 0.040798 |
| H105 | 0/3 | 15 | 0.701700 | 0.706033 | 0.698600 | 0.717800 | 0.008416 |
| H106 | 0/3 | 15 | 0.680500 | 0.680033 | 0.651400 | 0.708200 | 0.023191 |

### 最終候補 B2

| ケース | 成功回数 | CLI数（3回計） | 中央値 | 平均 | 最小 | 最大 | 母標準偏差 |
|---|---:|---:|---:|---:|---:|---:|---:|
| H001 | 3/3 | 12 | 0.557800 | 0.565867 | 0.552800 | 0.587000 | 0.015082 |
| H002 | 3/3 | 12 | 0.552300 | 0.551100 | 0.538500 | 0.562500 | 0.009835 |
| H003 | 3/3 | 12 | 0.552300 | 0.560300 | 0.541600 | 0.587000 | 0.019379 |
| H004 | 3/3 | 12 | 0.547300 | 0.567500 | 0.546600 | 0.608600 | 0.029063 |
| H005 | 3/3 | 12 | 0.795100 | 0.735233 | 0.607900 | 0.802700 | 0.090092 |
| H006 | 3/3 | 12 | 0.550700 | 0.563533 | 0.548400 | 0.591500 | 0.019798 |
| H007 | 3/3 | 12 | 0.564900 | 0.572900 | 0.512000 | 0.641800 | 0.053292 |
| H008 | 3/3 | 12 | 0.543800 | 0.566567 | 0.540300 | 0.615600 | 0.034701 |
| H009 | 3/3 | 12 | 0.609900 | 0.602133 | 0.530700 | 0.665800 | 0.055427 |
| H010 | 3/3 | 12 | 0.554100 | 0.573967 | 0.530800 | 0.637000 | 0.045575 |
| H011 | 3/3 | 12 | 0.551300 | 0.578567 | 0.538200 | 0.646200 | 0.048122 |
| H012 | 3/3 | 12 | 0.529300 | 0.562033 | 0.512700 | 0.644100 | 0.058424 |
| H013 | 3/3 | 12 | 0.527900 | 0.533467 | 0.519500 | 0.553000 | 0.014231 |
| H014 | 3/3 | 12 | 0.542800 | 0.549967 | 0.519800 | 0.587300 | 0.028019 |
| H015 | 3/3 | 12 | 0.641200 | 0.608533 | 0.514000 | 0.670400 | 0.067900 |
| H016 | 3/3 | 12 | 0.546700 | 0.550900 | 0.521900 | 0.584100 | 0.025566 |
| H017 | 3/3 | 12 | 0.564300 | 0.565233 | 0.516900 | 0.614500 | 0.039850 |
| H018 | 3/3 | 12 | 0.607100 | 0.626900 | 0.576700 | 0.696900 | 0.051030 |
| H019 | 3/3 | 12 | 0.598200 | 0.571467 | 0.514300 | 0.601900 | 0.040451 |
| H020 | 3/3 | 12 | 0.585500 | 0.603500 | 0.582300 | 0.642700 | 0.027749 |
| H021 | 3/3 | 12 | 0.563300 | 0.582433 | 0.538900 | 0.645100 | 0.045418 |
| H022 | 3/3 | 12 | 0.554100 | 0.554300 | 0.542200 | 0.566600 | 0.009962 |
| H023 | 3/3 | 12 | 0.608600 | 0.604200 | 0.514700 | 0.689300 | 0.071348 |
| H024 | 3/3 | 12 | 0.586700 | 0.568067 | 0.525200 | 0.592300 | 0.030397 |
| H025 | 3/3 | 12 | 0.558200 | 0.554067 | 0.525600 | 0.578400 | 0.021753 |
| H026 | 3/3 | 12 | 0.541500 | 0.540167 | 0.532700 | 0.546300 | 0.005632 |
| H027 | 3/3 | 12 | 0.547500 | 0.584500 | 0.543700 | 0.662300 | 0.055035 |
| H028 | 3/3 | 12 | 0.594300 | 0.717200 | 0.558900 | 0.998400 | 0.199363 |
| H029 | 3/3 | 12 | 0.541400 | 0.547200 | 0.519900 | 0.580300 | 0.024997 |
| H030 | 3/3 | 12 | 0.552100 | 0.557900 | 0.542500 | 0.579100 | 0.015495 |
| H031 | 3/3 | 12 | 0.559800 | 0.571367 | 0.552000 | 0.602300 | 0.022104 |
| H032 | 3/3 | 12 | 0.560400 | 0.556000 | 0.534800 | 0.572800 | 0.015822 |
| H033 | 3/3 | 12 | 0.575200 | 0.577433 | 0.543600 | 0.613500 | 0.028580 |
| H034 | 3/3 | 15 | 0.528100 | 0.532067 | 0.517100 | 0.551000 | 0.014121 |
| H035 | 3/3 | 15 | 0.526100 | 0.617033 | 0.520900 | 0.804100 | 0.132293 |
| H036 | 3/3 | 15 | 0.538600 | 0.527900 | 0.501100 | 0.544000 | 0.019078 |
| H037 | 3/3 | 15 | 0.502300 | 0.504633 | 0.497900 | 0.513700 | 0.006658 |
| H038 | 3/3 | 15 | 0.564500 | 0.555600 | 0.524000 | 0.578300 | 0.023044 |
| H039 | 3/3 | 15 | 0.564500 | 0.575500 | 0.553600 | 0.608400 | 0.023686 |
| H040 | 3/3 | 15 | 0.535300 | 0.548200 | 0.507100 | 0.602200 | 0.039882 |
| H041 | 3/3 | 15 | 0.520100 | 0.512767 | 0.481400 | 0.536800 | 0.023204 |
| H042 | 3/3 | 15 | 0.495800 | 0.522667 | 0.492500 | 0.579700 | 0.040351 |
| H043 | 3/3 | 15 | 0.558700 | 0.546733 | 0.492700 | 0.588800 | 0.040135 |
| H044 | 3/3 | 15 | 0.531700 | 0.526000 | 0.513100 | 0.533200 | 0.009142 |
| H045 | 3/3 | 15 | 0.503700 | 0.512467 | 0.501300 | 0.532400 | 0.014129 |
| H046 | 3/3 | 15 | 0.517300 | 0.517867 | 0.502300 | 0.534000 | 0.012948 |
| H047 | 3/3 | 15 | 0.536000 | 0.580933 | 0.534200 | 0.672600 | 0.064822 |
| H048 | 3/3 | 15 | 0.502300 | 0.533533 | 0.498300 | 0.600000 | 0.047027 |
| H049 | 3/3 | 15 | 0.511900 | 0.513100 | 0.498500 | 0.528900 | 0.012440 |
| H050 | 3/3 | 15 | 0.572400 | 0.568667 | 0.539500 | 0.594100 | 0.022446 |
| H051 | 3/3 | 15 | 0.517800 | 0.515567 | 0.490900 | 0.538000 | 0.019293 |
| H052 | 3/3 | 15 | 0.549500 | 0.556433 | 0.508000 | 0.611800 | 0.042659 |
| H053 | 3/3 | 15 | 0.581100 | 0.573567 | 0.527900 | 0.611700 | 0.034623 |
| H054 | 3/3 | 15 | 0.520600 | 0.531767 | 0.515300 | 0.559400 | 0.019659 |
| H055 | 3/3 | 15 | 0.530900 | 0.515100 | 0.479300 | 0.535100 | 0.025372 |
| H056 | 3/3 | 15 | 0.537500 | 0.539033 | 0.536900 | 0.542700 | 0.002604 |
| H057 | 3/3 | 15 | 0.522500 | 0.524433 | 0.509900 | 0.540900 | 0.012729 |
| H058 | 3/3 | 15 | 0.565700 | 0.566767 | 0.558700 | 0.575900 | 0.007062 |
| H059 | 3/3 | 15 | 0.530800 | 0.528767 | 0.512800 | 0.542700 | 0.012291 |
| H060 | 3/3 | 15 | 0.525000 | 0.540167 | 0.496800 | 0.598700 | 0.042961 |
| H061 | 3/3 | 15 | 0.539200 | 0.538233 | 0.521200 | 0.554300 | 0.013530 |
| H062 | 3/3 | 15 | 0.605800 | 0.593900 | 0.554400 | 0.621500 | 0.028657 |
| H063 | 3/3 | 15 | 0.567800 | 0.554900 | 0.522700 | 0.574200 | 0.022918 |
| H064 | 3/3 | 15 | 0.557700 | 0.557500 | 0.555200 | 0.559600 | 0.001802 |
| H065 | 3/3 | 15 | 0.543700 | 0.529433 | 0.467800 | 0.576800 | 0.045628 |
| H066 | 3/3 | 15 | 0.646700 | 0.658233 | 0.509200 | 0.818800 | 0.126657 |
| H067 | 3/3 | 15 | 0.522800 | 0.520767 | 0.513700 | 0.525800 | 0.005145 |
| H068 | 3/3 | 6 | 0.224400 | 0.230033 | 0.212600 | 0.253100 | 0.017007 |
| H069 | 3/3 | 6 | 0.241800 | 0.244133 | 0.226200 | 0.264400 | 0.015682 |
| H070 | 3/3 | 6 | 0.228400 | 0.231667 | 0.221200 | 0.245400 | 0.010146 |
| H071 | 3/3 | 6 | 0.231600 | 0.230467 | 0.218100 | 0.241700 | 0.009668 |
| H072 | 3/3 | 6 | 0.222700 | 0.224133 | 0.219900 | 0.229800 | 0.004167 |
| H073 | 3/3 | 6 | 0.235200 | 0.233967 | 0.223300 | 0.243400 | 0.008252 |
| H074 | 3/3 | 6 | 0.234000 | 0.259400 | 0.225100 | 0.319100 | 0.042370 |
| H075 | 3/3 | 6 | 0.233900 | 0.232500 | 0.229600 | 0.234000 | 0.002051 |
| H076 | 3/3 | 6 | 0.235600 | 0.239367 | 0.211800 | 0.270700 | 0.024193 |
| H077 | 3/3 | 6 | 0.246500 | 0.252100 | 0.224100 | 0.285700 | 0.025458 |
| H078 | 3/3 | 6 | 0.235000 | 0.229833 | 0.214300 | 0.240200 | 0.011187 |
| H079 | 3/3 | 6 | 0.244200 | 0.252567 | 0.239400 | 0.274100 | 0.015352 |
| H080 | 3/3 | 9 | 0.435200 | 0.438500 | 0.382900 | 0.497400 | 0.046803 |
| H081 | 3/3 | 9 | 0.409300 | 0.408133 | 0.397700 | 0.417400 | 0.008085 |
| H082 | 3/3 | 9 | 0.411200 | 0.405367 | 0.390700 | 0.414200 | 0.010443 |
| H083 | 3/3 | 9 | 0.402800 | 0.411033 | 0.391700 | 0.438600 | 0.020012 |
| H084 | 3/3 | 9 | 0.409700 | 0.420533 | 0.406400 | 0.445500 | 0.017705 |
| H085 | 3/3 | 9 | 0.427300 | 0.421833 | 0.409800 | 0.428400 | 0.008521 |
| H086 | 3/3 | 9 | 0.404100 | 0.410367 | 0.403400 | 0.423600 | 0.009362 |
| H087 | 3/3 | 9 | 0.419200 | 0.420433 | 0.414800 | 0.427300 | 0.005177 |
| H088 | 3/3 | 9 | 0.427600 | 0.436400 | 0.419100 | 0.462500 | 0.018779 |
| H089 | 3/3 | 9 | 0.413700 | 0.441200 | 0.392100 | 0.517800 | 0.054878 |
| H090 | 3/3 | 9 | 0.436000 | 0.449333 | 0.398300 | 0.513700 | 0.048046 |
| H091 | 3/3 | 9 | 0.454100 | 0.470933 | 0.451300 | 0.507400 | 0.025811 |
| H092 | 3/3 | 9 | 0.443200 | 0.462733 | 0.387000 | 0.558000 | 0.071164 |
| H093 | 3/3 | 9 | 0.483000 | 0.469533 | 0.403400 | 0.522200 | 0.049426 |
| H094 | 3/3 | 9 | 0.403000 | 0.413267 | 0.381200 | 0.455600 | 0.031229 |
| H095 | 3/3 | 9 | 0.414700 | 0.430900 | 0.403600 | 0.474400 | 0.031091 |
| H096 | 3/3 | 9 | 0.423300 | 0.452633 | 0.395500 | 0.539100 | 0.062186 |
| H097 | 3/3 | 9 | 0.455400 | 0.461200 | 0.443500 | 0.484700 | 0.017313 |
| H098 | 3/3 | 9 | 0.456600 | 0.456667 | 0.446000 | 0.467400 | 0.008737 |
| H099 | 3/3 | 9 | 0.420700 | 0.439967 | 0.416600 | 0.482600 | 0.030193 |
| H100 | 3/3 | 9 | 0.451100 | 0.438967 | 0.405900 | 0.459900 | 0.023656 |
| H101 | 3/3 | 9 | 0.445100 | 0.464500 | 0.419900 | 0.528500 | 0.046409 |
| H102 | 3/3 | 9 | 0.445600 | 0.443600 | 0.436100 | 0.449100 | 0.005492 |
| H103 | 3/3 | 9 | 0.523100 | 0.512167 | 0.447600 | 0.565800 | 0.048870 |
| H104 | 3/3 | 15 | 0.771800 | 0.787967 | 0.770400 | 0.821700 | 0.023860 |
| H105 | 3/3 | 15 | 0.740700 | 0.739233 | 0.731000 | 0.746000 | 0.006211 |
| H106 | 3/3 | 15 | 0.790800 | 0.772233 | 0.722500 | 0.803400 | 0.035541 |

