"""Post-lock publication only. Does not import or execute a subject."""
from __future__ import annotations
import collections
import csv
import datetime
import hashlib
import json
import lzma
import os
from pathlib import Path
import shutil
import statistics
import tarfile

ROOT = Path(__file__).resolve().parent
DEST = ROOT.parent / "feature-verify/evals/reliability/final-workflow-regression"
NAMES = {
    "W01": "英語の既存recordへ履歴を保った追記",
    "W02": "日本語・空白を含むパス・証拠の任意関連情報",
    "W03": "失敗した前回レポートから新規作成しdigestを固定",
    "W04": "dry-run、適用、同じ追記の再適用",
    "W05": "正常フィールドと不正フィールドが混在するfragment",
    "W06": "重複JSONキーの保存済みrecordを拒否し復旧",
    "W07": "非有限数・float範囲外の巨大整数を拒否し復旧",
    "W08": "壊れたenvironmentを拒否し、削除済み一時パスを含む正常値へ復旧",
    "W09": "artifact関連情報と画像寸法の段階的な修復",
    "W10": "文字列booleanの観察を拒否し、型の正しい未取得証拠を保存",
    "W11": "fragmentからのrun注入を拒否し通常captureへ復旧",
    "W12": "期待値の変更・level縮小を拒否し、追加だけを受理",
    "W13": "利用するlog保存先の障害を起動前に拒否して修復",
    "W14": "既存失敗を保持し、JUnit保存先障害から復旧",
    "W15": "複数のoutputファイルの保存先障害から復旧",
    "W16": "未使用保存先を残したunit実行と、後で利用する保存先の修復",
    "W17": "画像・動画の両保存先を段階的に修復して収集",
    "W18": "中断時に残ったartifact名と競合しても元証拠を保全",
    "W19": "JUnit欠損の利用不能runを後続成功でも保持",
    "W20": "任意の.progressがファイルでも正常captureを保存",
    "W21": "progress.htmlの保存先障害を越えて保存・capture・render",
    "W22": "破損した残留診断とreader操作・新規captureの共存",
    "W23": "競合する2件の追記を排他・atomic保存",
    "W24": "contract okかつUnverifiedと、証拠を宣言したVerifiedを区別",
}
MAPPING = {
    "A": {"role": "candidate_final_B3", "label_ja": "改訂最終候補B3",
          "subject_path": "/workspace/scratch/74ef6df24410/final-subjects/slate-3d09",
          "package_sha256_supplied_by_parent": "a86f115b8931cc0d1cb6b18fb7f8025c29cc6362ab448d865854ab42f90dfaf4"},
    "B": {"role": "upstream_baseline_A", "label_ja": "upstream基準A",
          "subject_path": "/workspace/scratch/74ef6df24410/qualification2-subjects/quartz-724c",
          "package_sha256_supplied_by_parent": "200f0d6efe628c73758227012a65b83fcb7358b7188b22e0836c71cf5b339afb"},
}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def write_csv(path, rows, fields=None, compressed=False):
    fields = fields or list(rows[0])
    opener = lzma.open if compressed else open
    with opener(path, "wt", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def median_range(values):
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def build_report(frozen, score_lock, summary, calibration, per_case, time_rows, differing_calls, trial_rows, command_rows, exceeded):
    candidate = summary["conditions"]["A"]
    baseline = summary["conditions"]["B"]
    result_lines = []
    for condition, title in (("A", "最終候補B3"), ("B", "upstream基準A")):
        values = summary["conditions"][condition]
        repetitions = [values["repetitions"][str(i)] for i in (1, 2, 3)]
        scores = [r["mean_score"] for r in repetitions]
        cells = " | ".join(f"{r['passes']}/24・{r['mean_score']:.1f}点" for r in repetitions)
        result_lines.append(f"| {title} | {condition} | {cells} | {statistics.median(scores):.1f} [{min(scores):.1f}, {max(scores):.1f}] | {values['passes']}/{values['trials']} |")
    results_table = "\n".join(result_lines)
    case_table = "\n".join(f"| {r['case']} | {r['operation_ja']} | {r['candidate_passes']}/3 | {r['baseline_passes']}/3 |" for r in per_case)
    time_table = "\n".join(f"| {r['case']} | {r['baseline_median_s']:.3f} [{r['baseline_min_s']:.3f}, {r['baseline_max_s']:.3f}] | "
        f"{r['candidate_median_s']:.3f} [{r['candidate_min_s']:.3f}, {r['candidate_max_s']:.3f}] | {r['baseline_cli_calls']} | "
        f"{r['threshold_s']:.3f} | {'あり' if r['candidate_median_exceeds_threshold'] else 'なし'} |" for r in time_rows)
    differences = ", ".join(r["case"] for r in per_case if r["candidate_passes"] != r["baseline_passes"]) or "なし"
    differing_text = "; ".join(f"{row['case']}: 候補{row['candidate']}、基準{row['baseline']}" for row in differing_calls) or "なし"
    pre = json.loads((ROOT / "condition-provenance.json").read_text())
    gate = pre["quality_gate_supplied_by_parent"]
    retries = sum(max(0, len(j["attempts"]) - 1) for j in summary["jobs"])
    harness_errors = sum(any(a["harness_start_error"] for a in j["attempts"]) for j in summary["jobs"])
    timeouts = sum(row["timed_out"] for row in trial_rows)
    return f"""# B3最終package・既知操作列回帰

**これは既存24操作列の既知回帰です。未見評価やblind評価ではありません。** B2で事前に固定した入力生成・採点器・順序・予算をbyte不変で引き継ぎ、品質ゲート修正後の実際の最終候補B3と基準を各3回、計144試行で新たに実行しました。旧B2の結果をB3の実測として再利用していません。

今回の固定採点は、候補 **{candidate['mean_score']:.1f}点・{candidate['passes']}/{candidate['trials']}合格**、基準 **{baseline['mean_score']:.1f}点・{baseline['passes']}/{baseline['trials']}合格** です。差は{candidate['mean_score']-baseline['mean_score']:.1f}ポイントです。[全試行](trials.csv)、[ケース別中央値と範囲](cases.csv)、[固定結果](score-lock.json)に記録しました。

## 版・実行順・来歴

[最終統合の登録文書](specification-snapshot/integration-registration.md)に基づく既定の1ブロックです。親から、B2のprogress.pyの2つのタプルを、同じ値・順序の既存RUN_LABELS/RUN_LEVELS参照に置換したB3であること、正規化AST一致とvrecord.py同一bytesを確認したことが伝えられています。評価担当者自身が対象ソースを読んで行った検証ではありません。

比較前の全体品質ゲートは、親提供記録で`make check` **{gate['tests']}件、{gate['elapsed_s']:.3f}秒、fail {gate['failures']}、skip {gate['skipped']}**でした。ゲート通過後にB3の対象パスと開始指示を受け、今回の比較を実行しています。[条件provenance](condition-provenance.json)と[開始前準備](regression-preparation.json)を参照してください。

| 順序スロット | 実際の対象 | 親提供package manifest SHA-256 |
|---|---|---|
| A | 最終候補B3 | `{MAPPING['A']['package_sha256_supplied_by_parent']}` |
| B | upstream基準A | `{MAPPING['B']['package_sha256_supplied_by_parent']}` |

A/Bは未変更の順序ファイルに使われるスロット名です。条件対応は実行前から既知です。未変更harnessが出力する`score-lock.json`には固定値の`unblinding_occurred: false`が残りますが、**このフィールドを今回のblind性の根拠として使用しません**。正しい来歴は`condition-provenance.json`に明記しています。

旧B2の[独立CLI評価](../workflow-qualification/README.md)はそのまま保全し、今回の結果は別ディレクトリへ保存しました。スコアを良くするための再実行ではなく、品質ゲート修正後の実際の最終packageを確認する1ブロックです。追加ケース・採点修正・対象失敗の差し替えはしていません。

## 固定成績

| 条件 | スロット | 反復1 | 反復2 | 反復3 | 反復スコア中央値 [範囲] | 合格数 |
|---|---|---:|---:|---:|---:|---:|
{results_table}

各caseは全必要チェックを満たす場合に100、それ以外は0です。部分点はありません。各反復は新しいfixture・output・サブプロセスで実行しました。24種類の操作列を3反復した記録であり、72種類の異なる要件を試したものではありません。

## 24操作列と結果

| Case | 実際に覆った操作列 | 候補 | 基準 |
|---|---|---:|---:|
{case_table}

両条件の合格数に差があったcaseは **{differences}** です。[差または不合格を含むケースの原記録](differing-cases.json.xz)は、各反復の失敗した必要チェック、capture終了コード、stdout/stderr、前後stateを保持しています。

W13–W17は、使用先を通常ファイルで遮断した状態からの拒否・段階的な修復・再実行を扱います。log、JUnit、複数output、未使用保存先を残した実行、画像/動画の両保存先を含み、単一値の置換だけを並べたものではありません。W14は既存の失敗runと証拠を後の成功でも保持し、W20は任意の`.progress`保存先の障害が正常captureを妨げないことを確認します。

W01/W02は英語・日本語の既存recordの追記・render・gate、W03は前回レポートのdigestを固定した新規作成、W05–W12は入力の型/関連フィールド/不変条件の拒否と復旧、W18/W23は残留artifact名と競合追記、W19はJUnit欠損runの保存、W21/W22は任意の進捗表示や残留診断、W24はcontract okとVerifiedの区別を覆います。個々の合否は表と全trialの必要チェックから確認できます。

## 時間閾値の別集計

既存の補助ルールとして、双方の全3反復が合格した{len(time_rows)}caseについて、候補の操作列時間中央値を`基準中央値 × 1.2 + CLI呼出数 × 0.100秒`と比較しました。閾値超過は **{exceeded}/{len(time_rows)}件** です。正しさの固定採点に加点・減点していません。

時間は各`result.json`の`elapsed_s`で、fixtureのGit準備と操作列全体を含み、外側のworker起動は含みません。中央値と最小・最大をそのまま使用し、コストの再重み付けはしていません。全case中でCLI呼出数が異なったものは **{differing_text}** です。必要チェックの不合格で操作列が途中終了したcaseは、双方全反復合格の時間比較に含めません。

| Case | 基準秒・中央値 [最小, 最大] | 候補秒・中央値 [最小, 最大] | 基準CLI数・各反復 | 閾値秒 | 超過 |
|---|---:|---:|---:|---:|---|
{time_table}

[時間CSV](timing-passed-cases.csv)と[定義・全値](timing-summary.json)を保存しています。観測値と指定の余裕の比較であり、一般的な高速化や将来の時間上限を示すものではありません。

## 固定資産・校正・環境・障害

元の固定資産aggregate SHA-256は `{frozen['assets_sha256']}`。全固定ファイルの前後hashは[asset-integrity.json](asset-integrity.json)で一致しています。[freeze.json](freeze.json)は元の評価資産の固定記録をbyte不変で引き継いだもので、今回新たに未見ケースを作成したことを意味しません。

元の人工成果物による校正は **{len(calibration['samples'])}/{len(calibration['samples'])}合格**でした。その校正結果と正誤成果物もbyte不変で引き継いでいます。今回、追加の対象CLI校正や新しい採点基準は導入していません。

Python 3.12.16、Git 2.56.1、`PYTHONDONTWRITEBYTECODE=1`。未変更harnessは新しいROOTから`FEATURE_VERIFY_STATE_DIR`と`TMPDIR`を導くため、実際の保存先は`{ROOT}/runtime/state`と`{ROOT}/runtime/tmp`です。いずれもwritableで対象ソース・fixture checkoutの外です。固定budget.json内の元のパス文字列は変更せず、実際の新rootのパスを別provenanceに記録しました。

seed 20261207で固定した144試行を逐次実行しました。W23だけは競合の仕様確認として同じfixture内の2件の短いmergeを重ねています。対象CLIは{len(command_rows)}回。全体{summary['elapsed_s']:.3f}秒、開始前harness障害{harness_errors}、再試行{retries}、timeoutを含むtrial {timeouts}です。対象失敗を成績へ含めました。[環境と障害記録](environment-and-incidents.json)を参照してください。

結果SHA-256: `{score_lock['results_sha256']}`。score-lock SHA-256: `{digest(ROOT / 'score-lock.json')}`。対象package hashは親提供の来歴値であり、評価担当者が対象ソースを読んで測定した値ではありません。評価資産・出力状態・保存済み結果のhashは評価担当者が実測しています。

## 範囲と限界

これは既知のCLI操作列回帰です。B3の未見受入評価、LLMセッション、モデルA/B/C、text ablation、selection/e2e、実ホストへのloading、モデル性能、実コンテキスト消費を代替しません。これらの採用条件はこのブロックで未測定です。

ブラウザやネットワーク、実アプリケーションの統合環境、すべてのスキーマ組合せ・OS・ファイルシステム故障形態も測っていません。保存先障害は通常ファイルによるdirectory遮断であり、空き容量枯渇・実権限拒否・NFS・capture開始後の任意raceを代表しません。画像/動画は収集ルート確認用の人工fixtureで、実画面や再生品質の評価ではありません。

同じ24操作列の3反復は実行再現性の観測です。未知の利用者作業に対する成功確率や統計的信頼区間、最終採用の許可を主張しません。[統合登録文書](specification-snapshot/integration-registration.md)に記された未達の採用条件は別途扱います。

## 完全な記録と第三者再実行

`all-trials.tar.xz`は全fixture、Git履歴、fragment、最終record、証拠、HTML、全stdout/stderr、各CLI開始前後のstate、各trialの必要チェックをlossless圧縮したものです。圧縮前の全file/symlink inventoryとarchiveから読み戻したdigestを照合し、結果を`archive-verification.json`へ保存しています。公開ディレクトリへ大量の非圧縮ログの重複は置いていません。

- [trials.csv](trials.csv)：全144試行・全成績・所要時間・チェック・最終state hash
- [commands.csv.xz](commands.csv.xz)：全対象CLIのargv・stdout/stderr全文・終了コード・前後state hash
- [raw-inventory.csv.xz](raw-inventory.csv.xz)：archive内部の全file/symlink inventory
- [SHA256SUMS](SHA256SUMS)：公開ファイルのchecksum
- `assets/`：元の入力生成、採点器、24操作列、144件の順序、予算
- `calibration/`：元の校正記録と人工の正誤成果物

再実行する場合は2つの正確な対象packageを用意し、新規評価ディレクトリへ`assets/`、`calibration/`、`freeze.json`をコピーして、`runtime/state`と`runtime/tmp`を作成します。以前の`trials/`がある場所では実行しません。元の順序・採点を維持するため、`freeze`を再生成しません。

```sh
PYTHONDONTWRITEBYTECODE=1 python3 assets/harness.py run \\
  --subject-a /absolute/final-B3-checkout \\
  --subject-b /absolute/upstream-baseline-checkout
```

`publish.py`は既に完了した記録だけを集計し、対象CLIを起動しません。出版処理は入力・採点・固定scoreを変更していません。
"""


def main():
    DEST.mkdir(parents=True, exist_ok=False)
    frozen = json.loads((ROOT / "freeze.json").read_text())
    score_lock = json.loads((ROOT / "score-lock.json").read_text())
    summary = json.loads((ROOT / "anonymous-results.json").read_text())
    cases = json.loads((ROOT / "assets/cases.json").read_text())
    calibration = json.loads((ROOT / "calibration/calibration.json").read_text())
    assert digest(ROOT / "anonymous-results.json") == score_lock["results_sha256"]
    assert len(summary["jobs"]) == 144
    assert score_lock["unblinding_occurred"] is False
    actual_assets = {name: digest(ROOT / name) for name in frozen["files"]}
    assert actual_assets == frozen["files"]
    # Copies are publication artifacts. The original frozen files are unchanged.
    shutil.copytree(ROOT / "assets", DEST / "assets")
    shutil.copytree(ROOT / "calibration", DEST / "calibration")
    for name in ("freeze.json", "score-lock.json", "anonymous-results.json"):
        shutil.copyfile(ROOT / name, DEST / name)
    shutil.copyfile(Path(__file__), DEST / "publish.py")
    specification = DEST / "specification-snapshot"
    specification.mkdir()
    for original in frozen["public_spec_sha256"]:
        source = ROOT.parent / "baseline-snapshot" / original
        assert digest(source) == frozen["public_spec_sha256"][original]
        filename = "README.md" if original == "README.md" else Path(original).name
        shutil.copyfile(source, specification / filename)
    write_json(DEST / "asset-integrity.json", {
        "aggregate_frozen_sha256": frozen["assets_sha256"], "before": frozen["files"], "after": actual_assets,
        "all_equal": True, "frozen_manifest_sha256": digest(ROOT / "freeze.json"),
        "score_lock_sha256": digest(ROOT / "score-lock.json"), "result_digest_matches_score_lock": True,
        "subject_source_access": "No source text read or source hashing performed by the evaluator; package identities supplied by the parent before known-regression execution.",
        "record_evidence_before_after": "Each CLI event preserves a full output tree entry map with hashes before and after; raw logs archive includes these unchanged."})
    write_json(DEST / "condition-provenance.json", {
        "classification": "Known regression after final integration correction; not blind or unseen.",
        "mapping": MAPPING, "mapping_known_before_execution": True,
        "pre_execution_record": json.loads((ROOT / "condition-provenance.json").read_text()),
        "score_lock_sha256": digest(ROOT / "score-lock.json"),
        "saved_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "legacy_field_note": "The unchanged harness emits unblinding_occurred:false as a constant. That field is not evidence of blindness in this known regression block.",
        "source": "Parent provided final candidate and baseline identities before the execution instruction. Package hashes are supplied provenance."})
    for name in ("regression-preparation.json", "REGRESSION-PLAN.md", "run_known_regression.sh"):
        shutil.copyfile(ROOT / name, DEST / name)
    shutil.copyfile(ROOT.parent / "feature-verify/docs/skill-reliability-20261206-integration.md", specification / "integration-registration.md")
    trial_rows, command_rows, loaded = [], [], []
    for job in summary["jobs"]:
        attempt = job["attempts"][-1]
        result_path = ROOT / attempt["fixture"] / "result.json"
        result = json.loads(result_path.read_text())
        subjects = [e for e in result["events"] if e["type"] == "subject"]
        expected_score = 100 if result["checks"] and all(c["ok"] is True for c in result["checks"]) else 0
        assert result["score"] == job["score"] == expected_score
        assert not any(a["harness_start_error"] for a in job["attempts"])
        loaded.append((job, result, subjects))
        failed = [c["name"] for c in result["checks"] if not c["ok"]]
        trial_rows.append({"job": job["job"], "anonymous_condition": job["condition"], "role": MAPPING[job["condition"]]["role"],
            "repetition": job["repetition"], "case": job["case"], "operation_ja": NAMES[job["case"]], "score": job["score"],
            "elapsed_s": result["elapsed_s"], "worker_elapsed_s": attempt["elapsed_s"], "subject_cli_calls": len(subjects),
            "subject_cli_elapsed_sum_s": sum(e["elapsed_s"] for e in subjects), "required_checks_executed": len(result["checks"]),
            "failed_checks": json.dumps(failed, ensure_ascii=False), "child_command_starts": result["child_start_count"],
            "harness_start_error": result["harness_start_error"], "attempts": len(job["attempts"]),
            "timed_out": attempt["timed_out"] or any(e["timed_out"] for e in subjects), "error": result.get("error") or "",
            "final_state_sha256": result["final_state"]["sha256"], "fixture": attempt["fixture"], "result_sha256": digest(result_path)})
        for e in subjects:
            command_rows.append({"job": job["job"], "anonymous_condition": job["condition"], "repetition": job["repetition"],
                "case": job["case"], "step": e["step"], "argv_json": json.dumps(e["argv"], ensure_ascii=False),
                "returncode": e["returncode"], "timed_out": e["timed_out"], "elapsed_s": e["elapsed_s"],
                "stdout": e["stdout"], "stderr": e["stderr"], "before_state_sha256": e["before"]["sha256"],
                "after_state_sha256": e["after"]["sha256"], "fixture": attempt["fixture"],
                "stdout_file": e["stdout_file"], "stderr_file": e["stderr_file"]})
    write_csv(DEST / "trials.csv", trial_rows)
    write_csv(DEST / "commands.csv.xz", command_rows, compressed=True)
    per_case, time_rows = [], []
    differing_calls = []
    for case in cases:
        cid = case["id"]
        row = {"case": cid, "operation_ja": NAMES[cid], "requirement": case["requirement"], "kind": case["kind"]}
        stats = {}
        for condition, role in (("A", "candidate"), ("B", "baseline")):
            entries = [t for t in trial_rows if t["case"] == cid and t["anonymous_condition"] == condition]
            entries.sort(key=lambda t: t["repetition"])
            scores = [t["score"] for t in entries]
            times = [t["elapsed_s"] for t in entries]
            calls = [t["subject_cli_calls"] for t in entries]
            row.update({f"{role}_scores": json.dumps(scores), f"{role}_median_score": statistics.median(scores),
                        f"{role}_min_score": min(scores), f"{role}_max_score": max(scores),
                        f"{role}_passes": sum(s == 100 for s in scores), f"{role}_median_elapsed_s": statistics.median(times),
                        f"{role}_min_elapsed_s": min(times), f"{role}_max_elapsed_s": max(times),
                        f"{role}_cli_calls": json.dumps(calls)})
            stats[condition] = {"scores": scores, "times": times, "calls": calls}
        all_good = all(v == 100 for c in stats.values() for v in c["scores"])
        equal_calls = len(set(stats["A"]["calls"] + stats["B"]["calls"])) == 1
        row["both_all_repetitions_passed"] = all_good
        row["cli_call_counts_equal"] = equal_calls
        if not equal_calls:
            differing_calls.append({"case": cid, "candidate": stats["A"]["calls"], "baseline": stats["B"]["calls"]})
        per_case.append(row)
        if all_good:
            threshold = statistics.median(stats["B"]["times"]) * 1.2 + stats["B"]["calls"][0] * 0.1 if equal_calls else None
            time_rows.append({"case": cid, "operation_ja": NAMES[cid],
                "candidate_median_s": statistics.median(stats["A"]["times"]), "candidate_min_s": min(stats["A"]["times"]),
                "candidate_max_s": max(stats["A"]["times"]), "baseline_median_s": statistics.median(stats["B"]["times"]),
                "baseline_min_s": min(stats["B"]["times"]), "baseline_max_s": max(stats["B"]["times"]),
                "candidate_cli_calls": json.dumps(stats["A"]["calls"]), "baseline_cli_calls": json.dumps(stats["B"]["calls"]),
                "threshold_s": threshold, "candidate_median_exceeds_threshold": statistics.median(stats["A"]["times"]) > threshold if threshold is not None else "not comparable"})
    write_csv(DEST / "cases.csv", per_case)
    write_csv(DEST / "timing-passed-cases.csv", time_rows)
    exceeded = sum(t["candidate_median_exceeds_threshold"] is True for t in time_rows)
    write_json(DEST / "timing-summary.json", {
        "classification": "Inherited descriptive timing rule applied separately to known-regression records; original correctness grade unchanged.",
        "elapsed_definition": "Per-case result.elapsed_s: fixture setup plus the complete workflow; excludes outer worker startup. No cost reweighting.",
        "threshold_formula": "baseline median elapsed_s * 1.2 + identical subject CLI calls per case * 0.100 seconds",
        "comparator": "candidate median elapsed_s > threshold", "eligible_cases": len(time_rows), "threshold_exceeded_cases": exceeded,
        "eligible_case_cli_call_counts_all_equal": all(r["cli_call_counts_equal"] for r in per_case if r["both_all_repetitions_passed"]),
        "different_cli_call_counts_across_all_cases": differing_calls,
        "excluded_different_count_reason": "Cases with a failed repetition are excluded. No cost reweighting is performed when CLI counts differ.",
        "rows": time_rows})
    write_json(DEST / "environment-and-incidents.json", {
        "python": "3.12.16", "git": "2.56.1", "PYTHONDONTWRITEBYTECODE": "1",
        "FEATURE_VERIFY_STATE_DIR": str(ROOT / "runtime/state"), "TMPDIR": str(ROOT / "runtime/tmp"),
        "state_and_tmp_outside_subject_and_fixture_checkouts": True,
        "seed": 20261207, "independent_cases": 24, "conditions": 2, "repetitions_per_condition": 3, "jobs": 144,
        "subject_cli_calls": {c: sum(t["subject_cli_calls"] for t in trial_rows if t["anonymous_condition"] == c) for c in ("A", "B")},
        "harness_start_errors": 0, "retries": 0, "subject_timeouts": sum(e["timed_out"] for e in command_rows),
        "worker_timeouts": sum(a["timed_out"] for j in summary["jobs"] for a in j["attempts"]),
        "elapsed_total_s": summary["elapsed_s"], "calibration_samples": len(calibration["samples"]), "calibration_all_passed": calibration["all_passed"],
        "source_read_restriction": "Frozen assets inherited byte-identically from the original public-specification evaluation. This known-regression block also read the integration registration and own records; mappings and changes were known. Subject source was never read or imported.",
        "unsupported_claims": ["LLM performance", "real context consumption", "browser behavior", "network behavior", "arbitrary unseen application correctness"]})
    differences = []
    for cid in [r["case"] for r in per_case if r["candidate_passes"] < 3 or r["baseline_passes"] < 3]:
        entry = {"case": cid, "operation_ja": NAMES[cid], "conditions": {}}
        for condition in ("A", "B"):
            samples = []
            for job, result, events in loaded:
                if job["case"] != cid or job["condition"] != condition:
                    continue
                samples.append({"repetition": job["repetition"], "job": job["job"], "fixture": job["attempts"][-1]["fixture"],
                    "score": job["score"], "failed_checks": [c for c in result["checks"] if not c["ok"]],
                    "capture_events": [{k: e[k] for k in ("step", "returncode", "stdout", "stderr", "before", "after")}
                                       for e in events if "capture-" in e["step"]]})
            entry["conditions"][condition] = samples
        differences.append(entry)
    with lzma.open(DEST / "differing-cases.json.xz", "wt", encoding="utf-8") as stream:
        json.dump(differences, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write("\n")
    case_table = "\n".join(f"| {r['case']} | {r['operation_ja']} | {r['candidate_passes']}/3 | {r['baseline_passes']}/3 |" for r in per_case)
    time_table = "\n".join(f"| {r['case']} | {r['baseline_median_s']:.3f} [{r['baseline_min_s']:.3f}, {r['baseline_max_s']:.3f}] | "
        f"{r['candidate_median_s']:.3f} [{r['candidate_min_s']:.3f}, {r['candidate_max_s']:.3f}] | {json.loads(r['baseline_cli_calls'])[0]} | {r['threshold_s']:.3f} | なし |" for r in time_rows)
    report = build_report(frozen, score_lock, summary, calibration, per_case, time_rows, differing_calls, trial_rows, command_rows, exceeded)
    (DEST / "README.md").write_text(report, encoding="utf-8")
    originals = [ROOT / name for name in ("assets", "calibration", "trials", "freeze.json", "score-lock.json",
                 "anonymous-results.json", "running-results.json", "routing.json", "run.console.log", "run.console.stderr", "regression-preparation.json", "condition-provenance.json", "REGRESSION-PLAN.md", "run_known_regression.sh")]
    inventory = []
    for top in originals:
        paths = [top, *sorted(top.rglob("*"))] if top.is_dir() else [top]
        for path in paths:
            name = str(path.relative_to(ROOT))
            if path.is_symlink():
                inventory.append({"path": name, "type": "symlink", "bytes": 0, "sha256": "", "target": os.readlink(path)})
            elif path.is_file():
                inventory.append({"path": name, "type": "file", "bytes": path.stat().st_size, "sha256": digest(path), "target": ""})
    write_csv(DEST / "raw-inventory.csv.xz", inventory, compressed=True)
    print(json.dumps({"phase": "summary-written", "trials": len(trial_rows), "commands": len(command_rows),
                      "timing_exceeded": exceeded, "raw_files": len(inventory), "raw_bytes": sum(i["bytes"] for i in inventory)}), flush=True)
    with lzma.open(DEST / "all-trials.tar.xz", "wb", preset=1) as compressed:
        with tarfile.open(fileobj=compressed, mode="w|") as archive:
            for source in originals:
                archive.add(source, arcname="workflow-evidence/" + str(source.relative_to(ROOT)), recursive=True)
    # Verify the complete lossless archive against the pre-compression inventory.
    expected = {"workflow-evidence/" + row["path"]: row for row in inventory}
    checked = 0
    with tarfile.open(DEST / "all-trials.tar.xz", "r:xz") as archive:
        for item in archive:
            if item.isfile():
                h = hashlib.sha256()
                file = archive.extractfile(item)
                for block in iter(lambda: file.read(1024 * 1024), b""):
                    h.update(block)
                assert h.hexdigest() == expected[item.name]["sha256"], item.name
                checked += 1
            elif item.issym():
                assert item.linkname == expected[item.name]["target"], item.name
                checked += 1
    assert checked == len(inventory)
    write_json(DEST / "archive-verification.json", {"lossless_archive_verified": True, "files_and_symlinks_checked": checked,
        "uncompressed_file_bytes": sum(i["bytes"] for i in inventory), "archive_bytes": (DEST / "all-trials.tar.xz").stat().st_size,
        "archive_sha256": digest(DEST / "all-trials.tar.xz"), "method": "Every regular archive member rehashed and every symlink compared to the pre-compression inventory; no extraction changes."})
    lines = []
    for path in sorted(DEST.rglob("*")):
        if path.is_file():
            lines.append(f"{digest(path)}  {path.relative_to(DEST)}")
    (DEST / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert {name: digest(ROOT / name) for name in frozen["files"]} == frozen["files"]
    assert digest(ROOT / "anonymous-results.json") == score_lock["results_sha256"]
    print(json.dumps({"phase": "publication-complete", "path": str(DEST), "archive_bytes": (DEST / "all-trials.tar.xz").stat().st_size,
        "archive_sha256": digest(DEST / "all-trials.tar.xz"), "sha256sums_sha256": digest(DEST / "SHA256SUMS"),
        "threshold_exceeded": exceeded, "eligible_timing_cases": len(time_rows)}), flush=True)


if __name__ == "__main__":
    main()
