# 証拠の同一性と収集結果の保持 — 固定した達成条件

記録日: 2026-12-04 JST。実装前に固定した計画。実行結果は後続の報告で追記し、ここにある母集団や条件を結果に合わせて変更しない。

## 目標と対象

今回の依頼は改善対象の指定がないため、プロジェクトの中心契約である「証拠が裏付けた範囲だけを検証済みとする」から、JUnit のファイル同一性と不正な証明レポートによる実行記録消失を対象に選んだ。100倍の高速化、コード量50%削減、全履歴のバグPBT化は指定された達成目標ではない。性能とコード量は代償を示すために測る。

| 項目 | 固定する内容 |
| --- | --- |
| 到達目標 | 新しい unit/e2e capture のすべての非空 JUnit `file` 表記について、収集時の checkout 内の識別子または解決不能を固定する。外部への絶対パス、相対 `..`、絶対 `..`、内部 symlink の相対・絶対表記が成功証拠にならない。後日のソース削除・リンク変更が固定済み結果を変えない。深い不正proof JSONで完了runを失わない。 |
| 対象 | `vrecord.py` の JUnit path snapshot / identity と proof parser、`run_capture.py` の収集・保存、対応validation・文書・テスト。POSIXファイルシステム、Python 3.9以上の標準ライブラリ。 |
| 基準状態 | upstream commit `f6d47362c5e9eb40d5a7f1de0d59eb0e80bf5d8c`、tree `1c1b6ad08d0f40a2231422f5579bda7396d8ddfe`。164ファイルのGit blob hashとtreeを検証。取得時のユーザー差分なし。 |
| 既存検証 | `make check`: 1,039 tests、failures=0、errors=0、skipped=1、228.187秒。Python 3.12.16 / Git 2.56.1 / Linux。最初の実行は利用不能な `/tmp` が原因で失敗し、既存設定 `TMPDIR` と `FEATURE_VERIFY_STATE_DIR` を書込み可能なcheckout外へ設定して再評価した。コード修正による回避ではない。 |
| 維持条件 | schema_version=1、標準ライブラリのみ、既存のselector・project・cwd分離、同名の別テストの非混同、失敗引用の削除防止、既存legacy snapshot読取り、評価時にsource filesystemを参照しない。正常なvirtual相対パスの既存互換を維持する。 |
| 判定方法 | 実captureで得た反例を基準版と最終版で実行。生成したパス・状態操作列のPBTと明示した有限状態の検査。snapshot欠落・改変・形式差替え、保存後の削除・復元を検査。全既存checkを同じ最終コードで実行。 |
| 完成条件 | 外部pathの5表記をすべて拒否し、内部の正常表記を受理する。固定済み内部aliasの失敗が削除・retarget・archive後も保持される。欠落snapshotで既存引用を削除できない。不正proofを伴う終了済みrunのexit code/log/JUnitが保存される。追加テストが基準版で対象不具合を検出し、最終版で成功する。 |
| 未確認事項 | 相対fileはrunnerによりroot/cwd基準が異なる。両者の実ファイルが異なる場合は曖昧として拒否し、推測して同一視しない。legacyにcapture時のsymlink情報がないことは復元不能な限界として残す。全過去バグ、全入力、OS全体、クラッシュや資源枯渇を含む形式証明は主張しない。 |

## 反証可能な性質

1. **境界:** 新snapshotでは、checkout外に解決されるfileを含むrunはusableにならない。1表記でも成功証拠になれば反証。
2. **同一性:** root/cwdが確定した同じ内部ファイルの別表記は同一identity、別ファイルは別identity。異なるprojectや曖昧な重複は既存どおり区別。
3. **不変性:** recordと収集済みevidenceが同じなら、source削除・symlink変更の前後で評価結果が同じ。後日のsource参照や結果差で反証。
4. **完全性:** 新snapshotの集合はraw JUnitの全非空file集合と等しい。未知・欠落・追加・型違い・別root/cwd/XML/所有run・旧形式への差替えを受理したら反証。
5. **失敗保持:** 不完全なpath evidenceの間、既存引用の削除・編集を拒否し、復元すれば元の失敗が戻る。
6. **完了run保持:** bounded-sizeの不正proof JSON（深度10,000、100KiB以下を含む）を収集しても、終了済みコマンドのrun/log/JUnitは保存される。正常な証明レポートの扱いは変えない。

## 設計上の判断

新しいcaptureはpath snapshotの版をrunにも記録し、snapshotの削除や旧形式への差替えでlegacy経路に戻らない。fileがない場合は空集合がXMLから確定するため、追加artifactを要求しない。fileがある場合は全表記をsnapshotに保存する。

相対fileはroot/cwdの両方からcapture時に確認する。実在する候補が同じ内部の実体へ定まる場合だけそれを採用する。双方が異なる実ファイルなら曖昧として使わない。実在しない通常のrelative reporter名は、親移動や外部symlinkがない場合に限り、従来の字句identityとcwd分離を維持する。評価時にsourceへ戻って判断しない。

proof parserの例外は入力エラーへ変換して既存のcapture problem経路へ渡す。無関係なparser・検証層の全面再設計は行わない。

## 測定条件

同じ新benchmarkを基準checkoutと最終checkoutへ向け、同じ絶対fixtureディレクトリを共有し、他テストを止めて順次計測する。主条件は1,000件の異なる内部test file、同一file反復1,000件、外部alias/不正pathを含む対照。各7標本のwall/CPU、別計測のPython peak allocationを出す。対象はpath snapshot作成と読取り・identity処理。完全captureの代償は既存capture benchmarkでも測る。短縮率の達成目標はなく、正しさの追加作業を隠して旧版と意味が同じと主張しない。

コード量はtracked `.py`/`.js`/`.cjs` の物理行とbytesを、本番・tests・developmentに区分して正味集計する。基準は本番15,737行、tests19,605行、development5,090行。追加テスト・benchmarkも含め、削減目標には使わない。

## 証拠の区別

実captureでの不具合は「反例あり」、回帰/PBTは「テストで確認」、有限状態の全探索は「有界検査で確認」と記す。モデルの成立を実装全体の形式証明とは呼ばない。今回の主経路は反例を具体化して修正することであり、形式証明済みの件数は実際に検査器が受理しない限り0とする。
