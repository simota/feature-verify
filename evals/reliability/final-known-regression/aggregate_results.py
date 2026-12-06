#!/usr/bin/env python3
"""Publish recorded results for the known 106-case regression comparison.

This program reads completed data. It never launches a subject CLI, imports a
grader, changes an input, or assigns a new grade. Run only after the custodian
has explicitly released the measurement window for reading and compression.
"""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import lzma
import math
from pathlib import Path
import shutil
import statistics
import tarfile


SUBJECTS = {
    "A": {
        "condition": "baseline",
        "display_name": "基準 A",
        "provided_package_sha256": "200f0d6efe628c73758227012a65b83fcb7358b7188b22e0836c71cf5b339afb",
    },
    "B": {
        "condition": "candidate_b3",
        "display_name": "最終候補 B3",
        "candidate_revision": "B3",
        "provided_manifest_sha256": "a86f115b8931cc0d1cb6b18fb7f8025c29cc6362ab448d865854ab42f90dfaf4",
        "provided_manifest_file_count": 41,
    },
}
EXPECTED_CASES = 106
EXPECTED_TRIAL_ROWS = 636
EXPECTED_CLI_ROWS = 2478
TIMING_NOTE = (
    "case_cli_elapsed_s は各 observations 配列の elapsed_s の合計。fixture準備、"
    "呼出し前後のsnapshot、採点などを含まない。記録された各CLI時間は小数4桁に"
    "丸められている。母標準偏差は条件ごと・ケースごとの3回を母集団として計算する。"
    "scores-locked.json の elapsed_s は試験ループ、fixture準備、観測・採点・保存、"
    "終端検証などを含む別の経過時間であり、CLI時間の合計とは同一でない。"
)
PROVENANCE_NOTE = (
    "この比較は既知の固定106ケースによる回帰評価であり、未見評価ではない。"
    "A=基準、B=最終候補B3の対応は実行時点で既知だった。元の試験器が出力する"
    "condition_mapping_supplied:false は初回用の静的値であり、今回のブラインド性を"
    "意味しない。原ログは改変せず、本公開物のmapping_known_during_execution:true"
    "で今回の来歴を明示する。入力・採点器・事前固定の実行順序は変更していない。"
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def json_cell(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_csv(path, rows, fields):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def write_csv_xz(path, rows, fields):
    """Stream the unchanged UTF-8 CSV bytes into XZ without a plain CSV file."""
    decoded_digest = hashlib.sha256()
    decoded_bytes = 0

    with lzma.open(path, "wt", encoding="utf-8", newline="") as stream:
        class HashingWriter:
            def write(self, value):
                nonlocal decoded_bytes
                encoded = value.encode("utf-8")
                decoded_digest.update(encoded)
                decoded_bytes += len(encoded)
                return stream.write(value)

        writer = csv.DictWriter(HashingWriter(), fieldnames=fields, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)

    verified_digest = hashlib.sha256()
    verified_bytes = 0
    with lzma.open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            verified_digest.update(chunk)
            verified_bytes += len(chunk)
    if verified_bytes != decoded_bytes or verified_digest.digest() != decoded_digest.digest():
        raise ValueError("The compressed CSV does not decode to the serialized CSV bytes")
    return {
        "schema_version": 1,
        "source_file": path.name.removesuffix(".xz"),
        "published_file": path.name,
        "format": "csv",
        "compression": "xz",
        "lossless": True,
        "encoding": "utf-8",
        "newline_parameter": "",
        "csv_record_separator": "CRLF",
        "decoded_identity": {"bytes": decoded_bytes, "sha256": decoded_digest.hexdigest()},
        "compressed_identity": {"bytes": path.stat().st_size, "sha256": sha256(path)},
        "decoded_identity_verified": True,
    }


def total(values):
    return round(math.fsum(values), 9)


def distribution(values, prefix=""):
    if not values:
        return {prefix + name: None for name in ("median_s", "mean_s", "min_s", "max_s", "population_stddev_s")}
    return {
        prefix + "median_s": round(statistics.median(values), 9),
        prefix + "mean_s": round(statistics.mean(values), 9),
        prefix + "min_s": min(values),
        prefix + "max_s": max(values),
        prefix + "population_stddev_s": round(statistics.pstdev(values), 9),
    }


def md(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def number(value):
    return "—" if value is None else f"{value:.6f}"


def make_archive(destination, entries):
    """Mechanically archive trees; do not follow or inspect source symlinks."""
    def normalized(info):
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mtime = 0
        return info

    with tarfile.open(destination, "w:xz", preset=6, dereference=False) as archive:
        for path, archive_name in entries:
            archive.add(path, arcname=archive_name, recursive=True, filter=normalized)


def verify_recorded_inputs(suite, binding, locked):
    seal = read_json(suite / "SEAL.json")
    manifest_digest = sha256(suite / "ASSETS.sha256")
    if manifest_digest != seal["asset_set_sha256"]:
        raise ValueError("The recorded sealed asset manifest does not match SEAL.json")
    checked = []
    for line in (suite / "ASSETS.sha256").read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Unsafe path in the recorded asset manifest")
        actual = sha256(suite / relative)
        if actual != expected:
            raise ValueError(f"A recorded sealed asset changed: {name}")
        checked.append({"path": name, "sha256": actual})
    schedule_digest = sha256(suite / "BLINDED_SCHEDULE.json")
    expected_schedule = (suite / "BLINDED_SCHEDULE.sha256").read_text(encoding="utf-8").split()[0]
    if schedule_digest != expected_schedule:
        raise ValueError("The recorded schedule digest does not match")
    for evidence in (binding, locked):
        if evidence["asset_set_sha256"] != manifest_digest or evidence["schedule_sha256"] != schedule_digest:
            raise ValueError("Recorded binding and score hashes disagree")
    orchestrator_digest = sha256(suite / "run_blinded.py")
    if orchestrator_digest != locked["orchestrator_sha256"]:
        raise ValueError("The recorded orchestrator digest does not match")
    return {
        "asset_set_sha256": manifest_digest,
        "schedule_sha256": schedule_digest,
        "orchestrator_sha256": orchestrator_digest,
        "sealed_assets": checked,
        "method": "Recorded byte hashes checked; no scorer or subject CLI executed",
    }


def compare_quality_equivalent_timing(case_stats, case_trials):
    indexed = {(row["subject"], row["case_id"]): row for row in case_stats}
    trial_indexed = {(row["subject"], row["case_id"], row["trial"]): row for row in case_trials}
    cases, trials, mismatches = [], [], []
    for case_id in sorted({row["case_id"] for row in case_stats}):
        baseline, candidate = indexed[("A", case_id)], indexed[("B", case_id)]
        counts_a = [baseline[f"trial_{trial}_cli_count"] for trial in (1, 2, 3)]
        counts_b = [candidate[f"trial_{trial}_cli_count"] for trial in (1, 2, 3)]
        counts_match = len(set(counts_a + counts_b)) == 1
        eligible = baseline["all_recorded_trials_passed"] and candidate["all_recorded_trials_passed"]
        common_count = counts_a[0] if counts_match else None
        threshold = round(baseline["median_s"] * 1.20 + 0.100 * common_count, 9) if eligible and counts_match else None
        row = {"case_id": case_id, "kind": baseline["kind"], "title": baseline["title"],
               "quality_eligible": eligible, "baseline_recorded_passed": baseline["recorded_passed_executions"],
               "candidate_recorded_passed": candidate["recorded_passed_executions"],
               "cli_counts_match_all_six": counts_match, "baseline_cli_counts_json": json_cell(counts_a),
               "candidate_cli_counts_json": json_cell(counts_b), "cli_count_per_trial": common_count,
               "baseline_median_s": baseline["median_s"], "candidate_median_s": candidate["median_s"],
               "threshold_s": threshold, "exceeds_threshold": candidate["median_s"] > threshold if threshold is not None else None}
        cases.append(row)
        if not counts_match:
            mismatches.append({"case_id": case_id, "quality_eligible": eligible, "baseline_cli_counts": counts_a, "candidate_cli_counts": counts_b})
        if eligible:
            for trial in (1, 2, 3):
                a, b = trial_indexed[("A", case_id, trial)], trial_indexed[("B", case_id, trial)]
                trial_threshold = round(a["case_cli_elapsed_s"] * 1.20 + 0.100 * common_count, 9) if counts_match else None
                trials.append({"case_id": case_id, "kind": baseline["kind"], "trial": trial,
                               "quality_eligible": True, "cli_counts_match_all_six": counts_match,
                               "baseline_order": a["order"], "candidate_order": b["order"],
                               "baseline_cli_count": a["cli_count"], "candidate_cli_count": b["cli_count"],
                               "baseline_case_cli_elapsed_s": a["case_cli_elapsed_s"],
                               "candidate_case_cli_elapsed_s": b["case_cli_elapsed_s"],
                               "threshold_s": trial_threshold,
                               "exceeds_threshold": b["case_cli_elapsed_s"] > trial_threshold if trial_threshold is not None else None})
    evaluable_cases = [row for row in cases if row["threshold_s"] is not None]
    evaluable_trials = [row for row in trials if row["threshold_s"] is not None]
    return {
        "definition": "Both subjects passed all three recorded repetitions; primary metric is each case's median summed CLI time",
        "formula": "candidate_median_s > baseline_median_s * 1.20 + 0.100 * cli_count_per_trial",
        "comparison": "strictly greater; equality is not an exceedance",
        "quality_eligible_case_count": sum(row["quality_eligible"] for row in cases),
        "evaluable_case_count": len(evaluable_cases),
        "primary_exceedance_count": sum(row["exceeds_threshold"] for row in evaluable_cases),
        "primary_exceeded_cases": [row["case_id"] for row in evaluable_cases if row["exceeds_threshold"]],
        "all_cases_cli_counts_match_all_six": not mismatches,
        "cli_count_mismatches": mismatches,
        "cli_count_mismatch_policy": "Preserve quality eligibility but exclude from threshold denominator because no common CLI count exists",
        "auxiliary_trial_formula": "candidate_trial_cli_time > baseline_trial_cli_time * 1.20 + 0.100 * cli_count_per_trial",
        "auxiliary_trial_pairing": "Same fixed repetition identifier, not concurrent or time-matched runs; primary eligibility retained for all three pairs",
        "auxiliary_trial_rows": len(trials),
        "auxiliary_evaluable_trial_count": len(evaluable_trials),
        "auxiliary_trial_exceedance_count": sum(row["exceeds_threshold"] for row in evaluable_trials),
        "case_comparisons": cases,
        "eligible_trial_comparisons": trials,
    }


def build_markdown(summary):
    locked = summary["locked_scores"]
    lines = [
        "# 最終候補B3：既知106ケースの回帰評価", "",
        PROVENANCE_NOTE, "",
        "## 固定された採点結果", "",
        "以下の成績は `scores-locked.json` の転記です。集計時の再採点は行っていません。", "",
        "| 条件 | 成功したケース実行 | 3回とも成功したケース | 不安定ケース数 | 試験器エラー数 | スクリプト前後一致 |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for subject, label in SUBJECTS.items():
        item = locked["subjects"][subject]
        lines.append(
            f"| {label['display_name']} | {item['passed_executions']}/{item['executions']} | "
            f"{item['all_three_passed_cases']}/{item['total_cases']} | {len(item['unstable_cases'])} | "
            f"{len(item['harness_errors'])} | {'一致' if item['source_unchanged'] else '不一致'} |"
        )
    context = summary["execution_context"]
    lines += ["", "## ラッパーと共通実行環境", "",
        "`../replay_independent.py` を使い、A/Bに同じPythonと環境設定を適用しました。"
        "固定スケジュールを逐次実行し、自動再試行はありません。"
        "下表は今回の計測時の設定値です。再現手順ではstate/tmpを新しい書込み可能なパスに置き換えます。", "",
        f"- ラッパーSHA-256: `{context['replay_wrapper_sha256']}`",
        f"- Python: `{md(context['python'])}`", "",
        "| 共通環境変数 | 計測時の値 |", "|---|---|"]
    for key, value in context["common_environment"].items():
        lines.append(f"| `{md(key)}` | `{md(value)}` |")
    lines += ["", "## 実行数と所要時間", "", TIMING_NOTE, "",
        f"記録されたケース実行は **{summary['counts']['case_trial_rows']}件**、CLI観測は "
        f"**{summary['counts']['cli_rows']}件**。想定値はそれぞれ636件、2478件です。",
        f"試験器全体の `elapsed_s` は **{number(locked['elapsed_s'])}秒**、全CLI記録値の合計は "
        f"**{number(summary['timing']['all_cli_elapsed_s'])}秒**です。", "",
        "| 条件 | 反復 | ケース数 | 成功数（固定採点） | CLI数 | CLI時間合計（秒） |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in summary["trial_summaries"]:
        lines.append(f"| {SUBJECTS[row['subject']]['display_name']} | {row['trial']} | {row['case_executions']} | "
                     f"{row['locked_passed_executions']} | {row['cli_count']} | {number(row['sum_case_cli_elapsed_s'])} |")
    timing_comparison = summary["quality_equivalent_timing"]
    lines += ["", "同じ `trial` 番号は事前固定された反復番号です。実行順はA/B・ケース・反復を混在させた"
              "固定順序で、3回の独立した一括走行ではありません。時間はこの1回の環境で得た記述統計であり、"
              "3標本から性能差の一般的な優劣を確定するものではありません。", "",
        "## 品質同等ケースの時間上限", "",
        "対象はA/Bとも3回すべて合格したケースです。主指標はケースごとのCLI時間合計の中央値です。"
        "候補Bの中央値が `基準Aの中央値 × 1.20 + 0.100秒 × 1反復あたりCLI数` を厳密に超えた場合を超過とします。"
        "同値は超過に含めません。この時間集計は固定採点を変更しません。", "",
        f"品質同等ケースは **{timing_comparison['quality_eligible_case_count']}件**、CLI数がA/B・全3反復で一致し比較できるケースは "
        f"**{timing_comparison['evaluable_case_count']}件**です。主指標の超過は "
        f"**{timing_comparison['primary_exceedance_count']}/{timing_comparison['evaluable_case_count']}件**です。",
        f"全ケースでのCLI数不一致は **{len(timing_comparison['cli_count_mismatches'])}件**です。不一致は別記し、共通CLI数を定義できないケースは時間上限の分母から除きます。",
        f"同じ品質同等ケースを反復番号ごとに比較する補助指標の超過は "
        f"**{timing_comparison['auxiliary_trial_exceedance_count']}/{timing_comparison['auxiliary_evaluable_trial_count']}件**です。"
        "補助比較ではA/Bそれぞれの同じ反復番号のCLI時間合計を使い、同時刻の対照試験とは扱いません。", "",
        "主指標の全ケース表は `timing_comparison_cases.csv`、品質同等ケースの各反復の補助表は `timing_comparison_trials.csv` に収録しています。", "",
        "## カテゴリ別の固定採点", "",
        "| 条件 | カテゴリ | 成功したケース実行 |", "|---|---|---:|"]
    for subject, label in SUBJECTS.items():
        for category, row in sorted(locked["subjects"][subject]["categories"].items()):
            lines.append(f"| {label['display_name']} | {md(category)} | {row['passed_executions']}/{row['executions']} |")
    lines += ["", "## 失敗", ""]
    if summary["failed_case_trials"]:
        lines += ["| 条件 | ケース | 反復 | 実行順 | 原ログの失敗理由 |", "|---|---|---:|---:|---|"]
        for row in summary["failed_case_trials"]:
            reason = "; ".join(row["failures"])
            if row.get("harness_error"):
                reason += "; " + row["harness_error"]
            lines.append(f"| {SUBJECTS[row['subject']]['display_name']} | {md(row['case_id'])} | {row['trial']} | {row['order']} | {md(reason)} |")
    else:
        lines.append("原ログに記録された失敗ケース実行はありません。")
    lines += ["", "## ハッシュと来歴", "",
        "Aの `provided_package_sha256` は親作業から提示された値で、算出対象・算出方法が未提示です。"
        "B3の `provided_manifest_sha256` は41ファイルの固定マニフェストについて親作業から提示されたSHAです。"
        "本公開処理ではこれらの提供digestを独立再計算していません。"
        "試験器が測定した `skills/feature-verify/scripts/*.py` の実行前後SHA、および本公開アーカイブのSHAとは区別します。", "",
        "| 条件 | 親提供digestの種類 | SHA-256 | 親提供ファイル数 |", "|---|---|---|---:|"]
    for subject, label in SUBJECTS.items():
        kind = "provided_manifest_sha256" if "provided_manifest_sha256" in label else "provided_package_sha256"
        file_count = label.get("provided_manifest_file_count", "—")
        lines.append(f"| {label['display_name']} | `{kind}` | `{label[kind]}` | {file_count} |")
    lines += ["", f"- 固定スコアSHA-256: `{summary['integrity']['scores_locked_sha256']}`",
        f"- 入力マニフェストSHA-256: `{summary['integrity']['asset_set_sha256']}`",
        f"- 固定順序SHA-256: `{summary['integrity']['schedule_sha256']}`",
        f"- 実行器SHA-256: `{summary['integrity']['orchestrator_sha256']}`",
        "- 前後の実測SHAは [source_hashes.csv](source_hashes.csv) と `summary.json` に収録。",
        "- 原本の `condition_mapping_supplied:false` は保持。今回の来歴は `provenance.json` に収録。", "",
        "## 公開ファイル", "",
        "| ファイル | 内容 |", "|---|---|",
        "| [summary.json](summary.json) | 固定スコア、全ケースの統計、636ケース実行、6反復集計、失敗、検証情報 |",
        "| [case_condition_stats.csv](case_condition_stats.csv) | 全ケース×A/Bの3回分の時間と統計 |",
        "| [case_trials.csv](case_trials.csv) | 636ケース実行の結果・CLI数・CLI時間合計 |",
        "| [trial_summary.csv](trial_summary.csv) | A/B×3回の計6行の集計 |",
        "| [timing_comparison_cases.csv](timing_comparison_cases.csv) | 各ケースの品質同等性・CLI数一致・中央値による時間上限比較 |",
        "| [timing_comparison_trials.csv](timing_comparison_trials.csv) | 同じ品質同等ケースの反復ごとの補助比較 |",
        "| [cli_observations.csv.xz](cli_observations.csv.xz) | 全CLI観測のCSVを可逆圧縮。時刻差、終了コード、標準出力・標準エラー、前後状態、record、errors |",
        "| [failures.csv](failures.csv) | 原ログの失敗理由を1理由1行で収録。失敗なしでもヘッダーを保持 |",
        "| [source_hashes.csv](source_hashes.csv) | binding/source_afterに記録された各スクリプトの実行前後SHA |",
        "| [provenance.json](provenance.json) | B3の来歴、対応既知、親提供digestと実測スクリプトSHAの区別 |",
        "| [all-logs.tar.xz](all-logs.tar.xz) | 実行ルートの全記録。原本は外部実行ルートに保持 |",
        "| [subjects.tar.xz](subjects.tar.xz) | 固定2subjectを内容検討せず機械的に保存 |",
        "| [README.md](README.md) | 元workspaceの絶対パスに依存しない再現手順 |",
        "| [MANIFEST.json](MANIFEST.json) / [ARTIFACTS.sha256](ARTIFACTS.sha256) | 公開ファイルの新マニフェストとSHA-256 |",
        "| [COMPRESSION.json](COMPRESSION.json) | 圧縮CSVのSHAと、展開後CSVのバイト数・SHAの同一性確認 |", "",
        "CLI観測CSVの列・行の順序、値、UTF-8 encoding、CSVの改行は保持しています。"
        "圧縮ファイル自体は `ARTIFACTS.sha256` で照合でき、展開後のバイト列の同一性は `COMPRESSION.json` に記録しています。"
        "読み方と検証手順は `README.md` を参照してください。", "",
        "## 全ケース×条件の3回統計", "",
        "単位は秒。中央値・平均・最小・最大・母標準偏差は、各反復のCLI時間合計3値から計算しています。"
        "成功数は原ログの `passed` の個数で、採点規則の再実行ではありません。", "",
    ]
    for subject, label in SUBJECTS.items():
        lines += [f"### {label['display_name']}", "",
            "| ケース | 成功回数 | CLI数（3回計） | 中央値 | 平均 | 最小 | 最大 | 母標準偏差 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for row in summary["case_condition_stats"]:
            if row["subject"] != subject:
                continue
            cells = [md(row["case_id"]), f"{row['recorded_passed_executions']}/{row['executions']}", str(row["cli_count_total"])]
            cells += [number(row[key]) for key in ("median_s", "mean_s", "min_s", "max_s", "population_stddev_s")]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execution-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--archive-subject-a", type=Path, required=True)
    parser.add_argument("--archive-subject-b", type=Path, required=True)
    args = parser.parse_args()
    root, out = args.execution_root.resolve(), args.output.resolve()
    if root == out or root in out.parents:
        parser.error("Publication must be outside the execution root")
    out.mkdir(parents=True, exist_ok=True)
    if (out / "summary.json").exists() or (out / "MANIFEST.json").exists():
        parser.error("Refusing to overwrite an already published summary")
    suite = root / "suite"
    result = suite / "results" / "replay"
    locked_path = result / "scores-locked.json"
    locked = read_json(locked_path)
    binding = read_json(result / "binding.json")
    for subject, archive_source in (("A", args.archive_subject_a), ("B", args.archive_subject_b)):
        if Path(binding["subjects"][subject]).resolve() != archive_source.resolve():
            raise ValueError("Archive source does not match the subject in this execution's recorded binding")
    recorded_lock_sha = (result / "scores-locked.sha256").read_text(encoding="utf-8").split()[0]
    if sha256(locked_path) != recorded_lock_sha:
        raise ValueError("The fixed score file does not match its lock SHA-256")
    integrity = verify_recorded_inputs(suite, binding, locked)
    integrity["scores_locked_sha256"] = recorded_lock_sha
    schedule = read_json(suite / "BLINDED_SCHEDULE.json")
    assignments = schedule["assignments"]
    expected_assignments = {(job["order"], job["subject"], job["case"], job["trial"]) for job in assignments}
    observed_assignments = set()
    case_trials, cli_rows, failure_rows, failed_trials = [], [], [], []
    results = sorted(result.glob("*/observations.json"))
    for path in results:
        raw = read_json(path)
        key = (raw["order"], raw["subject"], raw["id"], raw["trial"])
        if key in observed_assignments or key not in expected_assignments:
            raise ValueError(f"Unexpected or repeated case execution: {path.name}")
        observed_assignments.add(key)
        subject = raw["subject"]
        common = {"subject": subject, "condition": SUBJECTS[subject]["condition"],
                  "case_id": raw["id"], "kind": raw["kind"], "title": raw["title"],
                  "trial": raw["trial"], "order": raw["order"]}
        relative = str(path.relative_to(root))
        durations = []
        for index, obs in enumerate(raw["observations"], 1):
            elapsed = obs["elapsed_s"]
            if not isinstance(elapsed, (float, int)) or not math.isfinite(elapsed) or elapsed < 0:
                raise ValueError(f"Invalid recorded duration: {relative}")
            durations.append(elapsed)
            row = {**common, "observation_index": index, "stage": obs["stage"],
                   "returncode": obs["returncode"], "timed_out": obs.get("timed_out"),
                   "elapsed_s": elapsed, "command_json": json_cell(obs.get("command")),
                   "stdout": obs["stdout"], "stderr": obs["stderr"],
                   "before_json": json_cell(obs.get("before")), "after_json": json_cell(obs.get("after")),
                   "evidence_before_json": json_cell(obs.get("evidence_before")),
                   "evidence_after_json": json_cell(obs.get("evidence_after")),
                   "record_json": json_cell(obs.get("record")), "errors_json": json_cell(obs.get("errors")),
                   "observations_path": relative}
            cli_rows.append(row)
        case_row = {**common, "recorded_passed": raw["passed"], "cli_count": len(durations),
                    "case_cli_elapsed_s": total(durations), "failures_json": json_cell(raw["failures"]),
                    "harness_error": raw.get("harness_error", ""), "observations_path": relative}
        case_trials.append(case_row)
        if not raw["passed"]:
            failed_trials.append({**common, "failures": raw["failures"],
                                  "harness_error": raw.get("harness_error"), "observations_path": relative})
        for index, failure in enumerate(raw["failures"], 1):
            failure_rows.append({**common, "failure_index": index, "recorded_passed": raw["passed"],
                                 "failure": failure, "harness_error": raw.get("harness_error", ""),
                                 "observations_path": relative})
    if observed_assignments != expected_assignments:
        raise ValueError("The completed records do not cover the fixed execution schedule")
    case_trials.sort(key=lambda row: row["order"])
    cli_rows.sort(key=lambda row: (row["order"], row["observation_index"]))
    failure_rows.sort(key=lambda row: (row["order"], row["failure_index"]))
    failed_trials.sort(key=lambda row: row["order"])
    case_ids = sorted({row["case_id"] for row in case_trials})
    case_stats, trial_summaries, source_hashes, coherence = [], [], [], []
    for subject in SUBJECTS:
        selected = [row for row in case_trials if row["subject"] == subject]
        locked_subject = locked["subjects"][subject]
        coherence.append({"subject": subject, "locked_execution_count_matches": locked_subject["executions"] == len(selected),
                          "locked_passed_count_matches": locked_subject["passed_executions"] == sum(row["recorded_passed"] for row in selected)})
        for case_id in case_ids:
            rows = sorted((row for row in selected if row["case_id"] == case_id), key=lambda row: row["trial"])
            if [row["trial"] for row in rows] != [1, 2, 3]:
                raise ValueError("A case/condition does not have exactly three fixed repetitions")
            elapsed = [row["case_cli_elapsed_s"] for row in rows]
            item = {"subject": subject, "condition": SUBJECTS[subject]["condition"], "case_id": case_id,
                    "kind": rows[0]["kind"], "title": rows[0]["title"], "executions": len(rows),
                    "recorded_passed_executions": sum(row["recorded_passed"] for row in rows),
                    "all_recorded_trials_passed": all(row["recorded_passed"] for row in rows),
                    "cli_count_total": sum(row["cli_count"] for row in rows)}
            for row in rows:
                item[f"trial_{row['trial']}_cli_count"] = row["cli_count"]
                item[f"trial_{row['trial']}_s"] = row["case_cli_elapsed_s"]
            item.update(distribution(elapsed))
            case_stats.append(item)
        for trial in (1, 2, 3):
            rows = [row for row in selected if row["trial"] == trial]
            elapsed = [row["case_cli_elapsed_s"] for row in rows]
            grade = locked_subject["trials"][str(trial)]
            item = {"subject": subject, "condition": SUBJECTS[subject]["condition"], "trial": trial,
                    "case_executions": len(rows), "recorded_passed_executions": sum(row["recorded_passed"] for row in rows),
                    "recorded_failed_executions": sum(not row["recorded_passed"] for row in rows),
                    "locked_passed_executions": grade["passed"], "locked_total_executions": grade["total"],
                    "cli_count": sum(row["cli_count"] for row in rows), "sum_case_cli_elapsed_s": total(elapsed),
                    "harness_error_count": sum(bool(row["harness_error"]) for row in rows), **distribution(elapsed, "case_")}
            trial_summaries.append(item)
        before, after = binding["source_before"][subject], locked["source_after"][subject]
        for name in sorted(set(before) | set(after)):
            source_hashes.append({"subject": subject, "condition": SUBJECTS[subject]["condition"],
                                  "script": name, "before_sha256": before.get(name), "after_sha256": after.get(name),
                                  "unchanged": before.get(name) == after.get(name)})
    timing_comparison = compare_quality_equivalent_timing(case_stats, case_trials)
    portable_replay = read_json(root / "portable-replay.json")
    if portable_replay["execution_environment"] != binding["environment"]:
        raise ValueError("Recorded wrapper and binding environments disagree")
    provenance = {
        "publication_id": "final-known-regression",
        "candidate_revision": "B3",
        "evaluation_kind": "known_regression",
        "mapping_known_during_execution": True,
        "is_unseen_evaluation": False,
        "condition_mapping_supplied_in_raw_binding": binding.get("condition_mapping_supplied"),
        "condition_mapping_supplied_in_raw_locked_scores": locked.get("condition_mapping_supplied"),
        "raw_blinding_metadata_explanation": PROVENANCE_NOTE,
        "subjects": SUBJECTS,
        "provided_digests_definition": {
            "A": "Parent-provided package SHA-256; construction definition not supplied; not independently recomputed by publisher",
            "B": "Parent-provided frozen B3 manifest SHA-256 for 41 files; distinct from measured per-script hashes; not independently recomputed by publisher",
        },
        "recorded_source_sha256_definition": "Per-file SHA-256 of skills/feature-verify/scripts/*.py recorded by the fixed harness before/after execution",
        "grade_source": "Unmodified suite/results/replay/scores-locked.json; grader not rerun",
        "input_scorer_schedule_modified": False,
        "subject_source_handling": "Mechanically archived; contents not inspected or evaluated by publisher",
    }
    summary = {
        "schema_version": 1,
        "title": "最終候補B3：既知106ケースの回帰評価",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        **provenance,
        "counts": {"cases": len(case_ids), "expected_cases": EXPECTED_CASES,
                   "case_trial_rows": len(case_trials), "expected_case_trial_rows": EXPECTED_TRIAL_ROWS,
                   "cli_rows": len(cli_rows), "expected_cli_rows": EXPECTED_CLI_ROWS,
                   "case_condition_rows": len(case_stats), "trial_summary_rows": len(trial_summaries),
                   "failed_case_trial_rows": len(failed_trials), "failure_reason_rows": len(failure_rows),
                   "expected_counts_match": len(case_ids) == EXPECTED_CASES and len(case_trials) == EXPECTED_TRIAL_ROWS and len(cli_rows) == EXPECTED_CLI_ROWS},
        "timing": {"definition": TIMING_NOTE, "all_cli_elapsed_s": total(row["elapsed_s"] for row in cli_rows),
                   "harness_overall_elapsed_s": locked["elapsed_s"], "population_stddev_ddof": 0,
                   "repetitions_per_case_condition": 3, "recorded_cli_elapsed_precision_decimals": 4,
                   "subject_cli_totals": {s: {"cli_count": sum(row["subject"] == s for row in cli_rows),
                       "sum_cli_elapsed_s": total(row["elapsed_s"] for row in cli_rows if row["subject"] == s)} for s in SUBJECTS}},
        "integrity": integrity,
        "recorded_counts_coherence": coherence,
        "locked_scores": locked,
        "recorded_binding": binding,
        "execution_context": {
            "replay_wrapper_relative_path": "../replay_independent.py",
            "replay_wrapper_sha256": sha256(out.parent / "replay_independent.py"),
            "python": binding["python"],
            "environment_shared_by_both_subjects": True,
            "common_environment": binding["environment"],
            "portable_replay": portable_replay,
            "execution": "Fixed randomized schedule; sequential execution; no concurrent subjects and no automatic retries",
        },
        "source_hashes": source_hashes,
        "trial_summaries": trial_summaries,
        "quality_equivalent_timing": timing_comparison,
        "case_condition_stats": case_stats,
        "case_trials": case_trials,
        "failed_case_trials": failed_trials,
        "cli_observation_data": {"file": "cli_observations.csv.xz", "rows": len(cli_rows),
                                 "format": "csv", "compression": "xz", "encoding": "utf-8",
                                 "newline_parameter": "", "csv_record_separator": "CRLF",
                                 "compression_metadata": "COMPRESSION.json",
                                 "all_raw_logs": "all-logs.tar.xz", "archive_root": "recorded-run/"},
    }
    write_json(out / "provenance.json", provenance)
    write_json(out / "summary.json", summary)
    (out / "summary.md").write_text(build_markdown(summary), encoding="utf-8")
    write_csv(out / "case_condition_stats.csv", case_stats, list(case_stats[0]))
    write_csv(out / "case_trials.csv", case_trials, list(case_trials[0]))
    write_csv(out / "trial_summary.csv", trial_summaries, list(trial_summaries[0]))
    write_csv(out / "timing_comparison_cases.csv", timing_comparison["case_comparisons"], list(timing_comparison["case_comparisons"][0]))
    trial_comparisons = timing_comparison["eligible_trial_comparisons"]
    trial_comparison_fields = ["case_id", "kind", "trial", "quality_eligible", "cli_counts_match_all_six", "baseline_order",
                              "candidate_order", "baseline_cli_count", "candidate_cli_count", "baseline_case_cli_elapsed_s",
                              "candidate_case_cli_elapsed_s", "threshold_s", "exceeds_threshold"]
    write_csv(out / "timing_comparison_trials.csv", trial_comparisons, trial_comparison_fields)
    compression = write_csv_xz(out / "cli_observations.csv.xz", cli_rows, list(cli_rows[0]))
    write_json(out / "COMPRESSION.json", compression)
    failure_fields = ["subject", "condition", "case_id", "kind", "title", "trial", "order", "failure_index",
                      "recorded_passed", "failure", "harness_error", "observations_path"]
    write_csv(out / "failures.csv", failure_rows, failure_fields)
    write_csv(out / "source_hashes.csv", source_hashes, list(source_hashes[0]))
    original = out / "original-metadata"
    original.mkdir(exist_ok=False)
    for name in ("scores-locked.json", "scores-locked.sha256", "binding.json"):
        shutil.copyfile(result / name, original / name)
    for name in ("ASSETS.sha256", "SEAL.json", "BLINDED_SCHEDULE.json", "BLINDED_SCHEDULE.sha256"):
        shutil.copyfile(suite / name, original / name)
    shutil.copyfile(root / "portable-replay.json", original / "portable-replay.json")
    print(json.dumps({"phase": "aggregation_complete", "counts": summary["counts"]}), flush=True)
    make_archive(out / "all-logs.tar.xz", [(root, "recorded-run")])
    print(json.dumps({"phase": "logs_archived", "bytes": (out / "all-logs.tar.xz").stat().st_size}), flush=True)
    make_archive(out / "subjects.tar.xz", [(args.archive_subject_a.resolve(), "subjects/A"),
                                           (args.archive_subject_b.resolve(), "subjects/B")])
    print(json.dumps({"phase": "subjects_archived", "bytes": (out / "subjects.tar.xz").stat().st_size}), flush=True)
    artifacts = []
    for path in sorted(out.rglob("*")):
        if not path.is_file() or path.name in {"MANIFEST.json", "ARTIFACTS.sha256"} or "__pycache__" in path.parts:
            continue
        artifacts.append({"path": str(path.relative_to(out)), "bytes": path.stat().st_size, "sha256": sha256(path)})
    manifest = {
        "schema_version": 1,
        "publication_id": "final-known-regression",
        "candidate_revision": "B3",
        "evaluation_kind": "known_regression",
        "mapping_known_during_execution": True,
        "created_at_utc": summary["created_at_utc"],
        "grade_source_sha256": recorded_lock_sha,
        "replay_wrapper": {"relative_path": "../replay_independent.py", "sha256": sha256(out.parent / "replay_independent.py")},
        "archive_contents": {"all-logs.tar.xz": "Complete external execution root, under recorded-run/",
                             "subjects.tar.xz": "Fixed source trees under subjects/A/ and subjects/B/; no source inspection"},
        "archive_metadata": "uid/gid/mtime normalized to zero; symlinks preserved, not followed; files retained without content changes",
        "manifest_coverage": "All published files except this manifest and ARTIFACTS.sha256; ARTIFACTS.sha256 additionally includes this manifest",
        "artifacts": artifacts,
    }
    write_json(out / "MANIFEST.json", manifest)
    lines = [f"{item['sha256']}  {item['path']}" for item in artifacts]
    lines.append(f"{sha256(out / 'MANIFEST.json')}  MANIFEST.json")
    (out / "ARTIFACTS.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"phase": "publication_complete", "output": str(out),
                      "archives": [item for item in artifacts if item["path"].endswith(".tar.xz")],
                      "counts": summary["counts"], "locked_subject_scores": locked["subjects"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
