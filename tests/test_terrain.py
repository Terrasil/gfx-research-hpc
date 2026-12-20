import importlib.util
import tempfile
import unittest
from pathlib import Path

HAS_NUMPY = importlib.util.find_spec("numpy") is not None
if HAS_NUMPY:
    import numpy as np

    from experiments.terrain import exchange, generated, load_heights, row_layout, step


@unittest.skipUnless(HAS_NUMPY, "Terrain simulation requires NumPy")
class TerrainTests(unittest.TestCase):
    def updated(self, field, threshold=0.1, rate=0.2):
        padded = np.pad(field, ((1, 1), (0, 0)))
        exchange(padded, None, None)
        step(padded, threshold, rate)
        return padded[1:-1]

    def test_closed_edges_and_equilibrium(self):
        for shape in ((1, 1), (1, 4), (7, 1), (3, 5)):
            field = np.full(shape, 2.0)
            field[0, 0] += 0.05
            np.testing.assert_array_equal(self.updated(field), field)

        field = np.array([[1.0, 0.0, 0.0]])
        expected = np.array([[0.82, 0.18, 0.0]])
        np.testing.assert_allclose(self.updated(field), expected)
        np.testing.assert_allclose(self.updated(field.T), expected.T)

    def test_flux_matches_scalar_neighbor_sum(self):
        field = generated(9, 13, 0, 13, np.dtype("float64"))
        expected = field.copy()
        for y, x in np.ndindex(field.shape):
            for dy, dx in ((0, 1), (0, -1), (-1, 0), (1, 0)):
                i, j = y + dy, x + dx
                if 0 <= i < len(field) and 0 <= j < field.shape[1]:
                    difference = field[i, j] - field[y, x]
                    if abs(difference) > 0.1:
                        expected[y, x] += 0.2 * (difference - np.sign(difference) * 0.1)
        np.testing.assert_allclose(self.updated(field), expected, atol=1e-14, rtol=0.0)

    def test_conservation_and_range(self):
        for dtype, tolerance in (("float32", 1e-4), ("float64", 1e-11)):
            initial = generated(11, 17, 0, 9, np.dtype(dtype))
            result = initial
            for _ in range(50):
                result = self.updated(result, threshold=0.0, rate=0.25)
            self.assertEqual(result.dtype, initial.dtype)
            self.assertGreaterEqual(result.min(), initial.min())
            self.assertLessEqual(result.max(), initial.max())
            drift = result.sum(dtype=np.float64) - initial.sum(dtype=np.float64)
            self.assertLess(abs(drift), tolerance)

    def test_generated_fields_are_partition_independent(self):
        rows, first = row_layout(11, 3)
        self.assertEqual(rows, [4, 4, 3])
        self.assertEqual(first, [0, 4, 8])
        with self.assertRaises(ValueError):
            row_layout(2, 3)
        dtype = np.dtype("float64")
        blocks = [generated(n, 17, i, 51, dtype) for n, i in zip(rows, first, strict=True)]
        np.testing.assert_array_equal(np.vstack(blocks), generated(11, 17, 0, 51, dtype))

    def test_reject_invalid_terrain(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.npy"
            for invalid in ([1, 2, 3], [[np.nan]], [[np.inf]], [[1 + 1j]], [[object()]]):
                np.save(path, invalid)
                with self.assertRaises(ValueError):
                    load_heights(path, np.dtype("float64"))


if __name__ == "__main__":
    unittest.main()
