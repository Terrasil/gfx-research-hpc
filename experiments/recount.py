"""Recount HPC-01-CPU results from a ZIP in memory, without executing archived code."""

from __future__ import annotations

import argparse
import csv
import io
import itertools
import json
import math
import random
import re
import zipfile
from pathlib import Path
from statistics import mean, median

# Prespecified counts from the eight seeds of series A. These are replayed costs.
HISTORY = {"platform-control": 16, "platform-moved": 10, "bistro-moved": 8}
METHODS = [f"fixed-{n}" for n in (4, 6, 8, 10, 12, 14, 16, 24, 32)] + ["reuse", "reuse20", "gate"]
SEEDS = [42611, 58271, 62347, 75641]
LIMIT = 0.14
FILES = {"manifest.json", "raw.csv", "paired.csv", "summary.csv", "PODSUMOWANIE.txt"}
FIELDS = "view seed method spp ms energy_j pilot_error prediction rmse passed reference_noise sha256"
SUMMARY = (
    "view method cases passed lost_vs_16 gained_vs_16 false_accepts mean_spp mean_ms "
    "mean_rmse max_rmse saved_vs_16_pct mean_j"
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def table(content, fields):
    rows = csv.DictReader(io.StringIO(content), strict=True)
    require(sorted(rows.fieldnames or ()) == sorted(fields.split()), "Incorrect CSV header")
    for row in rows:
        require(None not in row and None not in row.values(), "Malformed CSV row")
        yield row


def close(a, b):
    return math.isclose(float(a), float(b), rel_tol=1e-11, abs_tol=1e-11)


def validate_decision(row):
    method = row["method"]
    if method.startswith("fixed-"):
        require(not row["pilot_error"] and not row["prediction"], "Unexpected fixed prediction")
        spp = int(method[6:])
    else:
        error = float(row["pilot_error"])
        require(math.isfinite(error) and error >= 0, "Invalid pilot estimate")
        if method == "gate":
            spp = 4 if error <= 0.7 * LIMIT else 16
        else:
            spp = 4
            bound = LIMIT / 1.2 if method == "reuse20" else LIMIT
            while spp < 32 and error * math.sqrt(4 / spp) > bound:
                spp *= 2
        predicted = error * math.sqrt(4 / spp) * (1.2 if method == "reuse20" else 1)
        require(close(row["prediction"], predicted), "Incorrect prediction")
    require(int(row["spp"]) == spp, "Incorrect sample count")


def recount_rows(data, meta):
    cases = list(itertools.product(HISTORY, SEEDS))
    trials = {}
    for view, seed in cases:
        for repeat in range(1, 4):
            order = METHODS.copy()
            random.Random(f"{meta['order_seed']}/{view}/{seed}/{repeat}").shuffle(order)
            for position, method in enumerate(order, 1):
                trials[view, seed, method, repeat] = position
    groups = {}
    for row in table(data["raw.csv"], FIELDS + " repeat position"):
        key = row["view"], int(row["seed"]), row["method"]
        position = trials.pop((*key, int(row["repeat"])), None)
        require(position == int(row["position"]), "Unknown, duplicate or misordered trial")
        time, error = float(row["ms"]), float(row["rmse"])
        require(time > 0 and math.isfinite(time), "Invalid timing")
        require(error >= 0 and math.isfinite(error), "Invalid RMSE")
        require(row["passed"] == str(error <= LIMIT), "Incorrect quality flag")
        require(re.fullmatch("[0-9a-f]{64}", row["sha256"]), "Invalid image digest")
        noise = float(row["reference_noise"])
        require(math.isfinite(noise) and noise >= 0 and not row["energy_j"], "Invalid metadata")
        require(close(noise, meta["views"][key[0]]["reference_noise"]), "Reference mismatch")
        groups.setdefault(key, []).append(row)
    require(not trials, "Missing raw trials")
    pairs = {case: {} for case in cases}
    for row in table(data["paired.csv"], FIELDS):
        key = row["view"], int(row["seed"]), row["method"]
        group = groups.pop(key, None)
        require(group is not None, "Duplicate or unknown pair")
        require(close(row["ms"], median(float(r["ms"]) for r in group)), "Incorrect median")
        for r in group:
            require(all(row[k] == r[k] for k in row if k != "ms"), "Inconsistent repeats")
        validate_decision(row)
        pairs[key[:2]][key[2]] = dict(
            row, ms=float(row["ms"]), rmse=float(row["rmse"]),
            spp=int(row["spp"]), passed=row["passed"] == "True",
        )
    require(not groups, "Missing pairs")
    for case in pairs.values():
        for method in ("reuse", "reuse20", "gate"):
            row = case[method]
            fixed = case[f"fixed-{row['spp']}"]
            require(abs(row["rmse"] - fixed["rmse"]) < 2e-6, "Unexpected adaptive RMSE")
    return pairs


def compare(cases, method):
    rows = [case[method if method != "history" else f"fixed-{HISTORY[view]}"]
            for (view, _), case in cases.items()]
    base = [case["fixed-16"] for case in cases.values()]
    cost = mean(row["ms"] for row in rows)
    changes = [100 * (1 - a["ms"] / b["ms"]) for a, b in zip(rows, base)]
    return dict(
        cases=len(rows), passed=sum(a["passed"] for a in rows),
        lost_vs_16=sum(b["passed"] and not a["passed"] for a, b in zip(rows, base)),
        gained_vs_16=sum(a["passed"] and not b["passed"] for a, b in zip(rows, base)),
        mean_spp=mean(a["spp"] for a in rows), mean_ms=cost,
        mean_rmse=mean(a["rmse"] for a in rows), max_rmse=max(a["rmse"] for a in rows),
        saved_vs_16_pct=100 * (1 - cost / mean(a["ms"] for a in base)),
        median_pct=median(changes), faster=sum(x > 0 for x in changes),
    )


def validate_summary(text, pairs):
    subsets = {v: {k: a for k, a in pairs.items() if k[0] == v} for v in HISTORY}
    subsets["moved"] = {k: a for k, a in pairs.items() if k[0].endswith("-moved")}
    subsets["all"] = pairs
    pending = set(itertools.product(subsets, METHODS))
    for row in table(text, SUMMARY):
        view, method = row["view"], row["method"]
        require((view, method) in pending, "Duplicate or unknown summary")
        pending.remove((view, method))
        cases = subsets[view]
        scores = compare(cases, method)
        for field in SUMMARY.split()[2:-1]:
            if field == "false_accepts":
                count = "" if method.startswith("fixed-") else str(sum(
                    float(c[method]["prediction"]) <= LIMIT and not c[method]["passed"]
                    for c in cases.values()
                ))
                require(row[field] == count, "Incorrect false accepts")
            else:
                require(close(row[field], scores[field]), f"Incorrect summary for {method}, {field}")
        require(not row["mean_j"], "Unexpected energy readings")
    require(not pending, "Missing summaries")


def recount(archive: Path) -> str:
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        require(len(names) == len(FILES) and set(names) == FILES, "Unexpected CPU ZIP contents")
        require(sum(f.file_size for f in z.infolist()) <= 5_000_000, "Oversize CPU ZIP")
        data = {n: z.read(n).decode("utf-8-sig") for n in FILES}
    meta = json.loads(data["manifest.json"])
    require(isinstance(meta, dict) and meta.get("pilot_id") == "HPC-01-CPU"
            and meta.get("status") == "complete", "Expected a complete HPC-01-CPU run")
    require(meta["methods"] == METHODS and meta["seeds"] == SEEDS and meta["repeats"] == 3
            and set(meta["views"]) == set(HISTORY) and meta["gate_factor"] == 0.7
            and meta["limit"] == LIMIT and not meta["energy_sources"]
            and meta["refs"] == [9901201, 9913457] and meta["warm"] == 753019
            and meta["order_seed"] == 926457, "Unexpected HPC-01-CPU protocol")
    pairs = recount_rows(data, meta)
    validate_summary(data["summary.csv"], pairs)
    lines = [
        "HPC-01-CPU | 432 timings | 144 medians | 60 summaries | RMSE limit 0.14",
        "Stored errors and hashes checked for consistency. Pixels are not in this archive.",
        "History replays series A budgets 16/10/8 without calibration or lookup cost.",
        "Savings use mean times relative to fixed-16. Pair medians use individual time ratios.",
    ]
    extra = {k: v for k, v in pairs.items() if k[1] != SEEDS[0]}
    for label, cases in (("All seeds", pairs), ("Additional seeds", extra)):
        lines.extend(["", label, "method        passed   mean ms  mean RMSE  max RMSE  saved %  pair med %  faster"])
        for method in [*METHODS, "history"]:
            a = compare(cases, method)
            lines.append(
                f"{method:12} {a['passed']:>3}/{a['cases']:<3} {a['mean_ms']:>9.2f}"
                f" {a['mean_rmse']:>10.5f} {a['max_rmse']:>9.5f} {a['saved_vs_16_pct']:>8.2f}"
                f" {a['median_pct']:>11.2f} {a['faster']:>5}/{a['cases']}"
            )
    remaining = {k: v for k, v in pairs.items() if v["gate"]["spp"] == 16}
    lines.append(f"Gate stopped at 4 spp in {len(pairs) - len(remaining)}/{len(pairs)} cases.")
    if remaining:
        saved = compare(remaining, "gate")["saved_vs_16_pct"]
        lines.append(f"Gate savings on cases reaching 16 spp only: {saved:.2f}%")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        print(recount(args.archive))
    except (OSError, ValueError, TypeError, KeyError, csv.Error, RuntimeError,
            zipfile.BadZipFile, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
