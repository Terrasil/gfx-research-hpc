"""Extract pre-existing observations once. No test cases enter the transfer model."""
import csv
import json
from pathlib import Path
import sys


def extract(source, output):
    info = json.loads((source / "manifest.json").read_text())
    assert info["status"] == "complete" and info["depth"] == 3
    assert (info["width"], info["height"]) == (64, 36)
    assert info["seeds"] == [514, 515, 516]
    keep = {"reuse", "fixed-4", "fixed-8", "fixed-16", "fixed-32"}
    with (source / "trials.csv").open() as stream:
        previous = list(csv.DictReader(stream))
    data = {}
    for view, meta in info["audits"].items():
        rows = [r for r in previous if r["view"] == view and r["method"] in keep
                and r["repeat"] == "1"]
        assert len(rows) == 15
        records = []
        for record in rows:
            records.append(dict(seed=int(record["seed"]), method=record["method"],
                                rmse=float(record["rmse"]), ms=float(record["time_ms"]),
                                forecast=float(record["predicted_error"] or 0)))
        data[view] = dict(family=meta["family"], scene=meta["scene"], records=records,
                          ref_ms=sum(x["time_ms"] for x in meta["references"]))
    output.write_text(json.dumps(data, indent=2))


if __name__ == "__main__":
    extract(Path(sys.argv[1]), Path(sys.argv[2]))
