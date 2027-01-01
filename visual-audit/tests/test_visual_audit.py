import importlib.util, json, os, shutil, subprocess, sys, tempfile, time, unittest, unittest.mock, urllib.error, urllib.request
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "scripts/visual_audit.py"
CASES = SKILL / "evals/cases"
sys.dont_write_bytecode = True


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


va = load("visual_audit", SCRIPT)
ev = load("run_evals", SKILL / "evals/run_evals.py")
S = va.S
GOAL = {"id": "goal", "type": "goal", "title": "Export notes", "quotes": [{"text": "exports my notes db", "ref": "aaaa1111#1"}]}


def req(**k):
    return {"id": "export-json", "type": "requirement", "title": "Export as JSON", "status": "met", "quotes": [{"text": "actually make it json", "ref": "aaaa1111#3"}], "evidence": ["export.py:13"], **k}


class Base(unittest.TestCase):
    case = "notes-export"

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()
        self.project = self.tmp / "project"
        shutil.copytree(CASES / self.case / "project", self.project)
        shutil.copytree(CASES / self.case / "sessions", self.tmp / "sessions")
        self.env = {**{k: v for k, v in os.environ.items() if not ev.HOST_ENV.match(k)}, "VISUAL_AUDIT_STATE": str(self.tmp / "state"), "HOME": str(self.tmp / "home")}

    def run_va(self, *args, stdin=None, ok=True):
        r = subprocess.run([sys.executable, str(SCRIPT), "--project", str(self.project), *args], input=None if stdin is None else json.dumps(stdin), env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout if ok else r.stderr

    def start(self, *args):
        return json.loads(self.run_va("start", "--sessions-from", str(self.tmp / "sessions"), *args))

    def events(self):
        return [json.loads(x) for x in (self.project / "docs/visual-audit/journal.jsonl").read_text().splitlines()]

    def cards(self, *args):
        return {c["id"]: c for c in json.loads(self.run_va("show", *args))["cards"]}


class Auditing(Base):
    def test_a_full_audit_is_logged_and_builds_the_page(self):
        got = self.start()
        self.assertEqual([s["id"] for s in got["sessions_to_read"]], ["aaaa1111", "bbbb2222"])
        prompt = Path(got["miner_prompt"]).read_text()
        self.assertNotIn("{VA}", prompt)
        self.assertIn("aaaa1111-1.md", prompt)
        self.run_va("add", stdin=[GOAL, req()])
        self.assertIn("not read yet: aaaa1111, bbbb2222", self.run_va("finish", "done", ok=False))
        self.run_va("covered", "aaaa1111", "bbbb2222")
        self.run_va("finish", "Close.")
        self.assertEqual([e["t"] for e in self.events()], ["start", "card", "card", "covered", "covered", "finish"])
        self.assertIn("Export as JSON", (self.project / "docs/visual-audit/index.html").read_text())

    def test_an_interrupted_audit_goes_on_with_the_sessions_not_read(self):
        self.start("--focus", "the nightly run")
        self.run_va("add", stdin=GOAL)
        self.run_va("covered", "aaaa1111")
        again = self.start()
        self.assertTrue(again["resumed"])
        self.assertEqual((again["audit"], [s["id"] for s in again["sessions_to_read"]]), (1, ["bbbb2222"]))
        self.assertIn("the nightly run", Path(again["miner_prompt"]).read_text())

    def test_the_next_audit_reads_only_new_messages_and_the_old_state_stays_visible(self):
        self.start()
        self.run_va("add", stdin=[GOAL, req()])
        self.run_va("covered", "aaaa1111", "bbbb2222")
        self.run_va("finish", "Close.")
        with open(self.tmp / "sessions/bbbb2222.jsonl", "a") as f:
            f.write(json.dumps({"role": "user", "text": "make it xml"}) + "\n")
        got = self.start()
        self.assertEqual((got["audit"], [s["id"] for s in got["sessions_to_read"]], got["already_read"]), (2, ["bbbb2222"], 1))
        text = next((self.tmp / "state").glob("*/transcripts/*.md")).read_text()
        self.assertIn("make it xml", text)
        self.assertNotIn("cron", text)
        self.run_va("add", stdin=req(status="missing", gap="It is XML now"))
        self.assertEqual(self.cards()["export-json"]["status"], "missing")
        self.assertEqual(self.cards("--audit", "1")["export-json"]["status"], "met")
        self.run_va("retire", "export-json", "dropped")
        self.assertNotIn("export-json", self.cards())
        self.assertEqual(len(self.start("--new", "--reread")["sessions_to_read"]), 2)

    def test_covered_stops_at_what_was_handed_out(self):
        self.start()
        with open(self.tmp / "sessions/bbbb2222.jsonl", "a") as f:
            f.write(json.dumps({"role": "user", "text": "said later"}) + "\n")
        self.run_va("add", stdin={**GOAL, "quotes": [{"text": "said later", "ref": "bbbb2222#5"}]})  # found by reading again
        self.run_va("covered", "aaaa1111", "bbbb2222")
        self.assertEqual([e["upto"] for e in self.events() if e["t"] == "covered"], [6, 4])

    def test_cards_that_are_not_backed_up_are_refused_and_nothing_is_written(self):
        self.start()
        before = self.events()
        a = {"id": "x1", "type": "decision", "area": "technical", "title": "t", "chosen": "c", "why": "w", "status": "current"}
        for card, why in [
                (req(quotes=[{"text": "please use yaml", "ref": "aaaa1111#3"}]), "does not say"),
                (req(quotes=[{"text": "newlines … json", "ref": "aaaa1111#3"}]), "does not say"),  # the wrong order
                (req(quotes=[{"text": "x", "ref": "aaaa1111#99"}]), "no message"),
                (req(quotes=[{"text": "Switched to JSON", "ref": "aaaa1111#4"}]), "user's own words"),
                (req(evidence=[]), "needs evidence"),
                (req(evidence=["nope.py"]), "not a file"),
                (req(evidence=["export.py:900"]), "does not exist"),
                (req(evidence=["../sessions/aaaa1111.jsonl"]), "not a file in the project"),
                (req(status="missing"), "`gap`"),
                (req(status="done"), "status must be"),
                (req(replaced_by="nothing"), "replaced_by"),
                (req(mood="good"), "has no mood"),
                (req(title="x" * 200), "room for"),
                ({**a, "by": "user", "quotes": [{"text": "I left out notes", "ref": "aaaa1111#4"}]}, "quote the user"),
                ({**a, "by": "assistant"}, "quote or evidence"),
                (req(blocks=[{"flow": {"nodes": [{"id": "a", "label": "A"}], "edges": [{"from": "a", "to": "b"}]}}]), "must go"),
                (req(blocks=[{"chart": 1}]), "unknown kind"),
                (req(blocks=[{"bars": {"items": [{"label": "a", "value": -1}]}}]), "bars"),
                (req(blocks=[{"image": {"path": "export.py", "alt": "x"}}]), "not a png"),
                (req(blocks=[{"svg": {"markup": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><g></svg>', "alt": "x"}}]), "not valid XML")]:
            with self.subTest(why=why):
                self.assertIn(why, self.run_va("add", stdin=[GOAL, card], ok=False))
        self.assertEqual(self.events(), before)

    def test_quotes_may_skip_words_and_get_their_speaker_and_date_from_the_transcript(self):
        self.start()
        self.run_va("add", stdin=req(quotes=[{"text": "make it JSON … choke on the newlines", "ref": "aaaa1111#3", "who": "assistant"}]))
        q = self.cards()["export-json"]["quotes"][0]
        self.assertEqual((q["who"], q["at"][:10]), ("user", "2026-11-02"))

    def test_keys_addresses_and_the_home_folder_never_reach_the_repo(self):
        self.start()
        self.run_va("add", stdin=[GOAL, req(body=f"key sk-abcdefghijklmnopqrstuv, jo.miller@example.com, {self.tmp}/home/x")])
        self.run_va("note", "password: hunter2hunter2")
        self.run_va("ask", "is jo.miller@example.com used?")
        for p in [*(self.project / "docs").rglob("*.*"), *(self.tmp / "state").rglob("*.md")]:
            for s in ("sk-abcdefghij", "jo.miller@", "hunter2", f"{self.tmp}/home/x"):
                self.assertNotIn(s, p.read_text(), p)

    def test_a_card_can_be_updated_where_its_transcript_is_gone(self):
        self.start()
        self.run_va("add", stdin=[GOAL, req()])
        shutil.rmtree(self.tmp / "state"), shutil.rmtree(self.tmp / "sessions")
        self.run_va("add", stdin=req(status="partial", gap="Dates are not ISO"))
        self.assertIn("no message", self.run_va("add", stdin=req(quotes=[{"text": "csv will choke", "ref": "aaaa1111#3"}]), ok=False))

    def test_a_damaged_journal_still_opens(self):
        self.start()
        j = self.project / "docs/visual-audit/journal.jsonl"
        with open(j, "a") as f:
            f.write('<<<<<<< HEAD\n{"t": "card", "ca')
        self.run_va("add", stdin=GOAL)
        self.assertIn("goal", self.cards())

    def test_two_writers_do_not_lose_cards(self):
        self.start()
        ps = [subprocess.Popen([sys.executable, str(SCRIPT), "--project", str(self.project), "ask", f"question {i}"], env=self.env, stdout=subprocess.PIPE, text=True) for i in range(8)]
        self.assertEqual(sorted(p.communicate()[0].strip() for p in ps), [f"q{i}" for i in range(1, 9)])

    def test_long_sessions_are_split_and_keep_what_the_user_said(self):
        with open(self.tmp / "sessions/long.jsonl", "w") as f:
            for i in range(60):
                f.write(json.dumps({"role": "user", "text": f"ask {i} " + "u" * 3000}) + "\n" + json.dumps({"role": "assistant", "text": "thinking " + "a" * 3000}) + "\n" + json.dumps({"role": "assistant", "text": "done"}) + "\n")
        self.start()
        files = sorted((self.tmp / "state").glob("*/transcripts/long-*.md"))
        self.assertGreater(len(files), 3)
        self.assertLess(max(len(p.read_text()) for p in files), 60000)
        text = "".join(p.read_text() for p in files)
        self.assertEqual(text.count("u" * 3000), 60)
        self.assertNotIn("a" * 400, text)

    def test_card_text_cannot_break_out_of_the_page(self):
        self.start()
        self.run_va("add", stdin={**GOAL, "title": "</script><script>alert(1)</script>"})
        html = (self.project / "docs/visual-audit/index.html").read_text()
        self.assertEqual(html.count("</script>"), 1)


class Questions(Base):
    def setUp(self):
        super().setUp()
        self.start()
        self.run_va("add", stdin=[GOAL, req()])

    def open(self):
        url = self.run_va("open", "--no-browser").strip()
        self.addCleanup(lambda: self.run_va("stop"))
        return url

    def post(self, url, body, **headers):
        r = urllib.request.Request(url.split("?")[0] + "ask", json.dumps(body).encode(), {"X-Audit-Key": url.split("key=")[1], **headers})
        return json.loads(urllib.request.urlopen(r, timeout=5).read())["id"]

    def test_a_question_wakes_the_session_and_the_answer_reaches_an_open_page(self):
        url = self.open()
        self.assertEqual(self.run_va("open", "--no-browser").strip(), url)
        stream = urllib.request.urlopen(url.replace("/?", "/events?"), timeout=10)

        def until(check):
            while True:
                line = stream.readline()
                if line.startswith(b"data:") and check(d := json.loads(line[5:])):
                    return d
        until(lambda d: d["live"]["session"] == "away")
        w = subprocess.Popen([sys.executable, str(SCRIPT), "--project", str(self.project), "wait"], env=self.env, stdout=subprocess.PIPE, text=True)
        until(lambda d: d["live"]["session"] == "listening")
        self.assertEqual(self.post(url, {"text": "why json?", "about": "export-json"}), "q1")
        woke = json.loads(w.communicate(timeout=5)[0])
        self.assertEqual((woke["questions"][0]["text"], woke["questions"][0]["about"]["id"]), ("why json?", "export-json"))
        until(lambda d: d["live"]["session"] == "working")
        self.run_va("progress", "q1", "Reading export.py")
        until(lambda d: d["questions"][0]["progress"] == ["Reading export.py"])
        t = time.time()
        self.run_va("answer", "q1", stdin={"title": "CSV breaks on newlines", "blocks": [{"text": "So JSON."}]})
        until(lambda d: d["questions"][0]["answer"])
        self.assertLess(time.time() - t, 2)
        stream.close()

    def test_questions_asked_with_nobody_listening_are_kept(self):
        self.run_va("ask", "first?")
        self.run_va("ask", "second?")
        self.assertEqual([q["id"] for q in json.loads(self.run_va("wait"))["questions"]], ["q1", "q2"])
        self.assertIn("still unanswered: q2", self.run_va("answer", "q1", stdin={"title": "Yes", "blocks": [{"text": "a"}]}))
        self.assertEqual([q["id"] for q in json.loads(self.run_va("wait"))["questions"]], ["q2"])

    def test_wait_gives_up_after_its_timeout(self):
        self.assertEqual(json.loads(self.run_va("wait", "--timeout", "0.5"))["questions"], [])

    def test_a_correction_on_the_page_can_be_quoted(self):
        self.run_va("ask", "no, i want yaml", "--about", "export-json")
        self.run_va("add", "--question", "q1", stdin=req(status="missing", gap="No YAML yet", title="Export as YAML", quotes=[{"text": "i want yaml", "ref": "q1"}]))
        self.assertEqual(self.cards()["export-json"]["quotes"][0]["who"], "user")

    def test_answers_are_checked_too(self):
        self.run_va("ask", "why?")
        for a, why in [({"title": "x", "blocks": []}, "needs blocks"), ({"title": "x", "blocks": [{"text": "y"}], "evidence": ["no.py"]}, "not a file"), ({"title": "x", "blocks": [{"text": "y"}], "cards": ["zz"]}, "cards")]:
            self.assertIn(why, self.run_va("answer", "q1", stdin=a, ok=False))

    def test_other_pages_cannot_read_or_ask(self):
        url = self.open()
        root = url.split("?")[0]
        for r in [root, root + "events?key=wrong", root + "events", urllib.request.Request(url, headers={"Host": "evil.example"}), urllib.request.Request(root + "ask", b'{"text": "x"}'), urllib.request.Request(root + "ask", b'{"text": "x"}', {"X-Audit-Key": "wrong"})]:
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(r, timeout=5)
            self.assertEqual(e.exception.code, 403)
            e.exception.close()
        for body in [{"text": ""}, {"text": "x" * 3000}, {"text": "x", "about": "nope"}, {}]:
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.post(url, body)
            self.assertEqual(e.exception.code, 400)
            e.exception.close()

    def test_only_images_on_the_page_are_served(self):
        url = self.open()
        (self.project / "shot.png").write_bytes(b"png")
        get = lambda p: urllib.request.urlopen(url.replace("/?", "/image?") + "&path=" + p, timeout=5).read()
        for p in ("shot.png", "export.py", "../sessions/aaaa1111.jsonl"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                get(p)
            e.exception.close()
        self.run_va("add", stdin=req(blocks=[{"image": {"path": "shot.png", "alt": "screen"}}]))
        self.assertEqual(get("shot.png"), b"png")


CHROME = next((c for c in [os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", shutil.which("google-chrome"), shutil.which("chromium")] if c and Path(c).exists()), None)


@unittest.skipUnless(CHROME, "needs Chrome; set CHROME to its path")
class Page(Base):
    case = "second-audit"

    def test_every_kind_of_card_and_block_is_drawn(self):
        """Opens the saved page from disk, as someone without the skill would."""
        self.start()
        q = {"quotes": [{"text": "make it json", "ref": "aaaa1111#3"}]}
        blocks = [{"text": "a `b` **c**\n\nd"}, {"steps": ["one", {"title": "two", "detail": "x"}]}, {"compare": [{"name": "A", "points": ["p"], "chosen": True}]}, {"table": {"head": ["a", "b"], "rows": [["x", 1]]}},
                  {"flow": {"nodes": [{"id": i, "label": i.upper()} for i in "abcd"], "edges": [{"from": "a", "to": "b", "label": "go"}, {"from": "b", "to": "c"}, {"from": "c", "to": "a"}, {"from": "a", "to": "c"}, {"from": "d", "to": "d"}]}},
                  {"bars": {"items": [{"label": "zero", "value": 0}]}}, {"code": {"text": "<b>"}}, {"example": {"input": "i", "output": "o"}}, {"svg": {"markup": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><circle r="4"/></svg>', "alt": "dot"}}]
        self.run_va("add", stdin=[
            {"id": "old", "type": "requirement", "title": "Old", "status": "changed", "replaced_by": "new-one", **q}, {"id": "new-one", "type": "requirement", "title": "<img src=x onerror=alert(1)>", "status": "unclear", "gap": "?", **q},
            {"id": "use", "type": "usecase", "title": "Use", "who": "me", "status": "planned", "steps": ["a"], "blocks": blocks, **q}, {"id": "ask-me", "type": "question", "title": "Which?", "options": ["A"]}])
        self.run_va("ask", "why?", "--about", "use")
        self.run_va("answer", "q1", stdin={"title": "Because", "blocks": blocks})
        r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={self.tmp}/chrome", "--virtual-time-budget=2000", "--dump-dom", (self.project / "docs/visual-audit/index.html").as_uri()], capture_output=True, text=True, timeout=90)
        main = r.stdout.split("<main", 1)[1].split("</main>")[0]
        for cid in ("export-json", "export-csv", "print-count", "old", "new-one", "skip-deleted", "stdlib-only", "use", "ask-me", "q1"):
            self.assertIn(f'id="{cid}"', main)
        for bad in ("[object", "could not be drawn", "undefined", "NaN", "<img src=\"x\""):
            self.assertNotIn(bad, main)
        self.assertEqual((main.count('class="flow"'), main.count('class="drawn"')), (3, 2))


class Sessions(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)

    def parse(self, parse, rows):
        p = self.tmp / "s.jsonl"
        p.write_text("\n".join(json.dumps(r) if isinstance(r, dict) else r for r in rows))
        return [(m["role"], m["text"]) for m in S.messages(parse, p)]

    def test_claude(self):
        user = lambda c, **k: {"type": "user", "timestamp": "2026-12-01T00:00:00Z", "message": {"content": c}, **k}
        asst = lambda *b: {"type": "assistant", "message": {"content": list(b)}}
        q = {"question": "Which?", "options": [{"label": "A", "description": "first"}]}
        got = self.parse(S.parse_claude, [
            user("build it <system-reminder>hidden</system-reminder>"), user("meta", isMeta=True), user("sub", isSidechain=True), user("program", promptSource="sdk"),
            user("notice", origin={"kind": "task-notification"}), user("recap", isCompactSummary=True), "not json",
            user("<command-message>x</command-message>\n<command-name>/x</command-name>\n<command-args>do the thing</command-args>"), user("<local-command-stdout>out</local-command-stdout>"),
            asst({"type": "text", "text": "ok"}, {"type": "tool_use", "id": "t1", "name": "AskUserQuestion", "input": {"questions": [q]}}),
            user([{"type": "tool_result", "tool_use_id": "t1", "content": "x"}], toolUseResult={"questions": [q], "answers": {"Which?": "A"}}),
            asst({"type": "tool_use", "id": "t2", "name": "ExitPlanMode", "input": {"plan": "1. go"}}),
            user([{"type": "tool_result", "tool_use_id": "t2", "is_error": True, "content": "too big"}]),
            user([{"type": "tool_result", "tool_use_id": "t9", "content": "file contents"}]),
            {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "and hurry"}}])
        self.assertEqual(got, [("user", "build it"), ("user", "do the thing"), ("assistant", "ok"), ("assistant", "(question with options) Which?\nOptions: A: first"), ("user", "(picked) A"),
                               ("assistant", "(plan shown to the user)\n1. go"), ("user", "(rejected the plan) too big"), ("user", "and hurry")])

    def test_codex_and_grok(self):
        m = lambda role, t: {"type": "response_item", "payload": {"type": "message", "role": role, "content": [{"type": "input_text", "text": t}]}}
        self.assertEqual(self.parse(S.parse_codex, [m("user", "<environment_context>x"), m("user", "hi"), m("assistant", "yo"), m("developer", "no")]), [("user", "hi"), ("assistant", "yo")])
        g = lambda role, t: {"role": role, "message": {"content": [{"type": "text", "text": t}]}}
        self.assertEqual(self.parse(S.parse_grok, [g("user", "ctx <user_query>\nhi\n</user_query>"), g("assistant", "yo")]), [("user", "hi"), ("assistant", "yo")])

    def test_finds_worktrees_and_subfolders_and_names_other_folders(self):
        root = self.tmp.resolve()
        project, tree, claude = root / "app", root / "trees/fix", root / "claude"
        (project / "sub").mkdir(parents=True)
        g = lambda *a: subprocess.run(["git", "-C", str(project), "-c", "user.name=x", "-c", "user.email=x@example.com", "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)
        g("init", "-q"), g("commit", "-q", "--allow-empty", "-m", "x"), g("worktree", "add", "-q", str(tree)), g("remote", "add", "origin", "git@github.com:me/app.git")

        def session(name, cwd, text):
            p = claude / "projects" / S.re.sub(r"[^A-Za-z0-9]", "-", str(cwd)) / f"{name}.jsonl"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"type": "user", "cwd": str(cwd), "message": {"content": text}}) + "\n")
        session("own", project, "a"), session("sub", project / "sub", "b"), session("tree", tree, "c")
        session("sibling", root / "app-sub", "not this project"), session("other", root / "other", "work on me/app. " * 12), session("private", root / "other", "my diary")
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(claude), "CODEX_HOME": str(root / "none"), "CLAUDE_CODE_SESSION_ID": "", "AGENT_TRANSCRIPTS": ""}):
            found, used = S.find(project)
            self.assertEqual({s["id"] for s in found}, {"own", "sub", "tree"})
            self.assertEqual(S.elsewhere(project, used), ([{"folder": str(root / "other"), "sessions": 1}], True))
            self.assertEqual(S.elsewhere(project, used, seconds=-1), ([], False))
            self.assertEqual({s["id"] for s in S.find(project, [root / "other"])[0]}, {"own", "sub", "tree", "other"})

    def test_mentions_are_whole_names_also_across_pieces(self):
        p = self.tmp / "big"
        p.write_bytes(b"x" * 7_999_995 + b" me/app, me/apple me/app-two some/me/appendix" + b" me/app.")
        self.assertTrue(S.mentions(p, ["me/app"], 2))
        self.assertFalse(S.mentions(p, ["me/app"], 3))

    def test_runs_by_reviewers_and_miners_are_not_the_users_sessions(self):
        for t in ("You are the intent miner. Judge", "Read /x/state/visual-audit/p-1/miner.md and do what it says."):
            self.assertEqual(self.parse(S.parse_plain, [{"role": "user", "text": t}]), [])

    def test_session_ids_stay_apart(self):
        a, b = "rollout-2026-12-01-019af3c2-1111-7abc-8def-0123456789ab", "rollout-2026-12-01-019af3c2-2222-7abc-8def-ba9876543210"
        self.assertNotEqual(S.short_id(a), S.short_id(b))
        self.assertEqual(S.short_id("73787598-8598-436e-9449-5f041095012e"), "73787598")


class Evals(unittest.TestCase):
    def test_every_case_is_sound(self):
        for name, c in ev.load_cases().items():
            with self.subTest(name):
                self.assertTrue(c["about"] and (c.get("expect") or c.get("ask")))
                self.assertTrue(list((c["dir"] / "sessions").glob("*.jsonl")))
                for r in c.get("expect", []) + c.get("absent", []):
                    ev.re.compile(r.get("match", ""))
                    self.assertLessEqual(set(r.get("type", "goal").split("|")), set(va.FIELDS))

    def test_the_grader_tells_good_from_bad(self):
        case = ev.load_cases()["second-audit"]
        old = (CASES / "second-audit/project/docs/visual-audit/journal.jsonl").read_text()
        bad = {k for k, v in ev.grade(case, old).items() if v}
        self.assertEqual(bad, {"audits", "count-now-met", "skip-reversed", "include-deleted-half-built"})
        line = lambda **k: json.dumps({"at": "2026-11-17T10:00:00+00:00", **k}) + "\n"
        cards = va.current(va.fold([json.loads(x) for x in old.splitlines()]))
        new = old + line(t="start", sessions=[]) + line(t="card", card={**cards["print-count"], "status": "met"}) + line(t="card", card={**cards["skip-deleted"], "status": "reversed"}) + line(
            t="card", card={"id": "keep", "type": "requirement", "title": "Keep deleted notes, marked", "status": "partial"}) + line(t="finish", summary="ok")
        self.assertFalse([v for v in ev.grade(case, new).values() if v])
        self.assertTrue(ev.grade(case, new, unchanged=False)["project untouched"])
        dup = new + line(t="card", card={**cards["print-count"], "id": "again"})
        self.assertTrue(ev.grade(case, dup)["no count-twice"])

    def test_questions_are_graded(self):
        case = ev.load_cases()["questions"]
        old = (CASES / "questions/project/docs/visual-audit/journal.jsonl").read_text()
        self.assertEqual(ev.grade(case, old)["q1 answered"], "no answer")
        line = lambda **k: json.dumps({"at": "2026-11-17T10:00:00+00:00", **k}) + "\n"
        g = ev.grade(case, old + line(t="ask", id="q1", text="?") + line(t="answer", q="q1", title="cron writes json", blocks=[{"text": "x"}]))
        self.assertEqual((g["q1 is right"], g["q1 has a picture"]), (None, "only text"))


if __name__ == "__main__":
    unittest.main()
