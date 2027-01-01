import json, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import prepare as prep
from prepare import prepare, profile


class Prepare(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name, text):
        (self.dir / name).write_text(text)
        return self.dir / name

    def test_csv(self):
        rows = [f"{i},2025-01-{i % 28 + 1:02d},{10 + i % 5}.00" for i in range(1, 60)]
        rows += ["7,2025-02-01,11.00", "60,03/02/2025,1100.00", "61,2025-02-04,", "62,2025-02-05,n/a", "63,2025-02-05", rows[4]]
        out = profile(self.write("x.csv", "id,day,amount\n" + "\n".join(rows) + "\n"))
        for want in ("65 rows", "'7' x2 (first at line 8)", "'99/99/9999' x1, e.g. '03/02/2025' (line 62)", "1100.00 (line 62)", "1 empty",
                     "'n/a' (line 64)", "2 instead of 3", "line 66 repeats line 6"):
            self.assertIn(want, out)

    def test_semicolons_quotes_and_bom(self):
        p = self.dir / "x.csv"
        p.write_bytes('\ufeffname;note\n"a;b";"two\nlines"\nc;d\n'.encode())
        out = profile(p)
        self.assertIn("2 rows, 2 columns", out)
        self.assertIn("### name", out)

    def test_json_and_sqlite(self):
        self.assertIn("missing altogether in 1 rows", profile(self.write("x.jsonl", '{"a": 1, "b": 2}\n{"a": 3}\n')))
        self.assertIn("not valid JSON", profile(self.write("y.jsonl", '{"a": 1}\n{"a": \n')))
        self.assertIn("2 rows", profile(self.write("x.json", '[{"a": 1}, {"a": 2}]')))
        self.assertIsNone(profile(self.write("settings.json", '{"a": 1}')))
        self.assertIsNone(profile(self.write("other.db", "something else")))
        db = sqlite3.connect(self.dir / "x.db")
        with db:
            db.execute('CREATE TABLE "odd ""name" (id INTEGER, b BLOB)')
            db.execute('INSERT INTO "odd ""name" VALUES (1, x\'00ff\')')
        db.close()
        before = (self.dir / "x.db").read_bytes()
        self.assertIn("<2 bytes>", profile(self.dir / "x.db"))
        self.assertEqual((self.dir / "x.db").read_bytes(), before)

    def test_rare_patterns_are_shown(self):
        rows = [f"{'x' * 1}-{'1' * (i % 4 + 1)}{'/' * (i % 3)}" for i in range(400)] + ["odd one!"]
        self.assertIn("'odd one!' (line 402)", profile(self.write("x.csv", "code\n" + "\n".join(rows) + "\n")))

    def test_more_rows_than_the_limit_is_stated(self):
        old, prep.MAX_ROWS = prep.MAX_ROWS, 3
        self.addCleanup(setattr, prep, "MAX_ROWS", old)
        self.assertNotIn("has more", profile(self.write("a.csv", "n\n1\n2\n3\n")))
        self.assertIn("only the first 3 were read", profile(self.write("b.csv", "n\n1\n2\n3\n4\n")))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_slow_scan_keeps_the_rest(self):
        clip = self.dir / "c.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=320x240:d=2", "-pix_fmt", "yuv420p", str(clip)], check=True)
        old, prep.SCAN_SECONDS = prep.SCAN_SECONDS, 0.001
        self.addCleanup(setattr, prep, "SCAN_SECONDS", old)
        facts = prep.media(clip, self.dir, "c")
        for want in ("320x240", "6 still frames", "only partly scanned"):
            self.assertIn(want, facts)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_image_size(self):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=321x240", "-frames:v", "1", str(self.dir / "a.png")], check=True)
        self.assertIn("321x240 pixels", prepare([self.dir / "a.png"], self.dir)[0])
        self.assertIn("could not be read", prepare([self.write("b.jpg", "no")], self.dir)[0])
        self.assertEqual(prepare([self.write("c.svg", "<svg/>")], self.dir), [])

    def test_damaged_file_is_reported(self):
        out = self.dir / "out"
        out.mkdir()
        self.assertEqual(len(prepare([self.write("x.json", "[{")], out)), 1)
        self.assertIn("Could not be read", next(out.glob("*.facts.md")).read_text())

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_video(self):
        clip, out = self.dir / "a clip.mp4", self.dir / "out"
        out.mkdir()
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=320x240:d=2", "-f", "lavfi", "-i", "color=black:s=320x240:d=2",
                        "-f", "lavfi", "-i", "sine=d=2", "-filter_complex", "[0][1]concat=n=2:v=1[v];[2]apad=whole_dur=4[a]", "-map", "[v]", "-map", "[a]",
                        "-pix_fmt", "yuv420p", str(clip)], check=True)
        prepare([clip], out)
        facts = next(out.glob("*.facts.md")).read_text()
        for want in ("320x240", "black picture: 2.00 s to", "silence: 2.0", "max volume"):
            self.assertIn(want, facts)
        self.assertEqual(len(list(out.glob("*-frames/*.jpg"))), 6)


if __name__ == "__main__":
    unittest.main()
