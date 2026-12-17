"""Generate an offline report next to the measurements and rendered previews."""

import json
from html import escape
from pathlib import Path, PurePosixPath
from string import Template
from urllib.parse import quote


class _ReportTemplate(Template):
    delimiter = "@@"


def _preview(value: str | None) -> str:
    """Only link relative PNG files in the result directory."""
    if not value:
        return ""

    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or ":" in value:
        return ""
    if path.suffix.lower() != ".png":
        return ""
    return quote(path.as_posix())


def _script_data(summary: dict) -> str:
    rows = [{**row, "preview": _preview(row.get("preview"))} for row in summary["rows"]]
    content = {
        **summary,
        "rows": rows,
        "reference": _preview(summary.get("reference")),
    }
    # Script elements stay in raw text mode even with type="application/json".
    # An untrusted plan name must never be able to close the element.
    payload = json.dumps(content, ensure_ascii=False, allow_nan=False)
    return payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")


def write_report(directory: Path, summary: dict) -> None:
    source = Path(__file__).with_name("report_template.html")
    template = _ReportTemplate(source.read_text("utf-8"))
    report = template.substitute(
        experiment=escape(summary["experiment"]),
        payload=_script_data(summary),
    )
    (directory / "report.html").write_text(report, encoding="utf-8")
