import io
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import slow


def run(text, top=10):
    out = io.StringIO()
    return slow.report(text, top, out), out.getvalue()


class ActionGraph(unittest.TestCase):
    GRAPH = json.dumps([
        {"Mode": "go test", "Package": ""},
        {"Mode": "build", "Package": "fmt"},
        {"Mode": "build", "Package": "m/a", "Cmd": ["compile"], "CmdReal": 1000000000, "CmdUser": 2000000000},
        {"Mode": "link", "Package": "m/a.test", "Cmd": ["link"], "CmdReal": 3000000000},
    ])

    def test_slowest_first_and_cached_only_counted(self):
        code, out = run(self.GRAPH)
        self.assertEqual(code, 0)
        self.assertIn("ran 2 commands, 1 steps", out)
        self.assertNotIn("fmt", out)
        lines = out.splitlines()
        self.assertTrue(lines[-2].endswith("link  m/a.test"))
        self.assertTrue(lines[-1].endswith("build m/a"))

    def test_top_limits_the_list(self):
        self.assertNotIn("build m/a", run(self.GRAPH, 1)[1])


class TestOutput(unittest.TestCase):
    def test_replayed_times_are_left_out(self):
        events = [
            {"Action": "pass", "Package": "m/a", "Test": "TestOld", "Elapsed": 9},
            {"Action": "output", "Package": "m/a", "Output": "ok  \tm/a\t(cached)\n"},
            {"Action": "pass", "Package": "m/a", "Elapsed": 0},
            {"Action": "fail", "Package": "m/b", "Test": "TestNew", "Elapsed": 2},
            {"Action": "fail", "Package": "m/b", "Elapsed": 2.1},
        ]
        code, out = run("go: downloading x\n" + "\n".join(map(json.dumps, events)))
        self.assertEqual(code, 0)
        self.assertIn("1 packages ran, 1 came from the cache", out)
        self.assertIn("TestNew", out)
        self.assertNotIn("TestOld", out)

    def test_one_line_of_events(self):
        code, out = run(json.dumps({"Action": "pass", "Package": "m/b", "Elapsed": 2.1}))
        self.assertEqual(code, 0)
        self.assertIn("m/b", out)

    def test_something_else_is_refused(self):
        self.assertEqual(run("hello")[0], 2)


if __name__ == "__main__":
    unittest.main()
