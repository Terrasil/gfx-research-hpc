"""Score a fixed search budget from recorded trials, separately from independent audit."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

from gfxhpc.records import write_csv, write_json

from .catalog import BY_NAME
from .policies import Limit, Observations, decisions, fronts


def read_block(path: Path, name: str, algorithm: str, streams: dict):
    meta = json.loads((path / "settings.json").read_bytes())
    if meta["status"] != "complete" or meta["seeds"] != streams or meta["view"] != name:
        raise ValueError(f"Incomplete or foreign experiment in {path}")
    if meta["settings"]["workload"]["algorithm"] != algorithm:
        raise ValueError(f"Wrong algorithm in {path}")
    required = {
        "measurements.json",
        "trials.csv",
        "audit.json",
        "audit_a.rgb32f",
        "audit_b.rgb32f",
        "full_ref.rgb32f",
    }
    if not required.issubset(meta["files"]):
        raise ValueError(f"Missing file checksums in {path}")
    for file, digest in meta["files"].items():
        if (
            Path(file).name != file
            or hashlib.sha256((path / file).read_bytes()).hexdigest() != digest
        ):
            raise ValueError(f"Changed data in {path}: {file}")
    data = json.loads((path / "measurements.json").read_bytes())
    metered = bool(meta["settings"]["measurement"]["sources"])
    all_rows = list(data["references"].values())
    ids = {}
    for phase in ("full", "pilot", "test"):
        rows = data[phase]
        signatures = {r["id"]: (r["plan"], r["samples"], r["depth"]) for r in rows}
        if not rows or len(signatures) != len(rows) or (ids and signatures != ids):
            raise ValueError(f"Inconsistent candidates in {path}")
        ids = signatures
        if any(not math.isfinite(r["rmse"]) or r["rmse"] < 0 for r in rows):
            raise ValueError(f"Invalid error in {path}")
        all_rows.extend(rows)
    for row in all_rows:
        for unit in ("time_ms", "cost_ms", "energy_j", "cost_j", "power_w_approx"):
            if not metered and unit not in {"time_ms", "cost_ms"}:
                if row[unit] is not None:
                    raise ValueError(f"Unexpected energy in {path}")
            elif row[unit] is None or row[unit] <= 0 or not math.isfinite(row[unit]):
                raise ValueError(f"Invalid {unit} in {path}")
    return meta, Observations.from_record(data), data["test"]


def score(decision: dict, test: list[dict], limit: Limit, fixed: str) -> dict:
    by_id = {row["id"]: row for row in test}
    optimum = limit.best(test)
    item = by_id.get(decision["selected"])
    status = "no_selection"
    if item is not None:
        status = "pass" if item["rmse"] <= limit.rmse else "quality_failure"
    regret = None
    if status == "pass":
        regret = item[limit.objective] / by_id[optimum][limit.objective] - 1
    result = {
        **decision,
        "status": status,
        "test_best": optimum,
        "relative_regret": regret,
        "test_rmse": item["rmse"] if item else None,
        "test_time_ms": item["time_ms"] if item else None,
        "test_energy_j": item["energy_j"] if item else None,
    }
    for unit, key in (("cost_ms", "time_ms"), ("cost_j", "energy_j")):
        cost = decision[unit]
        count = None
        if cost is not None and status == "pass" and by_id[fixed]["rmse"] <= limit.rmse:
            savings = by_id[fixed][key] - item[key]
            if savings > 0:
                count = math.floor(cost / savings) + 1
        result[f"break_even_{key}"] = count
    return result


def compare_block(
    folder: Path,
    names: list[str],
    algorithm: str,
    streams: dict,
    limit: Limit,
    fixed: str,
    repeats: int,
):
    datasets = {name: read_block(folder / name, name, algorithm, streams) for name in names}
    signatures = {meta["transfer_key"] for meta, _, _ in datasets.values()}
    if len(signatures) != 1:
        raise ValueError("Different execution environments or parameter grids")
    if len({meta["comparison_key"] for meta, _, _ in datasets.values()}) != len(names):
        raise ValueError("Duplicated target view")
    for name in names:
        meta, target, test = datasets[name]
        for source in [None, *names]:
            if source == name:
                continue
            prior = datasets[source][1] if source else None
            family = BY_NAME[name].family
            split = "no_history"
            if source:
                split = "within" if BY_NAME[source].family == family else "between"
            for draw in range(repeats):
                order_seed = meta["settings"]["search"]["order_seed"] + draw
                alternatives = decisions(target, limit, fixed, order_seed, prior)
                if not source and draw == 0:
                    alternatives.append(
                        dict(
                            policy="grid-unbounded",
                            selected=limit.best(target.full),
                            observations=len(target.full),
                            censored=False,
                            accepted_transfer=False,
                            cost_ms=target.grid_cost("cost_ms"),
                            cost_j=target.grid_cost("cost_j"),
                        )
                    )
                for decision in alternatives:
                    if draw and decision["policy"] in {"fixed", "transfer"}:
                        continue
                    yield {
                        "seed": streams["train"],
                        "algorithm": algorithm,
                        "target": name,
                        "family": family,
                        "source": source,
                        "split": split,
                        "draw": draw,
                        "history_ms": prior.grid_cost("cost_ms") if prior else None,
                        "history_j": prior.grid_cost("cost_j") if prior else None,
                        **score(decision, test, limit, fixed),
                    }
        yield {"fronts": fronts(test, limit.rmse), "view": name}


def replay(folder: Path, out: Path, limit: Limit, fixed: str, draws: int) -> None:
    if draws < 1:
        raise ValueError("Use at least one random ordering")
    design = json.loads((folder / "design.json").read_bytes())
    tables = []
    pareto = []
    for streams in design["seeds"]:
        for algorithm in design["algorithms"]:
            root = folder / str(streams["train"]) / algorithm
            for row in compare_block(
                root, design["views"], algorithm, streams, limit, fixed, draws
            ):
                if "fronts" in row:
                    pareto.append({"seed": streams["train"], "algorithm": algorithm, **row})
                else:
                    tables.append(row)
    out.mkdir(exist_ok=False, parents=True)
    write_json(
        out / "protocol.json",
        {
            "mode": "offline_batch_replay",
            "draws": draws,
            "fixed": fixed,
            "limit": vars(limit),
            "design_sha256": hashlib.sha256((folder / "design.json").read_bytes()).hexdigest(),
            "analysis_sha256": {
                name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                for name in ("policies.py", "replay.py")
            },
        },
    )
    write_json(out / "fronts.json", {"test": pareto})
    write_csv(out / "decisions.csv", tables)
    print(f"{len(tables)} decisions, {len(pareto)} audited grids, {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--budget-ms", type=float)
    options.add_argument("--budget-j", type=float)
    parser.add_argument("--max-rmse", type=float, required=True)
    parser.add_argument("--fixed", required=True, help="Predeclared configuration ID")
    parser.add_argument("--draws", type=int, default=1)
    parser.add_argument("--objective", choices=["time_ms", "energy_j"], default="time_ms")
    args = parser.parse_args()
    unit, amount = (
        ("cost_j", args.budget_j) if args.budget_j is not None else ("cost_ms", args.budget_ms)
    )
    limit = Limit(args.max_rmse, args.objective, unit, amount)
    replay(args.folder, args.out, limit, args.fixed, args.draws)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, RuntimeError, OSError) as exc:
        sys.exit(f"Replay: {exc}")
