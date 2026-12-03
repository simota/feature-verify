# 固定した検証条件を、表現の同一視で弱めない

2026-12-04 / Asia/Tokyo

## 1. 目標と判定

今回の抽象的な依頼を、**PLANで固定した予算と証明対象が、表現上の同一視に
よって別の条件へ置き換わらないこと**へ具体化した。実装前の
[固定条件](integrity-20261204-plan.md)をlocal commit `c05760c` に保存した。
同じtreeは[GitHub上の計画commit](https://github.com/simota/feature-verify/commit/28cddd2a4a56ebe86bc55ef565f9e37073ad53ae)にも保存した。

新発見の二つの反例は最終runtimeで防止でき、新規21テストは成功した。
全既存テストを含む最終 `make check` は1060 tests、失敗・error 0、skip 1、
213.769秒、exit 0で終了し、14 referenceの整合検査も成功した。
主目標の完成条件を満たし、追加で固定したUIの48項目も候補25d3a5cで全て成功した。
問題の切り分けと修正は後述する。証拠を統合した最終headに対するCIの結果は[PR #83](https://github.com/simota/feature-verify/pull/83)本文のCI結果欄に記録する。
100倍高速化、コード半減、過去の全バグの
PBT化は指定されていないため、今回の達成条件にはしていない。

## 2. 基準状態

| 項目 | 基準 |
|---|---|
| repository | simota/feature-verify |
| commit | f6d47362c5e9eb40d5a7f1de0d59eb0e80bf5d8c |
| tree | 1c1b6ad08d0f40a2231422f5579bda7396d8ddfe |
| 取得検証 | 164ファイル全てGit blob hash一致。署名付きcommitも同一SHAで取得 |
| 既存差分 | 作業開始時なし。元のtreeを保持し独立baseline worktreeを作成 |
| ローカル履歴 | 浅いcheckout。別に312 commits / 82 PRの取得一覧を保存 |
| 実行環境 | Python 3.12.16 / Git 2.56.1 / Linux。詳細は結果JSON |
| 基準の全体検証 | 1039 tests、失敗0、skip1、221.147秒。14 referenceの整合検査成功 |
| 環境上の修正 | /tmpを利用できないため、TMPDIRとFEATURE_VERIFY_STATE_DIRを明示 |

最初の環境未設定の試行は363 failures / 12 errorsだった。ログを保存したまま、
run environmentの保存先が利用できないという原因を個別captureで確認し、
同じコードで再実行した。環境エラーを製品の不具合や修正の効果へ数えていない。
skip1は音声合成ツール不足による既存の実音声テスト。

## 3. 実装で再現した反例と修正

### CE-1: 同じとされたbudgetでFailedがVerifiedになる

| 要素 | 値 |
|---|---|
| 固定したlimit | 1.801439850948199e16 |
| evaluatorがJSON表記から解釈する値 | 18014398509481990 |
| 再送するlimit | 18014398509481992 |
| head/baseのcustom metric | 各5回とも18014398509481991 |
| max_regression | 1 |
| Pythonによる旧limit == 新limit | True |

旧guardはPythonの辞書比較を使い、evaluatorは記録された十進表記を
`Fraction(str(value))` で厳密比較していた。この二つの数値領域が異なるため、
同じcapture済みsamples、同じcitationのままlimitの更新が受理され、criterionが
FailedからVerifiedへ変わった。これは浮動小数点数の比較自体の誤りではなく、
**契約を固定する側と判定する側の数値解釈の不一致**である。

修正はrecord.pyの `same_budget`。metric集合、各ruleのkey集合、非数値フィールドを
保ち、異型の数値はevaluatorと同じ十進数値で比較する。同型の検証済み有限数値は
通常比較で同じ意味になるため、不要なFraction変換を避ける。`1` と `1.0`、
符号付きゼロ、同じ十進値を表す大きなint/floatは引き続き受理する。

修正後は実mergeもdry-runもexit 1で拒否し、保存済みverification.jsonのbyte列は
不変、判定はFailedのまま。limitのlower/higher、max_regressionのlower/higherも
実capture経路で検証した。失敗citationを削除していない。

### CE-2: 別の命題を同じ証明対象として受理する

| 要素 | 内容 |
|---|---|
| PLANの命題 | `"a  b" = "a b"` |
| reportの命題 | `"a b" = "a b"` |
| 旧比較 | 引用内部まで空白runを1個へ圧縮するため一致 |
| 基準のcriterion判定 | unit=ok、computed/effective=Verified |
| 修正後 | unit=weak、computed/effective=Unverified |
| 両版の証拠整合性 | broken/invalidとも空、baseで失敗した事実は保持 |

PLAN→hash付きproof reportのcapture→base capture→citation merge→evaluate、さらに
生成元checkout削除後に保存した証拠から再評価する経路で確認した。これは
**proof reportを監査する境界の反例**であり、実Lean kernelが偽命題を証明した
という主張ではない。checkerは既存test fixtureである。また、ここで示すのは
criterion単位の誤Verifiedであり、必要なmedia等を欠くfixtureが出力全体のgateを
通ったという主張ではない。

修正はvrecord.pyの `same_proof_statement`。全checkerで完全一致は受理する。
異なる文字列の折返しを許すのはplainなlean4印字のspace/LF/CRLFだけ。
quote、escape、quoted identifier、comment、既知のlayout構文、tab/単独CR/その他の
空白、未対応checkerは完全一致を必要とする。診断には空白を消していないrawの
reprを残す。

独立レビューで、最初の修正には `λ`、構造体の改行区切り、`clear%` が漏れていた。
これはcustom notationだけの問題ではなかったため、`{} λ % := =>` と追加keywordも
厳密比較へ変更し、正負の回帰例を追加した。これらの追加例はPythonの照合経路で
再現・拒否確認したもので、Leanでのコンパイル・意味差のkernel検査は未実施。

一次資料:

- [Leanの空白・comment・拡張可能な構文](https://lean-lang.org/doc/reference/latest/Source-Files-and-Modules/)
- [custom syntaxと位置に依存するparser](https://lean-lang.org/doc/reference/latest/Notations-and-Macros/Defining-New-Syntax/)
- [標準term parser](https://github.com/leanprover/lean4/blob/master/src/Lean/Parser/Term.lean)

## 4. 同じ検証コードによる変更前後

| 検査 | 基準runtime | 最終runtime | 分類 |
|---|---|---|---|
| CE-1実capture | Failed→Verified、merge=0 | Failedを維持、merge=1、record byte不変 | 反例あり→テストで修正確認 |
| CE-2実capture | 別命題でVerified | Unverified、base failureは保持 | 反例あり→テストで修正確認 |
| 新規21 test methods | 502 subtest failures / 0 errors | 失敗0 / errors0 / skip0 | テストで確認 |
| 全体make check | 1039 tests / 失敗・error0 / skip1 / 221.147秒 | 1060 tests / 失敗・error0 / skip1 / 213.769秒 | テストで確認 |
| reference整合 | 14 reference、成功 | 14 reference、成功 | 検査で確認 |
| 修正済みDOMモデルの26操作 | 旧SCRIPTで6 failures / errors0 | 26 tests、失敗・error0 | モデル修正後の差分テスト |
| 数値生成 | 下記の同じ生成器 | 全期待判定に一致 | テストで確認 |
| merge操作列 | 反例を検出 | 216列 / 648遷移で違反なし | 有界検査で確認 |
| 形式証明 | なし | なし | 未実施 |

数値の主campaignは33,802組。exponent=0..1023の各2の冪と31個の後続binary64値、
IEEE境界10組、seed=20261204の有限binary64 bit pattern 1024組を使う。
NaN/Infinityだけを既存入力仕様に従って除外する。各組をlimit/max_regressionの
両フィールドへ展開し、lower/higher、符号、metric複数、key順序変更、JSON roundtripを
確認する。独立oracleは `Decimal(str(number))` の厳密比較であり、productionの
Fraction比較を呼ばない。

同型fast pathの追加campaignは、各exponentの先頭1個・同じIEEE境界・同じ乱数の
2,058組について、同型の同値・隣接float/intを検証する。別に十進整数alias、
0/-0.0、1/1.0等の正例も保持する。主入力digestは
`d7a06188e256825da8e68456acb26bb6d7187904547ad6dcf39a97cf2eb57681`。

縮小した数値反例は、上記exponent/step順序で最初に現れるe=54、step=2。
この順序内のfirstであり、全JSON入力に対する大域最小性を主張しない。
文字列は元の反例と `"  "` / `" "` の小さい反例を保持し、seed=20261204の異なる
文字列値256組、seed=20261205のplainな折返し256組も確認した。さらに19個の
sensitive pairsと19個のlayout wordsを正負両側で検査する。

操作列の有限領域は、resend / annotate / preview / binary_alias / remove_limit /
atomic_refusalの6操作、長さ3の全6³列。各遷移で受理/拒否、十進予算不変、decision
の保存、拒否とdry-runのbyte不変を独立状態モデルと比較する。長さ4以上や任意の
外部直接書換えに対する全称証明として扱わない。

## 5. 履歴とPBTの対応

取得母集団はdefault branchから到達可能な312 commits（85 merge / 227 non-merge）、
82 merged PR、通常issue0件。全parentが集合内に解決し、次pageが空であることも
確認した。一方、全non-merge差分・全reviewを精査して全過去バグを分類したわけでは
ない。過去バグの総数と未PBT化数は未確定であり、312をバグの分母にしない。

| 根拠 | 契約・今回の対応 | 検出力の確認 |
|---|---|---|
| [f42dc1c](https://github.com/simota/feature-verify/commit/f42dc1c97629094fd8326791bbdca2ffbd90d504) | perf導入とbudget先行固定。新しいbudget PBTと保存状態の有限検査で境界を強化 | CE-1は今回の基準runtimeそのもので失敗 |
| [5bd0c18](https://github.com/simota/feature-verify/commit/5bd0c18fc17d0592a0ed77e233789ec7d3ba71a5) | 数値境界を十進厳密比較へ修正した履歴。既存のperf boundary回帰は保持 | その過去修正の前版を今回再実行したわけではない |
| [32efd91](https://github.com/simota/feature-verify/commit/32efd913004b054e70f10a7420afaf51f76ac04c) | PLAN固定命題・allowed axiomsを導入。新しい文字列PBTで過剰な空白同一視を検出 | CE-2は今回の基準runtimeそのもので失敗 |
| [PR #2](https://github.com/simota/feature-verify/pull/2)、[PR #30](https://github.com/simota/feature-verify/pull/30)、[PR #33](https://github.com/simota/feature-verify/pull/33) | scope・failure citation・既定値の履歴。既存回帰を削除していない | 今回これら全件を新PBTへ変換したとは数えない |

今回の主目標である2件は、2件とも一般化した生成テストあり、2件とも基準runtimeでの
失敗と最終runtimeでの成功を確認済み。関連履歴を、この2件以外の「全過去バグ
PBT化済み」へ水増ししていない。後述するUI製品不具合2件は既存ブラウザー回帰と
修正したDOMモデルで保護し、PBT化済みへ数えない。CI起動設定1件と検査側の
CSP待機・読み位置判定・select操作のfocus・popup状態の観測の修正も、
製品不具合やPBT化済み件数とは別項目として記録する。

## 6. 不変条件・論証・未解決

| ID | 条件 | 結果と前提 |
|---|---|---|
| I-BUDGET | 受理された既存budgetの再送は、数値の十進解釈とrule構造を保つ | CE-1修正、生成テストで確認。有効なrecord/fragmentを通常のmergeへ渡す前提 |
| I-STATEMENT | 指定したsensitive構文・unknown checkerの異なる文字列を正規化で同じにしない | CE-2と追加layout反例を拒否。生成・実captureで確認 |
| I-TRANSACTION | 拒否/dry-runでrecord不変、後段fragment拒否で前段を保存しない | 全216列/648遷移の有界検査とcapture済みrecordで確認 |
| I-PROOF-SEMANTICS | 任意Lean構文・custom notationの意味同一性 | 未解決。parser/kernelを組み込んでいない |
| I-GLOBAL-FAILURE | あらゆる後続runに対してFailedが単調 | 既知の仕様判断待ち。PR #49 S-3b / PR #51 OOS-001を保持 |

I-BUDGETの論証は次の通り。validatorが数値を有限int/floatに限定する。
guardはmetricとkey集合の一致を確認し、異型数値をevaluatorと同じ有理数へ写して
比較し、同型数値・非数値はその領域の等値で比較する。従って受理されたbudgetは
同じsampleに対するしきい値を変えない。初期PLANのbudgetをB₀とすれば、許可された
再送でこの写像が保たれ、拒否では保存しないため、通常mergeの帰納的な保存構造に
対応する。**これはソースに基づく論証であり、証明検査器が受理した形式証明ではない。**
Python実装・標準ライブラリ・validator・filesystemの振舞いを信頼している。

形式証明済み0件。新しい実装反例2件は修正・回帰済み。指定した有限操作モデルは
1領域。全状態の証明や、全不変条件の発見完了を主張しない。

## 7. 性能と資源の代償

同じ新benchmarkをbase→finalの順で実行。各workloadは7 samples、各sample200回、
budgetは50 metrics。各workloadの全7 samplesの前に200回のwarm-upを1回実施した。入力・index・
source hash・結果検査はtimer外。helper呼出し、例外の分類、loop、結果bufferへの
保存がtimer内。CPU値と全sampleをJSONに保持し、allocationは別のtracemalloc batch。

| workload | 基準のwall中央値/呼出し | 最終中央値/呼出し | 最終sample範囲/呼出し | allocation peak 基準→最終 |
|---|---:|---:|---:|---:|
| budget / 同型 | 5.545 µs | 22.486 µs | 22.128–23.116 µs | 88→376 B |
| budget / 同じ十進値の異型 | 6.026 µs | 389.871 µs | 382.222–463.802 µs | 88→2172 B |
| budget / 不正な数値置換 | 5.682 µs | 30.631 µs | 26.231–55.528 µs | 88→3853 B |
| proof / raw同一 | 2.918 µs | 1.857 µs | 1.806–3.320 µs | 1736→1736 B |
| proof / plain折返し | 3.220 µs | 11.414 µs | 10.883–22.810 µs | 1736→2134 B |
| proof / 異なる文字列 | 2.348 µs | 2.283 µs | 2.121–2.968 µs | 1736→2372 B |

全6 workloadのinput digestは一致。正常4 workloadはresult digestも一致。
不正2 workloadは基準1400回受理→最終1400回拒否であり、これは修正の意図した差。
異なる成功条件の仕事として高速化率を主張しない。sample範囲はbatch時間を200で
割った値であり、個別呼出しのtail latency分布ではない。allocationはPythonの一時
割当でありprocess RSSではない。capture、hash検査、I/O、renderの速度を測ったもの
ではなく、OS cacheを操作する処理も測定対象にない。

最初の修正は同型数値も全てFractionへ変換し、同型budgetが406.676 µsだった。
同じ型の検証済み有限数値では通常比較が同じ意味を保つため、変換を異型だけに
限定した。その後の最終測定は22.486 µsだった。この変更後に同型の独立oracle検査と全campaignを
取り直した。それでも元の不正確な比較より遅い正常経路があり、上表に残した。
UI統合後の最初の測定は、process完了を回収する前に検証processを起動したため、
CPU競合の可能性があり比較から棄却した。その記録も保存し、他の検証が止まった
状態でbase→finalを順番に再測定した値だけを上表へ採用している。

本番Pythonは15737→15786行、testは19605→20133行、開発用は5327→6337行、
合計40669→42256行（+1587）。全保守対象のpy/js/cjs/mjs/sh/yml/yamlとMakefileの
物理行を、空行・comment込みで同じ規則で数えた。追加した検証コードも含む。
docs配下のmobile操作実験82行とCDP adapterの対照実験113行も開発用へ計上した。
Markdown・JSON data・binaryは除外。半減の達成主張はない。

### CI起動で見つかった既存設定の修正

最初の[GitHub Actions run](https://github.com/simota/feature-verify/actions/runs/47145137577)
では、既存のui-review.ymlがジョブを一つも生成せずfailureになった。
job-level envにあるrunner.tempは、[GitHub公式のcontext許可表](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#context-availability)
で許可されない。基準のworkflowも同一だった。そこで出力先の決定を先頭のrun
stepへ移し、RUNNER_TEMPからGITHUB_ENVへ書き込むようにした。既存の比較対象、
Chromium操作、artifact保存、権限、timeoutは維持し、正味1行を追加した。

この設定変更はruntime・test・benchmarkのhashを変えない。修正後のworkflowの
受付と実行結果は[PR #83のchecks](https://github.com/simota/feature-verify/pull/83/checks)
で確認する。起動前failureのrun metadataは証拠archiveにも保存した。

### 実ブラウザーで露見した既存UIと検査モデルの修正

起動できた[run 47146332536](https://github.com/simota/feature-verify/actions/runs/47146332536)
はChromium 151.0.7922.34 / Playwright 1.62.0で34 passed / 14 failedだった。
追加の[固定条件](integrity-20261204-ui-plan.md)をlocal commit 9ff1230、
[対応するGitHub commit](https://github.com/simota/feature-verify/commit/13fe2b55289f5d5aaf488c6045124fdb5945292d)へ保存した。
基準と変更後の98 HTML組を比較し84組はbyte一致、14組の差異はprogress.htmlだった。
失敗したflowページとdashboardはbyte一致し、主目標2件による表示回帰ではなかった。

| 観測 | 原因・修正 | 維持する検査 |
|---|---|---|
| 幅768/721/720/390/320 × light/darkの10失敗 | 長いMermaidソースpreのoverflow。screenのみ内部スクロール、tabindexを追加 | 文書全体の横はみ出しなし。全ソース保持。実ArrowRightで内部scrollLeft増加、page scrollX=0 |
| lightbox desktop/touchの2失敗 | pushStateとCSS :targetの状態不一致。JS時の表示クラスを明示同期 | 表示、focus trap、画像切替、Escape、Back/Forward、元のURL・scroll・focus復帰。非JS表示も維持 |
| file reloadの読み位置1失敗 | 絶対scrollYをoracleにするとtoolbarの高さ変更を誤判定し得る。読書対象のviewport位置を比較 | 同じ#progress-resultsのtopを前後±4px、focus/pause保持、手動navigationちょうど1回。前後座標とtoolbar高さも保存 |
| 動画1失敗 | wait_for_function内部のevalがCSPに拒否される。Python側の期限付きread-only観測へ変更 | currentTime > 0.1、Spaceでpause、実decode duration > 2。CSPは維持 |

[MDNの仕様説明](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Selectors/:target)
はpushState/replaceStateがCSS targetを更新しないことを明記する。既存offline DOMも
両者を同一視していたため、そのモデルを修正し、同じ26操作を旧SCRIPTと新SCRIPTへ
実行した。旧は6 failures、新は0。SCRIPT・モデル・logのSHAと失敗名を保存した。
有限の操作モデルであり、ブラウザー全体の形式証明ではない。

file reloadの契約は既存READMEのreading position復元に基づく。製品のanchor選択を
oracleへコピーせず、検査側が読む対象を指定して測る。旧HTMLのfile操作と動画も
同じ修正済みoracle・fresh contextで再評価し、before-interaction-observations内へ
結果を保存する。新旧で異なる判定基準を採用しない。トップレベル48項目を維持し、
失敗時のexit 1も維持した。実ブラウザーの最終成否は同じ公開headに対するCIで
判定し、PR本文にrun URLと結果を固定する。ローカルChromiumはwrapperのみで実体が
なく、この検査をローカルで成功したとは主張しない。

次の[run 47152211655](https://github.com/simota/feature-verify/actions/runs/47152211655)
では47 passed / 1 failedとなり、初回の14失敗は全て成功した。同じ修正済みoracleで
旧HTMLのfile reloadと動画も成功した。読書対象のtopは新旧とも250.984375→
251.078125px、toolbar高さは183.96875→207.0625px、scrollYは590→613pxだった。
これはtoolbarの高さ増加を補正して読書位置を保つ動作であり、絶対scrollYの不一致を
製品の不具合として数えていない。動画は新旧ともduration=3秒、currentTimeが0.1秒を
超えてからSpaceでpauseした。

残るD20はControl-clickで開いた新tabの画像locatorを取得する際、navigation完了待ち
で失敗した。元の検査にはpopup自身のURL・consoleがなく、この記録だけでは原因を
確定できなかった。そこで両popupの完全URL待機とイベント記録を追加し、次に失敗時
だけのCDP診断を追加した。以下の失敗を消去せず、仮説と判断を保存した。

| run / head | 観測 | 判断 |
|---|---|---|
| [47156364565](https://github.com/simota/feature-verify/actions/runs/47156364565) / 0d10b13 | 47/48。画像popupはPlaywright上でabout:blankのまま8秒を超過 | 完全URL待機だけでは解消しない。mediaのERR_ABORTEDは成功popupにもあり、原因とは断定しない |
| [47158480329](https://github.com/simota/feature-verify/actions/runs/47158480329) / 0e59f60 | 47/48。D20は成功し失敗時診断は発火せず。代わりにmobileの2回目のselect後のfocus検査が失敗 | D20の成功経路は同一なので解決と数えない。selectの実操作条件を別に調査する |
| [47160482570](https://github.com/simota/feature-verify/actions/runs/47160482570) / 87f9cec | 47/48。D20は5回必須の1回目成功、2回目失敗。残りは実行せず。CDPは目的URL・complete・lb-openを観測した一方、PlaywrightのURLは採取前後ともabout:blank | 同じpopupの保持状態と実documentが食い違う反例を得た。成功するまでの再試行で救済しない |
| [47165931228](https://github.com/simota/feature-verify/actions/runs/47165931228) / e0b56ca | 47/48。D20の1回目・最初のCtrl-clickでpage eventの30秒待機が失敗。popup記録は空、CDP observerと8対照検査は未到達 | 実tabが未生成だったのか通知が欠落したのかを、この記録では判別できない。タブ生成の観測も実browserへ移す |
| [47175420803](https://github.com/simota/feature-verify/actions/runs/47175420803) / 25d3a5c | 48/48。別tabの生成から実documentまで公開CDPで観測。D20の5回全てと、先に実行する8可視性対照・誤URL拒否が成功 | この条件で修正を支持。過去の失敗runは成功へ変更せず、最終統合headでも全gateを再実行する |

87f9cecのCDP採取は開始から8.707488秒後である。実状態との不一致は示すが、旧runが
8秒以内にloadしたことや5秒以内に可視だったことは遡って証明しない。また
display:flexだけで可視性全体を確認したとは扱わない。driver内部の初期化raceの
具体的原因は未確定である。

最終検査では、両popup・全5回を同じCDP観測へ統一した。元pageのbrowserContextIdと
click前のtarget集合を取得し、一度のControl-clickで新しく作られた同一contextの
通常pageが30秒以内にちょうど1件であることを要求する。PlaywrightのPage通知は
診断として記録するが、生成の合否は実browserのTarget.getTargetsで判定する。
選んだtarget IDへTarget.attachToTargetで接続し、Target.sendMessageToTargetと
Target.receivedMessageFromTargetを使ってRuntime評価の応答を受ける。外側のACKを
評価結果にせず、session IDと単調増加するrequest IDを照合し、不正応答を拒否する。

同じRuntime評価から完全URL、readyState、対象数、接続状態、native checkVisibility、
computed visibility、bounding rectangleを取得する。目的URLとcompleteを8秒以内、
画像はさらに5秒以内に対象1件・接続済み・可視・幅高さが正であることを要求する。
可視性のsnapshotでもURLとcompleteを再確認し、重複要素は即失敗、欠損・不正型・
非有限geometry・評価例外・期限後の応答も拒否する。

[Playwrightの可視性契約](https://playwright.dev/python/docs/actionability#visible)に合わせ、
opacity:0は可視、display:none・visibility:hidden・零寸法は不可視とする。この通常の
light DOM上のflex要素での対応であり、任意selectorやdisplay:contents一般の同値性は
主張しない。別の一時pageで先に8条件（通常、opacity:0、display:none、visibility:hidden、
幅0、高さ0、対象なし、重複）と誤URL拒否を同じ判定器で検査する。製品DOMは
書き換えず、CSP回避flagをfalseのまま保ち、元tabのURL・検索・modal保持のassertion、
同じpage/contextで5回全て必須、失敗時exit 1を維持した。対照も同じtarget照会・
転送・Runtime判定を通し、対照自体のエラーを期待した不可視として扱わない。
各popupの終了時には対象を閉じ、元の集合以外の通常pageが残らないことを確認する。

読み込み中に限り、整数code=-32000と完全一致するmessage
`Cannot find default execution context` の組を準備中として扱う。
[対象V8実装](https://chromium.googlesource.com/v8/v8/+/refs/tags/15.1.206.8-pgo/src/inspector/v8-runtime-agent-impl.cc)
で、これはJavaScript評価前に既定contextがまだ存在しない応答である。待つ場合も
同じtarget・同じ8秒の期限を維持する。clickの再試行、別targetへの差し替え、期限の
リセット、tabのforeground化は行わない。他のprotocol error、評価例外、CSP拒否、
可視性検査や対照内のcontext欠損は不合格にする。応答の型とmessageの厳密な区別は、
独立した6件のin-memory adapter対照でも確認した。この6件は実browser検査ではない。

使用する[公開CDPのTarget転送API](https://github.com/ChromeDevTools/devtools-protocol/blob/master/pdl/domains/Target.pdl)
はdeprecatedであり、将来の版への互換性は保証していない。Playwright 1.62.0の
CDPSession.sendには外側の呼出しを中断するtimeout引数がない。全体のCI期限は維持し、
遅れて返った結果を期限内成功へ採用しないが、通信自体の8秒・30秒での強制中断は
保証しない。実ブラウザーで確認した版はChromium 151.0.7922.34である。

候補25d3a5cでは、5回の計10popupが全て成功し、各targetの閉鎖も確認した。
最大の生成待ちは0.267015秒、target発見後のload待ちは0.516376秒、load後の
可視性確認は0.015903秒だった。3popupでは、実documentが目的URL・completeに
達した成功時にもPlaywrightのPage一覧が空、またはURLがabout:blankだった。
このrun内で観測方法の差を確認できた。全47 Runtime commandで上記の既定context欠損は
0件だったため、この待機分岐を実browserでも通過したとは数えない。

mobileのselectは、focusせずvalueを変える検査操作とscroll spyの相互作用を調べた。
実製品SCRIPTと既存DOMモデルで、未focus時にはscroll処理が選択を現在sectionへ戻し、
selector/buttonにfocusがある場合は選択を保つ操作列を再現した。固定geometry・3件の
criteria・同期animation frameの実験であり、失敗した実ブラウザー内の実行順そのものを
記録したわけではない。検査はselectorへfocusして選択する操作へ修正し、既存の到着先
とfocus assertionを保持した。製品のscroll spyは変更していない。

候補25d3a5cの実ブラウザー判定は上記runに固定し、5回それぞれの観測と判定器の
対照検査をartifactへ保存した。証拠を統合した最終headのCI結果はPR本文へ固定し、
候補の成功だけを最終headの実行結果へ置き換えない。

## 8. 再実行

更新版checkoutから、基準worktreeを別の絶対pathに用意する。
下記のplaceholderは実際のpathへ置換し、writable-scratchの親は事前に存在する
書き込み可能なdirectoryを指定する。結果の出力先の親directoryも先に作成する。

```sh
git worktree add --detach /absolute/path/to/base f6d47362c5e9eb40d5a7f1de0d59eb0e80bf5d8c
verify_scratch=$(mktemp -d /absolute/path/to/writable-scratch/feature-verify.XXXXXX)
export TMPDIR="$verify_scratch"
export FEATURE_VERIFY_STATE_DIR="$verify_scratch"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p /absolute/path/to/results

python3 scripts/verify_contract_identity.py --scripts /absolute/path/to/base/skills/feature-verify/scripts --expect vulnerable --out /absolute/path/to/results/base
python3 scripts/verify_contract_identity.py --expect protected --out /absolute/path/to/results/final
make check

python3 scripts/benchmark_contract_identity.py --scripts /absolute/path/to/base/skills/feature-verify/scripts --samples 7 --batch 200 --metrics 50 > /absolute/path/to/results/benchmark-base.json
python3 scripts/benchmark_contract_identity.py --samples 7 --batch 200 --metrics 50 > /absolute/path/to/results/benchmark-final.json
```

UIは同じheadのPRでBrowser UI review workflowを実行し、fixture-manifest.jsonの
base_commitが `f6d47362c5e9eb40d5a7f1de0d59eb0e80bf5d8c` と一致することも確認する。
PR用workflowはその時点のbase.shaを使うため、後日mainが進んだ場合の比較元は自動で
固定されない。workflow_dispatchを使う場合はbase_refへ上記SHAを指定する。
または、そのworkflowと同じPlaywright 1.62.0 / Chromium 151.0.7922.34、ffmpeg、
フォントを用意して以下を実行する。

```sh
python3 scripts/ui_review_fixtures.py --base f6d47362c5e9eb40d5a7f1de0d59eb0e80bf5d8c --out /absolute/path/to/ui-evidence
python3 scripts/ui_browser_check.py --reports /absolute/path/to/ui-evidence
```

mobileのscroll interleaving実験は、Nodeがある更新版checkoutから次で再実行する。

```sh
python3 docs/integrity-20261204-experiments/mobile-jump-spy-experiment.py --repo /absolute/path/to/feature-verify --output /absolute/path/to/results/mobile-jump-spy-experiment.json
```

CDP adapterの6件の決定的対照は、browserを起動せずに次で再実行する。外側ACKと
内側結果の区別、待機対象errorの完全一致、類似errorの拒否だけを検証する。
target生成、DOM可視性、cleanup、実Playwrightのevent配送をこの実験で確認したとは扱わない。

```sh
python3 docs/integrity-20261204-experiments/cdp-transport-controls.py --repo /absolute/path/to/feature-verify --output /absolute/path/to/results/cdp-transport-controls.json
```

lightboxの修正済みDOMモデルによる旧SCRIPTの検出力は、更新版checkoutから次で
再実行できる。Nodeが必要。基準worktreeのpathは上と同じものを指定する。

```sh
python3 - <<'PY'
import runpy, sys, unittest
sys.path.insert(0, 'tests')
import test_report_navigation as checks
current = checks.render.SCRIPT
baseline = runpy.run_path('/absolute/path/to/base/skills/feature-verify/scripts/render.py')['SCRIPT']
for name, script, failures in [('baseline', baseline, 6), ('final', current, 0)]:
    print(name)
    checks.render.SCRIPT = script
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(checks))
    assert (result.testsRun, len(result.failures), len(result.errors), len(result.skipped)) == (26, failures, 0, 0)
PY
```

二つのverificationコマンドは同じ更新版scriptとtestを使用する。対象runtimeの全
moduleを先に読み込み、各moduleの実pathが指定先と一致することをassertして、
旧runtimeへ新実装が混ざる比較を防ぐ。出力先は新規に限定し前回結果を上書きしない。
作成したtemp directoryの削除は、必要な結果を保管してから行う。

コード量は、同じ規則で各checkout上の次のコマンドを使って再集計できる。
新規fileは先にGitのindexへ追加してから実行する。

```sh
python3 - <<'PY'
from pathlib import Path
import subprocess
names = subprocess.check_output(['git', 'ls-files', '-z']).decode().split('\0')
paths = [Path(n) for n in names if n and
         (Path(n).suffix in {'.py', '.js', '.cjs', '.mjs', '.sh', '.yml', '.yaml'} or n == 'Makefile')]
print(sum(len(p.read_bytes().splitlines()) for p in paths))
PY
```

## 9. 成果物と証拠の対応

- 本番修正: record.py / vrecord.py / render.py。既存schema、capture、保存・lock方式は維持。
- 生成・回帰: `tests/test_budget_identity.py`、`tests/test_proof_statement_identity.py`、
  `tests/test_contract_identity.py`。
- 再実行器: repository-root scriptsのverify_contract_identity.pyと
  benchmark_contract_identity.py。前者は失敗log、hash、条件、capture一式を保存する。
- [証拠一式](integrity-20261204-evidence.zip): baseline/finalの再実行結果・保存した
  artifact・test log、全体検証log、benchmark生sample、history inventory、code count、
  source manifest。UIで棄却した仮説、実状態との不一致、mobile操作実験も保持する。
  archive内のMANIFEST.jsonで、MANIFEST自身を除く全証拠memberのSHA-256を確認する。

archiveの各証拠とmanifestの一致は、checkoutから次で確認できる。これは破損・変更の
検出であり、独立した署名者によるattestationではない。

```sh
python3 - <<'PY'
import hashlib, json, zipfile
with zipfile.ZipFile('docs/integrity-20261204-evidence.zip') as archive:
    expected = json.loads(archive.read('MANIFEST.json'))['files']
    assert set(archive.namelist()) == set(expected) | {'MANIFEST.json'}
    for name, digest in expected.items():
        assert hashlib.sha256(archive.read(name)).hexdigest() == digest, name
    print('verified', len(expected), 'evidence members')
PY
```

最終runtimeのSHA-256:

| file | SHA-256 |
|---|---|
| record.py | c49c7e4ca396df41ccd23668947c54f3604243de0e7e59c26849f075926c9821 |
| vrecord.py | 91f0d3e87189a65ee3ba938d318057d1efa94b340dd3bcee2752a2352870f750 |
| render.py | 24e6174a423f910740ea17d0ac8499743ea89eae366ff1a86bb9384597de3550 |

これらは再実行結果とbenchmarkの両方に記録されている。テスト追加だけを実行済みと
数えず、全21メソッドの出力とsource hashを結び付けた。

## 10. 限界と自己改善

数値の主張は有効なrecord/fragmentを通常のmergeへ渡す範囲。証拠とrecordの両方を
直接書き換えられる主体への署名・独立attestationは追加していない。proof報告を
作るwrapperの忠実さ、fixed theoremが利用者の要求を表すこと、任意custom notationの
意味同一性、macOS、実Lean、音声合成skipは未確認。
Python3.9と3.12は[候補25d3a5cのCI](https://github.com/simota/feature-verify/actions/runs/47175421002)
でも各1060 tests・失敗/error 0・skip19を確認した。CIにないffmpeg等でskipした18件は、
同じruntimeのローカル検証で成功したことを個別のtest名で照合した。音声合成の1件は
未実行のまま。PR本文に記録する最終headの成否と、候補版でのこの実測を混同しない。
既知のselector曖昧化と同一atomic merge中間状態の仕様判断は変更していない。

採用した行動規則と今回の適用結果:

1. **等値を使う前に比較領域を揃える。** guardとevaluatorの数値解釈を並べて
   確認し、Decimal oracleの生成で再検証した。CE-1を閉じた。
2. **失敗例と一緒に正例を生成する。** 全拒否で通る検査を避け、同十進値、raw同一、
   通常wrapを同じsuiteで確認した。正当なVerifiedを保持した。
3. **構文の例外を見つけたら同族のseparatorを調べる。** 独立レビューのλ/構造体/
   clear%指摘を、marker全体の厳密比較と回帰へ反映し、再検査した。
4. **正しさの修正も測定する。** 全Fraction変換の費用を観測し、同型限定の安全な
   fast pathへ変更。変換を避けた領域も別の生成テストで確かめた。
5. **環境の不適合を基準不具合へ混ぜない。** 最初の失敗logを保存し、保存先を
   明示した個別capture→全体suiteの順で原因を切り分けた。
6. **モデルやoracleの前提も実機で疑う。** 実Chromiumがoffline DOMの:targetの誤りと
   動画待機のCSP違反を明らかにした。修正済みDOMを旧SCRIPTへ戻して6失敗を確認し、
   読み位置・動画の旧HTMLにも同じ新oracleを適用する検査を追加した。
7. **測定processの終了を確認してから次へ進む。** CPU競合の可能性がある標本を
   比較から除外し、終了コード0を回収してから次の測定を開始する手順で取り直した。
8. **間欠失敗は成功するまでやり直さず、観測先を分離する。** D20の保持状態と実documentを
   同じpopupで比較し、不一致を採取した。成功・失敗とも実documentを観測する方式へ
   統一し、同じ期限と5回全必須、判定器自身の正負の対照検査で確認する。
9. **自動操作に人の操作条件が含まれるか確認する。** mobileのselectでfocusを伴わない
   操作を発見し、scrollとの操作順を実製品SCRIPTで再現した。focusを明示した実操作と
   到着先の既存assertionを一緒に検査する。

最終全体検証のログは証拠archiveのfinal-make-check.logに保存した。
本作業の完了後に任意Lean構文の意味同一性まで拡張する場合は、標準のprinter設定を
固定するか、checker由来のcanonicalな構文表現を契約として導入する設計から始める。
