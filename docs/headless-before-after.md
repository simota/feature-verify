# 画面のない機能の before / after と性能 — 設計

状態: 実装済み。対象は API・バッチ・CLI など画面を持たない機能。手順は `skills/verify-scan/reference/perf.md`。

## 決定事項（依頼者確認済み）

| 論点 | 決定 |
|---|---|
| 画面証拠 | スクリーンショットと動画の必須は**維持**する。画面のない機能でも、ターミナルや API クライアントの画面、バッチ実行の画面録画を before / after で残す（既存の手動キャプチャの仕組みで足りる） |
| 追加する証拠 | 機能が**出力したもの**の before / after（新レベル `output`）と、**性能**の before / after（新レベル `perf`） |
| 性能の判定 | base 比の劣化許容幅で判定し、仕様に上限値があれば絶対値でも判定する |
| 計測項目 | 経過時間・CPU 時間・ピークメモリは記録器が自分で計る。件数などのスループットは、コマンドが書き出す指標 JSON から取り込む |

## 既存の形に合わせる点

- before = `meta.base`、after = `meta.head`。`STATES` と `state: "before"` をそのまま使う（`skills/verify-scan/scripts/vrecord.py`）
- 実行はすべて `run_capture.py` 経由で、記録はスクリプトだけが書く。エージェントが数値を打ち込むことはない
- 期待値（`expected`）と同様に、性能予算（`budget`）は PLAN で、最初の計測より前にマージし、以後は変更しない
- 判定は `vrecord.evaluate_all` が計算し、`contract_check.py` と `render.py` が同じ結果を使う

## レベル `output` — 出力の before / after

画面の代わりに「何が出力されたか」を観察する。仕組みは `visual` と同じ（期待値を先に書き、レビューした観察を before / after の両方で引用する）。

- **収集**: `run_capture.py --level output --label head|base --output PATH ... -- COMMAND`
  - `PATH` はコマンドが書くファイル（API レスポンス JSON、バッチの出力 CSV、DB ダンプなど）。JUnit と同じ鮮度確認（開始後に書かれ、実行前と内容が違うこと）を通ったものを、新しい種類 `output` の証拠として登録する
  - CLI の標準出力が成果物そのものなら、その実行のログを引用してよい
  - `output` レベルの実行には `--junit` を要求しない。base ラベルでも「失敗すること」を要求しない（反証用の実行ではないため）。base 側は `meta.base` のワークツリーで同じコマンドを流す
- **観察**: `{"artifact": "ART-020", "level": "output", "state": "before", "expected": "…", "observed": "…", "matches": true}`。期待値のキーは `output` と `before:output`
- **判定**: 観察が `ok` になる条件は `visual` と同じ。証拠が引用元のコミットのクリーンな実行から出ていること、before / after がそろっていること
- **ダッシュボード**: 既存の比較ブロックで、画像の代わりにテキストを左右に並べる。差分は行単位（`difflib`）で、削除行は before 側、追加行は after 側に色を付ける。JSON は表示用にキーを整列して整形する（ハッシュは元のバイト列のまま）。長い出力は先頭 N 行で切り、全文へのリンクを付ける

## レベル `perf` — 処理時間と性能

### 計測

`run_capture.py --level perf --label head|base --repeat N [--warmup K] [--metrics PATH] -- COMMAND`

- 1 回の起動で、ウォームアップ K 回のあとに N 回実行する。1 回ごとに次を記録する
  - `wall_s`: 単調時計で計った経過時間
  - `cpu_s`: `os.wait4` が返す rusage の user + sys（子孫プロセスを含む）
  - `peak_rss_bytes`: 同じ rusage の `ru_maxrss` を単位補正したもの（Linux は KB、macOS は B）
  - `recorder_rss_bytes`（Linux のみ）: コマンドを起動する直前の記録側プロセスの常駐メモリ。fork された子は親のページを引き継ぐため `ru_maxrss` はこの値を下回らない。`peak_rss_bytes` がこれ以下のサンプルは記録側を測っただけなので値なし（`weak`）として扱う
  - `metrics`: `--metrics PATH` を指定した場合、その回にコマンドが新しく書いた JSON オブジェクトの数値（例 `{"rows": 1000000}`）
- 1 回でも終了コードが 0 以外なら、その実行は性能証拠にならない（exit 3、`UNUSABLE`）
- 実行には環境情報 `host`（ホスト名、OS、アーキテクチャ、CPU 数、Python のバージョン）を記録する。head と base で一致しなければ比較しない
- head と base を交互に流すこと（base → head → base → head）を手順として推奨する。同じラベルの複数の実行はサンプルをまとめて扱う

### 予算（PLAN でマージ、以後変更不可）

```json
{"id": "AC-004", "levels": ["unit", "perf"],
 "budget": {"wall_s": {"max_regression": 0.10, "limit": 30},
            "rows_per_s": {"direction": "higher", "max_regression": 0.05, "derive": "rows / wall_s"}},
 "checks": [{"run": "RUN-007", "level": "perf"}]}
```

- 組み込み指標（`wall_s`、`cpu_s`、`peak_rss_bytes`）は値が小さいほど良い。独自指標は `direction` で向きを宣言する
- `max_regression` は base の中央値に対する許容劣化率、`limit` は絶対値の限度（任意。値が大きいほど良い指標では下限になる）
- `record.py merge` は、perf の実行が 1 件でも記録された後の `budget` の追加・変更を拒否する（`expected` を画像より先に固定するのと同じ理由）

### 判定（基準 × 指標ごと、すべてが `ok` のときだけレベルが `ok`）

1. 引用した head の実行と、**同じ argv・同じ相対作業ディレクトリ**の使える base の実行がある。なければ `missing`
2. 各ラベルのサンプル数が 5 以上で、`host` が一致する。満たさなければ `weak`
3. 絶対値: `limit` があれば、head の**最悪のサンプル**が限度を超えたら `failed`（中央値ではなく最悪値で比べ、慎重側に倒す）
4. 雑音を超える劣化: 劣化率が `max_regression` と base の相対 IQR（四分位範囲 ÷ 中央値）の和を超えたら、ばらつきでは説明できないので `failed`
5. 雑音の検査: base の相対 IQR が `max_regression` を超えるなら、予算を判別できないので `weak`（理由に実測のばらつきを出し、`--repeat` を増やすか計測環境を静かにするよう示す）
6. 劣化: head の中央値が base の中央値 ×（1 + `max_regression`）を超えたら `failed`。向きが `higher` の指標は逆向きで比べる
7. それ以外は `ok`。理由には `base 中央値 → head 中央値（Δ%）` を書く

perf には反証（`proof`）の概念を持ち込まない。base との比較そのものが before / after になっているため。perf だけの基準も「unit か e2e が必要」という規則の例外にはせず、`unit` / `e2e` / `perf` のどれか 1 つを要件とする。

### ダッシュボード

- 基準ごとの「性能」表: 指標 | base 中央値 | head 中央値 | 変化率 | 予算 | 状態
- サンプルの分布は、指標ごとに base と head の点列を並べたインライン SVG で示す（スクリプト不要。CSP の変更もいらない）
- 冒頭の「変更前後の比較」に、perf の組を数値カードとして加える（左に base、右に head、中央に Δ%）

## ゲート（`contract_check.py`）に足すもの

- `output` を要件とする基準: レビューした before と after の `output` 観察がない → 違反
- unit / e2e の before 結果と `proof` の要求は、unit / e2e を要件とする基準だけに適用する（perf は base との比較そのものが before）
- `perf` を要件とする基準: 予算が宣言されていない、または比較できる base の実行がない → 違反
- スクリーンショットと動画の全体必須は**変更しない**

## 含めないもの

- 負荷試験（同時実行数・QPS）、プロファイリング、フレームグラフ
- 本番やステージングの監視データとの比較（実行は従来どおりローカルか使い捨て環境だけ）
- API サーバーや DB の起動・停止の管理（コマンド側か依頼者の責任。既存の切り離しプロセスの規則に従う）
- 出力に含まれるタイムスタンプや ID の自動マスク（観察者が判断する。必要になったら追加）
- 異なるマシン間の性能比較、中央値と IQR を超える統計検定

## 前提と、この設計が誤りになる条件

- **前提**: `os.wait4` の rusage で、1 回の実行ごとの CPU 時間とピークメモリが孫プロセスまで含めて取れる。macOS では実測で確認した（孫プロセスが 200MB を確保したとき `ru_maxrss` は 217MB）。Linux は `tests/test_probes.py` の孫プロセスのテストが CI（ubuntu）で確かめる
- `ru_maxrss` は「いちばん大きかった単一プロセスのピーク」であり、並行するプロセスの合計ではない。複数プロセスで処理するバッチのメモリは過小評価になる。ダッシュボードの表示名もそれに合わせる
- **誤りになる条件**: 同じマシンで base と head を交互に 5 回以上流しても相対 IQR が典型的な予算（10%）を超えるなら、この判定方式は大半を `weak` にしてしまい役に立たない。最初の実装の段階で、実リポジトリのバッチ 1 本で測って確かめる

## 実装順

1. **perf**（先に出す。出力より仕組みの変更が大きいため）
   1. `run_capture.py` に `--level perf`、`--repeat`、`--warmup`、`--metrics` を追加し、サンプルと `host` を記録する。Linux の rusage を CI で確認するテストを最初に書く
   2. `validation.py` と `record.py` に `budget` を追加する（スキーマ、変更不可、計測後のマージ拒否）
   3. `vrecord.py` の評価とゲート
   4. ダッシュボード（表、SVG、比較カード）
   5. SKILL.md の実行規約と、新しい参照文書 reference/perf.md。evals のケース
2. **output**
   1. `run_capture.py` に `--level output` と `--output` を追加する。証拠の種類 `output` を追加する
   2. 観察の評価（`visual` の規則を流用）とゲート
   3. ダッシュボードのテキスト差分
   4. visual-evidence.md と record-schema.md に追記し、evals のケースを追加する

最初に着手する一歩: perf の 1-1 のうち、Linux と macOS で rusage を確かめるテストと、`--repeat` によるサンプルの記録だけを実装する。
