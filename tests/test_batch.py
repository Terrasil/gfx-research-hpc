"""Fresh grouped outputs, transparent omissions and independent MPI paths."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import research
from tools.batch import Batch, run_batch


class BatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.log = io.StringIO()

    def drive(self, plan, missing, action, stamp="run"):
        batch = Batch(self.base, stamp, plan)
        code = run_batch(batch, missing, {"PATH": ""}, action, lambda x: None, self.log)
        archive, = self.base.glob(f"ZBIORCZE-*-{stamp}.zip")
        with ZipFile(archive) as data:
            self.assertIsNone(data.testzip())
            self.assertEqual(json.loads(data.read("status.json"))["stages"], batch.rows)
            self.assertIn("PODSUMOWANIE.txt", data.namelist())
        return code, batch, archive

    def test_missing_launcher_never_blocks_local_measurements(self):
        seen = []
        plan = ("tests", "mpi", "hpc02", "hpc01", "transfer", "visibility", "historical-local",
                "visibility-mpi", "historical-mpi", "sampling", "shadows")
        code, batch, archive = self.drive(plan, {"launcher": "mpiexec"}, seen.append)
        self.assertEqual(code, 3)
        self.assertIn("CZESCIOWY", archive.name)
        self.assertEqual(seen, ["tests", "hpc02", "hpc01", "transfer", "visibility",
                                "historical-local", "sampling"])
        for stage in {"mpi", "visibility-mpi", "historical-mpi", "shadows"}:
            self.assertEqual(batch.rows[stage], {"status": "SKIPPED", "reason": "mpiexec"})

    def test_no_previous_session_log_or_pixel_buffers_in_zip(self):
        def simulate(stage):
            root = self.base / "ALL-run"
            for name in ("raw.csv", "LOG-all.txt", "img.rgb32f", "images.npz", "temporary.exe"):
                (root / name).write_bytes(b"ok")

        (self.base / "previous.csv").write_bytes(b"old")
        code, batch, archive = self.drive(["hpc01"], {}, simulate)
        self.assertEqual(code, 0)
        self.assertTrue((batch.root / "img.rgb32f").is_file())
        with ZipFile(archive) as z:
            self.assertEqual(set(z.namelist()), {"status.json", "PODSUMOWANIE.txt", "raw.csv"})
        with self.assertRaises(FileExistsError):
            Batch(self.base, "run", ["tests"])

    def test_python_and_cpp_availability_are_independent(self):
        for cause, stages in (("python", ["visibility-mpi"]), ("compiler", ["mpi"])):
            with self.subTest(cause=cause):
                seen = []
                code, _, _ = self.drive(["mpi", "visibility-mpi"], {cause: cause}, seen.append, cause)
                self.assertEqual(code, 3)
                self.assertEqual(seen, stages)

    def test_failed_stage_is_not_an_omission(self):
        seen = []
        def execute(stage):
            seen.append(stage)
            if stage == "historical-local":
                raise ValueError("invalid results")
        plan = ["historical-local", "historical-mpi", "sampling"]
        code, batch, _ = self.drive(plan, {}, execute)
        self.assertEqual(code, 1)
        self.assertEqual(seen, ["historical-local", "sampling"])
        self.assertEqual(batch.rows["historical-local"]["status"], "FAILED")
        self.assertEqual(batch.rows["historical-mpi"]["status"], "SKIPPED")

    def test_failed_unit_tests_stop_measurements(self):
        def fail(stage):
            raise RuntimeError(stage)
        code, batch, _ = self.drive(["tests", "hpc01"], {}, fail)
        self.assertEqual(code, 1)
        self.assertEqual(batch.rows["hpc01"]["status"], "PENDING")

    def test_history_split_keeps_local_protocol(self):
        with patch.object(research, "call") as call:
            for stage in ("historical-local", "historical-mpi"):
                research.execute(stage, {}, self.log, "s", None, self.base)
        commands = [c.args[0] for c in call.call_args_list]
        modules = [cmd[cmd.index("-m")+1] for cmd in commands]
        self.assertEqual(modules, ["experiments.series_a", "experiments.visibility_probe.local",
                                  "experiments.visibility_probe.local", "experiments.historical_audit",
                                  "experiments.visibility_probe.distributed",
                                  "experiments.historical_audit", "experiments.historical_audit"])
        self.assertIn("--local-only", commands[3])
        self.assertEqual(commands[3][-2], commands[-1][-1])
