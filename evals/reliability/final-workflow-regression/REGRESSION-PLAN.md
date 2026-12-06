# 最終版の既知操作列回帰

これは品質ゲート修正後の最終packageを確認する、既存24操作列の既知回帰ブロックである。旧B2の未見評価をB3の未見評価として流用しない。旧B2の公開パッケージを変更しない。

`assets/`、`calibration/`、`freeze.json`は先の評価rootからbyte不変でコピーした。全15固定ファイルのSHA-256を既存freezeと照合し一致した。採点器、入力生成、24操作列、144試行のseed 20261207による順序、15秒/command・90秒/case・2400秒/全体の予算は変更しない。新しいケースや採点修正は加えない。

固定資産aggregate SHA-256:

`bfdf9d7a13a7b98bde44f73d712675883f1273755720ba28e5ceb9d47044b570`

新しい実行rootは `/workspace/scratch/74ef6df24410/workflow-b3-regression-private`。未変更harnessはそのROOTからruntime保存先を導くため、実行時の`FEATURE_VERIFY_STATE_DIR`と`TMPDIR`はこのrootの`runtime/state`と`runtime/tmp`になる。固定budget.json内の元のパス文字列は改変せず、実際の新規パスを`regression-preparation.json`に別記した。

開始指示と最終対象のパスを受け取ってからだけ、次を実行する。匿名記号Aに最終候補、Bに基準を渡し、順序ファイルは変更しない。対応は既知でありblindの再主張はしない。

```sh
bash /workspace/scratch/74ef6df24410/workflow-b3-regression-private/run_known_regression.sh \
  /approved/final-candidate-root \
  /approved/baseline-root
```

対象CLI開始前のharness障害だけ、元ログを保持したうえで新しいfixtureに1回retryする。その他の対象失敗、timeout、操作列不合格はそのまま採点する。scoreを上げるための再実行はしない。

結果は旧B2評価と分離し、`feature-verify/evals/reliability/final-workflow-regression/`へ公開する。元のharnessが出力する`score-lock.json`のフィールド名はbyte不変のためそのまま残し、既知条件で実施したことと実際の版の対応を出版資料に明記する。
