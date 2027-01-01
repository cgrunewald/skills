import contextlib
import importlib.util
import io
import os
import pathlib
import shutil
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("doctor", HERE.parent / "scripts" / "lean_doctor.py")
doctor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(doctor)


def write(root, files):
    for name, text in files.items():
        p = pathlib.Path(root, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


class Text(unittest.TestCase):
    def test_comments_are_removed_and_nest(self):
        code = doctor.strip_comments("a /- x /- sorry -/ y -/ b -- sorry\nc")
        self.assertEqual(code, "a  b \nc")

    def test_scan(self):
        with tempfile.TemporaryDirectory() as d:
            write(d, {
                "A.lean": "/- head -/\nmodule\npublic import Mathlib\n-- sorry\n",
                "B.lean": "import Mathlib.Tactic.Ring\ntheorem x : True := by\n  sorry\n",
                "C.lean": "theorem y : 1 = 1 := by decide +native\n",
                ".lake/packages/mathlib/M.lean": "sorry",
            })
            s = doctor.scan(d)
        self.assertEqual((s["files"], s["modules"]), (3, 1))
        self.assertEqual(s["import Mathlib"], ["A.lean"])
        self.assertEqual(s["sorry"], ["B.lean"])
        self.assertEqual(s["native_decide"], ["C.lean"])

    def test_parse(self):
        rows, looked, users = doctor.parse(
            "P.lean:4:0: info: DOCTOR\tsorryAx\thole\tA\n"
            "DOCTOR\tbv1._native.bv_decide.ax_1\tbv1\tA\nDOCTOR-END\t7\t2\n")
        self.assertEqual([r[0] for r in rows], ["native", "sorry"])
        self.assertEqual((looked, users), (7, 2))

    def test_parse_without_the_end_is_not_a_pass(self):
        self.assertIsNone(doctor.parse("DOCTOR\tsorryAx\thole\tA\n"))

    def test_kind(self):
        self.assertEqual(doctor.kind("Lean.ofReduceBool"), "native")
        self.assertEqual(doctor.kind("mine"), "axiom")

    def test_strange_module_name_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(doctor.axioms(".", ["A] #eval 1"], []), 2)


@unittest.skipUnless(shutil.which("lake") and os.environ.get("LEAN_DOCTOR_TOOLCHAIN"),
                     "set LEAN_DOCTOR_TOOLCHAIN, e.g. leanprover/lean4:v4.37.1, to run Lean")
class WithLean(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        write(self.tmp.name, {
            "lean-toolchain": os.environ["LEAN_DOCTOR_TOOLCHAIN"] + "\n",
            "lakefile.toml": 'name = "t"\n[[lean_lib]]\nname = "T"\n\n[[lean_lib]]\nname = "Dep"\n',
            "Dep.lean": "theorem far : 1 = 2 := by sorry\n",
            "T/Good.lean": "theorem good (a b : Int) (h : a < b) : a + 1 ≤ b := by omega\n",
            "T/Hole.lean": "theorem hole : 1 = 2 := by sorry\ntheorem above : 1 = 2 := hole\n",
            "T/Native.lean": "theorem nat : (List.range 9).length = 9 := by native_decide\n",
            "T/Uses.lean": "import Dep\ntheorem direct : 1 = 2 := far\n",
            "T/Mod.lean": "module\nprivate theorem p : 1 = 2 := by sorry\npublic theorem q : 1 = 2 := by exact p\n",
        })

    def check(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = doctor.axioms(self.tmp.name, list(args), self.allow)
        return code, out.getvalue()

    allow = []

    def test_all(self):
        self.assertEqual(self.check("T.Good")[0], 0)
        code, out = self.check("T.Hole")
        self.assertEqual(code, 1)
        self.assertIn("sorry   hole", out)
        self.assertNotIn("sorry   above", out)
        self.assertEqual(self.check("T.Native")[0], 1)
        code, out = self.check("T.Uses")
        self.assertEqual(code, 1, "a hole in another package's lemma counts: " + out)
        code, out = self.check("T.Mod")
        self.assertEqual(code, 1, "a private hole behind the module system counts: " + out)
        self.assertEqual(self.check("T.Missing")[0], 2)
        self.allow = ["native"]
        self.assertEqual(self.check("T.Native")[0], 0)


if __name__ == "__main__":
    unittest.main()
