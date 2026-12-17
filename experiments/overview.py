"""Report both successful and failed decisions without pooling unrelated cases."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from gfxhpc.records import write_csv


def summarize(rows: list[dict], objective: str) -> list[dict]:
    groups = defaultdict(list)
    for row in rows:
        key = tuple(row[k] for k in ("seed", "algorithm", "target", "split", "policy"))
        groups[key].append(row)

    cost = "cost_j" if objective == "energy_j" else "cost_ms"
    summary = []
    for key, group in sorted(groups.items()):
        seed, algorithm, target, split, policy = key
        statuses = Counter(row["status"] for row in group)
        if set(statuses) - {"pass", "no_selection", "quality_failure"}:
            raise ValueError(f"Unknown decision status for {key}")
        identities = {(row["source"], row["draw"]) for row in group}
        if len(identities) != len(group):
            raise ValueError(f"Duplicate source and draw for {key}")
        successful = [row for row in group if row["status"] == "pass"]
        regrets = [float(row["relative_regret"]) for row in successful]
        totals = [
            float(row[cost]) + float(row[f"test_{objective}"])
            for row in successful
            if row[cost] != ""
        ]
        # Suppress the median when timeout censoring hides any successful cost.
        cost_observed = totals and len(totals) == len(successful)
        summary.append(
            {
                "seed": seed,
                "algorithm": algorithm,
                "target": target,
                "split": split,
                "policy": policy,
                "decisions": len(group),
                "sources": len({row["source"] for row in group if row["source"]}),
                "pass": statuses["pass"],
                "quality_failure": statuses["quality_failure"],
                "no_selection": statuses["no_selection"],
                "censored": sum(row["censored"] == "True" for row in group),
                "accepted_transfer": sum(row["accepted_transfer"] == "True" for row in group),
                "pass_median_regret": median(regrets) if regrets else None,
                f"pass_median_search_plus_one_{objective}": median(totals)
                if cost_observed
                else None,
            }
        )
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    protocol = json.loads((args.folder / "protocol.json").read_bytes())
    with (args.folder / "decisions.csv").open(newline="", encoding="utf-8") as file:
        summary = summarize(list(csv.DictReader(file)), protocol["limit"]["objective"])
    if not summary:
        parser.error("No decisions")
    if args.out.exists():
        parser.error("Choose a new output file")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_csv(args.out, summary)
    print(f"{len(summary)} groups, {args.out}")


if __name__ == "__main__":
    main()
