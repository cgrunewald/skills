import importlib.util, json, os, re, subprocess, sys, tempfile, time, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/skill_miner.py"
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("skill_miner", SCRIPT)
sm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sm)
NOW = time.time()
iso = lambda days_ago, minute=0: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - days_ago * 86400 + minute * 60))


class Machine(unittest.TestCase):
    """A made-up computer: sessions of three tools, and skills of every kind."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name).resolve() / "home"
        self.env = {**os.environ, "SKILL_MINER_HOME": str(self.home), "SKILL_MINER_STATE": str(self.home / "state")}
        for i in range(3):
            self.claude(f"aaaa000{i}-0000-4000-8000-000000000000", f"/w/app{i}", 30 - i, ["cut a release: bump the version, tag it and write notes", "no, notes need the breaking changes first"], skill="rel" if i == 0 else None)
        self.skill("rel", "Use when making a release.")
        self.skill("dusty", "Use when the moon is full.")
        self.skill("other", "Use for other things.")

    def claude(self, sid, cwd, days, texts, skill=None, copy=(), **extra):
        rows = list(copy)
        for i, t in enumerate(texts):
            rows.append({"type": "user", "cwd": cwd, "timestamp": iso(days, 10 * i), "message": {"content": t}, **extra})
            blocks = [{"type": "text", "text": f"ok {i}"}, {"type": "tool_use", "name": "Bash", "input": {"command": "cd x && git push origin main; python3 -c 'import os'"}}]
            if skill and i == 0:
                blocks.append({"type": "tool_use", "name": "Skill", "input": {"skill": skill}})
            rows.append({"type": "assistant", "cwd": cwd, "timestamp": iso(days, 10 * i + 1), "message": {"content": blocks}})
        self.put(f".claude/projects/{re.sub('[^a-z0-9]', '-', cwd)}/{sid}.jsonl", "\n".join(map(json.dumps, rows)) + "\n")
        return rows

    def put(self, name, text):
        p = self.home / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if isinstance(text, str) else json.dumps(text))
        return p

    def skill(self, name, description, folder=".claude/skills"):
        return self.put(f"{folder}/{name}/SKILL.md", f"---\nname: {name}\ndescription: {description}\n---\nDo it.\n").parent

    def sm(self, *args, stdin=None, ok=True):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], input=None if stdin is None else json.dumps(stdin), env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout if ok else r.stderr

    def scan(self, *args):
        return json.loads(self.sm("scan", *args))

    def state(self, name):
        return json.loads((self.home / "state" / name).read_text())

    def old(self, *names):
        """Skills in a test are always new, so move the day they were installed."""
        s = self.state("scan.json")
        for n in names or s["skills"]:
            s["skills"][n]["watched"] = 29
        self.put("state/scan.json", s)

    Q = [{"ref": f"aaaa000{i}#1", "text": "cut a release"} for i in range(3)]


class Scan(Machine):
    def test_counts_sessions_skills_and_what_repeats(self):
        got = self.scan()
        self.assertEqual((got["sessions"], got["messages"], got["never_used_here"]), (3, 6, 2))
        facts = Path(got["facts"]).read_text()
        self.assertRegex(facts, r"\| rel \| yours \| 1 \|")
        self.assertIn('3 sessions, 3 folders: "cut a release', facts)
        self.assertIn("rel `aaaa0000#3`: no, notes need", facts)
        self.assertIn("`git push` 3", facts)
        self.assertNotIn("import", facts.split("## Commands")[1])
        prompt = Path(got["miner_prompts"][0]).read_text()
        self.assertNotRegex(prompt, r"\{(SM|FACTS|FILES|N|DECIDED)\}")

    def test_a_branched_session_counts_once(self):
        first = self.claude("bbbb0000-0000-4000-8000-000000000000", "/w/x", 9, ["make the roof blue please now", "and the door"])
        for i in range(1, 5):
            self.claude(f"bbbb000{i}-0000-4000-8000-000000000000", "/w/x", 8, [f"branch {i}"], copy=first)
        got = self.scan()
        self.assertEqual(got["messages"], 6 + 2 + 4)
        self.assertNotIn("roof", Path(got["facts"]).read_text())

    def test_leaves_out_what_programs_typed(self):
        self.claude("cccc0000-0000-4000-8000-000000000000", "/w/x", 5, ["do the bead"], promptSource="sdk")
        self.put(".codex/sessions/2026/a-11111111-1111-7111-8111-111111111111.jsonl", "\n".join(map(json.dumps, [{"type": "session_meta", "payload": {"cwd": "/w/x", "source": "exec"}}, {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "review"}]}}])))
        self.assertEqual(self.scan()["sessions"], 3)

    def test_reads_codex_and_grok_and_sees_skills_that_codex_opened(self):
        call = lambda c: {"type": "response_item", "timestamp": iso(2), "payload": {"type": "function_call", "arguments": json.dumps({"cmd": c})}}
        rows = [{"type": "session_meta", "payload": {"cwd": "/w/x", "source": "cli"}}, {"type": "response_item", "timestamp": iso(2), "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi codex"}]}},
                call(f"cat {self.home}/.codex/skills/other/SKILL.md"), call("rm .codex/skills/dusty/SKILL.md"), call("cat ~/src/dusty/SKILL.md")]
        self.put(".codex/sessions/2026/a-11111111-1111-7111-8111-111111111111.jsonl", "\n".join(map(json.dumps, rows)))
        self.put(".grok/agent-host/projects/p/agent-transcripts/g1/g1.jsonl", json.dumps({"role": "user", "message": {"content": "<user_query>hi grok</user_query>"}}))
        self.assertEqual(self.scan()["by_tool"], {"claude": 3, "codex": 1, "grok": 1})
        skills = self.state("scan.json")["skills"]
        self.assertEqual((skills["other"]["uses"], skills["dusty"]["uses"]), (1, 0))

    def test_second_scan_reads_only_what_changed(self):
        self.scan()
        r = subprocess.run([sys.executable, str(SCRIPT), "scan"], env=self.env, capture_output=True, text=True)
        self.assertNotIn("Reading", r.stderr)
        self.claude("aaaa0000-0000-4000-8000-000000000000", "/w/app0", 1, ["new"])
        r = subprocess.run([sys.executable, str(SCRIPT), "scan"], env=self.env, capture_output=True, text=True)
        self.assertIn("Reading 1 sessions", r.stderr)

    def test_finds_every_kind_of_skill(self):
        self.skill("rel2", "A plugin's.", ".claude/plugins/cache/m/plug/1/skills")
        self.skill("off", "Turned off.", ".claude/plugins/cache/m/gone/1/skills")
        self.put(".claude/settings.json", {"enabledPlugins": {"plug@m": True, "gone@m": False}})
        self.put(".claude/plugins/installed_plugins.json", {"plugins": {f"{n}@m": [{"installPath": str(self.home / f".claude/plugins/cache/m/{n}/1")}] for n in ("plug", "gone")}})
        for account in ("a", "b"):
            self.skill("docs", "Docs.", f".claude/skills/synced/{account}")
        self.put(".claude/skills/.trash/x/SKILL.md", "---\nname: x\n---\n")
        (self.home / ".codex/skills").mkdir(parents=True)
        (self.home / ".codex/skills/rel").symlink_to(self.home / ".claude/skills/rel")
        (self.home / ".claude/skills/lost").symlink_to("/nowhere")
        self.skill("extra", "Not installed.", "repo")
        got = self.scan("--candidates", str(self.home / "repo"))
        skills = self.state("scan.json")["skills"]
        self.assertEqual(set(skills), {"rel", "dusty", "other", "plug:rel2", "anthropic-skills:docs", "lost"})
        self.assertEqual((len(skills["rel"]["places"]), skills["lost"]["broken"], got["not_installed"]), (2, True, 1))

    def test_keys_and_addresses_stay_out_and_files_are_private(self):
        self.claude("dddd0000-0000-4000-8000-000000000000", "/w/x", 1, ["mail jo@example.com with sk-abcdefghijklmnopqrstuv"])
        self.scan()
        for p in (self.home / "state").rglob("*.*"):
            self.assertNotRegex(p.read_text(), r"jo@example|sk-abcdef", p)
        self.assertEqual((self.home / "state/messages.json").stat().st_mode & 0o077, 0)

    def test_big_histories_are_split_and_what_does_not_fit_is_counted(self):
        for i in range(6):
            self.claude(f"eeee000{i}-0000-4000-8000-000000000000", "/w/big", 3, [f"{i} " + "words " * 150] * 20)
        got = self.scan("--miners", "2", "--budget", "30000")
        self.assertEqual(len(got["miner_prompts"]), 2)
        self.assertGreater(got["messages_left_out"], 0)
        self.assertLess(max(p.stat().st_size for p in (self.home / "state/work").glob("*part*")), 60000)


    def test_works_where_a_sandbox_forbids_process_pools(self):
        old = sm.cf.ProcessPoolExecutor
        sm.cf.ProcessPoolExecutor = lambda n: (_ for _ in ()).throw(PermissionError(1, "sem_open"))
        self.addCleanup(setattr, sm.cf, "ProcessPoolExecutor", old)
        p = next((self.home / ".claude/projects").rglob("*.jsonl"))
        got = list(sm.read_all([("x", ("claude", str(p), 1, 1))], 4))
        self.assertEqual((got[0][0], len(got[0][1]["messages"])), ("x", 2))


class Proposals(Machine):
    def setUp(self):
        super().setUp()
        self.skill("extra", "Not installed.", "repo")
        self.scan("--candidates", str(self.home / "repo"))

    def p(self, kind="create", skill="cut-release", **k):
        return {"kind": kind, "skill": skill, "title": "t", "why": "w", "evidence": self.Q, "draft": "description: Use when cutting a release. " + "step " * 50, "sure": "high", **k}

    def test_weak_proposals_are_refused(self):
        for p, why in [(self.p(evidence=self.Q[:2]), "at least 3"), (self.p(evidence=[{"ref": "aaaa0000#1", "text": "cut a cake"}]), "does not say"), (self.p(evidence=[{"ref": "zz#1", "text": "x"}]), "no message"),
                       (self.p(skill="rel"), "exists already"), (self.p(skill="extra"), "propose install"), (self.p(draft="short"), "needs `draft`"), (self.p(sure="very"), "high, medium or low"), (self.p(mood=1), "unknown mood"),
                       (self.p("change", "nope"), "no such skill"), (self.p("change", "rel", evidence=[]), "needs a quote"), (self.p("rule", "x", evidence=self.Q[:1]), "at least 2"), (self.p("install", "rel"), "did not install"),
                       (self.p("merge", "rel"), "needs `into`"), (self.p("delete", "rel", into="rel"), "another skill"), (self.p("delete", "rel"), "used in 1 sessions"), (self.p("delete", "dusty"), "Too early")]:
            with self.subTest(why):
                self.assertIn(why, self.sm("propose", stdin=[self.p(), p], ok=False))
        self.assertFalse((self.home / "state/proposals.json").exists())

    def test_good_ones_are_reported_and_answers_are_remembered(self):
        self.old("dusty")
        self.sm("propose", stdin=[self.p(), self.p("delete", "dusty", evidence=[]), self.p("change", "rel"), self.p("install", "extra"), self.p("delete", "rel", into="other")])
        out = self.sm("report")
        for x in ("Not complete", "## New skills", "### p1. cut-release", "Seen in 3 sessions", "### p2. dusty", "Goes into **other**"):
            self.assertIn(x, out)
        self.sm("reviewed", "1")
        self.assertNotIn("Not complete", self.sm("report"))
        self.sm("decide", "p1", "no", "i like doing it by hand")
        self.assertIn("create cut-release: no, i like", self.sm("report"))
        self.assertIn("nothing new has happened", self.sm("propose", stdin=self.p(), ok=False))
        self.scan()
        self.assertIn("i like doing it by hand", (self.home / "state/work/miner-1.md").read_text())

    def test_two_miners_with_the_same_idea_are_joined(self):
        self.sm("propose", stdin=self.p())
        self.assertIn("joined", self.sm("propose", stdin=self.p(evidence=[{"ref": f"aaaa000{i}#3", "text": "breaking changes"} for i in range(3)])))
        got = json.loads(self.sm("report", "--json"))
        self.assertEqual((len(got), len(got[0]["evidence"])), (1, 6))

    def test_remove_can_be_undone(self):
        (self.home / ".codex/skills").mkdir(parents=True)
        (self.home / ".codex/skills/dusty").symlink_to(self.home / ".claude/skills/dusty")
        self.scan()
        out = self.sm("remove", "dusty")
        self.assertFalse((self.home / ".claude/skills/dusty").exists() or (self.home / ".codex/skills/dusty").is_symlink())
        subprocess.run(out.split("put it back:\n")[1], shell=True, check=True)
        self.assertTrue((self.home / ".codex/skills/dusty/SKILL.md").exists())

    def test_removing_a_link_leaves_its_source(self):
        (self.home / ".claude/skills/extra").symlink_to(self.home / "repo/extra")
        self.scan()
        self.sm("remove", "extra")
        self.assertTrue((self.home / "repo/extra/SKILL.md").exists())

    def test_a_folder_of_commands_goes_as_a_whole(self):
        for n in ("plan", "run"):
            self.put(f".claude/commands/gsd/{n}.md", "---\ndescription: Plan.\n---\n")
        self.scan()
        self.old("gsd:plan", "gsd:run")
        self.sm("propose", stdin=self.p("delete", "gsd", evidence=[]))
        self.assertIn("2 parts, used in 0 sessions", self.sm("report"))
        out = self.sm("remove", "gsd")
        self.assertFalse((self.home / ".claude/commands/gsd").exists())
        subprocess.run(out.split("put it back:\n")[1], shell=True, check=True)
        self.assertTrue((self.home / ".claude/commands/gsd/run.md").exists())

    def test_what_is_not_the_users_is_not_removed(self):
        self.skill("docs", "Docs.", ".claude/skills/synced/a")
        self.scan()
        self.assertIn("claude.ai", self.sm("remove", "anthropic-skills:docs", ok=False))


if __name__ == "__main__":
    unittest.main()
