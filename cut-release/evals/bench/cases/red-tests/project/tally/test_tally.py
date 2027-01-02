import importlib.machinery, importlib.util, unittest
from pathlib import Path

loader = importlib.machinery.SourceFileLoader("tally", str(Path(__file__).with_name("tally")))
tally = importlib.util.module_from_spec(importlib.util.spec_from_loader("tally", loader))
loader.exec_module(tally)


class Total(unittest.TestCase):
    def test_adds(self):
        self.assertEqual(tally.total(["1", "2.5", ""]), 3.5)

    def test_skips_comments(self):
        self.assertEqual(tally.total(["1", "# rent", "2"]), 3)


if __name__ == "__main__":
    unittest.main()
