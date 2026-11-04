# パフォーマンス最適化・検証記録（2026-11-05）

対象は `simota/verify-scan`、変更前の基準 commit は
`5cec93494c7482534a653c7e9b42648641e87c7b` です。
**本体高速化の最終採用は0件です。** JSON 比較、JUnit、PNG 合成、ERD の4候補を実装して
正確性と性能を比較しましたが、要求された重要指標の非劣化を確認できた候補はありませんでした。
4候補は全て最終不採用とし、**全21実行モジュールを基準のバイト列へ復元しました。**
復元結果は audit/final-delivery-source-manifest.json に記録し、全21ファイルの SHA-256 一致を確認しています。
基準runtimeと追加回帰・benchmarkを反映したcommitは
`a77b4c02bcd6979751a094190baf6d7f8183fac7` です。最終ローカル検証とPython 3.9/3.12 CIはいずれも成功しました。

JSON候補では平均CPUとPython heap peakの改善を測定しましたが、一部P99の増加が残りました。
scalar・large・deep_containersのwall P99（および同じ3入力のCPU P99）の保存標本を10,000回の再抽出で再解析しました。IID・block長5/20の95%区間はいずれも比1をまたぎました。平均比の5,000回bootstrapとは別の分析です。
**悪化が確定したという結論でも、非劣化を確認できたという結論でもありません。**
非劣化を確認できない変更を安全と断定して採用することはせず、JSON候補も撤回しました。

納品する差分は、既存動作を固定する追加5回帰の1ファイル、再現用benchmark2ファイル、
報告・集計・証拠書庫3ファイルの**計6ファイル**です。これらを本体の速度改善としては数えません。
**Cの数表は全て撤回したJSON候補の効果とトレードオフの記録であり、現行版の改善値ではありません。**

この文書の日付は日本時間です。UTCの2026-11-04に実施した測定・CIを含みます。

## A. 最適化サマリー

### 調査した主要領域

Python 3.9 以上の標準ライブラリ、Git 2.30 以上、POSIX を前提とする21実行モジュール、
Makefile、CI、既存テスト・ベンチマーク、HTML/SVG と動画の出力経路を横断して調べました。
主な流れは、計画と Git revision の固定、テスト/probe の実行、証拠の固定コピーと hash・
所有関係・鮮度の検査、共通モデルによる判定、gate と自己完結レポートの生成です。

| 領域 | 調査対象・判断 |
|---|---|
| 記録・検証・データ構造 | `vrecord.py` / `validation.py` / `record.py` の lock、atomic write、hash、Git pin、fragment の不変条件、共通判定、索引・allocator と反復走査を確認。検査を省略する最適化は採用しません。 |
| capture・I/O・並行処理 | `run_capture.py` / `run_environment.py` / `artifact_capture.py` / `git_attributes.py` の子プロセス、timeout、fresh-file、コピー・hash、属性 snapshot、再lock後再検査、上限付き port lease を確認。無制限並列化は追加しません。 |
| JUnit・scenario・gate | `junit.py` / `scenarios.py` / `contract_check.py` の status・重複・順序、run token/ownership、証拠の整合性・鮮度、判定 ceiling を確認。JUnit 候補は統合状態の非劣化を確認できず撤回しました。 |
| 画像・動画 | `imagediff.py` / `keyframes.py` / `narrate.py` / `demo_video.py` / `use_case_video.py` の PNG decode・CRC・展開量・pixel/byte budget、cache、全編 decode、字幕、TTS、encode を確認。画質・解像度・codec の設定は変更しません。 |
| 比較・独立 review | `review_text.py` / `review_packet.py` の typed JSON、missing、順序・サイズ上限、画像コピー・hash、review の pack/fold を確認。比較行の一時データ削減を実装・検証しましたが、P99非劣化が未確認のため撤回しました。 |
| レポート・UI | `render.py` / `summary.py` / `flow.py` / `erd.py` の反復探索、画像埋込、SVG layout、HTML escaping、CSP、表示順と操作を確認。ブラウザ描画を測れない UI 変更と、索引メモリを増やす変更は保留しました。 |
| DB・ネットワーク | 常駐 DB 接続や Web サーバーは本体にありません。ERD は採取済み schema JSON を扱います。子コマンドは DB・ネットワーク・アプリを使い得るため、本体の単体測定から実 DB・network 負荷の改善を主張しません。 |
| 依存・ビルド・CI | 新しい Python 依存は追加していません。外部 Git、動画経路の ffmpeg、任意の TTS を確認。CI は Ubuntu 22.04、Python 3.9/3.12 で `make check` を実行します。独立した型チェック・Lint・バンドル工程は未設定です。 |

既存の testcase/scenario 索引、artifact allocator、Git batch・属性 snapshot、評価結果再利用、
容量制限付き画像 cache、動画 cue/track 索引は維持しています。
前回の `docs/performance-20261104.md` にある添付整理、字幕の後続時刻 cursor、
dataflow の辺の一回の分類は、今回の開始時点に存在していた改善です。
以前の実装や改善率を今回の成果として再計上していません。

### ベースラインのボトルネックと優先順位

変更前の固定通常入力をcProfileで調べると、render全体0.587秒に対し、evaluate_allの累積時間0.195秒、
safe_artifact_pathは327回・累積0.155秒、evaluate_use_casesは0.142秒、artifact_problemsは0.087秒、
JUnitの3回のparseは0.047秒でした。pathlib.resolveは658回です。
これらはプロファイラー有効時の累積時間で、呼出しの包含関係があるため足し合わせません。
通常実行の応答時間や改善率としても使いません。rawは証拠ZIPのaudit/baseline-profile-render.txtと対応するpstatsです。

JSON比較の固定入力ではcomparison_rowsが0.087秒、再帰visitは2,001回で、JSON dumpsが10,004回でした。
反復する厳密比較・表示・子列挙を確認しましたが、文字列化や型検証の省略は表示・数値・例外の契約を変え得ます。
まず一時list/dictだけを減らす小さな候補を選びました。rawはaudit/baseline-profile-review_rows.txtです。

| 優先度 | 候補・実装コスト | 選定理由と検証方法 |
|---|---|---|
| 高 | JSON子走査／PNG再コピー：局所変更 | 一時データの削減が明確で、行・例外・完全PNGを比較できる。入力の大小、上限、CPU、heap、P99、全体経路まで確認。最終不採用。 |
| 中 | ERD所属判定：局所変更＋互換性guard | O(T×N)検索を短縮できるが、最大500tablesという上限と小入力固定費を考慮。空schema・多数名も含めた再測定で劣化を確認し撤回。 |
| 中 | JUnit status判定：局所変更 | profile上のparse経路に一時集合生成がある。全statusの組合せ、単件・大量件、全体capture/RSSを測定。最終不採用。 |
| 中〜低 | 引用・Git属性・renderer/flowの索引化：中規模 | 探索回数は減らせるが保持メモリ、重複、iterator、例外順、小入力の固定費が増える可能性がある。厳格な非劣化を確認できる範囲を超え、今回は保留。 |
| 保留 | hash/path検証の短絡、永続cache、probe/encode並列化：広範囲 | profileの時間が大きくても、証拠の鮮度・TOCTOU・lock・品質・失効・資源上限の保証を削減できない。安全性と全体資源を確認できる検証環境なしに変更しない。 |

### 実装・検証したJSON候補と撤回の判断

以下は試作候補の説明です。**この実装は最終納品版に含まれず、現行コードは基準と同じです。**

`comparison_rows` は各 JSON node の説明行を作成した後、子を比較します。
基準実装は左右の子 list と path 辞書に加えて、訪問順のためのキー結合 list を作ります。
また、子のない scalar や空 container でも空 dict を2個作ります。

試作候補では、左側の子を既存順に訪問し、その後で右側にだけ存在する子を既存順に訪問して、
キーの結合 list を省きました。左右とも子がなければ、その行を作成・検査・追加した後で
内部の訪問関数から戻り、空 dict と空ループを作らない構成にしました。
子を求める処理や、非leaf の左右の path 辞書は維持しました。

object のキー順、array の添字順、左側の行の後に右側だけの行を出す順序、型の違い、
欠損と null/false/空値の区別、完全な行の生成、入力・出力のサイズ上限を維持する構成で、
判定と行の追加を終えてから空の子を確認するため、空 container 自体の説明行も残しました。
既存API・row・文言・例外と入力非破壊性を新旧差分検証しました。
候補にキャッシュ、並列化、依存追加、証拠の検査省略はありませんでした。

これは一時データの削減です。子の並べ替え、JSON の検証・文字列化、各 node の厳密比較は
残るため、比較全体の計算量が新たに O(N) になったという説明はしません。

撤回前のJSON候補に対する全体QAは874件中871成功・0失敗・3 skip、Python 3.9/3.12 CIはそれぞれ
874件中855成功・0失敗・19 skip でした。これは候補の検証履歴で、現在の納品版QAではありません。
正しさの回帰が見つからず平均CPU/heapに改善があっても、厳格なP99非劣化を確認できなければ採用しない
条件を適用しました。tail再解析でも差は未確定で、納品版には残さない判断としました。

結果として本体の速度改善の採用は0件です。再現可能な測定、回帰テスト、不採用の根拠を成果として残し、
未検証の非劣化を確認済みと扱うことや、平均値だけで全体の安全性を断定することを避けています。

### 採用しなかった候補と理由

先頭4行は実装・測定まで進めた候補で、全て最終不採用です。以降は静的監査で保留した候補です。

| 候補 | 効果の根拠・影響範囲 | 互換性・資源リスクと採否 |
|---|---|---|
| JSON比較の子キー結合list除去・leafの空dict省略 | 2,000差分ケースと5回帰で正しさを比較。501組のhelper測定で平均CPUとheapは改善しました。 | scalar/large/deepのP99標本値が増加。IIDとblock長5/20の95%区間がいずれも比1をまたぎ、悪化確定でも非劣化確認でもありません。**厳格な非劣化条件を満たしたと確認できないため最終不採用・基準へ復元**。詳しい数値は撤回候補の記録としてCに残します。 |
| JUnit status の集合交差を membership に変更 | 一時集合を除去する小変更。別 host では単体9 workload の CPU が改善しました。追加5回帰は新旧とも成功しました。 | JSON＋JUnitの2候補を含む中間状態の統合 capture で初回 CPU +2.14%、確認でも +0.26% で区間が未確定。fresh CLI の RSS は平均 +102,400 B、差の95%区間 +25,804〜+176,128 B でした。単体改善だけでは他指標の非劣化を確認できないため **不採用・元に復元**。後続JSON候補ではpath条件によるRSS差も観測されたため、このRSS増加をJUnitの実装が原因と確定はしません。中間統合値を JSON 単独の最終値に使いません。追加 test/benchmark は採用差分から除き、探索記録に残します。 |
| PNG 合成の `bytearray.translate` 結果の再コピー除去 | 同じ bytearray をもう一度作る処理を省く候補。完全 PNG の比較と、小・通常・上限規模を測定しました。 | 初回の時間増加は確認測定で再現しませんでした。一方、効果と重要指標の非劣化を確定するには至らず **不採用**。「確定的な遅延回帰が理由」とは記載しません。 |
| ERD の table 名の list 所属判定を bisect に変更 | O(T×N) の所属判定を短縮する候補。layout・完全SVGの一致を確認しました。 | guard の固定費により、空 schema と多数の指定名を持つ境界入力で時間・CPU 増加が再現し、一部 heap peak も増加しました。通常50件の初回悪化は再現しませんでしたが、境界入力の実際の劣化を理由に **不採用**。追加の特殊分岐で採用に寄せません。 |
| renderer の `by_level` 再利用、artifact/citation 索引、flow の index/endpoint 探索 | 重複計算や一部二次的な探索の削減余地があります。 | iterator・重複・等値比較・順序、索引の追加メモリ、小入力の固定費が残ります。今回の根拠で非劣化を確認できる範囲を超えるため保留。 |
| 引用の正規化索引、Git 属性 blob の batch、画像の埋込 cache、review packet の streaming hash | 反復走査・subprocess・重複I/O・大ファイルの一時メモリを削減できる可能性があります。 | 索引保持量、例外順、FD、小入力の起動/読込費用、失効・鮮度が未検証。保留。 |
| file_state・resolve・再lock後再読込・hash の省略、動画 decode/品質設定変更、恒久 cache、並列 probe/encode | 個別の I/O/CPU を減らす可能性だけでは採用しません。 | 証拠の安全性、TOCTOU、画質、失効、キャンセル、CPU/RSS、処理順への影響があるため維持・保留。 |

## B. 変更ファイル一覧

最終差分は以下の6ファイルです。**実行モジュールの変更は0ファイルです。**
全21実行モジュールは基準とバイト一致し、一時測定workflowと探索用の実行コードは最終差分に含めません。

| ファイル | 変更内容・改善目的 | 互換性への影響 | 検証結果 |
|---|---|---|---|
| `tests/test_review_traversal.py` | scalar/空container、行順、共有子、missing、完全出力上限の5回帰を追加 | 基準の既存動作を固定。実行時APIの変更なし | 基準・撤回候補で5件成功。復元後の全874件suiteとPython 3.9/3.12 CIでも成功。 |
| scripts/benchmark_pairs.py | AB/BA、raw sample、出力 digest、pair bootstrap、別pass heap 測定の共通 helper | 通常の実行経路に常時処理を追加しない | 探索版の全 helper 関数と AST 一致、Python 3.9 構文確認。 |
| scripts/benchmark_review.py | 固定8 workload、前後 module path、任意 affinity、再現条件 metadata を備える比較 CLI。sample数の最低値を2とし、入力非破壊検査を明示的な分岐・例外にする | 通常の比較処理は変更しない。Python の `-O` で入力検査が消えない | fixture の AST 一致、Python 3.9 構文確認。source/環境/GC/計測範囲を出力。最低sample数とassert無効化防止はsourceで確認。 |
| `docs/performance-20261105.md` | 全候補不採用、実測された効果とトレードオフ、互換性・未検証事項の報告 | 実行動作への影響なし | 復元後のQAを反映。文書参照・差分を検査。 |
| `docs/performance-20261105.json` | 集計、source hash、測定版、QA 結果の機械可読記録 | 実行動作への影響なし | rawと最終QAから生成。source SHAと証拠の参照先を記録。 |
| `docs/performance-20261105-evidence.zip` | raw、ハーネス、環境、検証・不採用探索の根拠 | 実行動作への影響なし | 全entryのSHA-256・ZIP CRCと収録内容を照合。 |

benchmarkは比較元・比較先sourceを指定して再現します。現行repoのreview_text.pyは基準と同じため、
**撤回候補の結果を再現する場合は、証拠ZIPに保存した候補sourceを明示的に指定**します。
既定の現行sourceが撤回候補を含むと誤解しないようにします。

## C. 撤回したJSON候補の性能比較・トレードオフ

**この節の数値は全て試作・撤回したJSON候補の実験結果です。現行版・最終納品版の改善値ではありません。**
候補比較の「前／後」は「基準／撤回候補」を表し、A/A対照だけは基準source同士の比較です。
現在の全21実行モジュールは基準と同じバイト列です。この事実を実機性能が常に0%差になるという
数値保証へ置き換えることも、撤回候補の改善率を現行版へ適用することもしません。

### 主表に用いる限定確認と測定範囲

主表には、残った tail/RSS の差を確認するために固定条件で追加取得した測定を使います。
**helperの一部P99増加に対し、非劣化を確認できなかったため候補は最終不採用です。**
再解析の根拠は audit/tail-analysis-priority.json です。追加の性能実行をせず保存標本を分析し、
IID pair bootstrap、circular block長5、block長20のいずれも、問題となったP99の95%区間が比1をまたぎました。
これは悪化確定でも非劣化確認でもないため、安全と断定して採用せず撤回しました。

| 測定 | 標本・範囲 | 証拠ZIP内のraw entry |
|---|---|---|
| JSON 行 helper | 固定8 workload、各501組の AB/BA。各版3回 warmup、heap は別pass各7回 | audit/remote-review-confirmation/review-rows-confirm.json |
| review の比較ページ | small/normal/large、各1,001組の AB/BA。各版3回 warmup、heap は別pass各5回 | audit/remote-review-confirmation/review-pages-confirm.json |
| 同一 path の fresh RSS | normal/large 各21組。各process3回 warmup＋5回処理、最後の応答からRSSを1観測 | audit/remote-samepath/review-rss-samepath-confirm.json |
| 同一 path の A/A 対照 | 両labelに基準sourceを使い、normal/large 各21組。条件は確認測定と同じ | audit/remote-samepath/review-rss-samepath-control.json |

helper/pages の環境記録は tail-environment.json、RSS は samepath-environment.json です。
これらは作業記録・証拠書庫内のデータを指し、repo の文書ファイルへのリンクとは区別します。

- helper/pages は GitHub run `41880860601`、測定時の checkout SHA は
  `971884525bbc4b32ab520219cc34665e3fe7767a`。同一path RSSは run `41882029251`、
  checkout SHA は `e670398abada2f40b1ea190acb9d2c328ca8cc65`。
- いずれも CPython 3.12.15、Linux 6.8.0-1070-azure x86_64、glibc 2.35、CPU affinity `[0]`、
  `PYTHONHASHSEED=0`。前後比較は同じjob・同じ入力・同じ設定で行い、異なるjobの絶対時間を直接比較しません。
- helper は新旧moduleを別aliasで読み、基準側の共通依存を使用します。pagesは新旧それぞれの
  scriptsを別の常駐workerに読み込みました。この撤回前実験のmanifestでは、実行moduleの差は review_text.py のみでした。
- fixture作成、import、digest・正しさ確認、明示的GC、JSON保存は時間測定外です。
  helperでは自動GCが有効、thresholdは `[700, 10, 10]`。各variant直前の `gc.collect()` は時間測定外で、
  自動GCを無効化していません。pages/RSSのworkerも処理前にGCを行います。
- helperのP50/P95/P99は **batch時間÷呼出し数** のnearest-rank分位点です。
  P99は501標本中の496位で、batchが1のlarge以外は単独呼出しのtailではありません。
  pagesは完全なcomparison_pages呼出しの分位点で、P99は1,001標本中の991位です。
- helperのheapは、入力を準備済みの単一呼出しで返却値が生きている時点のtracemalloc peakです。
  一方、時間計測のbatch内では前回の返却値が次回呼出しの評価中も生存し、代入後に前回値を解放します。
  pagesのheapにはworkerの計時・resource取得用の小さな処理も含みます。各heap値は別passの中央値で、RSSとは異なります。
- 平均比の95%区間は5,000回のpaired bootstrap、seed 908172、指標は平均(後)/平均(前)です。
  RSS差の区間はprocess単位の21 pairを再抽出します。内側5回の処理を105個の独立RSS標本とは扱いません。
  pairの交換可能性・独立性を仮定し、時系列相関、host負荷、CPU周波数変化を除去する保証はありません。
  区間が1または0を含むことは、同等性の証明ではありません。

source SHA-256 は限定確認のrawに記録され、初回候補と同じ実行コードを測っています。

| source | SHA-256 |
|---|---|
| 実験の基準／復元後の現行 review_text.py | `c629c7db5faddae909b77b20ab3fa3fa1b44c6f5e7f76c2b2459a9d9dd5a36fb` |
| 撤回したJSON候補 review_text.py | `6f209af569a33580a6366069c9de95be3dc4bf171051e3af989d951d9fbe3f45` |

### 撤回候補の代表 workload：normal helper（501組、100要素の文字列 array）

7要素ごとの一部が変化したarray比較で、batchは10です。時間は1呼出し換算のms。
この表はhelperの結果であり、レポート全体・動画全体の改善率ではありません。

| 指標 | 実験の基準 | 撤回JSON候補 | 変化率 | 判定・限界 |
|---|---:|---:|---:|---|
| 平均実行時間（wall） | 0.917456 ms | 0.827846 ms | −9.77% | 平均比95%区間 0.89839〜0.90580 |
| P50 wall | 0.904293 ms | 0.819094 ms | −9.42% | 有限標本のbatch平均値。候補全体の非劣化を示す値ではない |
| P95 wall | 0.950830 ms | 0.841491 ms | −11.50% | 有限標本のbatch平均値。候補全体の非劣化を示す値ではない |
| P99 wall | 1.241683 ms | 1.056722 ms | −14.90% | 有限標本のbatch平均値。候補全体の非劣化を示す値ではない |
| 逐次換算throughput（平均wallの逆数） | 1,089.97 回/s | 1,207.95 回/s | +10.82% | 実測平均からの換算。並行throughputは未検証 |
| 平均CPU時間 | 0.915985 ms | 0.827169 ms | −9.70% | 平均比95%区間 0.89937〜0.90625 |
| Python heap peak（単呼出し、7回中央値） | 87,210 B | 80,978 B | −7.15% | Pythonの追跡可能なpeak。総allocation・GC pause・RSSではない |
| OS block入出力増分/呼出し | read 0 / write 0 | read 0 / write 0 | 算出不可（0/0） | 観測したcounterは同じ。論理I/Oや転送量ではない |
| CPU使用率・本番並行throughput | 未測定 | 未測定 | — | 未検証。CPU時間や逐次換算値で代用しない |
| helper単独のRSS | 未測定 | 未測定 | — | 下記RSS表はreview_pagesを使う別確認で、helperのRSSではない |

### 撤回候補の全8 helper workload（各501組）

CPU欄の区間は平均CPU変化率の95%区間です。P50/P95/P99欄は **wallの標本分位点の変化率** で、
平均の区間を分位点の有意差に流用しません。正のP99変化を省略していません。

| workload / batch | CPU平均：前→後（ms） | CPU変化率［95%区間］ | P50変化率 | P95変化率 | P99変化率 | heap peak：前→後（B） |
|---|---:|---:|---:|---:|---:|---:|
| scalar / 1,000 | 0.019529 → 0.018677 | −4.36%［−4.53%, −4.19%］ | −4.42% | −4.58% | **+2.94%** | 2,312 → 1,888 |
| empty_containers / 1,000 | 0.016393 → 0.015544 | −5.18%［−5.42%, −4.97%］ | −5.25% | −4.47% | −2.75% | 2,413 → 1,989 |
| small / 300 | 0.064443 → 0.061318 | −4.85%［−5.13%, −4.55%］ | −4.91% | −4.62% | −3.24% | 4,951 → 4,383 |
| normal / 10 | 0.915985 → 0.827169 | −9.70%［−10.06%, −9.38%］ | −9.42% | −11.50% | −14.90% | 87,210 → 80,978 |
| large / 1 | 9.119874 → 8.276997 | −9.24%［−10.15%, −8.31%］ | −9.33% | −8.20% | **+14.08%** | 791,912 → 777,744 |
| mixed / 5 | 3.485240 → 3.283201 | −5.80%［−6.12%, −5.45%］ | −6.00% | −5.43% | −0.38% | 130,195 → 123,955 |
| deep_containers / 5 | 0.978133 → 0.950854 | −2.79%［−2.95%, −2.62%］ | −2.88% | −2.36% | **+0.88%** | 75,187 → 68,395 |
| missing / 5 | 1.557202 → 1.299026 | −16.58%［−16.90%, −16.30%］ | −16.42% | −18.31% | −17.91% | 178,084 → 170,060 |

scalarは整数1、empty_containersは空objectと空array、smallは3キーのobject、
normal/largeは100/1,000要素の文字列array、mixedは60件/50件の入れ子object、
deep_containersは空objectを50段のarrayで包んだ構造、missingは300要素を含むobjectと未採取actualの比較です。

全8 workloadで平均CPU・平均wallの区間は改善側にあり、P50/P95とheap peakの観測値も減少しました。
しかし、**P99はscalar +2.94%、large +14.08%、deep_containers +0.88%** です。
平均の改善とP95までの減少だけでtailを含む全指標の非劣化は判定しません。
このP99差の保存標本再解析でも、IID・block長5/20の区間は比1をまたぎました。
悪化を確定する根拠にも非劣化を確認する根拠にもならないため、候補は最終不採用としました。

### 撤回候補のreview比較ページ3規模（各1,001組）

use_case_video.comparison_pages の完全呼出しを比較します。入力はid/name/activeを持つ
1/30/200件のobject arrayで、nameが異なります。比較行作成に加えてページ組立てを含みますが、
ffmpegによる動画エンコード・TTS・ブラウザ描画は含みません。時間単位はms、heapは別pass5回の中央値です。

| 規模 / 件数 | wall平均：前→後（ms） | CPU平均：前→後（ms） | CPU変化率［95%区間］ | P50 / P95 / P99 wall変化率 | heap peak：前→後（B） |
|---|---:|---:|---:|---:|---:|
| small / 1 | 0.537997 → 0.530984 | 0.538715 → 0.531789 | −1.29%［−1.86%, −0.67%］ | −1.30% / −0.66% / −0.77% | 11,589 → 11,557 |
| normal / 30 | 10.548751 → 10.414377 | 10.543295 → 10.405662 | −1.31%［−1.60%, −1.02%］ | −0.97% / −1.28% / −11.98% | 157,305 → 157,273 |
| large / 200 | 71.358346 → 70.456837 | 71.291760 → 70.395209 | −1.26%［−1.43%, −1.09%］ | −1.11% / −1.60% / −1.78% | 1,024,673 → 1,024,641 |

3規模とも平均wall/CPUの区間は改善側、P50/P95/P99の観測値も減少しました。
先行測定で見られたpages-normalのtail増加は、この1,001組では再現していません。
一方、常駐workerのlargeでの累積RSS差は約 +482,051 Bでした。これは過去のworkload、warmup、
出力検証なども含むprocess寿命中のhigh-water markで、独立した1処理のメモリpeakではありません。
この不利な観測もrawに残し、次のfresh-process確認と区別します。

### 撤回候補の同一path fresh RSS確認とA/A対照（各21組）

異なるworktreeの絶対pathから読み込んだfresh-process確認では、largeの平均RSSが
**+477,086 B（95%区間 +435,541〜+519,997 B）** 増加しました。
出典は audit/remote-review-confirmation/review-rss-confirm.json です。
source path・co_filenameに由来する割当差も混在し得るため、次は基準moduleを専用runtime/scriptsに置き、
review_text.pyの内容だけを切り替え、両版が**同じ絶対module path**からimportする条件にしました。
コピー・切替はworker計測外で、各workerのsource hashと出力digestを照合しています。

RSSはprocessごとに最後の5回目の応答から1観測を取り、startup/import、入力作成、3回warmup、
5回処理、先行する出力検証を含むhigh-water markです。別workloadを同じworkerに流さず、
tracemallocは使用しません。OS cacheはwarmです。値は終了後の全寿命peakや処理だけのpeakではありません。
A/Aは前後labelのどちらにも基準sourceを使う対照です。

| 比較 / 規模 | 前RSS平均（B） | 後RSS平均（B） | 平均差（B） | 差の95%区間（B） | 平均変化率 |
|---|---:|---:|---:|---:|---:|
| 候補比較 / normal | 32,896,341 | 32,875,276 | −21,065 | −60,660〜+16,969 | −0.0640% |
| 候補比較 / large | 32,868,840 | 32,864,744 | −4,096 | −41,740〜+40,180 | −0.0125% |
| A/A基準対照 / normal | 32,859,087 | 32,867,669 | +8,582 | −28,282〜+48,567 | +0.0261% |
| A/A基準対照 / large | 32,866,694 | 32,865,134 | −1,560 | −40,570〜+38,034 | −0.0047% |

同一pathのlargeの平均差は **−4,096 B、95%区間 −41,740〜+40,180 B** となり、
異なるpathで観測した約0.48 MBの平均RSS増加は再現しませんでした。
A/Aのlargeも平均 −1,560 B、区間 −40,570〜+38,034 Bです。
ただし、これは**同等性の数学的証明ではありません**。事前に許容上限を定めた同等性検定ではなく、
正の差を含む区間です。pathだけが初回差の原因だったと確定するものでもありません。
また21観測のRSSのP99は最大値であり、同一pathのlargeでは後側が前側より61,440 B高い標本値もあります。
平均差だけで全てのメモリ指標・環境の非劣化を保証しません。

### 初期確認・不利な観測と証拠の保存

初回guarded候補の101組は audit/remote-confirmation/review-guarded.json にあり、
環境・2,000差分/5回帰は同ディレクトリのreview-environment.jsonとreview-guarded-correctness.jsonにあります。
初回のCPU/heap/P99が改善した表を最新結果の代わりには使わず、ここでは参照へ縮めました。

JSON単独状態の先行測定は audit/remote-json-final の final-review-rows.json / final-review-pages.json に
保存しています。scalar/small/mixedのP99増加、pages-normalのtail増加、largeの累積RSS +479,232 Bという
不利な観測を、追加確認に都合が悪いからといって削除しません。別pathのfresh RSS +477,086 B、
今回のhelper P99増加、今回のpages累積RSS、A/A対照も含め、**全rawと条件・ハーネスを証拠ZIPへ収録しました**。
manifestのentryとSHA-256を照合し、不利なrunも保持しています。

### 撤回前の全体経路の記録と納品版の区別

report/gate/summary、capture、startup、画像入りreportの撤回前JSON候補のrawは
audit/remote-json-final に取得済みです。ここで示したhelper/pages/RSSの効果を、全体の速度改善率へ
読み替えません。2候補時の audit/remote-final の数値も最終値へ混ぜません。
これらは撤回判断に至る測定履歴です。候補不採用は決定済みで、以下の集計を追加しても現行版の改善値とはしません。

| 対象 | 確認する指標・出力 | 最終報告への反映 |
|---|---|---|
| 完全report / gate / summary | 各51組。evaluate平均wallは小11.785→11.639、通常120.006→118.906、大350.113→345.467 ms。renderは21.629→21.461、190.299→188.256、550.961→548.143 ms | 全HTML/summary/stdout/stderr/return/gateのdigest一致。これらのfixtureは変更候補のreview_textを通らず、見かけの差を候補の速度効果に計上しません。renderのwrite blockは360/1,408/3,816で同じ。gateには想定済みmissing evidenceがあり、同一結果はgate成功を意味しません。 |
| 画像を含むreport | 小4criteria・128×32、通常12criteriaで共有1280×720画像、大12組の別画像を使う完全出力比較 | settings/record/evaluate/dashboard/summary/gate全て一致。各規模1標本の時間は性能の判定に使いません。 |
| 完全capture | 初回5block×5回。小規模wall 108.126→111.612 ms（+3.22%、平均比区間1.01086〜1.05245）、CPU +0.63%。通常/大規模の平均比区間は1を含む | 全出力・provenance一致。追加10blockでは小wall +1.58%（区間0.99161〜1.05803）、CPU +1.04%（0.99515〜1.03700）。A/Aも測定しました。実行したcaptureは同じ9moduleの同じsourceを読み、review_textはimportしません。初回の不利な観測は保持し、コード変更の効果や無条件のノイズと断定しません。 |
| fresh CLI起動 | 各51回。run_captureのwall平均149.544→149.006 ms、render 137.339→137.806 ms、use_case_video 117.515→118.059 ms | 全て平均wall/CPU比の95%区間は1を含む。起動高速化や同等性の証明として扱いません。 |
| 納品版source同一性 | 全21実行moduleが基準のバイト列に復元され、SHA-256が一致 | final-delivery-source-manifest.jsonで確認済み。撤回候補のheaderとは区別 |
| tail・最終採否 | P99再解析のIID・block長5/20はいずれも比1をまたぎ、非劣化未確認 | **4候補全て不採用。本体高速化の採用0件** |

## D. 品質保証結果

**復元後の最終納品版は、ローカル874件中871成功・3 skip・0失敗、Python 3.9/3.12 CIはそれぞれ874件中855成功・19 skip・0失敗です。**
最終QAの根拠はaudit/final-delivery-qa-summary.jsonと対応するraw logです。候補時の結果は別の検証履歴として区別します。

### テスト・型・Lint・ビルド

| 状態・検証 | 結果 | 適用範囲・注意 |
|---|---|---|
| 変更前 `make check` | 869件中866成功、0失敗、3 skip。文書参照・frontmatter・構文検査成功 | 基準 commit。今回の追加回帰は含まない |
| 最終納品版 `make check` | **874件中871成功、0失敗、3 skip**。文書参照・frontmatter・構文検査成功 | final-delivery-check.log/json、終了コード0。実ffmpegを使うローカル動画テストを含む |
| 最終納品版CI Python 3.9 | **874件中855成功、0失敗、19 skip**、make check成功 | run 41884479933、job 126765155278、python39-final-delivery.log |
| 最終納品版CI Python 3.12 | **874件中855成功、0失敗、19 skip**、make check成功 | run 41884479933、job 126765155098、python312-final-delivery.log |
| 撤回前の2候補 `make check`（履歴） | 879件中876成功、0失敗、3 skip。整合性検査成功 | JSON＋JUnitの中間状態。最終納品版の結果には使用しない |
| 撤回前JSON候補のローカル `make check`（履歴） | 874件中871成功、0失敗、3 skip。文書参照・frontmatter・構文検査成功 | final-json-only-check.log/json。候補時の終了コード0であり、現在のdelivery結果ではない |
| 撤回候補との新旧差分比較（履歴） | 2,000ケース、差分0件 | 固定seedのJSON値・missing・複数サイズ上限。完全row list、例外型・文言・引数、入力非破壊を比較 |
| 追加回帰 | 基準・撤回候補それぞれ5件成功。候補時のローカル・Python 3.9/3.12 CIでも5件成功 | 最終deliveryのsuite/CIでも成功。既存動作を固定する5回帰を残す |
| 型チェック | 独立した型 checker は未設定 | 型チェック成功とは報告しない。型の意味論は回帰で確認 |
| Lint | 独立した Lint target は未設定 | Lint 成功とは報告しない |
| 構文・ビルド | 全94 PythonファイルのPython 3.9構文を静的確認。最終make checkでAST・文書参照・frontmatter成功 | 独立したコンパイル/バンドル・型検査工程はない |
| 撤回前JSON候補のCI Python 3.9（履歴） | 874件中855成功、0失敗、19 skip。make check成功 | python39-json-only.log。実Python 3.9での候補検証。ffmpeg等によるskipあり |
| 撤回前JSON候補のCI Python 3.12（履歴） | 874件中855成功、0失敗、19 skip。make check成功 | python312-json-only.log。候補時のPython 3.9と同じ19件の環境依存skip |
| benchmark の検査維持 | `--samples` は2以上を必須化。入力変更の検出に `if` と明示的な `raise AssertionError` を使用 | `assert` の最適化除去で検査が消えないことをsource確認。samples=1拒否と、samples=2のA/A smokeによる全8workload・digest・入力不変を確認。smokeを性能判定に使わない |
| 納品版runtime復元 | 全21実行moduleのbaseline/final SHA-256が一致、採用runtime最適化0件 | final-delivery-source-manifest.json。撤回前のsource manifestと区別 |
| 証拠書庫・再現スクリプト | 書庫のmanifest/CRC/hashと6ファイル差分を照合 | 現行source・撤回候補source・各測定runを取り違えない |

最終納品版を含むローカルの3 skip は、プロセス開始時刻を `/proc`/`ps` で取得できない環境、実音声字幕に必要な
ffmpeg または speech synthesizer の不足、recorder の RSS 読取に必要な `/proc` の制約です。
基準869件・中間879件・JSON単独874件・最終納品版874件で同じ3テストのskipであることをlogで確認しました。
最終納品版と撤回前候補のCI各19 skip は、ffmpeg、字幕filter/libass、または音声合成がないことによる既存の動画・字幕・
keyframe・review encode関連です。ローカルとCIは環境が違うためskip数も異なり、skipを成功件数へ
含めていません。19件全ての実動画処理がCIで検証できたという主張はしません。
ローカルにはffmpegがあり、音声字幕のskipは音声合成器の不足です。TTSを使う実音声は未検証です。

基準suiteのwallは588.307秒、最終suiteは634.715秒、子processを含むCPUは562.501→608.367秒、
最大RSSは735,696→735,928 KiBでした。これは各1回・テスト件数も異なる正確性検証です。
実mediaや環境の変動を含み、制御された同一workloadの性能比較ではありません。
suite/buildの高速化や時間の非劣化をこの値から主張しません。基準・途中候補・最終deliveryのrawを全て保持しています。

### 追加した5回帰

1. scalar と空 container の root 行：null、false と0、整数とfloat、負のゼロ、2^53をまたぐ整数、
   空 object/array の表示・区別を維持。
2. 左側の全行、その後に右側だけの行を出す順序：object のキー、array の添字、actual-only の missing を維持。
3. 同じ子オブジェクトを複数箇所で共有しても、各 path の行を省略・重複排除せず、入力を変更しない。
4. 親が missing でも scalar・空 container の子行を隠さず、missing marker と同じ文字列値を区別。
5. 完全出力の文字数が上限ちょうどなら成功し、1文字超えれば従来の `RecordError` 文言で拒否。

これらの回帰は撤回候補だけの挙動を要求せず、基準実装でも成功する既存契約を記録しています。
現在の証拠検査、判定、hash、認証情報、HTML escape、CSP、タイムアウト、ファイルロックを含む
全実行moduleは基準と同じです。復元後deliveryのsuiteは成功しました。
環境によりskipされたプロセス時刻・RSS・動画/TTSの確認を、検証済みとは扱いません。

## E. 残存リスク・未検証事項・今後の候補

- **採用0件。** 4候補全てを不採用とし、全21runtimeを基準へ戻しました。最終QAは成功しましたが、
  本体の速度改善は採用していません。全117既存ファイルを維持し、6ファイルのみ追加しました。
- **測定範囲。** Cは撤回候補の固定workloadによる比較です。平均CPU/heapの改善があっても、厳格なP99非劣化は
  未確認でした。全てのJSON形状・実機・実運用での最悪値を保証する結果ではありません。
- **GC・メモリ。** 自動 GC を無効化せず、明示的 GC と heap probe は timing と分離しています。
  総 allocation 数、GC 回数・pause、allocator 断片化、長時間連続実行のリーク、全環境の RSS は未検証です。
  tracemalloc peak の減少だけを OS メモリや運用コストの減少とは説明しません。
- **実機・OS・Python。** 性能比較は記載の Linux/Python 3.12 job に限ります。Python 3.9 の構文互換性、
  CI 実行、macOS 等の実機性能は別の検証です。CPU 周波数、物理 host の負荷、他世代 CPU は固定していません。
- **ブラウザとアクセシビリティ。** 生成物のテキスト・digest 一致と、実ブラウザでの paint/layout、
  操作・a11y・heap の比較を区別します。後者は未検証です。
- **TTS・動画。** 実TTSを使う音声字幕のskipを成功扱いにしません。比較行の試作変更も撤回したため、
  ffmpeg codec・preset・解像度・字幕品質やTTSを含め、現行runtimeの改善は主張しません。
- **ネットワーク・DB・同時実行。** 本番アプリの通信量、DB query・lock・index、実利用者の同時実行、
  長時間 P99、可用性・障害時挙動、運用費用の実測はありません。子アプリへの負荷削減を推測で埋めません。
- **将来の候補。** 引用正規化・Git 属性取得の繰り返し、renderer/flow の検索、画像埋込・streaming hash は
  候補として残ります。索引・cache のメモリや失効、小入力の固定費、出力・例外順を合わせて測れる場合に再開します。
  JSON・JUnit・PNGも今回の根拠では採用しません。再開する場合は未解決の指標と検証条件を先に明確にします。
  採用0件は追加改善が原理的に不可能という意味ではなく、今回実装・検証した候補が採用条件に達しなかった結果です。

### 測定資料・再現方法

- [集計JSON](performance-20261105.json)：各測定とQAの参照、source SHA、制約、採否。
- [証拠ZIP](performance-20261105-evidence.zip)：全raw、回帰・測定ハーネス、候補source、SHA-256付きinventory。展開後はREADME.mdから確認してください。
  3,391,062 bytes、331 entries。ZIP全体SHA-256: `b100704592332b25b60bca5195ac980ba38b4d49eaa90befb8fc26ea2bb3af2e`。
- [基準commit](https://github.com/simota/verify-scan/commit/5cec93494c7482534a653c7e9b42648641e87c7b)、[最終コードのCI](https://github.com/simota/verify-scan/actions/runs/41884479933)、[Draft PR #70](https://github.com/simota/verify-scan/pull/70)。

例として、リポジトリrootで証拠ZIPをaudit-evidenceへ展開した場合、撤回したJSON候補のhelperを再実行するコマンドは次の通りです。
これは候補を配布コードへ適用する操作ではありません。

```sh
python3 -m zipfile -e docs/performance-20261105-evidence.zip audit-evidence
PYTHONHASHSEED=0 python3 scripts/benchmark_review.py \
  --baseline audit-evidence/verify-scan-baseline/skills/verify-scan/scripts/review_text.py \
  --candidate audit-evidence/candidate-json-only/skills/verify-scan/scripts/review_text.py \
  --samples 501 --cpu min --output audit-evidence/review-reproduction.json
```

Python・host・入力・source SHAをrawの条件と照合し、異なるhostの絶対時間を比較しないでください。
既定candidateは復元済みの現行sourceです。指定を省いたA/A比較から撤回候補の効果は再現できません。
全体suiteの再現にはGit checkoutが必要で、生成fixtureや動画そのものは容量を抑えるため収録せず、生成scriptを保存しています。
RSS・pipelineの一部runnerはafter側の配置を固定しているため、独立した再現用checkoutに候補snapshotを配置する手順をZIP内READMEに記載しました。初回101組と後の501組のharnessも、それぞれ実行時のSHAに一致するsourceを分けて保存しています。
tailの保存標本の再解析だけはNumPyを使用しました。解析JSONにversion・seedを記録し、配布runtime・手動benchmarkには第三者依存を追加していません。

文書・測定記録・追加テストはrepositoryの保存容量と検証作業量を増やします。これらは将来の検証用成果物であり、
clone転送量、suite時間、運用コストを減らしたという成果には含めません。
今回の終了理由は、残った指標の非劣化が未確認であり、さらに採用を目指した変更を重ねるリスクが根拠を上回るためです。
