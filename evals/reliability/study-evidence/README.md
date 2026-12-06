# 管理側の調査・開発比較・最終検証の証拠

これは常時読み込むskillの一部ではありません。実行対象の版、記録、採点器、
基盤障害と採点器の誤りを保存し、実際のモデル試験が未実施であることを明示します。
最終的な判定は[報告](../../../docs/skill-reliability-20261206.md)と
[adoption-decision.json](adoption-decision.json)を参照してください。

## 結果と版

| ファイル | 内容 |
|---|---|
| final-development-trials.csv | 最終B3と基準Aの全78開発試行 |
| final-development-cases.csv | 13task×2条件、3回の得点、中央値・範囲・時間の母標準偏差 |
| final-development-results.json.xz | B3の完全な集計・チェック結果 |
| development-v1-results.json.xz | B1の採点器v1。誤ったoracleを含むので採否には使用しない |
| development-v2-results.json.xz | 候補を変えず採点器を直して全78件を再実行したB1 |
| development-b2-results.json.xz | 配列型の修正後B2の全78件 |
| baseline-package.json / candidate1-package.json / candidate2-package.json / final-package.json | 全fileのbytes、文字数、hash、参照条件、import、実測できなかった項目 |
| final-package-postcheck.json | 管理元と実行copyの比較後の全41file照合 |
| final-make-check.log | B3の1113件、失敗0、skip1と文書・構文検査 |
| candidate2-failed-make-check.log | B2のVocabulary違反。失敗を保存 |
| baseline-configured-make-check.log | 共通環境を設定した基準の1081件、失敗0、skip1 |
| final-distribution-check.json | B3の正式make link、再link、CLI入口、manifest、unlink確認 |
| distribution-check.json | それ以前のB2についての配布確認 |
| integration-equivalence.json | B2/B3で共通定数と正規化ASTが一致する確認 |
| text-identity.json / progress-ui-definition-identity.json | 本文・参照、および指定UI定義の同一性。モデル/ブラウザ試験ではない |
| model-platform-preflight.json | Codex CLIの未認証とnamespace起動probeの実測結果 |
| upstream-tree.json | 取得時のupstream Git treeとblob SHA |

XZファイルはPython標準ライブラリでも読めます。

```python
import json, lzma
with lzma.open('final-development-results.json.xz', 'rt') as stream:
    results = json.load(stream)
print(results['mean_task_median'])
```

## 全原記録

`runtime-study.tar.xz`には管理側のevidenceとruntime-auditを収録しています。
最初の失敗再現、既知の保存先障害で実行が失われる操作列、採点器のnegative
controls、全開発試行のstdout/stderr・終了値・最終record・digest・順序、
各候補のfrozen package、focus/full testログを含みます。
最初にstate/tempを設定せず失敗した基準のログも残しています。

一時的なport registryとtemp root、fixtureの.git、__pycache__は除外しました。
fixtureのGit状態は保存したbuilderから作り直します。file内容は変更せず、tarの
ownerとmtimeだけを正規化しています。archiveを読み戻して全memberのhash/size/
symlink targetを照合し、`runtime-study-inventory.json`に結果を保存しています。
`package_study.py`がその出版処理です。元の実行環境がある場合だけ、未使用の出力先で
再実行できます。これを実行しても評価の採点は再実行しません。

独立した106件と24操作列、その後の既知回帰は、このarchiveには重複収録しません。
隣のindependent-cli、workflow-qualification、known-regression-candidate2、
final-known-regression、final-workflow-regressionのそれぞれに、固定資産・全原ログ・
score lock・対応開示・制約・再実行手順があります。

## ローカル履歴の再構成

GitHub APIから取得した182fileのGit treeはupstreamと同じ
`9ea9ad9900f9ff08f8c0f4f5e134d670c654b410`です。ローカルsnapshotは親を持たない
独自commitなので、upstreamのcommit SHAとは異なります。GitHubへの公開commitも
upstreamを親にして作成するため、実験中のローカルcommit SHAとは別になります。

`baseline-local-commit.txt`はそのローカルroot commitの生のGit object内容です。
`local-experiment-history.bundle`はそこからB2まで、`integration-history.bundle`は
B2から最終B3までの実際のcommitを保持します。登録を実装より先に行った順序も
`local-commits.txt`と`integration-commits.txt`に残しています。

upstreamの全履歴を取得した使い捨てcloneで、必要な場合だけ次を実行します。

```sh
git hash-object -t commit -w baseline-local-commit.txt
git update-ref refs/audit/feature-verify-baseline dd5ad35072296f1b76e3573f6ebcc9cc1d50e07e
git bundle verify local-experiment-history.bundle
git fetch local-experiment-history.bundle refs/heads/improve/skill-reliability-20261206:refs/audit/feature-verify-b2
git bundle verify integration-history.bundle
git fetch integration-history.bundle refs/heads/improve/skill-reliability-20261206:refs/audit/feature-verify-b3
```

checkoutを移動したりmainを書き換えたりするコマンドではありません。通常の評価再実行に
この履歴復元は不要です。[評価の入口](../README.md)から、基準と候補のpackageを
指定して新しいfixtureで実行してください。

## 判定の制約

全試行はPython subprocessのCLI試験です。LLMの選択精度、実トークン、本文の
追加価値、スキルなし条件との比較、実ホストでのloadingは未実施です。
最終B3では全比較集合が既知になっていることも保持しています。原ログの静的な
blindnessフィールドだけを、独立性の証明として使いません。
