#!/usr/bin/env python3
"""Summarize benchmark_pairs.measure_pair results without discarding raw samples.

Each input JSON must contain a workloads mapping. A workload may be a measurement
directly, or contain nested measurements with before/after metric distributions.
All original input JSON, including samples, metadata and previously reported
ratios, is embedded in the output. Existing ratio summaries are not substituted
for a fresh calculation from the paired samples.

Wall/CPU inference uses after / before ratios of means and nearest-rank P50,
P95 and P99. The same pair indices are resampled on both sides. IID and circular
moving-block bootstraps are reported separately. A confidence interval containing
1 is inconclusive; it never proves equivalence or non-inferiority. Sparse tail
order statistics are flagged: resampling cannot supply unobserved tail events.
No inference is made about maximum latency, RSS or production performance.
"""
import argparse
import datetime
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import statistics
import sys


TIME_METRICS = ("wall_s", "cpu_s")
LABELS = {"improvement_evidence": "改善の証拠", "regression_evidence": "悪化の証拠",
          "inconclusive": "不確定", "not_measured": "未測定"}


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def digest_bytes(value):
    return hashlib.sha256(value).hexdigest()


def stable_seed(base_seed, *parts):
    value = json.dumps([base_seed, *parts], ensure_ascii=True, separators=(",", ":"))
    return int.from_bytes(hashlib.sha256(value.encode("ascii")).digest()[:8], "big")


def sample_quantile(ordered, probability):
    """Nearest rank, matching benchmark_pairs.distribution."""
    return ordered[max(0, math.ceil(len(ordered) * probability) - 1)]


def bootstrap_quantile(ordered, probability):
    """Linear interpolation between sorted bootstrap estimates (index (B - 1) p)."""
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def describe(values):
    if not values:
        return {"count": 0, "mean": None, "median": None, "p50": None, "p95": None,
                "p99": None, "min": None, "max": None, "stdev": None}
    ordered = sorted(values)
    return {"count": len(values), "mean": statistics.mean(values), "median": statistics.median(values),
            "p50": sample_quantile(ordered, .50), "p95": sample_quantile(ordered, .95),
            "p99": sample_quantile(ordered, .99), "min": ordered[0], "max": ordered[-1],
            "stdev": statistics.stdev(values) if len(values) > 1 else None}


def extract_samples(distribution, location):
    if not isinstance(distribution, dict) or not isinstance(distribution.get("samples"), list):
        raise ValueError(f"{location}: expected a distribution containing a samples list")
    values = distribution["samples"]
    if any(type(value) not in (int, float) or not math.isfinite(value) or value < 0 for value in values):
        raise ValueError(f"{location}: samples must be finite nonnegative numbers, not booleans")
    return values


def decision(interval, usable=True):
    if not usable or interval is None:
        status = "inconclusive"
    elif interval[1] < 1:
        status = "improvement_evidence"
    elif interval[0] > 1:
        status = "regression_evidence"
    else:
        status = "inconclusive"
    return {"status": status, "label_ja": LABELS[status]}


def bootstrap_ratio(before, after, repetitions, seed, confidence, block_length=None, quantile=None):
    """Paired bootstrap of a mean/nearest-rank quantile ratio, preserving local block ordering."""
    count = len(before)
    output = {"method": "iid" if block_length is None else "circular_moving_block",
              "estimator": "mean" if quantile is None else f"p{round(quantile * 100)}",
              "block_length": block_length, "pairs": count, "repetitions": repetitions,
              "seed": seed, "confidence_level": confidence, "interval": None,
              "undefined_resamples": 0, "usable_for_evidence": True, "limitations": []}
    if count < 2:
        output["usable_for_evidence"] = False
        output["limitations"].append("At least two paired measurements are required for resampling inference.")
        output.update(decision(None))
        return output
    if any(value <= 0 for value in before + after):
        output["usable_for_evidence"] = False
        output["limitations"].append(
            "A timing sample is zero; clock resolution or an undefined ratio prevents ratio inference.")
        output.update(decision(None))
        return output
    if block_length is not None and count < 2 * block_length:
        output["usable_for_evidence"] = False
        output["limitations"].append(
            "Fewer than two requested block lengths are observed; the block interval is not treated as evidence.")
    rng = random.Random(seed)
    estimates = []
    population = range(count)
    for _ in range(repetitions):
        if block_length is None:
            indexes = rng.choices(population, k=count)
        else:
            indexes = []
            while len(indexes) < count:
                start = rng.randrange(count)
                length = min(block_length, count - len(indexes))
                indexes.extend((start + offset) % count for offset in range(length))
        if quantile is None:
            denominator = math.fsum(before[index] for index in indexes)
            numerator = math.fsum(after[index] for index in indexes)
        else:
            denominator = sample_quantile(sorted(before[index] for index in indexes), quantile)
            numerator = sample_quantile(sorted(after[index] for index in indexes), quantile)
        if denominator <= 0 or not math.isfinite(denominator) or not math.isfinite(numerator):
            output["undefined_resamples"] += 1
        else:
            ratio = numerator / denominator
            if not math.isfinite(ratio):
                output["undefined_resamples"] += 1
            else:
                estimates.append(ratio)
    if output["undefined_resamples"] or not estimates:
        output["usable_for_evidence"] = False
        output["limitations"].append("One or more undefined bootstrap ratios prevent a complete percentile interval.")
    else:
        estimates.sort()
        tail = (1 - confidence) / 2
        output["interval"] = [bootstrap_quantile(estimates, tail), bootstrap_quantile(estimates, 1 - tail)]
        if estimates[0] == estimates[-1]:
            output["limitations"].append(
                "The empirical bootstrap distribution is degenerate; it cannot estimate unobserved variation.")
    output.update(decision(output["interval"], output["usable_for_evidence"]))
    return output


def consensus(methods):
    statuses = [method["status"] for method in methods.values()]
    usable = all(method["usable_for_evidence"] for method in methods.values())
    if usable and statuses and all(status == "improvement_evidence" for status in statuses):
        status = "improvement_evidence"
        explanation = "All requested bootstrap intervals are strictly below 1."
    elif usable and statuses and all(status == "regression_evidence" for status in statuses):
        status = "regression_evidence"
        explanation = "All requested bootstrap intervals are strictly above 1."
    else:
        status = "inconclusive"
        explanation = ("At least one interval includes 1, a method lacks enough data, or methods disagree. "
                       "This does not establish equivalence or non-inferiority.")
    return {"status": status, "label_ja": LABELS[status], "explanation": explanation,
            "any_regression_signal": "regression_evidence" in statuses,
            "any_improvement_signal": "improvement_evidence" in statuses}


def ratio_analysis(before, after, args, source_hash, path, metric, quantile=None):
    estimator = "mean" if quantile is None else f"p{round(quantile * 100)}"
    ratio_key = "mean_ratio_after_over_before" if quantile is None else "quantile_ratio_after_over_before"
    change_key = "mean_change_pct" if quantile is None else "quantile_change_pct"
    if not before:
        return {"estimator": estimator, ratio_key: None, change_key: None, "bootstrap": {},
                "assessment": {"status": "not_measured", "label_ja": LABELS["not_measured"]}}
    denominator = statistics.mean(before) if quantile is None else sample_quantile(sorted(before), quantile)
    numerator = statistics.mean(after) if quantile is None else sample_quantile(sorted(after), quantile)
    ratio = numerator / denominator if denominator > 0 else None
    if ratio is not None and not math.isfinite(ratio):
        ratio = None
    methods = {}
    for name, length in [("iid", None), *[(f"circular_block_{size}", size) for size in args.block_lengths]]:
        seed = stable_seed(args.seed, source_hash, path, metric, name)
        # The seed intentionally excludes the estimator: mean and quantiles
        # reuse the same resampled indices for a given metric and method.
        methods[name] = bootstrap_ratio(before, after, args.repetitions, seed, args.confidence, length, quantile)
    result = {"estimator": estimator, ratio_key: ratio,
              change_key: 100 * (ratio - 1) if ratio is not None else None,
              "bootstrap": methods, "assessment": consensus(methods)}
    if quantile is not None:
        rank = math.ceil(len(before) * quantile)
        slots = len(before) - rank + 1
        sparse = slots < 5
        result["tail_resolution"] = {
            "probability": quantile, "sample_count": len(before), "nearest_rank_one_based": rank,
            "upper_tail_order_slots_including_quantile": slots,
            "nominal_exceedance_count_n_times_one_minus_p": len(before) * (1 - quantile),
            "sparse_tail_warning": sparse,
            "warning_rule": "fewer than 5 upper-tail order positions; a descriptive warning, not a hypothesis test",
            "limitations": [
                "The interval resamples only observed pairs; it cannot estimate missing extreme events.",
                "A sparse empirical tail can yield unstable or degenerate percentile intervals.",
                "These intervals do not establish tail equivalence or non-inferiority."]}
        if sparse:
            result["tail_resolution"]["limitations"].append(
                f"Only {slots} order position(s) lie at or above this nearest-rank quantile; "
                "any directional bootstrap evidence is conditional on this sparse observed tail.")
    return result


def find_measurements(value, path=()):
    if not isinstance(value, dict):
        return
    if isinstance(value.get("before"), dict) and isinstance(value.get("after"), dict):
        if any(isinstance(item, dict) and "samples" in item for item in value["before"].values()):
            yield path, value
            return
    for key, item in value.items():
        if isinstance(item, dict):
            yield from find_measurements(item, (*path, key))


def analyze_measurement(pair, path, args, source_hash):
    sides = {side: pair[side] for side in ("before", "after")}
    keys = {side: {key for key, value in values.items() if isinstance(value, dict) and "samples" in value}
            for side, values in sides.items()}
    if keys["before"] != keys["after"]:
        raise ValueError(f"{path}: before/after metric names differ")
    metrics = {}
    for name in sorted(keys["before"]):
        before, after = (extract_samples(sides[side][name], f"{path}/{side}/{name}")
                         for side in ("before", "after"))
        if len(before) != len(after):
            raise ValueError(f"{path}/{name}: unequal sample counts cannot be paired")
        summaries = {"before": describe(before), "after": describe(after)}
        deltas = [right - left for left, right in zip(before, after)]
        observed = {key + "_difference": (summaries["after"][key] - summaries["before"][key]
                                           if before else None)
                    for key in ("mean", "p50", "p95", "p99", "max")}
        denominator = summaries["before"]["mean"]
        observed["mean_change_pct"] = (100 * (summaries["after"]["mean"] / denominator - 1)
                                       if denominator is not None and denominator > 0 else None)
        entry = {**summaries, "observed_changes": observed,
                 "paired_differences_after_minus_before": {**describe(deltas), "samples": deltas}}
        if name in TIME_METRICS:
            entry["mean_ratio_inference"] = ratio_analysis(before, after, args, source_hash, path, name)
            entry["quantile_ratio_inference"] = {
                label: ratio_analysis(before, after, args, source_hash, path, name, probability)
                for label, probability in (("p50", .50), ("p95", .95), ("p99", .99))}
        if name in ("heap_peak_bytes", "heap_current_bytes"):
            entry["units"] = "bytes"
            entry["allocation_observation"] = (
                "not_measured" if not deltas else "all_pairs_equal" if all(value == 0 for value in deltas)
                else "no_pair_increased" if all(value <= 0 for value in deltas)
                else "no_pair_decreased" if all(value >= 0 for value in deltas)
                else "mixed_pair_differences")
            entry["allocation_scope"] = "Observed Python allocations only; no equivalence or RSS inference."
        metrics[name] = entry
    wall = metrics.get("wall_s")
    throughput = None
    if wall:
        bmean, amean = wall["before"]["mean"], wall["after"]["mean"]
        bps = 1 / bmean if bmean is not None and bmean > 0 else None
        aps = 1 / amean if amean is not None and amean > 0 else None
        throughput = {"before_per_s": bps, "after_per_s": aps,
                      "ratio_after_over_before": aps / bps if aps is not None and bps is not None else None,
                      "change_pct": 100 * (aps / bps - 1) if aps is not None and bps is not None else None,
                      "definition": "1 / mean normalized wall time; not an independent throughput experiment."}
    return {"path": list(path), "measurement_metadata": {
                key: value for key, value in pair.items() if key not in ("before", "after", "ratios")},
            "metrics": metrics, "throughput": throughput}


def analyze_source(path, args):
    raw_bytes = path.read_bytes()
    original = json.loads(raw_bytes)
    if not isinstance(original, dict) or not isinstance(original.get("workloads"), dict):
        raise ValueError(f"{path}: expected a JSON object with a workloads mapping")
    source_hash = digest_bytes(raw_bytes)
    measurements = list(find_measurements(original["workloads"]))
    if not measurements:
        raise ValueError(f"{path}: no paired measurements found in workloads")
    analyzed = [analyze_measurement(pair, location, args, source_hash) for location, pair in measurements]
    return {"source_path": str(path.resolve()), "source_sha256": source_hash,
            "measurements": analyzed, "raw": original}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path, nargs="+")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--repetitions", type=positive, default=2000)
    parser.add_argument("--seed", type=int, default=908172)
    parser.add_argument("--block-lengths", type=positive, nargs="+", default=[5, 20])
    parser.add_argument("--confidence", type=float, default=.95)
    args = parser.parse_args()
    if not 0 < args.confidence < 1 or args.repetitions < 2:
        parser.error("confidence must be between 0 and 1, and repetitions must be at least 2")
    if len(set(args.block_lengths)) != len(args.block_lengths):
        parser.error("block lengths must be distinct")
    result = {"format": "paired-performance-analysis/1",
              "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "python": platform.python_version(), "platform": platform.platform(),
              "analysis_script_sha256": digest_bytes(Path(__file__).read_bytes()),
              "settings": {"bootstrap_repetitions": args.repetitions, "confidence_level": args.confidence,
                           "base_seed": args.seed, "circular_block_lengths": args.block_lengths,
                           "sample_quantiles": "nearest rank, ceil(n*p)-1; median also reported separately",
                           "bootstrap_quantiles": "linear interpolation at sorted index (B-1)*p",
                           "seed_derivation": "first 8 SHA-256 bytes of JSON [seed,input_sha256,path,metric,method]",
                           "paired_estimators": "mean and nearest-rank P50/P95/P99(after) / the same statistic(before)",
                           "pairing": "same resampled indices for before/after and for all estimators of one metric/method",
                           "circular_block_sampling": "uniform random starts, wrapping at the end, truncated to n pairs",
                           "minimum_block_evidence": "at least 2 * block_length observed pairs",
                           "sparse_tail_warning": "fewer than 5 order positions at or above the requested quantile",
                           "consensus": "all requested usable methods must put the entire interval on the same side of 1"},
              "interpretation": [
                  "An interval containing 1 is inconclusive, not proof of equivalence or non-inferiority.",
                  "No equivalence margin was prespecified or tested.",
                  "Separate inference is reported for mean and nearest-rank P50/P95/P99 ratios; maxima remain descriptive.",
                  "Tail intervals are conditional on the observed order statistics; sparse P95/P99 samples cannot reveal unobserved tails.",
                  "Bootstrap inference assumes the observed paired sequence represents the workload; it cannot certify other environments.",
                  "Circular blocks provide sensitivity to short-range dependence, not a guarantee of independence or stationarity.",
                  "Intervals are individual metric/workload intervals, without simultaneous multiple-comparison correction.",
                  "Batch-normalized quantiles are not single-request latency tails when batch > 1.",
                  "Raw input JSON and all original samples are preserved under each source's raw key."],
              "sources": [analyze_source(path, args) for path in args.inputs]}
    encoded = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    else:
        sys.stdout.write(encoded)


if __name__ == "__main__":
    main()
