import unittest

from batches import batches


class BatchesTest(unittest.TestCase):
    def test_last_batch_may_be_short(self):
        self.assertEqual(batches([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]])

    def test_exact_fit(self):
        self.assertEqual(batches([1, 2, 3, 4], 2), [[1, 2], [3, 4]])

    def test_empty(self):
        self.assertEqual(batches([], 3), [])

    def test_size_must_be_positive(self):
        for size in (0, -1):
            with self.assertRaises(ValueError):
                batches([1], size)


if __name__ == "__main__":
    unittest.main()
