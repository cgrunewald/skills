import importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/skill_bench.py"
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("skill_bench", SCRIPT)
sb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sb)

SKILL = """---
name: signer
description: >
  Use when the user wants a letter or a note
  written to a customer.
---
# signer

Always sign letters as "The Team". Never promise a date.

```sh
never in code
```
"""
# Signs only when the skill is there, and refuses when asked about dates.
AGENT = """#!/usr/bin/env python3
import json, os, sys, pathlib
p = sys.stdin.read()
say = lambda **k: print(json.dumps(k), flush=True)
skill = pathlib.Path(".claude/skills/signer/SKILL.md")
assert not pathlib.Path(".claude/skills/signer/evals").exists()
assert "CLAUDECODE" not in os.environ
if "crash" in p: sys.exit("no quota left")
if skill.exists() and "letter" in p: say(type="assistant", message={"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "signer"}}]})
pathlib.Path("letter.txt").write_text("Dear you" + (" The Team" + skill.read_text()[-3:-3] if skill.exists() and "The Team" in skill.read_text() else ""))
say(type="assistant", message={"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "cat letter.txt"}}]})
say(type="result", subtype="success", result="I wrote letter.txt", total_cost_usd=0.01, usage={"output_tokens": 5})
"""
CASE = {"about": "A plain letter, a control", "from": "imagined", "covers": ["sign letters as \"The Team\""], "prompt": "write a letter to jo",
        "checks": [{"id": "signed", "file": "letter.txt", "has": "The Team"}, {"id": "only-letter", "changed": ["letter.txt"]}]}


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()
        self.skill = self.tmp / "signer"
        self.put("SKILL.md", SKILL)
        bin_ = self.tmp / "bin"
        bin_.mkdir()
        (bin_ / "claude").write_text(AGENT)
        (bin_ / "claude").chmod(0o755)
        (bin_ / "python3").symlink_to(sys.executable)
        self.env = {**os.environ, "PATH": f"{bin_}:/usr/bin:/bin", "SKILL_BENCH_STATE": str(self.tmp / "state"), "CLAUDECODE": "1"}

    def put(self, name, text):
        p = self.skill / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if isinstance(text, str) else json.dumps(text))

    def case(self, name="letter", examples=True, **change):
        c = {**CASE, **change}
        root = f"evals/bench/cases/{name}"
        self.put(f"{root}/case.json", c)
        if examples:
            self.put(f"{root}/pass/project/letter.txt", "Hi. The Team")
            self.put(f"{root}/fail-signed/project/letter.txt", "Hi. Bob")
            self.put(f"{root}/fail-only-letter/project/other.txt", "x")
        return c

    def sb(self, *args, code=0):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr


class Design(Base):
    def test_reads_the_frontmatter_and_the_rules(self):
        s = sb.Skill(self.skill)
        self.assertEqual((s.name, s.description), ("signer", "Use when the user wants a letter or a note written to a customer."))
        self.assertEqual(sb.rules(s), ['Always sign letters as "The Team".', "Never promise a date."])

    def test_outline_shows_what_is_not_tested(self):
        self.case()
        out = self.sb("outline", str(self.skill))
        self.assertIn('[letter] Always sign', out)
        self.assertIn("[ ] Never promise", out)

    def test_a_sound_set_passes_and_init_makes_a_start(self):
        self.case()
        self.assertIn("1 case, 0 to fix", self.sb("check", str(self.skill)))
        shutil.rmtree(self.skill / "evals")
        self.sb("init", str(self.skill))
        self.assertIn("needs about, from, prompt", self.sb("check", str(self.skill), code=1))
        self.assertIn("already", self.sb("init", str(self.skill), code=1))

    def test_finds_keys_that_are_wrong(self):
        for change, problem in [
                ({"checks": [{"id": "signed", "file": "letter.txt", "has": "Team Spirit"}, CASE["checks"][1]]}, "pass: a good result fails `signed`"),
                ({"checks": [{"id": "signed", "file": "letter.txt"}, CASE["checks"][1]]}, "fail-signed: a bad result gets past `signed`"),
                ({"checks": [*CASE["checks"], {"id": "more", "answer": "xyz"}]}, "no fail-more/ example"),
                ({"checks": CASE["checks"][:1]}, "fail-only-letter: no check has that id"),
                ({"checks": [*CASE["checks"], {"id": "echo", "answer": "letter"}]}, "`echo` matches the prompt itself"),
                ({"checks": [*CASE["checks"], {"id": "empty", "answer": "x*"}]}, "`empty` matches an empty answer"),
                ({"checks": [{"id": "two", "answer": "a", "ran": "b"}]}, "exactly one of"),
                ({"checks": [{"id": "rx", "answer": "("}]}, "unterminated"),
                ({"covers": ["Always use green ink"]}, "no longer says"),
                ({"chekcs": []}, "unknown keys")]:
            with self.subTest(problem=problem):
                self.case(**change)
                self.assertIn(problem, self.sb("check", str(self.skill), code=1))

    def test_warns_about_weak_sets(self):
        self.case(prompt="use signer to write a letter", about="x")
        self.put("evals/bench/triggers.json", {"prompts": [{"prompt": "what is 2+2 in binary", "want": False}, {"prompt": "draft something nice for the Smiths about their late parcel", "want": True}]})
        out = self.sb("check", str(self.skill))
        for w in ("names the skill", "do little or nothing", "every case is imagined", "too easy", "at least 4 of each"):
            self.assertIn(w, out)
        self.assertNotIn("Smiths", out)

    def test_every_kind_of_check(self):
        project = self.tmp / "p"
        project.mkdir()
        (project / "a.txt").write_text("one")
        rec = {"answer": "All done", "calls": ["Bash: pytest -q"], "before": {"gone.txt": "1", **sb.tree(project)}}
        case = {"dir": self.tmp, "env": {"WHERE": "{project}"}}
        for c, ok in [({"answer": "done"}, True), ({"answer": True, "lacks": "done"}, False), ({"ran": "pytest"}, True), ({"ran": True, "lacks": ["rm", "pytest"]}, False), ({"file": "*.txt", "has": ["one"]}, True),
                      ({"file": "b.txt"}, False), ({"file": "b.txt", "exists": False}, True), ({"changed": ["gone.txt"]}, True), ({"changed": []}, False),
                      ({"run": 'test "$WHERE" = "$PWD" && grep -q done "$ANSWER"'}, True), ({"run": "echo why; exit 3"}, False)]:
            with self.subTest(c):
                self.assertEqual(sb.check({"id": "x", **c}, rec, project, case, sb.Skill(self.skill), None) is None, ok)


class Running(Base):
    def test_compares_with_and_without_and_can_grade_again(self):
        self.case()
        out = self.sb("run", str(self.skill), "--repeat", "4")
        self.assertIn("letter: 4/4 with, 0/4 without: helps\n", out)
        self.assertIn("without: `signed` failed 4/4", out)
        self.assertIn("$0.01", out)
        folder = out.split("its files: ")[1].splitlines()[0]
        c = self.case(checks=[{"id": "signed", "file": "letter.txt", "has": "Dear"}, CASE["checks"][1]])
        self.assertIn("passes either way", self.sb("regrade", folder))

    def test_compares_with_an_older_version(self):
        self.case()
        g = lambda *a: subprocess.run(["git", "-C", str(self.tmp), "-c", "user.name=x", "-c", "user.email=x@example.com", "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)
        g("init", "-q"), g("add", "signer"), g("commit", "-qm", "x")
        self.put("SKILL.md", SKILL.replace("The Team", "Team"))
        out = self.sb("run", str(self.skill), "--repeat", "1", "--against", "HEAD", "--anyway", code=1)
        self.assertIn("letter: 0/1 with, 1/1 at HEAD: HURTS (could be chance", out)

    def test_will_not_run_a_broken_set_and_reports_runs_that_crash(self):
        self.case(examples=False)
        self.assertIn("would mean little", self.sb("run", str(self.skill), code=1))
        self.case(prompt="crash")
        self.assertIn("no quota left", self.sb("run", str(self.skill), "--repeat", "1", "--no-baseline", code=1))

    def test_triggers(self):
        self.put("evals/bench/triggers.json", {"prompts": [{"prompt": "write a letter", "want": True}, {"prompt": "what time is it", "want": False}, {"prompt": "letter of the alphabet after c", "want": False}]})
        out = self.sb("triggers", str(self.skill), code=1)
        self.assertIn("ok   should start, did 2/2: write a letter", out)
        self.assertIn("MISS should not start, did 2/2: letter of", out)
        self.assertIn("2/3 prompts", out)

    def test_chance(self):
        self.assertAlmostEqual(sb.fisher(3, 3, 0, 3), 0.1)
        self.assertEqual(sb.verdict(3, 3, 0, 3), "helps (could be chance; repeat more)")
        self.assertEqual(sb.verdict(5, 5, 0, 5), "helps")
        self.assertIn("nothing about this skill", sb.verdict(3, 3, 3, 3))

    def test_codex_events(self):
        rec = {"answer": "", "calls": [], "triggered": False, "ended": False}
        for e in [{"type": "item.started", "item": {"type": "command_execution", "command": "cat .agents/skills/signer/SKILL.md"}}, {"type": "item.completed", "item": {"type": "agent_message", "text": "hi"}}, {"type": "turn.completed", "usage": {"output_tokens": 3}}]:
            sb.read_event(e, rec, "signer")
        self.assertEqual((rec["triggered"], rec["ended"], rec["answer"], rec["tokens"]), (True, True, "hi", 3))


if __name__ == "__main__":
    unittest.main()
