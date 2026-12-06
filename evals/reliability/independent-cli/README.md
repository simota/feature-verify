# 独立受入試験の管理記録

公開された契約と基準コミット `dd5ad35072296f1b76e3573f6ebcc9cc1d50e07e` の仕様・実装ファイルから、候補実装の提供前に作成した独立試験。
候補の作業内容、他の担当者の試験、監査レポートは作成に使用していない。
production ファイルの編集も行わない。

## 契約の分類

- 正常な fragment の受理、部分更新、既存動作との互換性。
- 不正な JSON、構造、型、値の説明付き拒否。
- プレビュー、拒否、複数 fragment の処理でレコードと証拠を保持すること。
- 拒否後に同じ出力ディレクトリで正しい処理へ復旧できること。
- gate、render の入力境界と、正しい証拠・既知の失敗に対する判定の互換性。
- 実行前に分かる証拠の保存不能を、テスト本体の実行前に拒否すること。
- 任意の進捗メタデータを証拠、判定、保存・capture 成否から隔離すること。

## 独立性と採点

入力は `assets/cases.json` と `assets/fixtures.json` に具体化されている。
`build_assets.py` は構築過程を保存するためのもので、固定後に再実行して試験を変更しない。
レコードの更新期待値と証拠の判定期待値は、対象実装の関数を呼ばずに作成した。
通常の gate の非0終了と、不正なレコードの入力拒否を別に採点する。
非0終了だけでは合格にならず、未処理例外、成功と誤認させる出力、変更された既存証拠、復旧不能を検出する。
正常な入力を常に拒否する実装は正常系で不合格になる。

`calibrate.py` は既知の正答と誤答を採点関数へ渡す校正試験。
`calibration.json` に各校正結果を保持する。
正常系に限った基準 CLI の事前実行は、fixture と採点器の整合性確認として保存されている。
候補採点前の試験全体の変更はない。

## 実行

```sh
python3 calibrate.py
python3 run_suite.py --target /absolute/path/to/feature-verify --label frozen-candidate --trials 3
```

3 回は互いに独立した出力ディレクトリを使用する。同じ label は上書きできない。
全 CLI 呼び出し、stdout、stderr、終了コード、前後のレコード・証拠スナップショット、失敗理由を保持する。
通常の CLI 呼び出しに加え、実際の使い捨て git リポジトリで capture を実行する。
生成したテストだけに使用し、ネットワーク、外部アプリ、外部投稿は行わない。

共通の実行環境は以下で固定する。

```text
TMPDIR=/workspace/scratch/74ef6df24410/evidence/tmp
FEATURE_VERIFY_STATE_DIR=/workspace/scratch/74ef6df24410/evidence/runtime-state
PYTHONDONTWRITEBYTECODE=1
PYTHONHASHSEED=0
PYTHONIOENCODING=utf-8:backslashreplace
```

Python の正確なバージョンと、対象 Python ファイルの実行前後 SHA-256 は毎回の report.json に記録する。
`ASSETS.sha256` と `SEAL.json` が固定した資産とその digest を示す。
結果は親から凍結完了の連絡を受けるまで開示しない。

初版の採点器で、適切な拒否説明のフィールド名だけを使う文を一般的なエラー語彙に一致させられない条件があった。
候補未参照の時点で校正正例を追加し、説明語彙の条件だけを修正した。
入力と期待する受入動作は変えていない。初版は `archive-v1/` に保持し、修正後に全試験を再度3回実行する。
