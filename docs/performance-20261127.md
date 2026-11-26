# リポジトリ最適化の調査・検証結果 — 2026-11-27

**実行時最適化の採用は 0 件です。試した全候補の実行時変更を基準へ戻し、ベンチマーク関連 3 ファイル、既存動作を守る 12 件の回帰テスト、報告書と証拠を追加しました。依頼された実行時の高速化は達成していません。** 一部の候補では大きな時間短縮を確認しましたが、メモリ増加の再現、他の重要指標の判定不能、効果が測定ノイズに収まることを理由に、非劣化の条件を優先して採用を見送りました。

比較基準は `49f54346fb11216f9f6dbcec2ca7442282394398`（以下 `49f5434`）です。最終状態の実行時 Python 24 ファイルは、基準とバイト単位の SHA-256 がすべて一致しています。以下の候補の性能値を、最終状態で得られる高速化として扱わないでください。

証拠は [主な計測・検証結果](performance-20261127-evidence.zip)、[他の不採用候補](performance-20261127-held-evidence.zip)、[配置と RSS の診断](performance-20261127-diagnostics.zip) に分けています。本文の証拠ファイル名は、そのアーカイブに収めるログ・JSON の名前です。各 ZIP は独立して展開でき、CRC と全 entry の bytes 一致を確認しています。

## A. 最適化サマリー

### 調査対象と実行環境

このリポジトリは Python 3.9 以上の標準ライブラリを使う、POSIX 向けの検証・証拠管理ツールです。verification record を中心に、テスト実行、捕捉した証拠、受け入れ条件、判定を管理し、gate とレポートで同じ評価処理を利用します。ファイルロック、原子的な保存、Git の head/base、ハッシュ付きの捕捉ファイルが整合性の境界です。

コードを変更する前に、Git の状態、実行時コード、主要エントリーポイント、モジュール依存関係、既存テスト・ベンチマーク・CI を調査しました。作業用と比較基準のディレクトリを分け、生成物や外部ライブラリへ無関係な変更を加えていません。作業用 checkout の初期状態に既存の未コミット変更はなく、元の作業を上書きしていません。調査結果は survey.json と環境記録に残しています。

| 領域 | 確認した内容 |
|---|---|
| 判定・アルゴリズム | unit/e2e/perf、JUnit ケース索引、proof の statement・axiom、シナリオ・スキーマ評価、探索と一時リストの計算量。 |
| データ・I/O | record の読み書き、捕捉ファイルのハッシュ・解析・所有関係、Git 属性、パス正規化、安全検査。 |
| メモリ・cache | 既存の評価内索引、画像・動画 cue の再利用、重複探索、リストコピー、保持期間、Python allocation と RSS。 |
| 非同期・並行処理 | テスト capture、外部プロセス、progress 更新、ロックと状態ディレクトリ。無制限の並列化は追加していません。 |
| 表示・メディア | HTML/SVG、比較カード、字幕、画像差分、動画・ナレーション生成。表示品質・文字列・ページ境界・エラーを確認対象にしました。 |
| 依存関係・ビルド・CI | 標準ライブラリ、Git・ffmpeg・音声合成などの外部コマンド、Makefile、GitHub Actions、既存の構文・文書整合性検査。 |

測定環境は Linux x86-64、Python **3.12.14**、Git **2.56.1** です。プロセスから見える CPU は **9**、性能測定の affinity は **CPU 2** に固定しました。ホストの CPU 表示は AMD EPYC 9V74 80-Core Processor ですが、この環境に物理コア全体を専有しているという意味ではありません。hash seed は 0、測定用 worker は順番に実行しました。cgroup の CPU・メモリ等の上限は取得できず、実際の割当上限を推測していません。

### 発見したボトルネック

通常の unit テストで theorem を宣言していない場合も、旧 `_proof_status` は引用ごとに、有効な clean head run のケースを調べて同名ケースを持つ run のリストを作ります。proof report を持たない suite でもこの再走査があり、引用数とケース数が大きい場合に費用が増えます。baseline-unit-profile.txt と baseline-unit.prof で、この経路の負荷を確認しました。

この部分に対して複数の実装を試し、既存動作の確認、同一入力での再測定、メモリ診断を繰り返しました。Git 属性選別と動画比較ページも候補として実装・検証しましたが、すべて元へ戻しています。

### 候補の評価と採否

proof 候補の場所は `skills/feature-verify/scripts/vrecord.py` の `_proof_status` です。V1〜V4 は調査用の識別名で、製品のバージョンではありません。

| 候補・場所 | 問題・根拠 | 効果・実装費と影響範囲 | 互換性・他指標のリスク | 採否と検証 |
|---|---|---|---|---|
| proof V1 | 未宣言の通常 unit でケースを再走査。 | 未宣言時に proof report のある run へ絞る。小さな関数変更。 | 外側の generator を用いた版で、宣言済み経路の単発 Python peak が 1,472→1,512 B、同名未宣言経路では 1,504→1,744 B。 | **不採用。** 時間短縮があっても allocation 増加を残さない条件を満たさない。 |
| proof V2 | V1 の探索を単純ループへ変更。 | dense 1,000 cases の平均時間 −46.29%、dense 5,000 cases −79.94%。宣言済み監査は維持。 | 公開 API だけの fresh-process 追試で、5,000 cases のピーク RSS が平均 +302,080 B、+0.70045%。 | **不採用。** 各版 4 workers で増加を再現。出力一致は性能の非劣化を意味しない。 |
| proof V3 | 共通ループで選別と監査を行い、matched heads のリストを除く案。 | 二つ目のリストを省ける可能性。scratch の関数と静的レビューのみ。 | 全 clean head リストが theorem 監査中も生存し、無関係 head が多く statement が長い場合に一時領域の重なりが増える可能性。 | **不採用。** リスト寿命のリスクを確認。性能の改善値は未測定。 |
| proof V4 | 宣言済み経路の matched heads の寿命を維持し、未宣言時だけ report のない head を先に除く。 | 通常系の microbenchmark では時間・heap の改善。小さな関数変更。 | 多数の無関係 proof head で全 head と proof head のリストが重なる。 | **不採用。** 正常な 1,001 heads 入力で単発 peak 10,240→17,864 B、+74.453125%。各 12 回で再現。 |
| Git 属性選別：`skills/feature-verify/scripts/git_attributes.py` | 属性候補以外でも Path を構築。 | 名前の前置フィルターで不要な Path 構築を減らす。変更は局所的。 | 小入力・属性のみの入力などで P99 を含む重要指標の非劣化を確定できない。 | **不採用。** 前後測定と回帰を実施したが、採用条件を満たす根拠が不足。 |
| 比較ページ：`skills/feature-verify/scripts/use_case_video.py` | 継続ページごとに残り全体のリストをコピー。 | 元リストからそのページだけを slice し、反復コピーの仕事量を減らす。 | ページ順、続き見出し、長文、欠損/null、字幕、拒否条件の維持が必要。 | **不採用。** 初期の前後測定では CPU affinity が一致せず、比較可能な条件で全体の効果・非劣化を確認できない。出力の一致だけでは採用しない。 |

proof の探索改善は、対象 citation 数を C、全 run 数を R、有効な clean unit head のケース総数を J、proof report を持つ head のケース総数を Jp とすると、該当部分を **O(C(R+J)) から O(C(R+Jp))** に減らすものです。report がなければ O(CR) になります。ただし `clean_head_runs` の全 run 走査とリスト生成、索引構築、証拠のハッシュ・解析は残ります。評価処理全体の線形化でも、補助領域 O(1) 化でもありません。最終コードにはこの変更を残していません。

### その他の候補と終了理由

評価をまたぐ証跡ハッシュ cache は、サイズ・mtime を維持した改変の検出を弱め得るため導入しませんでした。record 検証の無条件省略、厳密な Fraction 比較の float 化も、入力検証と境界値の判定を守るため除外しました。

WAV ヘッダー書込みの削減は、例外時の部分ファイルを含む意味論の検証が必要です。シナリオ・artifact の逆引き、statechart の一時リスト、flow の探索などには改善余地が残りますが、追加索引による保持量、順序・重複要素の意味、代表 workload での効果を未検証のまま採用しません。新しい依存関係、cache、並列実行は導入していません。

確認できた候補は性能トレードオフ、効果の不確定、または検証不足に達しました。時間を短縮するために他の重要指標の悪化を受け入れることは依頼条件に反するため、今回は実行時変更を終了しました。

## B. 変更ファイル一覧

最終変更は次の **8 ファイル**です。表の scripts はリポジトリ直下の計測用ディレクトリを指します。実行時の 24 Python ファイル、公開 API、record 形式、エラーメッセージ、ロック、認証・認可や証拠検査のコードは基準のままです。

| ファイルパス | 変更内容・改善目的 | 互換性への影響 | 検証結果 |
|---|---|---|---|
| scripts/benchmark_unit_proofs.py | 実際に捕捉した合成 fixture を再利用し、通常 unit・proof・混在、疎/密な引用を計測。 | 計測用の追加。製品の実行経路へ import しない。 | 入出力・fixture・ソース digest を照合。準備と計測、時間と allocation を分離。3.9 構文検査成功。 |
| scripts/benchmark_revision_pairs.py | 二つのモジュールを同一プロセス内で AB/BA 順に比較。 | 計測用の追加。共有依存モジュールと測定範囲を明示。 | 完全出力比較、変更検出、既存 measure_pair の利用。3.9 構文検査成功。 |
| scripts/analyze_pairs.py | raw samples の平均・分位点・paired bootstrap、block 感度を集計。 | 計測後の解析のみ。実行時の判断を変えない。 | 元データとの一致、固定 seed、尾部解像度と不確定判定を保存。 |
| `tests/test_proof_compatibility.py` | 同名 theorem、異常系、検査順、更新後の再評価、改変証拠の検出など 12 件の意味論回帰。 | 既存の正しい動作を固定。未採用アルゴリズムの訪問回数を製品テストの条件にしない。 | Python 3.13 で 12 件成功。Python 3.12 の最終全 1,005 件にも含まれ、失敗・エラー 0。 |
| `docs/performance-20261127.md` | 調査、採否、性能比較、検証範囲、再現方法を記録。 | runtime への影響なし。 | 数値を証拠と照合。文書参照チェックの最終結果は D 節に記載。 |
| `docs/performance-20261127-evidence.zip` | V2 主計測、公開 API RSS、品質、主要統計、再現コードを保存。 | runtime への影響なし。 | 802,663 B、110 files。CRC・全 entry bytes 一致。 |
| `docs/performance-20261127-held-evidence.zip` | Git 属性・動画・V1/V3/V4 などの不採用候補、反例、補助原稿を保存。 | 未採用コードを製品へ適用しない。 | 793,460 B、140 files。CRC・全 entry bytes 一致。 |
| `docs/performance-20261127-diagnostics.zip` | V2 初回別パスの起動/RSS、交差配置、同じパスでの切分けを保存。 | runtime への影響なし。 | 584,824 B、153 files。CRC・全 entry bytes 一致。 |

最終 runtime のバイト一致は、同じ動作のコードを残した根拠です。新しい回帰テストや証拠 ZIP による CI 時間・checkout サイズなどまで無影響と実測したという意味ではありません。

## C. 性能比較表

### 測定の意味と条件

**この節の「候補後」はすべて不採用 V2 の比較であり、最終状態の性能ではありません。** 最終状態に −46% や −80% の高速化は含まれません。候補 V2 の source hash は 0e59ff0f19e58c0dcc777eea69f0d1491c522e707c8efef99d2350868ce45d18、基準・最終 vrecord の hash は f0aa90756c3c1f4ebb90595ef09d82d141e2fc2eb564557e299298ec27ab42ab です。

同じ捕捉済み fixture と同じ設定を用い、ウォームアップ後に前後を交互に実行しました。complete evaluate_all の測定には record 検証、証拠のハッシュ・再解析、索引、check/proof 評価を含みます。fixture の作成、capture、JSON の事前読込み、出力照合、別のメモリ probe は時間測定から分離しています。実際の対象アプリのリクエスト、ブラウザ操作、動画 encode は含みません。

7 fixture・12 workload を比較しました。小入力の通常 unit と proof は各 401 pairs、50 cases は各 301 pairs、1,000 cases は各 201 pairs、5,000 cases は各 101 pairs、混在は各 151 pairs、proof 50 cases は各 201 pairs です。batch は 1、allocation probe は各 7 回です。疎な引用と全ケースを引用する dense を分けています。

### 不採用 V2：dense 5,000 cases の全体評価

| 指標 | 最適化前 | 不採用 V2 | 変化率 | 判定 |
|---|---:|---:|---:|---|
| 平均実行時間 | 1,445.177003 ms | 289.872848 ms | −79.9421% | この指標は改善 |
| P50 | 1,425.571938 ms | 287.582048 ms | −79.8269% | 改善 |
| P95 | 1,575.294031 ms | 322.942658 ms | −79.4995% | 観測された尾部では改善 |
| P99 | 1,692.787013 ms | 339.051125 ms | −79.9708% | 観測された尾部では改善 |
| 最大実行時間 | 1,762.956491 ms | 341.214496 ms | −80.6453% | 記述値。未観測の最悪値は保証しない |
| throughput 相当値 | 0.691957 calls/s | 3.449788 calls/s | +398.5555% | 1/平均 wall からの換算 |
| CPU 処理時間・平均 | 1,439.998151 ms | 288.961291 ms | −79.9332% | 改善 |
| CPU 使用率 | 未測定 | 未測定 | — | CPU 時間から推定しない |
| ピーク RSS・公開 API 別追試 | 43,126,784 B | 43,428,864 B | **+0.70045%** | **悪化。不採用の決定理由** |
| Python allocation peak・別 probe の平均 | 13,221,363.43 B | 13,221,298.14 B | 約 −0.00049% | 観測 probe で増加なし。RSS とは異なる |
| Python allocation current・平均 | 4,575,235.43 B | 4,575,170.14 B | 約 −0.00143% | 観測 probe で増加なし |
| kernel block read/write | 0 / 0 | 0 / 0 | — | warm cache の観測値。論理 I/O は未測定 |

RSS 行は別の fresh-process 追試の平均であり、時間比較と同じプロセスの値ではありません。throughput 換算値は同時実行負荷をかけた結果ではありません。allocation の小さな差を実用上の改善と断定しません。

### 不採用 V2：dense 1,000 cases の全体評価

| 指標 | 最適化前 | 不採用 V2 | 変化率 | 判定 |
|---|---:|---:|---:|---|
| 平均実行時間 | 100.296503 ms | 53.868744 ms | −46.2905% | この指標は改善 |
| P50 | 98.752766 ms | 52.723799 ms | −46.6103% | 改善 |
| P95 | 112.009822 ms | 63.959746 ms | −42.8981% | 観測された尾部では改善 |
| P99 | 120.805342 ms | 69.545776 ms | −42.4315% | 観測された尾部では改善 |
| CPU 処理時間・平均 | 100.261184 ms | 53.724540 ms | −46.4154% | 改善 |
| throughput 相当値 | 9.970437 calls/s | 18.563641 calls/s | +86.1868% | 1/平均 wall の換算 |

### 統計的な評価と、改善しなかった条件

report-metrics.json と rejected-v2-analysis.json には元の raw samples、平均、nearest-rank P50/P95/P99、比率と区間を保存しています。IID、循環 block 長 5、block 長 20 の paired bootstrap を基点 seed 908172 から指標ごとの seed を決定して各 2,000 回で比較し、全手法が同じ方向を示した場合だけ「改善の証拠」としました。

次は V2/基準の wall 比率の 95% 区間です。1 より小さい側が時間短縮です。

| workload・指標 | IID | block 5 | block 20 |
|---|---|---|---|
| dense 1,000・平均 | [0.530483, 0.544514] | [0.530165, 0.544502] | [0.531286, 0.542724] |
| dense 1,000・P95 | [0.536629, 0.598567] | [0.537411, 0.597727] | [0.540924, 0.594239] |
| dense 1,000・P99 | [0.485101, 0.727999] | [0.485101, 0.729126] | [0.485101, 0.753957] |
| dense 5,000・平均 | [0.198222, 0.203077] | [0.198167, 0.202962] | [0.198474, 0.202469] |
| dense 5,000・P95 | [0.194302, 0.217886] | [0.194922, 0.217588] | [0.195100, 0.212147] |
| dense 5,000・P99 | [0.183483, 0.215230] | [0.183483, 0.215230] | [0.183483, 0.215230] |

小規模・対照入力も除外していません。通常 unit tiny の平均 +1.7586%、unit 50 sparse +0.5500%、unit 1,000 sparse +0.4266%、unit 5,000 sparse −0.0539%、proof tiny −0.6292%、proof 50 sparse +0.5013% などは **不確定**でした。unit 50 dense は平均・P50 に改善の証拠がありますが P95/P99 は不確定です。mixed dense は平均 −42.3800% で各分位点にも改善の証拠がありますが、mixed sparse は不確定です。全 12 workload の判定を rejected-v2-summary.md に保存しています。

区間が 1 を跨ぐことを「同等」や「非劣化」の証明にしていません。非劣性の許容幅を設定した検定も行っていません。P99 は 101 pairs では上位 2 点、201 pairs では上位 3 点に依存し、未観測の極端な遅延を推定できたとは扱いません。各区間は個別指標の区間で、全比較を同時に覆う多重比較補正はしていません。外れ値、不利な worker、不利な tail を削除していません。

### RSS の配置交絡と公開 API での追試

初期の whole-harness RSS では mixed に増加が見えましたが、同じ runtime 絶対パスへ揃えると増加が消えました。異なるソース配置や import 条件を混ぜた結果だけで、実装由来の RSS 劣化と判断することはできません。そのため、同一パスでの診断、両配置への old/new ソースの交差配置を行い、毎回ソースを復元しました。途中の結果と条件も保存しています。

決定に用いたのは、その後の **同じ runtime 絶対パスで公開 API の evaluate_all だけを使った fresh-process 追試**です。private index phase や別密度の closure を除き、import、load、warmup、一つの密度の評価、完全な入出力照合を含むプロセス全体の高水位を測りました。tracemalloc はこの RSS 追試に含めていません。

dense 5,000 の baseline 4 workers は 43,122,688〜43,130,880 B、V2 4 workers は 43,397,120〜43,446,272 B でした。すべての V2 worker が baseline の最大値を超えています。隣接する 4 pairs の全 256 resamples による平均比率の 95% 区間は **[1.00660113, 1.00731314]**、差の区間は **[284,672, 315,392] B** です。少数 worker に条件付けた経験分布であり一般的な母集団保証ではありませんが、今回の厳格な非劣化条件を満たす結果ではありません。

同じ追試の 1,000 cases では平均 −0.06262%、mixed は −0.00890% でした。改善した入力があっても、5,000 cases の増加を相殺して採用する判断はしていません。証拠は public-evaluation-rss と rejected-v2-rss-analysis.json です。

### V4 のメモリ反例

通常 case 1 件を引用する head に、別名の proof case を持つ clean head を 1,000 件追加しました。各 run は 1 case で、全 head H=1,001、proof 付き P=1,000、同名一致 N=1 です。両版の validate_record を通し、実際に生成した 3,002 証拠ファイルのハッシュ、所有関係、JUnit・proof 内容の一致も確認しました。broken/invalid はともに 0 です。

共有 index の作成と証拠検査を計測外に置いた単発 tracemalloc は、baseline **10,240 B**、V4 **17,864 B**で、各 12 回とも同値でした。増加は **7,624 B、+74.453125%** です。current は双方 224 B、戻り値は同じ `("ok", "passed in RUN-0001")`、入力・index も不変です。これは H と P のリストが共存する懸念を実測したもので、RSS の値ではありません。外部の実 theorem checker は実行していません。生値・ソース hash・生成条件は v4-many-heads-memory.json に保存しています。

### 起動、GC、I/O、未測定指標

CLI の help 起動も 3 コマンドで測りました。各 61 AB/BA pairs、stdout/stderr の全 bytes と終了コードが一致しています。平均 wall は contract_check 67.510216→68.416649 ms、record 79.480797→78.525704 ms、render 98.373846→101.386067 ms で、wall/CPU の平均判定はいずれも不確定です。配置パスが異なり、独立再測定は不採用決定後に打ち切りました。起動の非劣化を確認済みとはしません。

初回 fresh-process 72 workers と公開 API 24 workers の計測区間では、対応する前後の GC 回数はすべて一致しました。GC 総時間、全 allocation 量、長時間のメモリ安定性が同じという意味ではありません。warm cache の kernel block I/O が 0 でも、論理的なファイル読み取りがなかったとは判断しません。

CPU 使用率、network I/O、DB 負荷、本番の応答時間、並行 throughput、cold cache、実際のビルド時間、可用性、障害耐性、運用コストは、この測定で非劣化を検証していません。計算量やコード不変だけから数値を補っていません。

## D. 品質保証結果

### テスト・構文・CI

| 検証 | 結果 | 範囲・注意 |
|---|---|---|
| baseline の既存全テスト・Python 3.12 | 993 件実行、992 成功、失敗/エラー 0、skip 1 | baseline-check.log。 |
| baseline の既存全テスト・Python 3.13 | 993 件実行、992 成功、失敗/エラー 0、skip 1 | baseline-check-py313.log。 |
| 最終追加の意味論回帰・Python 3.13 | 12 成功、失敗/エラー 0 | test_proof_compatibility。最終全スイートに含まれるため重複加算しない。 |
| 最終全スイート・Python 3.12 | **1,005 件実行、1,004 成功、失敗/エラー 0、skip 1。212.151 秒。** | delivered-check-py312.log。基準へ戻した runtime と追加 12 件の組合せ。 |
| Python 3.9 構文互換 | 116 ファイルすべて AST 検査成功 | Python 3.9 本体はこの環境にないため、3.9 での実行互換性は未検証。 |
| runtime の復元 | 24 ファイルの SHA-256 が baseline とすべて一致 | 実行時最適化は残していない。 |
| 型チェック | 専用型チェッカーによる検証は未実施 | 既存 Makefile/CI に専用 gate はない。構文確認と区別する。 |
| Lint・整合性 | make check は historical ZIP の文書参照 2 件で失敗。報告配置後の独立チェックは同じ欠落ファイルの参照 3 件 | 既存の文書参照・frontmatter・構文検査を無効化していない。専用 linter は未実施。 |
| ビルド | 通常のコンパイル/bundle gate はない | Python スクリプト中心。ビルド時間の改善を報告しない。 |
| GitHub Actions | **文書作成時点では未実行** | PR の Checks で確認する。matrix は Python 3.9/3.12。ローカル試験をリモート CI 成功の代わりにしない。 |

最終全スイートの初回はディスク満杯による **1 error・1 failure** で失敗しました。ログ delivered-check-py312-disk-full.log を保存し、データ圧縮・アーカイブ退避で約 113 MB を確保して再実行しました。再実行では上表のとおり失敗・エラー 0 でした。環境障害の初回ログも残しており、失敗を無視して成功扱いにしたものではありません。

baseline の make check は、既存文書が参照する historical evidence ZIP が取得環境にないため、テスト後の文書参照 2 件で失敗しました。対象は `docs/performance-20261105-evidence.zip` です。最終 make check の実行時も同じ 2 件が残り、全体は失敗です。報告書を追加した後の文書参照チェックでは、本報告の参照を含む 3 件が同じファイルの欠落を指しています。GitHub の基準 tree にはそのファイルが存在し、リモート変更では保持します。空ファイルの追加や検査の無効化で gate を通すことはしていません。

skip 1 件は実動画ナレーションの外部ツール条件によるもので、ログの理由は ffmpeg または音声合成器がないことです。skip を成功数に含めません。既存関連テストの別の途中実行では、state directory 未設定で runtime root を利用できず 8 件失敗しました。環境を設定した再実行で 133 件成功し、両ログを保持しています。

### 追加した 12 件が守る動作

通常 unit の判定、無関係な proof と別 classname の同名 theorem、report/theorem 不在の完全な文言、invalid・dirty・旧 commit・base の除外、failed/missing の優先、weak の保持、次回評価での証拠更新、宣言済み head のエラー順を検証します。未宣言の proof を先に発見しても後続の改変 proof/JUnit が broken/invalid として検出されること、先行する statement 違反が後続の axiom 違反より優先されることも含みます。

不採用 V2 については既存関連 133 件、追加原稿 12 件、固定 seed 20261127 の 4,000 ケース differential を実行し、差分・予期しない例外・入力変更は 0 でした。これらは候補の互換性を調べた結果です。最終の動作回帰テスト成功数に 4,000 を加算せず、出力一致をメモリ非劣化の証明にもしません。

公開 API、戻り値、record 形式、エラー文言、精度、NULL/欠損の意味、文字コード、処理順、証拠の整合性・安全検査を変えるコードは最終差分にありません。実ブラウザ・実音声・実動画の全 E2E、長時間・同時実行の stress test まで網羅した保証ではありません。

### 再現方法

以下はリポジトリのルートから実行します。FV_WORK は checkout 外の、空き容量のある絶対パスに設定してください。fixture の設定は前後で変えず、準備を計測から分離します。

```sh
export FV_WORK="/absolute/path/outside/checkout/feature-verify-perf"
mkdir -p "$FV_WORK"
git worktree add --detach "$FV_WORK/baseline" 49f54346fb11216f9f6dbcec2ca7442282394398
python3 scripts/benchmark_unit_proofs.py \
  --scripts "$FV_WORK/baseline/skills/feature-verify/scripts" \
  --fixture "$FV_WORK/unit-5000" --mode ordinary \
  --cases 5000 --checks 50 --head-runs 2 --prepare-only
taskset -c 2 env PYTHONHASHSEED=0 python3 scripts/benchmark_revision_pairs.py \
  --before "$FV_WORK/baseline/skills/feature-verify/scripts" \
  --after skills/feature-verify/scripts \
  --fixture "$FV_WORK/unit-5000" --mode ordinary \
  --cases 5000 --checks 50 --head-runs 2 \
  --samples 101 --batch 1 --memory-samples 7 \
  --output "$FV_WORK/current-pairs.json"
python3 scripts/analyze_pairs.py "$FV_WORK/current-pairs.json" \
  --repetitions 2000 --seed 908172 --block-lengths 5 20 \
  --output "$FV_WORK/current-analysis.json"
```

このコマンドは baseline と復元後の最終 runtime を比較するため、本文の V2 の改善率を再現するものではありません。不採用 V2 を再測定するときは、主証拠 ZIP の候補ソースを別の runtime コピーへ置き、after にそのコピーを指定します。本番・作業中の runtime へ候補を戻す必要はありません。

```sh
python3 -m zipfile -e docs/performance-20261127-evidence.zip "$FV_WORK/evidence"
export FV_V2_SOURCE="$FV_WORK/evidence/measured-harnesses/vrecord-v2.py"
cp -R "$FV_WORK/baseline/skills/feature-verify/scripts" "$FV_WORK/v2-runtime"
cp "$FV_V2_SOURCE" "$FV_WORK/v2-runtime/vrecord.py"
sha256sum "$FV_WORK/v2-runtime/vrecord.py"
taskset -c 2 env PYTHONHASHSEED=0 python3 scripts/benchmark_revision_pairs.py \
  --before "$FV_WORK/baseline/skills/feature-verify/scripts" \
  --after "$FV_WORK/v2-runtime" \
  --fixture "$FV_WORK/unit-5000" --mode ordinary \
  --cases 5000 --checks 50 --head-runs 2 \
  --samples 101 --batch 1 --memory-samples 7 \
  --output "$FV_WORK/rejected-v2-pairs.json"
```

候補 hash は C 節の値と照合します。通常の paired harness は同一プロセスで共有依存を使う比較であり、公開 API の fresh-process RSS 追試と同じ測定ではありません。公開 API RSS の専用 worker は主証拠、配置診断は diagnostics、V4 の多数 head メモリ反例は held evidence に、条件・生値・ソースとともに収めています。主証拠の measured-harnesses/vrecord-v2.py が不採用 V2 の完全なモジュール、measured-harnesses/evaluate_rss_worker.py と measured-harnesses/run_evaluate_rss.py が公開 API RSS の診断原稿です。他候補の measured-harnesses/benchmark_v4_many_heads_memory.py が V4 の反例を再現します。各 ZIP の manifest.json に全ファイルの SHA-256 を記録しています。診断原稿には当時の作業ディレクトリ構成を前提とするものがあり、別環境では明示的にパスを合わせて使います。

回帰と既存 gate は、環境で利用できる runtime state directory を設定して実行します。

```sh
mkdir -p "$FV_WORK/runtime-state"
export FEATURE_VERIFY_STATE_DIR="$FV_WORK/runtime-state"
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_proof_compatibility.py -v
make check
```

CPU 2 が使えない環境では利用可能な同じ CPU に両版を固定し、変更した条件を結果へ記録してください。異なる環境で本文と同じ数値になることを保証するコマンドではありません。

## E. 残存リスクと未検証項目

- **依頼された実行時高速化は未達です。** 計測・回帰・診断の再現性を残しましたが、bench や報告書の追加を実行時の高速化と呼びません。
- **測定環境は限定的です。** 一つの Linux/Python/CPU 条件での結果であり、別 Python、macOS、別 CPU・allocator・ファイルシステムへ一般化しません。cgroup の資源上限も不明です。
- **RSS と Python allocation は異なります。** allocation peak が同等でも RSS は増え得ます。今回その両方を確認して不採用を決定しましたが、allocator の内部機構まで原因を特定したとはしません。
- **尾部と少数 worker の限界があります。** P95/P99 や 4 workers の区間は観測データに条件付けられています。未観測の長い遅延や本番の分布、全指標の同時非劣化を保証しません。
- **I/O・cache の範囲は限定的です。** warm cache の block I/O と、全論理 read・転送量・cold cache は区別します。永続 cache は追加していません。
- **並行性・障害耐性・運用コストは未検証です。** 本番 network/DB、認証基盤、並行 throughput、lock 競合、長時間リーク、可用性、課金の比較は行っていません。既存安全検査を変更していないことと、これらを実測したことは別です。
- **実メディア E2E の網羅には限界があります。** 実 FFmpeg による review 動画生成・デコードの E2E は最終全スイートで成功しました。一方、音声関連 skip があり、実 browser・実 encode・実音声合成の全経路の品質・速度を確認したとは報告しません。動画候補は最終差分から除外しています。
- **検証環境の障害を隠しません。** historical ZIP 欠落、runtime state directory、ディスク満杯の失敗と成功した再実行を保存しています。リモート CI は文書作成時点では未実行で、PR Checks で別に確認する必要があります。
- **追加ファイルにも費用があります。** 3 scripts は製品実行時に読み込まれませんが、新しいテスト・証拠による checkout 容量や CI 総時間をゼロと推定しません。

将来の最適化では、今回の密な引用・疎な引用・通常/proof 混在・多数の無関係 proof head を含む fixture と回帰を再利用できます。性能条件を緩めずに採用するには、時間短縮に加えて、公開 API の process RSS、単発 allocation、対照入力の tail と CPU の非劣化を確認する必要があります。
