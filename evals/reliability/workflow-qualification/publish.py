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
DEST = ROOT.parent / "feature-verify/evals/reliability/workflow-qualification"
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
    "A": {"role": "candidate_final_B2", "label_ja": "改訂最終候補B2",
          "subject_path": "/workspace/scratch/74ef6df24410/qualification2-subjects/cedar-9e10",
          "package_sha256_supplied_by_parent": "ecefc6af92a6f55328bef7cc31cac53e246eed309d2aa93712058eebb2468beb"},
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
        "subject_source_access": "No source text read or source hashing performed by the evaluator; package identities supplied by the parent after score lock.",
        "record_evidence_before_after": "Each CLI event preserves a full output tree entry map with hashes before and after; raw logs archive includes these unchanged."})
    write_json(DEST / "unblinding.json", {
        "mapping": MAPPING, "disclosed_only_after_score_lock": True,
        "score_lock_sha256_before_disclosure": digest(ROOT / "score-lock.json"),
        "saved_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "source": "Parent agent's explicit mapping disclosure after anonymous grade lock; package hashes are supplied provenance, not independently measured here."})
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
    assert len(time_rows) == 18
    write_csv(DEST / "cases.csv", per_case)
    write_csv(DEST / "timing-passed-cases.csv", time_rows)
    exceeded = sum(t["candidate_median_exceeds_threshold"] is True for t in time_rows)
    write_json(DEST / "timing-summary.json", {
        "classification": "Additional descriptive check requested only after score lock; original grade unchanged.",
        "elapsed_definition": "Per-case result.elapsed_s: fixture setup plus the complete workflow; excludes outer worker startup. No cost reweighting.",
        "threshold_formula": "baseline median elapsed_s * 1.2 + identical subject CLI calls per case * 0.100 seconds",
        "comparator": "candidate median elapsed_s > threshold", "eligible_cases": 18, "threshold_exceeded_cases": exceeded,
        "eligible_case_cli_call_counts_all_equal": all(r["cli_call_counts_equal"] for r in per_case if r["both_all_repetitions_passed"]),
        "different_cli_call_counts_across_all_cases": differing_calls,
        "excluded_different_count_reason": "W20 baseline stops at its first required successful capture check, so its later operations are not executed. W20 is excluded because it fails correctness.",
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
        "source_read_restriction": "Only the three public specification files and limited pre-existing fixture examples were read. Subject source was never read or imported.",
        "unsupported_claims": ["LLM performance", "real context consumption", "browser behavior", "network behavior", "arbitrary unseen application correctness"]})
    differences = []
    for cid in ("W13", "W14", "W15", "W16", "W17", "W20"):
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
    report = f"""# 独立CLI操作列・受入評価

改訂最終候補B2は24操作列すべてを各3回通過し、upstream基準Aは18操作列を各3回通過しました。等重みの固定採点では **100.0対75.0点、差は25.0ポイント** です。固定した24操作列内の結果であり、未試験の用途まで合格すると推定する数値ではありません。

匿名スコアを先に固定し、その後に条件の対応を受領しました。[匿名固定スコア](score-lock.json)、[全144試行](trials.csv)、[ケース別の中央値・範囲](cases.csv)、[対応の開示記録](unblinding.json)から確認できます。

## 固定された成績

| 条件 | 匿名名 | 反復1 | 反復2 | 反復3 | 反復スコア中央値 [範囲] | 全試行合格 |
|---|---|---:|---:|---:|---:|---:|
| 改訂最終候補B2 | A | 24/24、100.0点 | 24/24、100.0点 | 24/24、100.0点 | 100.0 [100.0, 100.0] | 72/72 |
| upstream基準A | B | 18/24、75.0点 | 18/24、75.0点 | 18/24、75.0点 | 75.0 [75.0, 75.0] | 54/72 |

各caseは全必要チェックを満たせば100、それ以外は0です。部分点はありません。24種類の操作列を3回反復しており、72種類の独立要件を試したものではありません。3反復は固定fixture生成から作り直した実行再現性を確認します。採点時は改善案、比較結果、条件の対応、対象ソース本文を参照していません。

## 差が観測された6操作列

| Case | 実際に確認した状態遷移 | 基準で観測された不一致 | 候補で観測された結果 |
|---|---|---|---|
| W13 | log保存先が通常ファイルになっている → capture拒否 → 保存先修復 → 再実行 | エラーにはなるが、拒否前に子コマンドが起動した | 子コマンドを起動せず拒否し、修復後のrunを保存 |
| W14 | 失敗runを保存済み → JUnit保存先を遮断 → 修復 → 成功runを追記 → 以前の失敗を再評価 | 障害を拒否する前に子コマンドが起動した | 開始前に拒否し、修復後も元の失敗runと証拠を保持 |
| W15 | 既存履歴 → 2ファイルのoutput保存先を遮断 → 修復 → 両方を収集 | 子コマンドが起動し、成果物の登録に失敗したrunが終了コード0で保存された | 開始前に拒否し、修復後に2ファイルを収集 |
| W16 | 未使用のoutput/video保存先を遮断したままunit実行 → outputを利用 → outputだけ修復 | 未使用保存先を残したunit実行は通過。後でoutputを利用すると、障害を開始前に拒否しなかった | 未使用経路は妨げず、利用時には開始前に拒否。videoの未使用障害を残してoutputを保存 |
| W17 | 画像と動画の保存先を遮断 → 画像だけ修復 → 両方修復 → 収集 | 2回の障害状態で子コマンドを起動し、不完全な収集を終了コード0で保存した | どちらの障害も開始前に拒否し、両方の修復後に画像と動画を登録 |
| W20 | 任意の`.progress`が通常ファイル → 正常なunitコマンド → progress修復 → 再実行 | 子コマンドは起動したが、progressマーカー操作で終了コード2となりrunは未登録 | 警告にとどめてrunと証拠を登録。progress修復後の次のrunも保存 |

この差は各3回で同じcaseに現れました。基準でも、W13/W14の復旧、以前の失敗を残す挙動、W16の未使用経路の許容などは確認できています。表の不合格は操作列全体の必要チェックに対するものです。全stdout/stderrと開始前後の状態は[差のあったケースの抜粋](differing-cases.json.xz)および全ログarchiveに保存しています。

## 24操作列の範囲

| Case | 操作列 | 候補 | 基準 |
|---|---|---:|---:|
{case_table}

保存済みrecord/fragmentの型・関連フィールドを扱うW05–W12は、この試験では双方が通過しました。この領域の追加改善は本比較からは示していません。W01/W02は実行履歴を持つ正常recordの英語・日本語の保存、render、gate、既存証拠の保全を確認しています。W24ではcontract okかつUnverifiedの状態を受理し、head/baseの証拠を宣言した後にだけVerifiedになることを双方で確認しています。

## 固定後に求められた時間閾値の別集計

双方の全3反復が合格した18caseだけについて、候補の操作列時間中央値を、`基準中央値 × 1.2 + subject CLI呼出数 × 0.100秒`と比較しました。**超過は{exceeded}/18件**です。この集計は条件の対応とスコアを固定した後に追加された記述的な確認であり、元の合否・得点を変えていません。

時間は各`result.json`の`elapsed_s`で、fixtureのGit準備と操作列全体を含み、外側のworker起動時間は含みません。各caseの中央値と最小・最大をそのまま使用し、コストの再重み付けはしていません。18caseのCLI呼出数は両条件・全反復で一致しています。全24caseではW20だけ候補9回・基準3回です。基準は最初の必要captureが失敗した時点でその操作列を終了したためで、W20はこの時間比較に含めません。

| Case | 基準秒・中央値 [最小, 最大] | 候補秒・中央値 [最小, 最大] | CLI数 | 閾値秒 | 超過 |
|---|---:|---:|---:|---:|---|
{time_table}

詳細は[timing-passed-cases.csv](timing-passed-cases.csv)と[timing-summary.json](timing-summary.json)です。観測時間と定められた余裕の比較であり、一般的な高速化や将来の時間上限は測定していません。

## 固定・校正・環境

公開仕様の3ファイルと限定的な既存fixture例だけを読み、対象コードをimportせず公開CLIから実行しました。評価資産、fixture生成、採点器、順序、予算は比較前に固定しました。[freeze.json](freeze.json)と[asset-integrity.json](asset-integrity.json)は前後で全固定資産が一致することを示します。

- 固定資産aggregate SHA-256: `{frozen['assets_sha256']}`
- score-lock.json SHA-256: `{digest(ROOT / 'score-lock.json')}`
- 匿名結果 SHA-256: `{score_lock['results_sha256']}`
- 候補package SHA-256（対応開示時の親提供値）: `{MAPPING['A']['package_sha256_supplied_by_parent']}`
- 基準package SHA-256（対応開示時の親提供値）: `{MAPPING['B']['package_sha256_supplied_by_parent']}`

対象packageのhashは親から渡されたprovenanceです。評価担当者が候補ソースを読み直して測定した値ではありません。評価資産の前後hash、各CLI開始前後のrecord/evidence状態digest、結果ファイルhashは評価担当者が測定しています。

人工CLI出力と人工record/evidenceによる校正は**88/88チェック合格**です。適切な成功・制御された拒否・過去の失敗を保存する追記・contract okかつUnverifiedを受理し、traceback、timeout、失敗履歴の削除や書換え、ログの所有先違い、証拠改変、gate digest/終了コード不一致を拒否できることを確認しました。[校正結果](calibration/calibration.json)と校正用の正誤成果物を公開しています。校正に対象CLIは使っていません。

Python 3.12.16、Git 2.56.1、`PYTHONDONTWRITEBYTECODE=1`。`FEATURE_VERIFY_STATE_DIR`と`TMPDIR`はwritableな専用workspace内かつ対象ソース・fixture checkoutの外に固定しています。順序seedは20261207。144試行は逐次実行し、W23の仕様上の競合確認だけ同じfixture内で2件の短いmergeを並行させました。対象コマンドは1110回（候補564、基準546）です。

1コマンド15秒、1case90秒、全体2400秒の事前予算に対し、全体の記録時間は{summary['elapsed_s']:.3f}秒。開始前のharness障害0、再試行0、対象/worker timeout 0、欠落試行0です。対象失敗は成績へ含めました。[環境と障害情報](environment-and-incidents.json)に記録しています。

## 未測定の用途・限界

これはCLI受入試験です。LLMセッション、モデル性能、実コンテキスト消費は未測定です。ブラウザ、ネットワーク、実アプリケーションの統合環境、OSやファイルシステムの全故障形態、すべてのスキーマの組合せも測っていません。既知の保存先障害は通常ファイルによるdirectory遮断で作っており、空き容量枯渇、実権限拒否、NFS、capture開始後の任意raceを代表しません。

画像・動画は収集ルートを確認する人工fixtureです。実画面の正しさ、再生品質、ffmpeg処理を検証する目的ではありません。24caseは異なる利用場面・状態遷移を持ちますが、母集団から無作為抽出した未知用途ではありません。3反復は同じ要件の実行再現性の観測であり、未知の利用者作業に対する成功確率や統計的信頼区間は主張していません。

## 監査と再実行

全ログは`all-trials.tar.xz`にlossless圧縮しています。fixture checkout、そのGit履歴、fragment、最終record、収集された証拠、HTML、全stdout/stderr、各CLIの開始前後state、各trialの全必要チェックが含まれます。`commands.csv.xz`は1110回の対象CLIを比較しやすい表で、全文stdout/stderrを持ちます。大きな非圧縮ログの重複はこの公開ディレクトリに置いていません。

1. `SHA256SUMS`で公開ファイルを確認し、必要なら`all-trials.tar.xz`を展開してください。archive内部の全file/symlink一覧とdigestは`raw-inventory.csv.xz`です。
2. 候補と基準の2つの対象checkoutを用意してください。対象コードは本ログarchiveに再収録していません。上記package identityを持つ公開元のスナップショットを使用します。
3. 新規の評価用ディレクトリへ`assets/`、`calibration/`、`freeze.json`をコピーし、その中に`runtime/state`と`runtime/tmp`を作成してください。以前の`trials/`がある場所では再実行しません。
4. Python/Gitバージョンを確認し、新規評価ディレクトリで次を実行します。Aに候補、Bに基準を渡します。凍結済みの`order.json`を使い、再度`freeze`して順序や予算を変更しないでください。

```sh
PYTHONDONTWRITEBYTECODE=1 python3 assets/harness.py run \\
  --subject-a /absolute/candidate-checkout \\
  --subject-b /absolute/baseline-checkout
```

`assets/harness.py`が入力生成・CLI呼出・採点・匿名スコア固定を行います。`assets/probe.py`が合成対象のコマンド、`assets/cases.json`が操作列の公開要求、`assets/order.json`が全144件の順序、`assets/budget.json`が予算です。`publish.py`は採点固定後に記録済みデータだけを集計した出版用処理であり、対象CLIを呼びません。
"""
    (DEST / "README.md").write_text(report, encoding="utf-8")
    originals = [ROOT / name for name in ("assets", "calibration", "trials", "freeze.json", "score-lock.json",
                 "anonymous-results.json", "running-results.json", "routing.json", "run.console.log", "run.console.stderr")]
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
        "threshold_exceeded": exceeded, "eligible_timing_cases": 18}), flush=True)


if __name__ == "__main__":
    main()
