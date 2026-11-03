# クライアント提出用 検証サマリー 設計

状態: 構築順の手順 1–5 を実装済み（手順 3 の比較・性能表と手順 4 の漏洩検査は 2026-11-03）。漏洩検査は `summary.html` の文字列ではなく、記録のうち summary に載る自由文（feature・statement・画像レベルの観察）を照合し、どの基準のどのフィールドかを違反に名指す。テスト名と RUN-/ART- ID、assessor も照合対象に加えた。

## 目的と範囲

`dashboard.html` は検証者・レビュー者が証拠を掘るためのページで、ローカルパス、
実行コマンド、ログ、テスト名、Run ID、ゲート違反の文言まで載る。クライアントへ
そのまま渡すには内部情報が多く、`evidence/` を相対参照するのでフォルダごとでないと
画像も切れる。そこで同じ記録から、提出用の `summary.html` を毎回あわせて描く。

決定済みの要件（依頼者と合意）:

| 項目 | 決定 |
|---|---|
| 形式 | 単一の自己完結 HTML。代表の before/after 画像を `data:` URI で埋め込み、印刷用 CSS でそのまま PDF 化できる。動画は載せない（キーフレーム画像のみ） |
| 生成 | 毎回。`render.py` が `dashboard.html` と同時に書く。出力セットに加え、SHA-256 スタンプもゲートで検査する |
| 出さない情報 | ローカルパス・実行コマンド・ログ本文、ゲート違反の文言（件数のみ）、assessor（モデル名）、テスト名・Run ID |
| 未完了時 | 生成する。冒頭で「検証未完了」を明示し、未達の基準を先頭に並べる |

含めないもの（この変更の範囲外）: PDF の直接生成（ブラウザ印刷に任せる）、
クライアント向けの文面を記録に新設するフィールド、動画・ナレーションの埋め込み、
ダッシュボード側の表示変更、提出物への電子署名。

## 載せる内容

上から順に（どれもスクリプトなしで読め、1 ページ目で結論が分かる）:

1. **結論** — `conclusion()` と同じ tone（問題あり / 未完了 / 検証済み）。
   ゲート違反があれば tone は最低でも「未完了」で、「機械検査で未解決の指摘が N 件」とだけ書く
2. **概要** — 機能名（`meta.feature`）、対象コミット（`head`/`base` の短縮 SHA）、作成日、
   判定の内訳（Verified / Partial / Unverified / Failed / NotApplicable の件数）
3. **未達の基準** — 実効判定が Verified/NotApplicable でない基準を重い順に。
   ID・要求文（`statement`）・判定・**構造化した理由**（下記）
4. **基準ごとの結果** — 全基準の表。ID・要求文・実効判定・検証の種類ごとの状態
   （単体テスト / E2E / 画面 / 動画 / 出力 / 性能 を 確認済み / 不十分 / 失敗 / 未実施 で）。
   表の下に各状態の意味の凡例（「不十分」はクライアントに自明でないため）
5. **変更前後の比較** — 基準×画像レベルごとに 1 組、before と after の画像を並べ、
   各々の `expected`・`observed`・一致/不一致。選び方はダッシュボードの比較と同じ
   （不一致がある側は不一致を代表にする）
6. **性能**（perf 基準があるときのみ） — 指標ごとの base / head 中央値、変化率、予算、判定
7. **照合情報**（末尾、小さく） — 記録の SHA-256、証拠ファイル数と改変検知数、
   「詳細な証拠はダッシュボードと `verification.json` で確認できる」旨

載せないもの: 実行一覧、ログ、JUnit ケース、証拠一覧、再検証コマンド、
`limitations`/`decisions`/`next_steps` の本文、ゲート違反の本文、レビュー者名。

## 設計判断

### 1. 理由は構造化データから作り、エージェントが書いた補足文は使わない

`verdict_reason()`（`skills/verify-scan/scripts/render.py`）は `evaluate_all` の
レベル注記をつなげるが、その注記は `"{test} failed in RUN-003"` のように
テスト名と Run ID を含む（`skills/verify-scan/scripts/vrecord.py` の各 `return "weak", f"…"`）。
また SKILL.md の Verdict 行は `limitations` の書式を `AC-003 (Partial): …; run: <command>`
と定めており、コマンドが入るのが正常系。どちらも要件「テスト名・Run ID・コマンドを出さない」と衝突する。

そこでサマリーの理由は `result["levels"]` の **(レベル, 状態)** だけから定型文で作る
（例:「E2E テスト: 2 回の安定実行が未達」ではなく「E2E テスト: 不十分」）。
レベルの状態は ok/weak/failed/missing の 4 つで閉じているので（`summary.py` の `STATUSES`）、定型文は ja/en で網羅できる。
use case も構造化データだけを使う（`status` と、その基準を `failed_criteria` に含むか。含めば未完了ではなく失敗と書く）。NotApplicable と「申告がより慎重」の場合は
理由文の代わりに「対象外（合意済み）」「検証者の判断で保留」と出す。
検証の内訳が空の場合、「対象外（合意済み）」と表示するのは実効判定が NotApplicable のときだけ。
それ以外は「必要な検証の種類が未指定」とし、未完成の PLAN を合意済みの除外と扱わない。

不採用: (a) 補足文を正規表現で伏せ字にする — 何が漏れるかを列挙しきれず、伏せ損ねが
静かに提出物へ出る。(b) 記録に `client_note` を新設 — スキーマ・merge 検証・SKILL 手順・
evals まで広がり、「未完了時に何と書くか」をまたエージェントの申告に戻してしまう。
必要になったら別変更で足す。

### 2. それでも表示する自由文と、その漏洩検査

`statement`、`expected`、`observed`、`meta.feature` はクライアントにとって中身そのもの
なので表示する（エスケープのみ、ダッシュボードと同じ）。ここにパスが混ざる可能性は残るため、
ゲートに機械検査を足す: `summary.html` が `meta.repo`、各 run の `cwd`、
各 artifact の `source` の文字列を含んでいたら違反
（「summary.html exposes a local path; reword the criterion text」）。
既知の文字列との照合なので誤検知が少なく、漏れたら提出前に止まる。

### 3. 画像の埋め込みと容量

埋め込むのは比較セクションで選んだ代表画像だけ（基準×レベルごとに before/after 最大 2 枚）。
改変検知された証拠（`broken`）は埋め込まず「証拠が改変されたため表示できません」。
標準ライブラリだけでは縮小できないので、1 枚の上限（定数、既定 2 MiB）を超える画像は
埋め込まず「大きいためダッシュボードで確認」と置く。合計上限は設けない
（代表画像のみで、基準数が上限を決める）。

### 4. ページの安全性

CSP は `default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'none'`。
スクリプトは持たない（フィルタもテーマ切替も不要、印刷前提）。外部参照なし。
ライトテーマ固定、`@media print` で改ページ位置（基準・比較ペアの途中で切らない）を指定。
長い機能名・要求・観察文は枠内で折り返す。画面幅 600px 以下では表を基準・性能指標ごとの
カードにし、各値に元の列見出しを表示する（変更前・変更後の中央値、変化率、許容幅など）。
印刷時は通常の表形式を保つ。
ダッシュボードと同じ `<meta name="verify-scan-source" content="sha256:…">` を持つ。

### 5. コードの置き場所

新モジュール `summary.py`（scripts/ 配下）に `render_summary(out, record, evaluation, broken, gate, digest, lang)`
を置き、`render_locked()` の最後で呼ぶ。`render.py` はすでに 1738 行で、
提出用ページの CSS と文言はダッシュボードと共有しない部分が大半のため分ける。
`render_locked` は `from scenarios import …` を関数内で行う前例があり、
`summary.py` からは `render` の `esc`・`verdict_tally`・`conclusion`・`SEVERITY` を
モジュールレベルで import し、`render.py` 側は関数内 import にして循環を避ける。
評価はロック内で 1 回だけ計算したものを渡す（2 ページが別々の評価から描かれることはない）。

比較の代表選び（`comparison()` 内の `min(shown, key=…)`）は小関数に切り出して両方から使う。
文言は `summary.py` に専用の `TEXT`（ja/en、キー一致をテストで検査）を持つ。

不採用: ダッシュボードの印刷用 CSS で代用 — 内部情報を消すには CSS で隠すことになり、
HTML ソースには残る。別スクリプトで任意実行 — 「毎回生成」の決定と合わない。

## 変更が及ぶ範囲

| ファイル | 変更 |
|---|---|
| `summary.py`（新規） | 上記のページ生成 |
| `skills/verify-scan/scripts/render.py` | 最後に `render_summary` 呼び出し、代表選びの切り出し、標準出力に summary のパスを 1 行 |
| `skills/verify-scan/scripts/contract_check.py` | 出力セットに `summary.html`、`--no-render` で任意扱い、スタンプ検査、漏洩検査 |
| `skills/verify-scan/SKILL.md` | Outputs 行・REPORT 行・Outputs 表に `summary.html`（クライアント提出用、編集禁止） |
| `skills/verify-scan/reference/record-schema.md` | ゲート項目に漏洩検査 |
| `README.md`、`docs/design.md` | スクリプト表と出力物の説明、スタンプ行 |
| テスト | 新規 `test_summary.py`（内部情報が出ないこと、未完了表示、broken 画像、サイズ上限、ja/en キー一致、CSP にスクリプトなし）、`tests/test_hardening.py` などの出力セット期待値を更新 |
| `evals/cases.json` | Outputs の指示が変わるので、それを守る eval ケースを追加・調整 |

## 構築順

1. `summary.py` の最小版（結論・概要・基準表のみ、画像なし）と `render.py` からの呼び出し、
   `contract_check.py` の出力セットとスタンプ。既存テストの出力セット期待値を更新し `make test` を通す
2. 未達の基準と構造化理由、ja/en 文言
3. 変更前後の比較（代表選びの切り出し、`data:` 埋め込み、サイズ上限、broken 表示）と性能表
4. 漏洩検査をゲートに追加
5. SKILL.md / reference / README / design.md / evals を更新し `make check`

## 前提が崩れる条件

- **この設計が誤りになるのは**、クライアントが未達の理由を具体的に（どのテストが、なぜ）
  知る必要がある場合。そのときは判断 1 の不採用案 (b) `client_note` が必要になる。
  最初の実提出の前に、提出先に「理由は種類別の定型文で足りるか」を確認するのが最も安い検証
- 代表画像が 2 MiB を超えるのが常態なら（高解像度の全画面キャプチャなど）、
  サマリーの比較がほぼ空になる。手元の過去の出力ディレクトリで画像サイズの分布を見て上限を決める
