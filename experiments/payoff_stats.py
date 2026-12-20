"""Paired comparisons of measured renders, with separate projections for repeated use."""

from collections import defaultdict
from math import ceil, fsum, isfinite
from statistics import mean, median

POLICIES = ("restart", "reuse", "adaptive")
STABLE = ("spp", "sha256", "rmse", "passed", "predicted_pass", "reference_noise")


def _validate_trial(row: dict, metered: bool) -> None:
    spp = row["spp"]
    if type(spp) is not int or spp <= 0 or spp & (spp - 1):
        raise ValueError("Expected a positive power of two for spp")
    if type(row["repeat"]) is not int or row["repeat"] < 1:
        raise ValueError("Repeat numbers start at 1")
    if row["method"] in POLICIES:
        if type(row["predicted_pass"]) is not bool:
            raise ValueError("Missing predicted quality decision")
    elif row["method"] != f"fixed-{spp}" or row["predicted_pass"] is not None:
        raise ValueError("Invalid fixed method or sample count")
    if type(row["passed"]) is not bool or not row["sha256"]:
        raise ValueError("Missing audit decision or output hash")
    for key in ("rmse", "reference_noise"):
        if not isfinite(row[key]) or row[key] < 0:
            raise ValueError(f"Invalid {key}")
    if not isfinite(row["time_ms"]) or row["time_ms"] <= 0:
        raise ValueError("Invalid elapsed time")
    energy = row["energy_j"]
    if (energy is not None) != metered:
        raise ValueError("Partial energy coverage")
    if metered and (not isfinite(energy) or energy <= 0):
        raise ValueError("Invalid energy measurement")


def _collapse(rows: list[dict], repeats: int) -> dict:
    numbers = {row["repeat"] for row in rows}
    if len(rows) != repeats or len(numbers) != repeats:
        raise ValueError("Missing or repeated timing measurement")
    first = rows[0]
    if any(row[key] != first[key] for row in rows[1:] for key in STABLE):
        raise ValueError(f"Unstable output or quality in {first['method']} repeats")
    result = {key: first[key] for key in STABLE}
    result["time_ms"] = median(row["time_ms"] for row in rows)
    result["energy_j"] = None
    if first["energy_j"] is not None:
        result["energy_j"] = median(row["energy_j"] for row in rows)
    return result


def _aggregate(blocks: list[dict], methods: list[str], baseline: str) -> list[dict]:
    """All blocks contribute to cost, including those that failed the audit."""
    base_ms = fsum(block[baseline]["time_ms"] for block in blocks) / len(blocks)
    results = []
    for method in methods:
        rows = [block[method] for block in blocks]
        passed = sum(row["passed"] for row in rows)
        total_ms = fsum(row["time_ms"] for row in rows)
        mean_ms = total_ms / len(rows)
        total_j = None
        if rows[0]["energy_j"] is not None:
            total_j = fsum(row["energy_j"] for row in rows)
        false_accepts = None
        if method in POLICIES:
            false_accepts = sum(row["predicted_pass"] and not row["passed"] for row in rows)
        results.append({
            "method": method,
            "cases": len(rows),
            "passed": passed,
            "false_accepts": false_accepts,
            "mean_ms": mean_ms,
            "mean_j": total_j / len(rows) if total_j is not None else None,
            "mean_spp": mean(row["spp"] for row in rows),
            "mean_rmse": mean(row["rmse"] for row in rows),
            "max_rmse": max(row["rmse"] for row in rows),
            "vs_baseline_pct": 100 * (base_ms - mean_ms) / base_ms,
            "ms_per_success": total_ms / passed if passed else None,
            "j_per_success": total_j / passed if passed and total_j is not None else None,
        })
    return results


def _break_even(first: float, subsequent: float, baseline: float) -> int | None:
    """First series length whose projected cost is at most that of the baseline."""
    if first <= baseline:
        return 1
    if subsequent >= baseline:
        return None
    return 1 + ceil((first - baseline) / (baseline - subsequent))


def _pair(block: dict, baseline: str) -> dict:
    reuse = block["reuse"]
    chosen = block[f"fixed-{reuse['spp']}"]
    compared = {
        "reuse": reuse,
        "restart": block["restart"],
        "adaptive": block["adaptive"],
        "baseline": block[baseline],
        "chosen_fixed": chosen,
    }
    result = {"baseline": baseline, "reference_noise": reuse["reference_noise"]}
    for name, row in compared.items():
        result[f"{name}_spp"] = row["spp"]
        result[f"{name}_ms"] = row["time_ms"]
        result[f"{name}_j"] = row["energy_j"]
        result[f"{name}_rmse"] = row["rmse"]
        result[f"{name}_passed"] = row["passed"]
        if name != "reuse":
            result[f"saved_vs_{name}_ms"] = row["time_ms"] - reuse["time_ms"]

    # The oracle knows the independent audit outcomes and is a diagnostic only.
    valid = [row for key, row in block.items() if key.startswith("fixed-") and row["passed"]]
    fastest = min(valid, key=lambda x: (x["time_ms"], x["spp"]), default=None)
    result["oracle_fixed_ms"] = fastest["time_ms"] if fastest else None
    result["oracle_fixed_spp"] = fastest["spp"] if fastest else None

    # Later frames are modeled at the one-shot cost of the selected sample count.
    first, later, base = reuse["time_ms"], chosen["time_ms"], block[baseline]["time_ms"]
    eligible = reuse["passed"] and chosen["passed"] and block[baseline]["passed"]
    result["break_even_frames"] = _break_even(first, later, base) if eligible else None
    result["projected_reuse_10_ms"] = first + 9 * later if eligible else None
    result["projected_baseline_10_ms"] = 10 * base if eligible else None
    return result


def summarize(trials: list[dict], baseline: str) -> tuple[list[dict], list[dict], list[dict]]:
    """Reduce timing repeats first, then assign equal weight to each view and seed."""
    if not trials:
        raise ValueError("No trials to compare")
    grouped = defaultdict(lambda: defaultdict(list))
    metered = trials[0]["energy_j"] is not None
    for row in trials:
        _validate_trial(row, metered)
        grouped[row["view"], row["seed"]][row["method"]].append(row)

    fixed = {row["method"] for row in trials if row["method"].startswith("fixed-")}
    if baseline not in fixed:
        raise ValueError("Expected a measured fixed baseline")
    methods = sorted(fixed, key=lambda name: int(name.removeprefix("fixed-"))) + list(POLICIES)
    repeats = max(row["repeat"] for row in trials)
    by_view = defaultdict(list)
    blocks = []
    paired = []
    for (view, seed), observations in sorted(grouped.items()):
        if observations.keys() != set(methods):
            raise ValueError(f"Incomplete method grid for {view}, seed {seed}")
        block = {name: _collapse(observations[name], repeats) for name in methods}
        if len({row["reference_noise"] for row in block.values()}) != 1:
            raise ValueError("Inconsistent audit references in a paired comparison")
        selected = block["reuse"]["spp"]
        if selected != block["restart"]["spp"] or f"fixed-{selected}" not in fixed:
            raise ValueError("Sample counts do not match between paired controls")
        blocks.append(block)
        by_view[view].append(block)
        paired.append({"view": view, "seed": seed, **_pair(block, baseline)})

    views = []
    for view, subset in by_view.items():
        noise = mean(block[baseline]["reference_noise"] for block in subset)
        for row in _aggregate(subset, methods, baseline):
            views.append({"view": view, "reference_noise": noise, **row})
    return _aggregate(blocks, methods, baseline), views, paired
