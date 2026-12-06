# 独立CLI操作列の受入評価

この評価は公開されたREADME、SKILL、record-schemaだけを根拠にする。対象モジュールをimportせず、実装ソースも読まず、公開CLIを新しいサブプロセスで呼ぶ。24の独立操作列は英語・日本語の既存レコード、復旧、履歴、保存先、任意の進捗情報、排他更新、gateとfeature verdictを扱う。fixtureのデータは実際の製品を検証したとの主張ではない。

## 採点

各操作列は必要なチェックをすべて満たす場合に100点、それ以外は0点。部分点、曖昧な裁量点、条件により変わる採点規則はない。拒否の確認では終了コード、制御された診断、子コマンド未起動、recordと証拠の完全な保全を組み合わせる。復旧の確認では保存済みrunとartifact、元の証拠バイト列、実際の子コマンド起動、gate JSONのrecord digestを確認する。正常系を拒否して異常系だけ通す実装は合格できない。

採点器は人工CLI出力と人工record/evidenceで校正する。成功・適切な拒否・既存の失敗を保つ追記・contract okかつUnverifiedを正しい成果物とする。traceback、timeout、失敗履歴の消去・改変、異なるrunが所有するログ、証拠改変、gate digestや終了コードの矛盾を誤った成果物とする。条件別の実行前に校正と資産ハッシュを固定する。

## 固定された実行方法

作業ディレクトリはこの評価専用ディレクトリだけを使う。Python 3.12.16、Git 2.56.1、`PYTHONDONTWRITEBYTECODE=1`を使い、`FEATURE_VERIFY_STATE_DIR`と`TMPDIR`は専用ディレクトリの`runtime/state`と`runtime/tmp`に固定する。両方とも対象ソースとfixture checkoutの外にある。

匿名条件はAとB。各条件で24件を3回ずつ実行し、合計144件の独立fixtureを作る。全144件の順序はseed 20261207で事前に固定する。試行は逐次実行する。排他制御を確認する1件の操作列だけは、同じfixture内で2件の短いmergeを競合させる。

1コマンドの上限は15秒、1操作列の上限は90秒、全体予算は2400秒。対象の失敗とtimeoutは0点。対象CLIを一度も呼ぶ前のharness開始障害だけは、元ログを保持して新しいfixtureで1回再試行できる。それ以外の再試行、採点変更、ケース差し替えはしない。予算に到達した場合は未実行項目を明示して0点を記録する。

```
PYTHONDONTWRITEBYTECODE=1 python3 assets/harness.py freeze
# 資産ハッシュを通知し、匿名パスと開始指示を待つ。
PYTHONDONTWRITEBYTECODE=1 python3 assets/harness.py run --subject-a /approved/anonymous/A --subject-b /approved/anonymous/B
```

保存される監査資料は、順序、予算、公開仕様と評価資産のハッシュ、校正結果、全CLIのargv・stdout・stderr・終了コード・経過時間、各コマンド開始前後と試行終了時の出力状態digest、子コマンド起動記録、全必要チェック、匿名条件別の全試行スコアである。最終スコアは`score-lock.json`にdigestとともに固定してから開示する。

## 測定の範囲

これはCLI受入試験であり、LLMセッション評価ではない。モデル性能、実コンテキスト消費、ブラウザ挙動、ネットワーク、実アプリケーションの動作は測定しない。経過時間は実行記録として残すが、性能優劣の採点には使わない。
