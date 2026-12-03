# JUnit パス同一性と証拠保持の検証

2026-12-04 JST。固定した目標と基準は `docs/evidence-integrity-20261204-plan.md`。
この報告の対象は JUnit のファイル同一性と、不正な証明レポートによる完了run消失である。
全gateの健全性、全過去バグのPBT化、100倍高速化、コード量50%削減を達成したという報告ではない。

## 1. 目標と判定

新しいunit/e2e captureの非空 `file` 表記を、収集時のcheckout内identityまたは解決不能へ固定する。
後日のsource削除・symlink変更では判定を変えず、欠落・不正なsnapshotで引用を捨てさせない。
補助proof JSONの深さ超過によって、完了したコマンドのrun/log/JUnitを失わせない。

基準は `f6d47362c5e9eb40d5a7f1de0d59eb0e80bf5d8c`、treeは
`1c1b6ad08d0f40a2231422f5579bda7396d8ddfe`。取得時のユーザー差分はなく、164ファイルのGit blobとtreeを一致確認した。
通常のGit認証が利用できなかったため接続済みGitHub経由で取得し、signed commitの元byte列もhash一致で復元した。
ローカル履歴はshallowである。GitHub側の履歴調査と区別する。

**判定: 上で固定した目標を、記録した入力・操作・環境の範囲で達成。**
同じ最終コード状態で1,060 tests（失敗0・エラー0・既存skip1）、文書整合検査、実demoのgate、有界36状態、性能・資源測定を実行した。
未解決の別契約や未探索入力を、この達成判定へ含めない。

## 2. 具体化した反例

| ID | 条件 | 基準版の観測 | 修正後に要求する結果 |
| --- | --- | --- | --- |
| NEW-01 | checkout外の同じfileをrelative `..`、absolute `..`、内部symlinkのrelative/absoluteで報告 | 4表記でcapture exit 0、unit computed Verified。通常の外部absoluteだけexit 3 | 外部5表記ともexit 3。run/log/JUnitを残し、成功証拠に数えない |
| NEW-02 | `suite.py` のpass後、同じfileへの内部aliasでhead failureを記録 | relative/absolute aliasの2表記でcomputed Verifiedのまま | 同じ内部identityに結び付けFailed。alias削除・retarget・checkout削除後も維持 |
| NEW-03 | 失敗JUnitとexit 1を出すコマンドが、深さ10,000のproof JSONも出力 | RecursionError、保存run数0 | 入力エラーをcapture problemに変換し、終了済みrun/log/JUnitとfailureを保存 |
| ITER-01 | 新形式で確定したsubdirectoryのfileと、旧形式の同じrelative名を混在 | 初期設計では別identityになり得ることをレビューで発見 | 同levelのfile付きlegacyを肯定的な比較に使わず、Verified化と引用削除を止める |
| ITER-02 | 初期のmixed処理でlegacy failureを一律invalidにし、無関係なv2を追加してからNotApplicableを通常merge | 記録済みFailedがPartial→NotApplicableへ変わり、gate exit 0 | 完全性エラーと比較情報の不足を分離。direct/repeat failureを保持し、誤った宣言をgate exit 1で拒否 |

NEW-01/02は最終PBTのうち実captureを通す3メソッドを、同じ基準コードへ追加して検出した。
結果は3 tests / 6 assertion failures / errors 0。新APIの引数違いや新metadataの欠落を不具合検出に数えていない。
NEW-03は同じ6 testsが基準版で5 errorsとなり、直接parser・実capture・decoder例外注入の各経路で捕捉漏れを確認した。
これらはcriterionとcaptureの反例であり、完全なreport gate passを偽装できたとまで主張しない。
ITER-02はこれと区別し、実際のgateまで通過する中間実装の回帰として追跡した。
新しい2回帰は基準版と修正版の両方で成功する。中間版の事前原本copyはないが、記録済みrepair patchの逆適用による再構成sourceを保存し、同じgate反例を再現した。

## 3. 実装

`skills/feature-verify/scripts/vrecord.py` は全distinct非空fileをcapture時に調べる。
absoluteの字句的な内外だけで分岐せず、内部symlink、parent traversal、symlinkを跨ぐparent traversalも解決する。
relativeはcheckout rootとcommand cwdの候補を調べ、異なる実ファイルがあれば曖昧として拒否する。
通常の存在しないvirtual reporter名は、全候補がcheckout内で親移動の根拠不足がない場合だけ、既存の字句identityとcwd分離を維持する。

`skills/feature-verify/scripts/run_capture.py` は `junit_paths_version: 2` を保存する。
fileがあるrunは全file集合を含むsnapshotを追加し、version/root/cwd/raw XML digestへ結び付ける。
`skills/feature-verify/scripts/validation.py` はversion markerの型・値・unit/e2e限定を検査する。
評価時にはsnapshotの所有run/commit、hash、完全な集合、値の正規形も検査し、sourceへ戻って再解決しない。
fileがないrunには追加artifactを要求しない。

legacyの単独読取りは維持する。fileを持つlegacyとv2が同levelに混ざると、legacyの欠けた履歴を推測せずidentity gapを報告する。
既存evidence検査は実行したまま、unit/e2e checkのpass・repeat・before・反証の肯定的な根拠にだけ制限をかける。
引用された旧failureも未引用の旧repeat failureも、従来どおりFailedとして保持し、merge時に既存引用を保護する。
旧baseは新checkの反証に使わない。fileなしlegacyやlevelの異なるrunはこの制約の対象ではない。

proof parserでは `RecursionError` を既存の入力エラーへ変換する。既存のcapture problem経路を使うため、命題・axiom・証拠hash・unit限定の判定を変更しない。

## 4. テスト、状態検査、再実行

`tests/test_junit_identity_properties.py` は標準ライブラリの固定seed生成器を使う。
40 filesystem構造×34表記と、24 root/cwd構造×8判断で **1,552 binding判断** を検査する。
raw testcaseには重複120件とfile欠落/空80件を含む。意味のある入力をfilterで除外していない。
期待値は生成器が実際に作成したtargetから決め、production resolverをコピーした参照実装にはしていない。
実capture 23回、source操作10段階、snapshot破損16種類と復元も確認する。seedは20261204〜20261208。

`tests/test_proof_input_properties.py` は正常100、不正shape80、syntax/UTF-8等199、bounded nesting22、decoder例外1を検査する。
さらに実captureの8操作で既存run/全artifact digest、新runのexit/log/JUnit、後続成功を加えた後のFailedとJSON gate非成功を確認する。
seedは344978313030、最大入力60,001 bytes、最大depth10,000。すべて拒否する実装では正常controlを通過できない。

`tests/test_junit_paths.py` の従来回帰を維持し、mixed versionの6ケースを追加した。
snapshot追加で変わるartifact連番をfixtureが決め打ちしないよう、同じkind/commit/runから同じ画像を選ぶ変更のみを加えた。
`tests/test_record_shape.py` はversion markerの型と適用先を検査する。
`tests/test_scenario_index.py` は、XMLを合成し直すfixtureに対応するsnapshotも生成する。selectorの走査回数・曖昧性・改変検出の既存assertionは維持した。

配列JSONのparser反例は、固定した深度1〜10,000を二分探索し、このworkerでdepth9,994の通常拒否と9,995の未捕捉例外を各2回確認した。
縮小は20,001→19,991 bytes（10 bytes）であり、同じ保存bytesを修正版へ渡すと2回ともRecordErrorとなる。
配列ネスト族での深度単調性を前提とする境界探索で、全JSONやcapture操作列の最小反例ではない。

[check_path_snapshot_model.py](../scripts/check_path_snapshot_model.py) はsource 3状態×evidence 12状態の直積36状態をすべて到達させる。
実ファイル、snapshot、metadataへ各状態を具体化して、保存・再読込み・hash検査・実際のsnapshot readerを検査する。
有効な3状態は同じidentity、不正33状態はRecordErrorで拒否される。540モデル辺はBFSで到達先を検査する。
これは **有界検査** であり、540本の実装遷移を実証した結果でも、transition refinementや実装全体の形式証明でもない。

通常のPOSIX環境では次で再実行できる。restricted環境ではcheckout外の既存directoryを設定する。

```sh
FV_RUNTIME=/absolute/path/to/writable-check-runtime
mkdir -p "$FV_RUNTIME/tmp" "$FV_RUNTIME/state"
export TMPDIR="$FV_RUNTIME/tmp"
export FEATURE_VERIFY_STATE_DIR="$FV_RUNTIME/state"
# FV_RUNTIMEは、このリポジトリおよび検査対象アプリのcheckout外を指定する。
export PYTHONDONTWRITEBYTECODE=1
make check
python3 -m unittest discover -s tests -p 'test_junit_identity_properties.py' -v
python3 -m unittest discover -s tests -p 'test_proof_input_properties.py' -v
python3 scripts/check_path_snapshot_model.py > path-model.json
make demo
```

基準版での反証は、基準commitの別checkoutに新規テスト2ファイルだけをコピーし、基準のproductionをimportして実行する。
path側は `RecordedIdentityProperties` の外部5表記と、relative/absoluteの内部alias failureの3メソッドを指定する。
コマンド全文、取得環境、stdout/stderr、生JSONは同梱evidenceに保存する。

## 5. 不変条件と証拠の種類

| 性質 | 結果の分類 | 範囲 |
| --- | --- | --- |
| 外部fileは表記でusableにならない | 基準版に反例あり／修正版をテストで確認 | 生成したPOSIX構造と実capture5表記 |
| 同じ内部fileの別表記がfailureを隠さない | 基準版に反例あり／修正版をテストで確認 | 一意に内部fileへ結び付く表記。別file/project/重複を同一化しない |
| sourceの後日変更で固定済みidentityが変わらない | テストで確認・有界検査で確認 | record/evidence不変、captureが発行したversion維持 |
| 不完全snapshotを受理しない | テストで確認・有界検査で確認 | 指定16破損パターン、source×evidence36状態 |
| 不完全snapshotで既存引用を捨てられない | テストで確認 | mergeを通す指定16破損パターン。モデルcheckerはmergeを実行しない |
| 不正proof JSONでも完了runを保存 | 基準版に反例あり／修正版をテストで確認 | bounded入力、正常な保存先、終了後のdecoder深度例外 |
| legacy/v2の混在から成功根拠を推測せず、失敗を保持する | テストで確認 | file付き・同level。direct/repeat failure、全5verdict、引用の削除・差替え拒否 |

形式証明済み: **0**。未知の不変条件をすべて列挙したとも主張しない。
収集前のsnapshotなし状態、証拠保存、reader検査、eval、mergeの各境界を対象とし、認可、全UI、並行する悪意あるfilesystem変更、電源断まで網羅した検証ではない。

## 6. 過去バグとの対応

main到達可能な312 commits（非merge227、merge85）、82 merged PR、通常issue検索0件を確認した。
全subjectと下記の関連差分を調査したが、全差分のバグ分解は未実施。別branch固有履歴・削除済み履歴・外部課題は網羅していない。

| 過去の契約違反 | 根拠commit | 今回の扱い |
| --- | --- | --- |
| absolute fileをhead/base別checkoutで比較できない | c3986400ba9b449665fcf2836a72298a0564ecf8 | 元回帰を維持。新規PBT化は未完了 |
| absolute selectorが他checkoutのrepeat/baseを見失う | dfad695315178bae75838face8b207dc784eb1ca | 元回帰を維持。新規PBT化は未完了 |
| symlink経由checkout名を別fileと扱う | 9414f94de2075869762e22ebddff929e1a614361 | 生成したsymlink構造へ一般化 |
| relativeの`.`や重複separatorがfailureを隠す | d089758736c088436e09004b4b9f98fa8886dc55 | 生成した表記・非混同・重複へ一般化 |
| 後日のalias削除/retargetで保存判定が変わる | 4021abf9862ff70c97d9e40a290ff0f27eeb0543 | source操作列・snapshot破損/復元へ一般化 |
| 別cwdの同名relativeが偽base proofになる | 5774f1fe0d2254c4540d9b2b45f69c0a1224eda5 | 元回帰を維持。新規PBT化は未完了 |
| relative/absoluteの同じfileを過剰に区別する退行 | 1bfea0ce44e9dea7c51d8f4b24a81345c5ca342a | 元回帰を維持。新規PBT化は未完了 |
| 別cwdのskip/duplicateを無視する退行 | e40b07ae9ca98406fb6c10b73915561607e7c5ce | 元回帰を維持。新規PBT化は未完了 |

調査したpathの母集団8件のうち、関連する一般性質を新規PBTへ展開したのは3件、残り5件は既存回帰のみ。
8件の歴史上修正前commitを実行した数は0。今回の基準版で検出したNEW-01/02の6 assertion failureと混同しない。
過去metricsの深いJSONによるrun消失（4e9f2d9c571db147b6fde5fb31511d8fe07d982b）は類似旧bug1件として別扱いにし、proof経路のNEW-03とは別に数える。
履歴台帳の詳細には元の回帰test名と具体的入力を対応付けた。

## 7. 性能・資源・コード量

パスhelperの固定workloadは異なる内部file1,000件、同じfile1,000回、境界対照15 cases。
各helper7標本、wall/CPU全標本、median/min/max、別の1回でPython peak allocationを記録する。
base/headは同じ絶対fixtureと新benchmarkを使い、他のテストを止めて順次実行する。OS cacheは消去しない。
基準は内部relativeを未検査だったため、path snapshot digestの変化は追加の検査仕事を表す。

完全captureは1,000 JUnit cases / 64 checkpoints / 7標本を同じfixtureで測り、別workerでallocationを測る。
command実行、Git検査、収集、hash、locking、保存を含み、fixture生成と結果確認を除く。
既存のartifact inventory digestは保持し、追加artifactの連番と独立した `verified_result_digest` を補助的に追加した。
補助digestは、各checkpointのraw JSONが保存済みcorrelation_idとactualに正確に一致することを確認してから、nonceを除いた実値を比較する。
最初のsmokeでraw evidence hashを使う案はrunごとのnonceで不一致となったため棄却した。これは計測前の再現性の修正であり、入力・仕事・維持条件は変更していない。

```sh
python3 scripts/benchmark_junit_paths.py --fixture /absolute/path/to/path-fixture \
  --cases 1000 --samples 7 --scripts /absolute/path/to/base/skills/feature-verify/scripts > paths-base.json
python3 scripts/benchmark_junit_paths.py --fixture /absolute/path/to/path-fixture \
  --cases 1000 --samples 7 --scripts /absolute/path/to/head/skills/feature-verify/scripts > paths-head.json
python3 scripts/benchmark_capture.py --fixture /absolute/path/to/capture-fixture \
  --cases 1000 --checkpoints 64 --samples 7 --memory-samples 0 \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > capture-base.json
python3 scripts/benchmark_capture.py --fixture /absolute/path/to/capture-fixture \
  --cases 1000 --checkpoints 64 --samples 7 --memory-samples 0 \
  --scripts /absolute/path/to/head/skills/feature-verify/scripts > capture-head.json
# allocationは別プロセスで測定する。このworkerの時間を上の7標本へ混ぜない。
python3 scripts/benchmark_capture.py --fixture /absolute/path/to/capture-fixture \
  --cases 1000 --checkpoints 64 --samples 1 --memory-samples 3 \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > capture-memory-base.json
python3 scripts/benchmark_capture.py --fixture /absolute/path/to/capture-fixture \
  --cases 1000 --checkpoints 64 --samples 1 --memory-samples 3 \
  --scripts /absolute/path/to/head/skills/feature-verify/scripts > capture-memory-head.json
```

コード量はtracked `.py`/`.js`/`.cjs` を同じ規則で集計する。追加tests・benchmark・モデルcheckerも分母から除外しない。
ファイルを圧縮したり別directoryへ移して削減と数える作業は行っていない。

## 8. 限界と未解決事項

- legacy snapshotは当時取得しなかった内部symlink情報を復元できない。単独読取りの互換性は当時の保証範囲に限られる。新形式と混ぜる場合は新しいoutputで再収集する。
- relativeのroot/cwd両候補が異なる実在fileなら、必要な基準を推測しない。reported fileが別の独自基準からの相対名であることは、この検査で証明できない。
- snapshotはcapture時に観測したfilesystemを記録する。並行する非協力的なfile/symlink差替えや、検証record全体を改ざんする攻撃への署名・attestationは追加していない。
- deep JSONの修正は捕捉漏れへの対処であり、無制限サイズのJSON、MemoryError、SIGKILL、電源断に対する完了runの永続化保証ではない。
- 全UIの変更はない。既存render/gateの回帰は全suiteで実行する。ブラウザの見た目を改善したという主張はない。
- 音声合成器が環境にないため、既存の実音声narrationテスト1件は基準・最終とも同じ条件でskipされる。
- 履歴のPR #49/#51 S-3b（後からselectorが曖昧になるとfailureが数えられなくなる仕様論点）は今回のsnapshot修正で解消済みとしない。
- 追加調査で、proof statementの全空白正規化が文字列内の空白も潰し、異なる命題を同一視する反例を得た。現行仕様の「空白列を1個にする」と「固定命題だけを証拠にする」の衝突であり、今回のproof parser例外修正とは独立。通常の折返し互換性と複数checkerのliteral構文を含む仕様訂正が未解決である。
- `meta.profile.requires=[{}]` でTypeErrorとなる別の入力境界の反例も得たが、今回の固定した対象外であり未修正として残す。

## 9. 実験から変更した進め方

1. suiteを変更する前に実行環境の原因を分離する。初回の多数失敗は `/tmp` 不在であり、既存設定を使った再実行で基準全suite成功を確認した。
2. sourceの物理的な事実をcapture時に固定し、evaluation時にはsourceを参照しない。新snapshotとarchive/retargetの操作列で適用し、同じ結果を確認した。
3. snapshot形式を増やす場合は旧形式との混在を先に反証する。subdirectory identityの不一致に加え、一律invalid化が失敗を消す反例が見つかった。肯定的比較の不足と証拠破損を分離し、通常merge・全5verdict・gateを通してdirect/repeat failure保持を再実行した。
4. 出力inventoryと利用者が必要とする結果の一致を別に検査する。追加artifactで連番が変わっても、元のdigestを残したままraw checkpointの値・相関ID確認から補助digestを作るよう修正し、base/headのsmokeで一致を確認した。

## 10. 保存済み結果

### 基準と最終状態

| 項目 | 基準 f6d4736 | 最終状態 |
| --- | ---: | ---: |
| `make check` | 1,039 tests、失敗0、error0、skip1 | 1,060 tests、失敗0、error0、skip1 |
| 全suite所要時間（性能指標にはしない） | 228.187s | 227.916s |
| 外部fileの5表記 | 1拒否・4誤受理 | 5拒否・0受理 |
| 内部alias failure 2表記 | 2件ともVerifiedのまま | 2件ともFailed、source操作後も維持 |
| 不正proof＋終了済み失敗コマンド | 未捕捉RecursionError、保存run 0 | 制御された問題記録、保存run 1、exit/log/JUnit保持 |
| 既存legacy failure＋無関係v2＋NA宣言 | Failed維持、gate拒否 | Failed維持、gate拒否 |
| 有界snapshot検査 | 新形式が存在せず対象外 | 実装36状態、モデル540辺、違反0 |
| demo | 既存の全suiteでpipeline検証 | 実demoを生成しgate exit 0 |

最終sourceは、維持する全`.py/.js/.cjs`を列挙したmanifest digest
`ff042b84378e439bfe90672329884e673957f3c42ac9cf345fb5c0cf4f3d96c7` で固定した。
中心実装 `vrecord.py` のSHA-256は
`6c76187f4da1ccbe7193f4c689435187c7529507272b4abf532f3444749f2b68`。
各fileのhashはarchive内 `source-manifest.json`、基準は `source-manifest-baseline.json` に保存した。
Python3.12.16で125 Python filesの3.9 grammarを受理した。これはPython3.9 runtimeの実行結果とは区別する。

### 処理時間と資源

7回のwall測定の中央値［最小〜最大］。完全captureはJUnit1,000件、64 checkpoints。
二つのcode checkout以外は同じfixture・harness・環境を用い、測定中に他のtests/benchmarksを実行していない。

| 測定対象 | 基準 | 最終 |
| --- | ---: | ---: |
| 異なる内部file 1,000件のpath capture | 0.076ms［0.074〜0.181］ | 54.114ms［53.529〜55.189］ |
| 同じ内部file 1,000回のpath capture | 0.067ms［0.066〜0.089］ | 0.127ms［0.124〜0.411］ |
| 境界対照15 casesのpath capture | 0.291ms［0.275〜0.482］ | 0.790ms［0.771〜1.010］ |
| 完全capture wall | 131.783ms［129.273〜135.167］ | 137.946ms［135.927〜162.452］ |
| 完全capture CPU合計の中央値 | 158.281ms | 167.533ms |
| 完全capture workerのpeak RSS（非trace、process lifetime） | 24,621,056 bytes | 24,965,120 bytes |
| capture中のPython peak allocation（別worker、3標本の最大） | 2,286,523 bytes | 2,290,523 bytes |

完全captureの中央値は **+6.164ms / +4.68%**、非trace worker RSSは **+344,064 bytes** だった。
異なる1,000fileのpath helperは、従来未確認だった内部パスへfilesystem検査を追加したため約54msかかる。
この異なる仕事量を同品質の速度比較とは呼ばない。identity構築自体の中央値は3.818→3.769ms、別測定allocationは142,606 bytesで同じだった。
境界対照のidentity呼出数は新たな拒否によって減るため、その短縮を速度改善に数えない。
いずれも単一host・合成入力の実測であり、母集団の遅延上限や統計的な確信区間ではない。

完全captureの入力設定・harness hashと `verified_result_digest` は両版・全反復で一致した。
digestは `6e45e3517abb4966046e4e6207d9443352767be3f7587780eff9ff5ad5325a98`。
snapshot追加によるartifact inventoryの変更は元の `output_digest` の相違として残した。
wall/CPUの全標本、I/O block数、allocation全3標本、個別source hashはraw JSONへ保存している。

### コード量

| 固定した区分 | 基準の物理行 | 最終の物理行 | 正味増減 |
| --- | ---: | ---: | ---: |
| 本番 | 15,737 | 15,830 | +93 |
| tests | 19,605 | 20,405 | +800 |
| development（benchmark・有界checkerを含む） | 5,090 | 5,549 | +459 |
| 合計 | 40,432 | 41,784 | **+1,352（+3.34%）** |

対象sourceは124→128 files、2,362,832→2,435,532 bytes。削減したという主張はない。
文書・設定・evidence archive内の再現補助scriptは、この事前固定した拡張子別のtracked-file計数の外であり、保守負担がないとは扱わない。

### 証拠の配布

最終統合ログ、基準の失敗ログ、生の測定結果、履歴台帳、生成器のseed、縮小済みJSON、再現script、再構成した中間回帰と修復diff、source manifestをevidence archiveに収録した。
archive内 `REPRODUCE.md` に基準checkout作成、テストのコピー、正確なメソッド指定、benchmarks、コード量再集計の手順がある。
`SHA256SUMS` は各収録fileを検証する。中間の不成功結果は `intermediate` / `before-fix` / `pre-integration` として最終の成功ログから区別した。

[evidence-integrity-20261204-evidence.zip](evidence-integrity-20261204-evidence.zip) は58 files、293,490 bytes。
archive SHA-256:
`a881d9e920edfd52df1085ce75542869c32fa3cb447997a559f4fb619a16367f`。

## 11. CI起動設定の補修

PR作成後、既存のBrowser UI reviewがジョブを1件も生成せず停止した
[実行47146620647](https://github.com/simota/feature-verify/actions/runs/47146620647)を確認した。
同時進行の[PR #83](https://github.com/simota/feature-verify/pull/83)にこの既存設定の修正があったため、
commit `e37c9c2e3ab0497adc376c5355983bd8f3e7e76b` のworkflow変更だけを同じ内容で適用した。
job-level envから利用できない `runner.temp` の参照を除き、先頭のrun stepで
`RUNNER_TEMP` から出力先を作り `GITHUB_ENV` へ設定する。
ブラウザの検査内容、入力、権限、依存、artifact保存は維持する。
PR #83のbudget・proof statementの実装はこのブランチへ取り込んでいない。

この補修はYAMLの正味1行増で、事前固定したPython/JavaScriptのコード量とsource manifestは変わらない。
ローカルで成功した同じ本番コードに対し、最終ブランチのGitHub ActionsでPython 3.9/3.12とブラウザ検査を確認する。
CI実行のURLと結果はPRに紐づく。archiveはローカル検証時の固定済み証拠として保持し、後日のCI結果を実行済みと遡及して書き足さない。
