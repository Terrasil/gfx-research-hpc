import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from gfxhpc.report import write_report


class ReportTests(unittest.TestCase):
    def generate(self, experiment="Porównanie", rows=None, **options):
        with TemporaryDirectory() as output:
            directory = Path(output)
            write_report(directory, {"experiment": experiment, "rows": rows or [], **options})
            document = (directory / "report.html").read_text(encoding="utf-8")
            raw = document.split('id="data">', 1)[1].split("</script>", 1)[0]
            return document, json.loads(raw)

    def test_escape_experiment_and_plan(self):
        value = "</script><script>window.injected=true</script>"
        page, data = self.generate(value, [{"plan": value, "energy_j": None}])
        self.assertNotIn(value, page)
        self.assertEqual(value, data["experiment"])
        self.assertEqual(value, data["rows"][0]["plan"])
        self.assertIsNone(data["rows"][0]["energy_j"])

    def test_local_previews_only(self):
        paths = [r"images\a b.png", "../bad.png", "https://example.com/image.png", "/bad.png"]
        rows = [{"preview": path} for path in paths]
        _, data = self.generate(rows=rows, reference="reference.png")
        self.assertEqual(data["reference"], "reference.png")
        self.assertEqual([r["preview"] for r in data["rows"]], ["images/a%20b.png", "", "", ""])

    def test_raw_data_links(self):
        page, _ = self.generate()
        for name in ["manifest.json", "summary.csv", "trials.csv"]:
            self.assertIn(f'href="{name}"', page)
