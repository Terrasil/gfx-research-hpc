"""Opt-in MPI tests for custom tasks. Run python tests/mpi_tasks.py."""

import os
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def tag(value):
    from mpi4py import MPI

    return MPI.COMM_WORLD.rank, value


def score(steps):
    return {"cost": steps, "error": 1.0 / steps}


def reciprocal(value):
    return 1 / value


def unpicklable_result(value):
    return lambda: value


def coordinator_only(value):
    return value


class DistributedTasks(unittest.TestCase):
    def test_custom_handler_and_serialization_error(self):
        session = self.session
        self.assertEqual(session.request("identity", 9), [(0, 9), (1, 9), (2, 9)])
        with self.assertRaises(RuntimeError):
            session.request("invalid", 3)
        self.assertEqual(session.request("identity", 7)[2], (2, 7))
        with self.assertRaises(ValueError):
            session.request("stop")

    def test_partition_and_order(self):
        from hiphpclib import map_tasks

        values = [6, 1, 0, 7, 9, 3]
        result = map_tasks(tag, iter(values), session=self.session, weights=[0, 1, 2])
        self.assertEqual(result, [(1, 6), (1, 1), (2, 0), (2, 7), (2, 9), (2, 3)])
        self.assertEqual(map_tasks(tag, [7, 2], session=self.session), [(0, 7), (1, 2)])
        self.assertEqual(map_tasks(abs, [], session=self.session), [])

    def test_distributed_optimization(self):
        from gfxhpc.optimization import optimize

        rows = optimize(
            score,
            [4, 8, 1, 16],
            session=self.session,
            weights=[0, 1, 1],
            objectives={"cost": "min", "error": "min"},
            limits={"error": 0.25},
            repeats=2,
        )
        self.assertEqual([row.item for row in rows], [4, 8, 1, 16])
        self.assertEqual([row.pareto for row in rows], [True, True, False, True])
        self.assertTrue(all(len(row.trials) == 2 for row in rows))

    def test_recover_after_failures(self):
        from hiphpclib import map_tasks

        with self.assertRaisesRegex(ValueError, "one worker"):
            map_tasks(abs, [1], session=self.session, workers=2)
        with self.assertRaisesRegex(ValueError, "serialize"):
            map_tasks(lambda item: item, [1], session=self.session)
        with self.assertRaisesRegex(RuntimeError, r"rank 1: .*task 1: ZeroDivisionError"):
            map_tasks(reciprocal, [4, 0, 6], session=self.session)
        with self.assertRaisesRegex(RuntimeError, r"rank 1: .*coordinator_only"):
            map_tasks(coordinator_only, [1, 2], session=self.session)
        with self.assertRaisesRegex(RuntimeError, r"rank 2: .*serialize task results"):
            map_tasks(unpicklable_result, [5], session=self.session, weights=[0, 0, 1])
        self.assertEqual(map_tasks(abs, [-6, -1, 3], session=self.session), [6, 1, 3])


def run_tests(session):
    DistributedTasks.session = session
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(DistributedTasks)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def main():
    if sys.argv[1:] == ["--rank"]:
        sys.path.insert(0, str(ROOT))
        from mpi4py import MPI

        from hiphpclib.mpi import MpiSession, launch

        class TestSession(MpiSession):
            def __init__(self, comm, mpi):
                super().__init__(comm, mpi)
                self.register("identity", tag)
                self.register("invalid", unpicklable_result)

        if MPI.COMM_WORLD.rank == 1:
            # Simulate different deployments without changing files on disk.
            del globals()["coordinator_only"]
        return launch(run_tests, session_type=TestSession)

    launcher = os.environ.get("MPIEXEC", "mpiexec")
    if not shutil.which(launcher):
        sys.exit(f"Cannot find {launcher}. Add mpiexec to PATH or set MPIEXEC to its absolute path.")
    flags = shlex.split(os.environ.get("MPIEXEC_FLAGS", ""))
    command = [launcher, *flags, "-n", "3", sys.executable, __file__, "--rank"]
    return subprocess.run(command, cwd=ROOT, timeout=60, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
