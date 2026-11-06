# パフォーマンス最適化・検証記録（2026-11-06）

対象は `simota/verify-scan`、変更前の基準 commit は
`c77ee69e431ee540e6d453e26ffbfc88ccccd2d9` です。
**採用した本体の変更は1件です。** unit/e2e capture が、テストコマンドの終了を
`Popen.wait(timeout)` のポーリング（sleep が 0.5 ms から 50 ms まで倍々に伸びる）ではなく、
Linux の pidfd を `poll(2)` で待ち、終了の瞬間に検知するようにしました。
タイムアウト・終了コード・プロセスグループの停止・ロックの扱いは変えていません。

## A. 最適化サマリー

### 調査した範囲とボトルネック

scripts/demo.py（`make demo` と同じ一連の capture → merge → render → gate）を cProfile で測りました。
全体 1.37 秒のうち、git などの子プロセス 224 回が 0.71 秒（うち `select.poll` 待ち 0.47 秒）、
`run_capture.execute` 4 回の待ちが 0.127 秒で、その全てが `subprocess._wait` 内の `time.sleep` 20 回でした。
テストコマンドの実行時間とは別に、終了の検知が最大 50 ms 遅れる構造です。
render は 0.039 秒、validate_record は 0.033 秒で、今回の入力では支配的ではありません。

| 候補 | 判断 |
|---|---|
| execute の終了待ち（ポーリング） | **採用。** pidfd + poll で終了の瞬間に戻る。下記の測定で wall は全分位で短縮、CPU・メモリは同等以下。 |
| 同じ待ちをスレッドの `Popen.wait()` で行う案 | **不採用。** wall は同様に短縮したが、recorder CPU が 1 呼出しあたり約 0.3 ms、peak RSS が約 250 KB 増えた。 |
| `git_env` の環境変数走査（git 呼出しごと） | **不採用。** 1 回 15〜63 µs で、git 子プロセス 1 回（約 2〜3 ms）の 3% 未満。結果を保持すると `os.environ` の変更が届かなくなる。 |
| `dirty_reason` / `tracked_diff` の git 呼出し統合 | **保留。** 実行前後の観測時点を変えるため、証拠の鮮度・TOCTOU の保証に影響し得る。 |
| `subprocess.run(timeout=...)`（ffmpeg・ps など） | 変更なし。パイプが閉じた後の wait だけがポーリングで、遅れは 1 ms 程度。 |
| 前回までの記録（`docs/performance-20261104.md`、`docs/performance-20261105.md`）の候補 | 再計上せず、今回は再検討していない。 |

### 採用した変更

`skills/verify-scan/scripts/run_capture.py` に `wait_bounded` を追加し、`execute` の usage なしの経路（unit/e2e/output）から呼びます。

- `os.pidfd_open` がある（Linux 5.3 以降、Python 3.9 以降）とき、子の pidfd を `select.poll` で `ceil(timeout × 1000)` ms まで待ちます。
  子はまだ reap されていないため PID は再利用されません。読める状態になれば `process.wait(timeout=残り時間)` で即座に回収します。
- `pidfd_open` が無い・失敗する（macOS、古いカーネル、seccomp）場合、または timeout が `None`・負・NaN・無限大・約 24.8 日超
  （`poll(2)` の C int ミリ秒に収まらない）の場合は、従来どおり `Popen.wait(timeout)` を使います。
- perf run の経路（`wait_with_usage`、`os.wait4` のスレッド）は変更していません。

## B. 変更ファイル

| ファイル | 内容・目的 | 互換性 | 検証 |
|---|---|---|---|
| `skills/verify-scan/scripts/run_capture.py` | 上記 `wait_bounded` と `POLL_LIMIT_S` | 戻り値 `(exit code, False)` / `(None, True)`、timeout の下限、停止処理は同じ | 全テスト、3.9/3.13、下記ベンチマーク |
| `tests/test_capture_wait.py` | 回帰 6 件：終了コード（0・3・SIGTERM）、timeout の境界、終了済み子と timeout 0、pidfd 不可時（ENOSYS・EPERM）、poll が受けない timeout の fallback | テストのみ | 追加分も含め全件成功 |
| scripts/benchmark_wait.py | execute の終了検知の wall・P50/P95/P99・recorder CPU・peak RSS | 通常経路に処理を追加しない | base/新の両方で実行 |
| `README.md` | benchmark_wait の使い方と待ちの仕組み | 文書のみ | doc 参照チェック成功 |

## C. 性能比較

同一マシン（Linux 6.18、Python 3.13.18）で、基準 commit の worktree と変更後を交互に実行しました。
OS のファイルキャッシュは消していません。bootstrap は 5,000 回の再抽出です。

### capture 全体（scripts/benchmark_capture.py、1,000 case・64 checkpoint、ABBA 6 ブロック × 15 標本 = 各 180 標本）

出力 digest は両者とも `e631f038…b7b0a` で一致しました。

| 指標 | 変更前 | 変更後 | 比 | 95% 区間 | 判定 |
|---|---|---|---|---|---|
| wall 平均 | 245.8 ms | 226.4 ms | 0.921 | 0.895–0.947 | 改善 |
| wall P50 | 250.7 ms | 230.8 ms | 0.920 | 0.902–0.939 | 改善 |
| wall P95 | 295.8 ms | 275.3 ms | 0.931 | 0.881–0.996 | 改善 |
| wall P99 | 309.5 ms | 296.5 ms | 0.958 | 0.873–0.998 | 改善 |
| スループット（1/wall 平均） | 4.07 /s | 4.42 /s | 1.086 | — | 改善 |
| recorder CPU 平均 | 132.1 ms | 130.1 ms | 0.985 | 0.943–1.031 | 同等 |
| recorder CPU P95 | 173.0 ms | 174.2 ms | 1.007 | 0.922–1.104 | 同等（区間が1をまたぐ） |
| recorder CPU P99 | 179.8 ms | 198.6 ms | 1.105 | 0.911–1.147 | 未確定（区間が1をまたぐ。下の単独測定を参照） |
| 子プロセス CPU 平均 | 72.7 ms | 71.5 ms | 0.983 | 0.965–1.001 | 同等 |
| peak RSS（tracemalloc なし、12 回の平均） | 29.05 MiB | 28.99 MiB | — | — | 同等 |
| 書込みブロック平均 | 2,709 | 2,650 | — | — | 同等 |

capture 全体の CPU はブロック間の揺れが大きく（ブロックごとの比 0.69〜1.39）、尾部の比は確定できません。
変更した待ちの部分以外は同一コードなので、待ちの CPU を単独で測りました。

### 終了待ちの単独測定（各 1,200 標本、base/new/new/base の順）

| コマンド | 指標 | 変更前 | 変更後 | 判定 |
|---|---|---|---|---|
| `true` | 待ちの CPU 平均 / P99 | 42.9 / 98.2 µs | 22.7 / 68.8 µs | 改善 |
| `true` | 待ちの wall 平均 / P99 | 1.11 / 1.20 ms | 0.66 / 0.94 ms | 改善 |
| `sleep 0.03` | 待ちの CPU 平均 / P99 | 183.4 / 335.2 µs | 108.9 / 188.1 µs | 改善 |
| `sleep 0.03` | 待ちの wall 平均 / P99 | 32.19 / 63.60 ms | 31.18 / 32.13 ms | 改善 |

### scripts/benchmark_wait.py（各 50 標本 × 4 回、平均の範囲）

| ワークロード | wall 平均 変更前 → 後 | recorder CPU 平均 変更前 → 後 |
|---|---|---|
| `python -c pass` | 17.3–19.6 → 12.3–13.4 ms | 1.02–1.32 → 0.92–1.21 ms |
| `sleep 0.2` | 216.9–217.2 → 203.7–204.1 ms | 1.86–2.04 → 1.50–1.71 ms |
| shell + 背景の子 | 66.3–66.6 → 54.6–55.6 ms | 1.62–1.77 → 1.36–1.67 ms |
| timeout 0.3 s | 302.9–303.7 → 303.1–303.7 ms | — |

### `make demo` 相当（20 回ずつ、5 回交互）

| 指標 | 変更前 | 変更後 | 判定 |
|---|---|---|---|
| wall 平均 / P95 | 0.960 / 1.027 s | 0.932 / 0.986 s | 改善 |
| CPU 平均（子プロセス合計） | 0.804 s | 0.816 s | 同等（+1.5%、標本間の揺れの範囲） |
| peak RSS（ru_maxrss） | 32,756–32,860 KB | 32,716–32,808 KB | 同等 |
| gate | contract ok | contract ok | 同一 |

### メモリについての注記

`os.pidfd_open` を初めて呼ぶと、ru_maxrss が一度だけ約 180 KB 増えます。
`/proc/self/smaps` で見ると、増えたのは Python 実行ファイル自身のコードページ（file-backed、
ページキャッシュと共有されるクリーンページ）で、`RssAnon` は変わりません（+4 KB 以内）。
2 回目以降は増えません。capture 全体と demo の peak RSS は上表のとおり同等です。

測定の途中、作業ツリーに `__pycache__` が残っていた回があり、その回の capture・demo の結果は破棄して取り直しました。上表は取り直した値です。

## D. 品質保証

| 項目 | 結果 |
|---|---|
| 変更前 `make check`（Python 3.13） | 925 件 OK（skip 1）、doc/frontmatter チェック成功、284 秒 |
| 変更後 `make check`（Python 3.13） | 931 件 OK（skip 1）、doc/frontmatter チェック成功 |
| 変更後 `make check`（Python 3.9.25） | 931 件 OK（skip 1）、doc/frontmatter チェック成功 |
| 型チェック・Lint | リポジトリに設定なし（未実施）。3.9 文法での AST 解析は成功 |
| 互換性 | `execute` の戻り値・timeout の下限・停止処理・ロックへの PID 記録は同じ。macOS は従来の経路のまま |

テストスイート全体の時間は変わりませんでした（capture の待ちがスイート時間の主因ではないため）。

## E. 残存リスク・未検証

- macOS では pidfd が無く、従来の `Popen.wait(timeout)` を使います。kqueue（`KQ_FILTER_PROC`）で同じ改善ができますが、検証環境が無いため実装していません。
- 測定は 1 台の Linux VM のみです。他のカーネル・コンテナ（seccomp で pidfd が拒否される環境）では fallback に入り、従来と同じ動作になります（テストで ENOSYS・EPERM を確認）。
- capture 全体の recorder CPU の P99 は区間が 1 をまたぎ、確定していません。変更した待ち単独では P99 も下がっています。
- git 呼出しの統合など、証拠の観測時点を変える候補は検証範囲を超えるため保留しています。
