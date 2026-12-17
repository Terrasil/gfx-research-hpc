"""Repeat the four search baselines on a held-out scene, with no external packages."""

from __future__ import annotations

import argparse
import random
import sys
from dataclasses import replace
from pathlib import Path
from statistics import median

from gfxhpc.compare import compare
from gfxhpc.config import Experiment, load_config, resolve_scene
from gfxhpc.execution import Session, check_launch
from gfxhpc.experiment import run
from gfxhpc.records import write_csv, write_json

ALTERNATIVES = ("random", "pilot", "transfer")


def _trial_row(seed: int, result: dict) -> dict:
    costs = result["costs"]
    row = {
        "seed": seed,
        "strategy": result["alternative_strategy"],
        "retained": result["retained_count"],
        "grid_count": result["grid_count"],
        "pareto_recall": result["pareto_recall_fraction"],
        "time_retained_regret": result["time_ms"]["retained_regret_fraction"],
        "time_selected_regret": result["time_ms"]["selected_regret_fraction"],
        "selected_id": result["time_ms"]["selected_id"],
        "selected_feasible_on_grid": result["time_ms"]["selected_grid_feasible"],
        "energy_selected_regret": None,
    }
    if result["energy_j"]:
        row["energy_selected_regret"] = result["energy_j"]["selected_regret_fraction"]
    for field, cost in costs.items():
        row[f"grid_{field}"] = cost["grid"]
        row[field] = cost["alternative"]
        row[f"ratio_{field}"] = cost["alternative_over_grid"]
    return row


def _aggregate(records: list[dict]) -> list[dict]:
    rows = []
    for name in ALTERNATIVES:
        group = [row for row in records if row["strategy"] == name]
        stats = {"strategy": name, "replications": len(group)}
        for key in (
            "pareto_recall",
            "time_selected_regret",
            "ratio_search_time_s",
            "ratio_measured_time_s",
            "ratio_measured_energy_j",
            "energy_selected_regret",
        ):
            values = [row[key] for row in group if row[key] is not None]
            stats[f"n_{key}"] = len(values)
            stats[f"median_{key}"] = median(values) if values else None
        rows.append(stats)
    return rows


def study(
    config: Experiment,
    source: str,
    seeds: list[int],
    directory: Path,
    *,
    session: Session | None = None,
) -> None:
    prior_scene = resolve_scene(source)
    if replace(config.workload, scene=prior_scene).scene_key == config.workload.scene_key:
        raise ValueError("Source and target scene must be distinct")
    if len(set(seeds)) != len(seeds) or config.workload.reference_seed in seeds:
        raise ValueError("Use distinct seeds different from the reference seed")
    if not seeds or not all(0 <= seed < 2**32 for seed in seeds):
        raise ValueError("Expected uint32 seeds")
    check_launch(config, session)
    directory.mkdir(parents=True, exist_ok=False)
    records = []
    for seed in seeds:
        root = directory / str(seed)
        target = replace(config.workload, seed=seed)
        prior = replace(target, scene=prior_scene)
        options = replace(
            config.search, strategy="grid", order_seed=(config.search.order_seed + seed) % 2**32
        )
        run(
            replace(
                config,
                workload=prior,
                search=options,
                name=f"Źródło transferu ({prior.scene_name})",
            ),
            root / "source",
            session=session,
        )
        order = ["grid", *ALTERNATIVES]
        random.Random(options.order_seed).shuffle(order)
        write_json(root / "order.json", {"target_order": order, "seed": seed})
        for strategy in order:
            experiment = replace(
                config, workload=target, search=replace(options, strategy=strategy)
            )
            run(
                experiment,
                root / strategy,
                root / "source" if strategy == "transfer" else None,
                session=session,
            )
        for strategy in ALTERNATIVES:
            result = compare(root / "grid", root / strategy)
            write_json(root / f"compare_{strategy}.json", result)
            records.append(_trial_row(seed, result))
        write_csv(directory / "comparisons.csv", records)
        write_csv(directory / "medians.csv", _aggregate(records))
    print("Comparison table:", (directory / "comparisons.csv").resolve())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--source", default="open")
    parser.add_argument("--seeds", type=int, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    config = load_config(args.config)
    study(config, args.source, args.seeds or [config.workload.seed], args.out)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError) as error:
        sys.exit(f"Error: {error}")
