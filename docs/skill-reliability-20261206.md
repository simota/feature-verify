# feature-verify 改善実験 — 2026-12-06

**正式採用と、依頼全体の改善完了は保留です。** 実行スクリプトの不具合を修正し、比較可能なCLI評価を実施しました。モデルA/B/C、本文の価値、自然な選択からの完遂、実ホストでの読込確認は未実施です。最終B3について、全回帰テストと全143タスク×2条件×3回の再実行を完了しました。候補の429実行はすべて成功しましたが、B3の未見受入評価とは呼びません。

## 対象と調査範囲

管理元は `skills/feature-verify/`。基準は
`da0d4cc4483fce475f0db2eb76597311e17a2280` です。GitHubプラグインで
182ファイルを取得し、全ファイルのGit blob SHAを照合しました。ローカルの
snapshot commitは `dd5ad35072296f1b76e3573f6ebcc9cc1d50e07e` で、
upstream commitとcommit object自体は異なりますが、ファイル内容は一致します。
最初の作業ツリーに利用者の既存変更はありませんでした。

`make link` は管理元をホストへsymlinkで公開します。通常のClaude、Codex、
Antigravity、指定PROJECT、明示SKILLS_DIRの経路があり、コピーを生成する処理
ではありません。この会話の個人スキル一覧にfeature-verifyはありませんでした。
利用者端末のインストール状態と実際の読み込み先は、今回確認した範囲に含まれていません。明示した使い捨てSKILLS_DIRだけを検証対象としました。

履歴では #77の改名、#79の独立criteria review、#80の依頼時proof作成、
#83のbudget/proof同一性、#84のJUnit snapshotと完了run保持を確認しました。
基準は#83と#84を統合済みです。#84の古い報告にあるproof空白問題は現行の
未修正事項に数えません。#79の追加criterion見落としも現行コードでは修正済み。
#85は別系統のopen PRで、基準に対し8 ahead / 16 behindでした。そのUI変更を
取り込んだり、既存ファイルをその版で置換したりしていません。

## 棚卸しと読み込み

基準パッケージは41ファイル、1,213,878 bytesです。

名前はfeature-verify。説明は、受入条件、記録済みテスト、反証、DB/adminを
含むアプリ間の操作列とreview videoによって変更を検証する用途を示しています。
選ばれるべき依頼は「機能を検証する」「検証済みという主張を監査する」です。
機能実装だけ、検証を求めない単なるテスト追加、文書編集だけへの自動適用は
対象外です。軽量なdiff profileは利用者が依頼した場合に限定されます。
これは[現行本文](../skills/feature-verify/SKILL.md)から読んだ適用契約で、
選択精度を測定した結果ではありません。

Makefileが定義する配布先は次のとおりです。利用者端末で実観測したpathでは
ありません。リンク先はMakefileを置いた物理checkoutのskill directoryです。

| 指定 | symlinkの作成先 |
|---|---|
| Claude | $HOME/.claude/skills/feature-verify |
| Codex | $CODEX_HOME/skills/feature-verify（CODEX_HOMEの既定値は$HOME/.codex） |
| Antigravity | $AGY_HOME/skills/feature-verify（AGY_HOMEの既定値は$HOME/.gemini/antigravity-cli） |
| PROJECT | 指定projectの.claude/skills/feature-verify |
| SKILLS_DIR | 指定directoryのfeature-verify |

優先順位はSKILLS_DIR、PROJECT、AGENTです。参照とscriptはリンク先skillから
解決されます。通常host、他skill、main、#85のbranchは変更していません。

| 分類 | 数 | bytes | 読み込み条件 |
|---|---:|---:|---|
| SKILL.md | 1 | 34,167 | name/descriptionは発見・選択用、本文は選択後 |
| reference | 14 | 188,691 | 各文書のRead whenと該当phase/levelに従う |
| Python runtime | 26 | 991,020 | 11 CLIと15補助module。Python importはモデルへの本文露出ではない |

正確なファイル別bytes、Unicode文字数、SHA-256、参照条件、importの一覧は
証拠内のpackage-inventory JSONに保存しています。利用するmodel/tokenizerが未固定で、
実トークン数、実際のモデル入力量、重複読み込み、取得回数は未測定です。
ファイルサイズを実際のコンテキスト消費とみなしていません。

| 参照 | 読む場面 |
|---|---|
| criteria | SCOPEでテストを読む前、PLANで未対応テストが見つかった時 |
| cross-application | use case計画、アプリ・DB・admin等をまたぐ実行とレビュー |
| data-model | database systemやschema/migration/ORM/data変更がある時 |
| diff-profile | 利用者が軽量・差分検証を依頼した時のみ |
| e2e | e2e/visual/video levelのPLANとRUN |
| falsification | key testの反証、proof checkを付ける前 |
| parallel-execution | 検証環境とserviceを作る前 |
| perf | output/perfの計画、最初のprobe前 |
| proofs | 既存proof checker、または依頼されたproof作成 |
| record-schema | JUDGE/REPORT、gate violationの解釈 |
| regression-surface | migration/upgrade/rename/cache/fallback/timer等 |
| ui-state | UI初期値・非同期状態・復元・reset等の計画 |
| unit-tests | unit levelのPLANとRUN |
| visual-evidence | expected固定、before取得、画像・動画の観察 |

他の名前付きスキルへの明示依存はありません。fresh reviewer、画像を開く
能力、必要なbrowser/service/proof checkerは実行基盤の条件です。画像生成物は
一次証拠を代替せず、生成HTMLの手編集はdigest契約と衝突します。feature本体を
変更する実装スキル、既存serverを再利用するbrowser手順とも責務を分けます。
これらの併用での実モデル挙動は未測定です。

独立したtemplates/assetsはなく、参照内のJSON/shell/TypeScript例は対象repoに
適応する例示です。既存lintは文書内のコード例全体を実行しません。
基準snapshotのevals/には74件の自然言語シナリオとREADMEがあり、実行可能な
fixture builder、model runner、過去のmodel実行ログは含まれていません。
外部に存在する過去の評価結果は今回取得していません。test_evals成功は
語句・構造整合の確認です。

## 原因と候補

### 実行前に検出できる保存先障害

基準はevidence直下しか書込み確認せず、JUnit保存先が通常ファイルでもテストを
実行しました。その失敗の後、登録rollbackと一時領域削除でRUN/log/JUnitが
消えました。保存先を直してpassing headとfailing baseだけを記録すると
Verifiedになる一方、正常な保存先の対照では最初のhead failureが残りFailedです。

候補は呼び出しが利用し得る保存先と出力rootを実行前に確認します。既知の障害は
終了コード2で拒否し、テストを開始しません。未使用の保存先は強制しません。
検査後に発生する容量不足、権限変更、非協調的なpath差替えは保証範囲外です。

### 任意の進捗情報が保存済み処理を失敗に見せる

不完全なlive marker、日時ではない既存created、任意durationの欠落により、
記録保存後に例外が出ました。実行結果が保存済みなのに失敗表示となる問題です。
この経路を証拠喪失とは呼びません。候補は診断情報の型・有限性を利用前に確認し、
使えない推定だけを欠測にします。record、証拠、判定、UIの定義は保ちます。
任意のExceptionを握り潰す処理は追加していません。

### 型・前提とJSON出力の境界

profileのrequiresを集合にする前、ruleのsystemを検索する前に型を検査します。
profileのbase欠落や不正なpathもreaderの内部例外より前に拒否します。
通常のPOSIX名（空白、改行、backslash、日本語、surrogateを含む）は維持します。
JSON gateはUnicodeをlosslessにescapeしてstrict stdoutへ出力し、記録が扱える
文字列を出力時のencoding errorで失いません。

### 独立評価で残った配列型の検証漏れ

初候補B1は106ケース中104件に合格しましたが、demo_spec_artifactsのnullは
lenでTypeError、mappingはキー列として通るため、不正recordが成功扱いになりました。
この集合を既知回帰へ移し、型・各IDをdemo_specの有無から独立して検査するB2を
作成しました。正しい旧recordでの省略、配列の順序、件数・demo所属の条件を保ち、
hashや所有RUNの意味的な判断を既存evaluatorに残しています。

### 全回帰で見つかった共通定数の重複

B2の全回帰は1113件中1件失敗、1件skipでした。progress.pyに直接書いた
head/base/mutantの列挙が、既存Vocabulary検査に違反しました。B3では同じ
値・順序のRUN_LABELS/RUN_LEVELSを使います。vrecord.pyのbytesは同一で、
定数を展開したprogress module全体のASTも同一です。この確認はモデル評価でも
最終版の未見評価でもありません。B2の結果を保持し、B3で全既知タスクを再実行しました。

## 機械化・本文・削除候補

今回の候補は入力境界と実行前検査の実装です。失敗時の注意書きを本文へ追加して
いません。名前、description、SKILL本文、14参照はbyte単位で基準と同一です。
本文削減・名称変更・スキル統合の効果は未実証なので採用していません。

本文の重複候補は、pin/freshnessの繰返し、生成ページの表示詳細、Vite overlay例、
handoff説明です。ただし、要求からACとlevelを決める、oracleを吟味する、反証の
失敗原因を見極める、画像を解釈する、proofの仮定を判断する、アプリへ環境を配線
する作業はruntimeだけでは代替できません。保持本文の効果も今回のCLI結果から
証明したことにはしていません。

## 目標・評価計画と判定

[最初の登録](skill-reliability-20261206-plan.md)、
[第二候補の登録](skill-reliability-20261206-cycle2.md)、
[最終統合の登録](skill-reliability-20261206-integration.md)を保存しています。

- 対象CLIタスクの正しい完遂100%、改善幅25ポイント以上を目標としました。
- 不正入力の制御された拒否、以前のrecord/証拠の保持、false Verifiedの防止、正しい旧入力との互換性は必須です。
- 各task/条件を3回、新しいfixtureとプロセスで実行。固定seedによる混合順で逐次実行しました。
- 全必要checkを満たせば100、他は0。taskごとに3回の中央値を取り、その平均を比較します。
- 正常・品質同等のtaskの時間上限は、基準の中央値×1.20＋CLI呼出数×100msです。
- 誤り・timeout・欠測は失敗。対象起動前の基盤障害だけ、原記録を保持して1度retry可能としました。
- 全体採用には、さらにモデルA/B/C、本文ablation、選択/e2e、未見の最終候補、許可済み実ホストの読込一致が必要です。

106件の広い集合では基準が83.02点なので、100点でも改善幅は16.98ポイントに
とどまります。最初の指標設定はこの上限を考慮できていませんでした。
25ポイントの基準は下げず、この集合について未達とします。集合の重みや分母を
変更して達成したことにしません。開発用と新規24操作列の結果は別々に示します。

## 版と比較結果

| 版 | runtimeのローカルcommit | package manifest SHA-256 |
|---|---|---|
| A・基準 | upstream da0d4cc4483fce475f0db2eb76597311e17a2280 | 200f0d6efe628c73758227012a65b83fcb7358b7188b22e0836c71cf5b339afb |
| B1・初候補 | 32fe531784a4d0e15606b3a2245046c929a11fc2 | 331198f5142336c3131c0f87d68cadbfae1459d6239091efe4ece98d1f049737 |
| B2・配列修正 | 077a39a8745cabf101c839e2e700b44acde6f187 | ecefc6af92a6f55328bef7cc31cac53e246eed309d2aa93712058eebb2468beb |
| B3・最終統合 | 0aa892bb670076a0c7f2f96ae2054178a3dd9477 | a86f115b8931cc0d1cb6b18fb7f8025c29cc6362ab448d865854ab42f90dfaf4 |

manifestは、相対path順に並べたpath、NUL、各fileのSHA-256を改行で連結し、
全体をSHA-256化しています。[棚卸しスクリプト](../scripts/audit_skill_package.py)
で再計算できます。Git blob SHAとpackage manifestは別物です。

### 独立評価と改訂の経過

| 比較 | 基準A | 当時の候補 | task中央値の平均 | 判定 |
|---|---:|---:|---|---|
| B1開発13件・採点器v2 | 6/39 | 39/39 | 15.38→100 | 開発上の改善 |
| B1独立106件 | 264/318 | 312/318 | 83.02→98.11 | 2件残り不採用 |
| B2開発13件 | 6/39 | 39/39 | 15.38→100 | 開発上の改善 |
| B2の既知106件 | 264/318 | 318/318 | 83.02→100 | 既知回帰通過 |
| B2の新規24操作列 | 54/72 | 72/72 | 75→100 | 当時の未見集合で＋25ポイント |

[初回独立評価](../evals/reliability/independent-cli/README.publication.md)、
[B2既知回帰](../evals/reliability/known-regression-candidate2/README.md)、
[B2新規操作列](../evals/reliability/workflow-qualification/README.md)に全試行と
原ログ、中央値・範囲、校正、失敗、source/asset hashを保存しています。
各caseの合否は全3回で一致しました。task mixは故障や境界を意図的に含み、
通常利用での成功率を推定する標本ではありません。

新規24操作列で差が出たのは、保存先を段階的に修復するW13–W17と、任意の
.progress保存先が通常ファイルになったW20です。W20の基準では子コマンドが
起動後に停止してrunが未登録になり、候補は警告にとどめて証拠とrunを保存しました。
これは先に観測した「保存後に表示だけが例外になる」経路とは分けて記録します。
他の18操作列は両条件とも合格しました。型検査の追加改善をこの24件だけから
主張せず、対応する開発・106件の証拠を参照します。

### 最終B3の実行

| 固定集合 | 基準A | 最終B3 | task中央値の平均 | 位置づけ |
|---|---:|---:|---|---|
| 開発13件 | 6/39 | 39/39 | 15.38→100 | 既知の開発回帰 |
| 106件 | 264/318 | 318/318 | 83.02→100 | 既知回帰 |
| 24操作列 | 54/72 | 72/72 | 75→100 | 既知回帰 |

最終構成で858試行、候補側429/429成功。各caseの合否は全3回で同じでした。
対象の失敗、timeout、欠測を成功に置き換えず、基準の失敗も保存しています。
B2の未見評価結果を、B3の未見結果として転記していません。

[最終106件の全試行と統計](../evals/reliability/final-known-regression/summary.md)、
[最終24操作列](../evals/reliability/final-workflow-regression/README.md)、
[開発試行・環境・全回帰・履歴の証拠](../evals/reliability/study-evidence/README.md)
から、stdout/stderr、終了値、前後state、全trial、中央値・範囲・失敗を参照できます。

正常系の代表2件の時間は次のとおりです。単位は秒、中央値［最小–最大］。

| task | 基準A | B3 | 1試行あたりCLI数 |
|---|---|---|---:|
| unused_obstruction | 0.2090 [0.1928–0.2141] | 0.2089 [0.2066–0.2159] | 1 |
| healthy_verification | 1.1895 [1.1373–1.2002] | 1.1679 [1.1543–1.2256] | 8 |

106件のうち両条件で3回とも正しく完遂した88件、24操作列の対応する18件で、
登録した時間上限の超過はそれぞれ0/88、0/18でした。24操作列のW20では基準が
途中で止まり、候補が後続処理も完遂するためCLI数は3対9です。品質の違うこのcaseを
高速化の根拠にせず、成功率には全試行を含めています。時間の閾値は全体計画で事前に
登録し、独立担当へのその集計依頼は採点固定後に行いました。得点は変更していません。

最終106件は全体335.6秒、CLI合計はAが163.6610秒、B3が164.9517秒。最終24操作列は
全体184.499秒です。時計区間が異なるため、これらを開発workflow時間と混ぜません。
少数試行の小さな時間差から一般的な高速化は主張しません。

最終source、実行用copy、使い捨てmake link先は同じ41ファイルのmanifestでした。
再link、record/capture/gate CLIの起動、unlinkと削除確認を実行しました。
この確認は実ホストの自然なスキル選択を代替しません。


### リポジトリ全体の検証

| 構成 | unittest | 経過時間 | 備考 |
|---|---|---:|---|
| 設定済み基準A | 1081件、失敗0、skip1 | 270.508秒 | 文書参照14件・構文検査成功 |
| B2 | 1113件、失敗1、skip1 | 249.220秒 | 共通vocabulary重複。失敗ログ保持 |
| B3 | 1113件、失敗0、skip1 | 247.455秒 | 文書参照14件・構文検査成功 |

skipは実音声合成を伴うnarrationです。全suiteの時間は対象test数も異なるため、
高速化の比較指標にはしていません。Python 3.9についてローカルではAST構文検査を
実施し、実行環境はPython 3.12.16、Git 2.56.1、Linuxです。新しいruntime依存は
追加していません。最初に実行基盤のstate/tempを設定せず実行した基準の379 failures /
31 errors / skip1も原ログに保持し、比較成績からは分離しています。

### 効率・読み込み・選択

最終packageは41 files、1,219,163 bytesで、基準より5,285 bytes増加しました。
SKILL.mdの34,167 bytesと14参照の188,691 bytesは不変です。実トークン数、
実際にモデルへ返った本文量、重複読み込み、取得回数、人間の修正回数は未測定です。
ファイルサイズの小ささや実行時間の記述統計を、モデル効率の改善に読み替えません。
選択精度、対象外への誤呼出し、類似スキルとの取り違え、C（対象スキルなし）との
追加価値、本文の2ポイント保持基準も未評価です。

### 採点器と方法自体の修正

開発採点器v1は、logic-only profileの正直なUnverifiedに対するgateの終了コードを
誤っていました。record契約okとfeatureのVerifiedを混同したためです。元78試行を
保持し、候補を変更せず採点器v2でA/B全78試行を再実行しました。異なる採点器の
点数を混ぜていません。[採点器の改訂記録](../evals/reliability/scorer-revisions.json)
に理由を残しました。

全回帰を受入評価の後まで遅らせたため、Vocabulary違反を遅く発見して再実行が
必要になりました。統合サイクルでは全make checkを先に通してから比較を開始しました。
この手順変更は実際に適用しましたが、改善活動全体の効率が良かったとは主張しません。

採点器の校正は、開発16件、初回独立32件、新規操作列88件です。正しい記録と、
traceback、timeout、改変digest、失敗run削除、所有者不一致等の誤った成果物を使い、
対象CLIの自己申告だけで合格させないことを確認しています。

## 評価の独立性と制約

開発用再現と独立受入用の入力を分離し、候補の実装を見ない担当が受入試験と
自動採点器を先に固定しました。担当の状態一覧操作で、固定後に別担当の実装概要
が意図せず返された例外があります。以後、入力・採点器・順序の変更を禁止し、
実行管理だけを担当させ、自動probeの得点を変更しません。完全な二重盲検とは
主張しません。条件名は匿名化し、自動採点を確定してから対応を開示します。

モデルによるA/B/C・本文ablation・自然な選択からの完遂は未実施です。
CLIはNot logged inで、model API credentialも設定されていません。
bwrapは起動できませんでした。追加確認ではunshareのuser/mount namespace
プロセスは起動できましたが、認証済みmodel runnerや会話subagentのtool読取隔離
は提供されません。fresh-context subagentを共有filesystemのまま使い、除外条件を
満たした独立実行と称することはしません。

## 再実行・反映・復元

[実験手順](../evals/reliability/README.md)に、fixture構築から全試行を再実行する
コマンドを保存しています。候補packageはSHA-256 manifestで固定しています。
既存のmainと利用者のインストールは採用基準未達のまま更新しません。
必要な残条件は、認証済み・読取隔離済みrunnerで同一model設定を固定し、
A/B/C、本文比較、自然選択、主要backend/UIタスク、未見タスクを各3回実行することです。

最終試験済みpackageと、許可された実ホストが実際に読み込むpackageの一致確認も
未完了です。使い捨てsymlink、manifest一致、CLI起動だけでは、自然な選択や
本文読み込み、実タスク完遂を確認したことにはしません。

候補を将来採用した後に戻す場合、通常commitならgit revert、PR merge commitなら
親を確認してgit revert -m 1を使い、取消commitをレビューします。実インストールの
symlinkが指すcheckoutへ取消を反映し、再読み込みも確認します。現在はmainと
実ホストを更新していないので、その復元は不要です。一時symlinkは作成元と同じ
物理checkoutから、作成時と同じSKILLS_DIRを指定したmake unlinkで除去します。

## 棄却した候補と残る範囲

B1は独立評価で2件失敗し不採用、B2はruntime評価に通ったものの既存の全体品質
ゲートに違反し、最終版としては不採用です。B3はその統合修正を含むreview候補です。
本文縮約、名称変更、分割・統合・廃止は未実証なので反映していません。未使用だった
ことを廃止の根拠にせず、実行資産の効果を本文保持の効果にも流用していません。

今回の保存先検査は、実行前に存在する遮断・unsafeな経路を対象とします。
検査後の容量不足、権限変更、電源断、非協調的なpath差替え、NFSの全故障、任意の
proof記法の同値性、実アプリのDB/admin/UI連携、実画面・動画の正しさまで
保証しません。3回反復は対象環境内の採否材料で、普遍的な優越や失敗確率ゼロの
証明ではありません。

再開に必要なのは、認証済みmodel runnerと実際のread隔離です。同一の解決済み
model ID/設定、共通スキル、fixture、権限を固定し、A/B/C、本文full/短縮/入口のみ、
自然選択から完遂までを各3回実行し、最終候補の新しい未見タスクと実ホストの
load記録を取得します。今の既知集合を新しい未見集合として再利用しません。
