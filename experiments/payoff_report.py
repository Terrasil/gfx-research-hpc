"""A standalone report for one measured sample-reuse experiment."""

from collections import defaultdict
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import quote

from .catalog import BY_NAME

LABELS = {
    "reuse": "Zachowanie próbek",
    "restart": "Renderowanie od początku",
    "adaptive": "Podwajanie liczby próbek",
}
DEVICES = {
    "cpu": "CPU",
    "amd": "AMD HIP",
    "cuda": "NVIDIA CUDA",
    "nvidia": "NVIDIA HIP",
    "mixed": "Plan wielourządzeniowy",
}


def _number(value: float, digits: int = 2) -> str:
    if value and abs(value) < 0.5 * 10**-digits:
        return f"{value:.2e}".replace(".", ",")
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def _label(method: str) -> str:
    if method.startswith("fixed-"):
        return f"Stałe {int(method.removeprefix('fixed-'))} spp"
    return LABELS[method]


def _passes(row: dict) -> str:
    style = "ok" if row["passed"] == row["cases"] else "warn"
    return f'<span class="{style}">{row["passed"]}/{row["cases"]}</span>'


def _comparison(reuse: dict, other: dict, heading: str) -> str:
    """Compare means of block medians, retaining the audit denominator on both sides."""
    delta = 100 * (other["mean_ms"] - reuse["mean_ms"]) / other["mean_ms"]
    if abs(delta) < 0.05:
        result = "Różnica poniżej 0,05%"
    else:
        direction = "krócej" if delta > 0 else "dłużej"
        result = f"{_number(abs(delta), 1)}% {direction}"

    rows = []
    for row in (reuse, other):
        rows.append(
            f'<div class="line"><span>{_label(row["method"])}</span>'
            f'<b>{_number(row["mean_ms"])} ms</b>{_passes(row)}</div>'
        )
    return (
        f'<article><h2>{heading}</h2><strong>{result}</strong>'
        '<div class="line labels"><span>Metoda</span><span>Czas</span>'
        f'<span>W limicie</span></div>{"".join(rows)}</article>'
    )


def _summary_table(summary: list[dict]) -> str:
    max_time = max(row["mean_ms"] for row in summary)
    metered = any(row["mean_j"] is not None for row in summary)
    header = "<th>Energia [J]</th>" if metered else ""
    rows = []
    for row in summary:
        method = row["method"]
        highlight = ' class="focus"' if method == "reuse" else ""
        width = 100 * row["mean_ms"] / max_time
        energy = ""
        if metered:
            value = "Brak" if row["mean_j"] is None else _number(row["mean_j"], 3)
            energy = f"<td>{value}</td>"
        errors = row["false_accepts"]
        rows.append(
            f'<tr{highlight}><th scope="row">{_label(method)}</th>'
            f'<td><div class="time"><span><i style="width:{width:.2f}%"></i></span>'
            f'{_number(row["mean_ms"])}</div></td>{energy}'
            f'<td>{_number(row["mean_spp"], 1)}</td>'
            f'<td>{_number(row["mean_rmse"], 4)}</td><td>{_number(row["max_rmse"], 4)}</td>'
            f'<td>{_passes(row)}</td><td>{errors if errors is not None else "n/d"}</td></tr>'
        )
    return (
        '<table aria-label="Wszystkie metody"><thead><tr><th>Metoda</th>'
        f'<th>Czas [ms]</th>{header}<th>Śr. spp</th>'
        '<th>Śr. RMSE</th><th>Maks. RMSE</th><th>W limicie</th><th>Fałszywe<br>akceptacje</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table>'
    )


def _view_name(directory: Path, view: str) -> str:
    name = escape(BY_NAME[view].title if view in BY_NAME else view)
    preview = Path("previews") / f"{view}.png"
    if view in BY_NAME or view in {"open", "cluster", "corridor"}:
        if not (directory / preview).is_file():
            return name
        return f'<a href="{quote(preview.as_posix())}" title="Podgląd obrazu">{name}</a>'
    return name


def _view_table(directory: Path, settings: dict, views: list[dict]) -> str:
    grouped = defaultdict(dict)
    for row in views:
        grouped[row["view"]][row["method"]] = row

    methods = ["reuse", "restart", settings["baseline"], "adaptive"]
    header = "".join(f"<th>{_label(method)}</th>" for method in methods)
    rows = []
    for view in settings["views"]:
        results = grouped[view]
        cells = []
        for method in methods:
            row = results[method]
            cells.append(f'<td>{_number(row["mean_ms"])} ms<br>{_passes(row)}</td>')
        noise = results["reuse"]["reference_noise"]
        alert = ' class="warn"' if noise >= settings["limit"] else ""
        rows.append(
            f'<tr><th scope="row">{_view_name(directory, view)}</th>{"".join(cells)}'
            f'<td{alert}>{_number(noise, 4)}</td></tr>'
        )
    return (
        '<table aria-label="Czasy i jakość według widoku"><thead><tr><th>Widok</th>'
        f'{header}<th>Szum wzorca</th></tr></thead><tbody>{"".join(rows)}</tbody></table>'
    )


def write_report(directory: Path, manifest: dict, summary: list[dict], views: list[dict]) -> None:
    methods = {row["method"]: row for row in summary}
    reuse = methods["reuse"]
    baseline = methods[manifest["baseline"]]
    comparisons = (
        _comparison(reuse, methods["restart"], "Zachowanie próbek a ponowne renderowanie")
        + _comparison(reuse, baseline, f'Zachowanie próbek a stałe {baseline["mean_spp"]:g} spp')
    )
    energy_note = (
        "Energia obejmuje wyłącznie domeny liczników wskazane w manifeście."
        if any(row["mean_j"] is not None for row in summary)
        else "W tej serii nie mierzono energii."
    )
    device = DEVICES[manifest["backend"]]
    if manifest["threads"] is not None:
        device += f' · liczba wątków na rangę {manifest["threads"]}'
    settings = (
        ("Algorytm", "Path tracing" if manifest["algorithm"] == "path" else "Ambient occlusion"),
        ("Rozdzielczość", f'{manifest["width"]} × {manifest["height"]}'),
        ("Limit RMSE", _number(manifest["limit"], 4)),
        ("Widoki × ziarna", f'{len(manifest["views"])} × {len(manifest["seeds"])}'),
        ("Powtórzenia", manifest["repeats"]),
    )
    facts = "".join(f"<div><dt>{key}</dt><dd>{value}</dd></div>" for key, value in settings)
    template = Template(Path(__file__).with_suffix(".html").read_text(encoding="utf-8"))
    html = template.substitute(
        device=device,
        ranks=manifest["ranks"],
        hosts=manifest["hosts"],
        settings=facts,
        comparisons=comparisons,
        summary=_summary_table(summary),
        views=_view_table(directory, manifest, views),
        energy_note=energy_note,
        depth=manifest["depth"],
        audit_depth=manifest["audit_depth"],
        audit_spp=manifest["audit_spp"],
        pilot_spp=manifest["pilot_spp"],
        max_spp=manifest["max_spp"],
    )
    (directory / "report.html").write_text(html, encoding="utf-8")
