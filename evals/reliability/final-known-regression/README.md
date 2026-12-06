# 最終候補B3：既知106ケースの回帰評価

このディレクトリは、既知の固定106ケースを基準Aと最終候補B3に各3回実行した比較の公開物です。**未見評価ではありません。** 条件とA/Bの対応は実行時点で既知でした。

試験器の `condition_mapping_supplied:false` は初回用の静的値です。原ログを変更せず保持し、今回の正しい来歴を `provenance.json` と `summary.json` の `mapping_known_during_execution:true` に記録しています。

## 結果の読み方

確定した成績と統計は [summary.md](summary.md) を参照してください。採点は `original-metadata/scores-locked.json` に固定された結果の転記です。公開処理は採点器を再実行せず、候補のCLIも起動しません。

全ケースの時間統計は `case_condition_stats.csv`、636ケース実行は `case_trials.csv`、A/B×反復1～3の6行集計は `trial_summary.csv`、各CLIの観測は `cli_observations.csv.xz` にあります。CLI観測CSVだけをXZで可逆圧縮しており、展開すると元のCSVと同一のバイト列になります。列・行の順序、値、UTF-8 encoding、CSVのCRLF区切りとセル内の改行を保持しています。複数行の標準出力・標準エラーは通常のCSV引用符で保持し、JSONを格納したセルの名称は `_json` で終わります。

ケース時間は、そのケース実行に含まれる `observations[].elapsed_s` の合計です。fixture準備や呼出し前後のsnapshot、採点などは含みません。中央値・平均・最小・最大・母標準偏差は、この合計時間3値から求めています。母標準偏差は `ddof=0` です。各CLIの原記録は小数4桁なので、それ以上の表示桁は計算結果の保持を目的とし、測定精度を増やすものではありません。

`scores-locked.json` の全体 `elapsed_s` は別の時計区間です。試験ループ、fixture準備、観測・採点・保存、終端検証などを含み、CLI時間合計とは一致しません。同じ反復番号は固定された反復の識別子であり、実行はA/B・ケース・反復が混在する固定順序で逐次行われています。

### 品質同等ケースの時間上限

A/Bとも3回すべて合格したケースを品質同等として扱います。主指標はケースごとの中央値です。候補Bの中央値が `基準Aの中央値 × 1.20 + 0.100秒 × 1反復あたりのCLI数` を厳密に超えた件数と分母を報告します。同値は超過に含めません。CLI数はA/B・全3反復の6値を照合し、不一致を別記します。不一致があれば品質同等の資格は保持しつつ、共通CLI数がないため時間上限比較の分母から除きます。

`timing_comparison_cases.csv` は全106ケースの主指標を記録します。`timing_comparison_trials.csv` は同じ品質同等ケースを反復番号ごとに対応させ、各反復のCLI時間合計に同じ上限式を適用した補助比較です。反復番号の対応は同時刻のペア測定を意味しません。これらの時間指標は採点を変更しません。

## 完全性の確認

このディレクトリをカレントディレクトリにして実行します。

```bash
sha256sum -c ARTIFACTS.sha256
```

`MANIFEST.json` は各公開ファイルのサイズとSHA-256を記録します。マニフェスト自身と `ARTIFACTS.sha256` は循環を避けるためマニフェストの列挙対象外です。`ARTIFACTS.sha256` はマニフェスト自身も含みます。

圧縮後の `cli_observations.csv.xz` もこのマニフェストの検証対象です。`COMPRESSION.json` には圧縮ファイルのサイズ・SHA-256と、展開後CSVのサイズ・SHA-256、および元のCSVバイト列との同一性確認を記録しています。圧縮ファイル自体の照合に加えて、次のコマンドで展開後のSHA-256とバイト数を確認し、`COMPRESSION.json` の展開後の値と比較できます。

```bash
xz -dc cli_observations.csv.xz | sha256sum
xz -dc cli_observations.csv.xz | wc -c
```

CSVを読むときも `xz -dc cli_observations.csv.xz` で展開できます。Pythonでは `lzma.open("cli_observations.csv.xz", "rt", encoding="utf-8", newline="")` を `csv.DictReader` に渡せます。公開ディレクトリに巨大な非圧縮CSVを作る必要はありません。

基準Aの `provided_package_sha256` は親作業からの値で、算出対象・算出方法が未提示です。最終候補B3の `provided_manifest_sha256` は、41ファイルの固定マニフェストについて親作業から提供されたSHAです。本公開処理では、これらの提供digest自体を独立再計算していません。試験器が実測した `skills/feature-verify/scripts/*.py` の前後SHAは `source_hashes.csv`、本公開アーカイブのSHAは `MANIFEST.json` と `ARTIFACTS.sha256` で別に確認できます。

今回の来歴には `publication_id:final-known-regression` と `candidate_revision:B3` を記録しています。成績、CLI観測、時間統計は、このB3比較の実行結果から作成します。集計器はアーカイブ対象のA/Bパスと、その実行の `binding.json` に記録された対象パスが一致することも確認します。

## 固定2subjectと固定試験器からの再現

必要なものはPython 3、Git、XZ対応のtar、およびPOSIX形式のファイル・シンボリックリンクを扱える環境です。`../replay_independent.py` を含むこのリポジトリの相対配置を保持します。元workspaceの絶対パスは使いません。

次のコマンドは実際に比較を新規実行します。出力先を既存の結果に重ねず、新しい作業用ディレクトリを作ります。

```bash
replay_work="$(mktemp -d)"
tar -xJf subjects.tar.xz -C "$replay_work"
tar -xJf all-logs.tar.xz -C "$replay_work" recorded-run/suite

python3 ../replay_independent.py \
  --suite "$replay_work/recorded-run/suite" \
  --subject-a "$replay_work/subjects/A" \
  --subject-b "$replay_work/subjects/B" \
  --output "$replay_work/new-replay" \
  --state "$replay_work/shared-state" \
  --tmp "$replay_work/shared-tmp"
```

`all-logs.tar.xz` の `recorded-run/suite` には今回使われた固定入力・採点器・固定順序が含まれます。ラッパーは固定マニフェストで指定された必要ファイルだけを新しい出力先へコピーするため、アーカイブ中の旧結果を実行結果として再利用しません。stateとtmpの実行先だけを上書きし、その変更を `portable-replay.json` に記録します。入力、採点器、事前固定順序は変更しません。

新しいスコアと観測は `$replay_work/new-replay/suite/results/replay/` に作られます。ラッパーの終了コード0は比較処理が完了したことを意味します。各条件の合否は `scores-locked.json` で確認します。再現時の処理時間は環境依存で、元の数値との完全一致は要件ではありません。

## 公開物の再集計

`aggregate_results.py` は完了済みの記録から表とアーカイブを作るプログラムです。採点器やsubject CLIは実行しません。計測中の処理時間への干渉を避けるため、別の計測が走っていないと確認してから実行します。

CLI観測CSVは従来と同じ `csv.DictWriter` の列順・行順・引用符・改行設定で直接XZストリームへ書き込みます。非圧縮CSVを公開先に残さず、書き込んだCSVバイト列とXZの展開結果のSHA-256・バイト数を照合して `COMPRESSION.json` に記録します。

```bash
publication_copy="$replay_work/new-publication"
mkdir "$publication_copy"
cp README.md aggregate_results.py "$publication_copy/"
cp ../replay_independent.py "$replay_work/replay_independent.py"

python3 aggregate_results.py \
  --execution-root "$replay_work/new-replay" \
  --output "$publication_copy" \
  --archive-subject-a "$replay_work/subjects/A" \
  --archive-subject-b "$replay_work/subjects/B"
```

再集計では、公開先の `../replay_independent.py` を参照してそのSHAも記録するため、上の配置を使います。既存の `summary.json` または `MANIFEST.json` がある公開先は上書きしません。固定スコアSHA、入力SHA、固定順序SHAと記録の対応を検証します。これはバイト列と保存済み結果の整合性確認であり、再採点ではありません。

アーカイブのルートは全記録が `recorded-run/`、固定subjectが `subjects/A/` と `subjects/B/` です。原ファイル内容を変更せず、所有者・グループ・更新時刻のアーカイブメタデータだけを正規化しています。シンボリックリンクは追跡せずそのまま保存しています。固定subjectの保存は機械的なコピーで、候補ソースの内容を検討する処理は含めていません。

既存の公開パッケージは今回の公開処理で変更していません。今回の原本は外部実行ルートに残したまま、この新しいディレクトリだけに集計と複製を作成しています。
