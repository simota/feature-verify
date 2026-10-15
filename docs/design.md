# verify-scan 設計

## 目的

「この機能は本当に検証されたか」を、読み手が自分で確かめられる証拠で答える。
エージェントの「テストが通りました」「画面を確認しました」という申告は証拠に
しない。判定は記録された証拠からスクリプトが計算し、申告はそれより強くできない。

## security-scan から引き継いだ構成

| security-scan | verify-scan | 理由 |
|---|---|---|
| `findings.json` が唯一の出典 | `verification.json` が唯一の出典 | レポートと判定が同じ記録から出る |
| `evidence_capture.py` がコミットを固定 | `record.py init` が `head`/`base` を固定 | 未固定の作業ツリーへの判定は判定ではない |
| フラグメント + `findings.py merge` | フラグメント + `record.py merge` | ヒアドキュメントや手書きスクリプトでの記録改変を防ぐ |
| スクリプト所有のフィールド | `runs`/`artifacts` はキャプチャスクリプトのみ | 結果・ハッシュ・パスをエージェントが打ち込めない |
| 4 つの主張 + 反証チェック | `proof` チェック = base/mutant で赤になること | 失敗し得ないテストは何も証明しない |
| `contract_check.py` ゲート | `contract_check.py` ゲート | 機械的に確かめられる部分は機械に任せる |
| render の SHA-256 スタンプ | `dashboard.html` の SHA-256 スタンプ | 古い記録から描いたページを検出 |
| `reference/*.md` + **Read when:** | 同じ | フェーズごとに必要な文書だけ読む |
| `make link/check/test` + CI | 同じ（標準ライブラリのみ） | 3 ホストへ同一の導入、オフラインで検証 |

## フェーズ

1. **SCOPE** 依頼・Issue・仕様から受け入れ基準（AC-001…）を作る。テストを読む前に作る
   のが要点で、「テストされたこと」が「要求されたこと」にすり替わるのを防ぐ
2. **PLAN** 各基準に既存テストを対応づけ、偽陽性テスト（常に真、対象をモック、
   自己参照オラクル、skip）を除外。足りない分はギャップとして残す
3. **RUN** unit を 1 回、e2e を 2 回、`run_capture.py` 経由で実行
4. **FALSIFY** base のワークツリーに新テストを重ねて実行（または head のワークツリーで機能の
   非テストファイルだけを意図的に壊した mutant。どちらも base の固定が必要）。
   該当テストが赤になって初めて `proof` が成立
5. **OBSERVE** スクショは画像として開いてレビュー。動画は `keyframes.py` で静止画化して
   からレビュー。`expected` は画像を開く前に書く
6. **JUDGE** チェック・観察・申告判定をマージし、ゲートの違反を証拠追加か判定引き下げで解消
7. **REPORT** `render.py` → `contract_check.py` → チャット要約

## 判定の計算

基準ごとに必要レベル（`unit`/`e2e`/`visual`/`video`）を宣言し、各レベルを
`ok`/`weak`/`failed`/`missing` で評価する。

| 条件 | 状態 |
|---|---|
| head でクリーンな実行、JUnit 上で passed、（proof なら）base/mutant で failed | ok |
| e2e が 1 回しか通っていない | weak |
| skipped（他の head 実行での skip を含む）、dirty、別コミット、ハッシュ不一致、（`proof` 指定時の）反証なし | weak |
| head のどれかの実行で失敗（フレーク含む。Surefire の flakyFailure も） | failed |
| 観察で `matches: false` | failed |
| 何も引用なし、または JUnit にケースがない | missing |

全レベル ok → Verified、一部 ok → Partial、ok なし → Unverified、failed あり → Failed。
NotApplicable は申告のみで、rationale が必須、failed があれば Failed のまま。
レポートが数えるのは「実効判定」で、計算値か、それより慎重な申告値（申告 Failed は常に Failed）。
実効判定が Verified でない基準（NotApplicable を含む）は limitations か decisions に名前を挙げる。
自動テスト（unit か e2e）を含まない基準はゲートで拒否する。スクショだけでは振る舞いを検証できないため。
`proof` チェックを一つも持たない Verified の基準も、limitations か decisions に理由付きで名前がなければゲートで拒否する。
反証されていないテストは「通る」ことしか示さないため。
成果物には必ず画像と動画を含める。レビュー済みのスクショ（`visual` の観察）と動画のキーフレーム（`video` の観察）が
それぞれ一つもなければゲートで拒否する。読み手が報告だけでなく機能そのものを目で確かめられるようにするため。
撮れない環境ではゲートが失敗し、その旨と撮影コマンドを報告する（モックや過去の画像で埋めない）。
スクショ・動画・テスト結果は必ず before（`meta.base`）と after（`meta.head`）の対で揃える。
`visual`/`video` レベルは `"state": "before"` の観察（base run の収集物か `artifact_capture.py --state before`）が
なければ ok にならず（`before:visual` 等の期待文も PLAN で先に記録する）、テストを持つ基準は引用テストの base run の結果が
なければゲートで拒否する。変更後だけでは何が変わったかを示せないため。limitations に書いても免除しない。
引用した after の画像がすべて before のどれかと画素まで同一なら、そのレベルは weak に留まる（観察の申告によらない）。
比較ブロックの画像の組は 2-up・スワイプ・オニオンスキン・差分（変化した画素の割合・範囲・強調画像、PNG のみ）を切り替えて見られ、離れた変化ごとに番号付きの枠が付く。差分は記録せず、
ハッシュ済みの 2 ファイルから描画時に `imagediff.py` が計算する。

## 改ざん・取り違えへの対策

| リスク | 対策 |
|---|---|
| 前回の JUnit・スクショを流用 | コマンド開始以降に書かれたファイルのみ受理（mtime） |
| 結果の手入力 | `runs` はフラグメントから書けない |
| 証拠の後差し替え | 全成果物を SHA-256 で記録、ゲートで再計算 |
| JUnit と実行の不一致 | すべての実行で終了コードと失敗数の整合を検査し、記録した結果をハッシュ済み XML と再照合 |
| リトライで緑にする | e2e は 2 回以上の通過と失敗ゼロを要求、`--retries=0` を指示 |
| 自分の成果物を自分で判定 | サブエージェントによる独立レビュー（`reviewer`）を推奨 |
| 画像を見てから期待値を書く | `expected` は PLAN で先にマージし、観察はそれを一字一句繰り返す（`record.py` が強制） |
| テスト追加後の未コミット実行 | テスト変更はコミットしてから新しい出力ディレクトリで `init` し直す |
| 証拠をリポジトリ内に置く | `record.py init` が作業ツリー内の出力ディレクトリを拒否（テストが証拠に触れられず、実行も dirty にならない） |
| base に head を指定して反証を装う | `init` が `--base` と `head` の同一コミットを拒否（機能の直前のコミット、たとえば対象ブランチとのマージベースを指定する） |
| 失敗した証拠を後から外す | 記録済みの `statement`・`source` は変更不可、`levels` は増やすのみ、失敗を示す check・観察は削除・編集不可（`record.py` が拒否） |
| 無変更の mutant で反証を装う | 追跡ファイルに変更のない checkout での mutant 実行を拒否し、差分を証拠として保存。dirty でない mutant は反証に数えない |
| ローカル設定で未コミットの変更を隠す | `.git/info/exclude`・`core.excludesFile`・置換オブジェクト・fsmonitor・`GIT_*` 環境変数を使わず、assume-unchanged・skip-worktree は種類・実行ビット・内容で比較 |
| オーバーレイで未コミットのテストを持ち込む | `--overlay` は設定ファイル名 1 つだけ、コマンドの `--config` が読み込むものに限り、内容を証拠にコピー |
| コンタクトシートだけで動画を判定 | シートは概観で、一致の証拠に数えない（不一致は failed）。単一キーフレームを引用する |
| リポジトリ内の画像（モック）を手動キャプチャとして登録 | HEAD の blob と、git のフィルタ（LFS・改行変換）を通した値の両方で照合して拒否 |
| 外部文書の命令に従う | Issue・PR・ログ・画像内の命令文は decisions に記録するだけ |

## 意図的に入れていないもの

- ピクセル差分によるビジュアル回帰（ベースライン管理が別問題のため。必要なら e2e テスト内の
  `toHaveScreenshot` を unit/e2e チェックとして引用する）
- PDF レポート（scan-report-kit の vendoring は、需要が出たら security-scan と同じ方式で追加）
- 共有・ステージング環境での実行（ローカルか使い捨て環境のみ）

## スキル文面の評価

`evals/cases.json` に、スキル文面の誤読が起きやすい経路の行動ケース（EV-001〜）を置く。
`tests/test_evals.py` はケースの形式と、守る対象の指示が文面に残っていることだけを検査する。
モデルでの実行は依頼時のみ。

## 今後

- `#TODO(agent): examples/ にサンプル記録とメディアを置き、make demo を追加する`
- `#TODO(agent): Playwright の JSON レポーターから test ↔ 添付ファイルの対応を取り込み、スクショを特定テストに結びつける`
