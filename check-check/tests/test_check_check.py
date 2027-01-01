"""Run with: python3 -m unittest discover -s tests   (no real CLI is started)"""
import json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/check_check.py"
FAKE_SR = r'''#!/usr/bin/env python3
import json, os, sys, subprocess, time
a = sys.argv[1:]
root = os.environ["FAKE_ROOT"]
if a[0] == "status":
    w = lambda n: [{"name": "7d", "used_percent": n}]
    print(json.dumps([{"provider": "codex", "account": "full", "available": True, "windows": w(1)},
                      {"provider": "codex", "account": "dead", "available": False, "windows": w(100)},
                      {"provider": "codex", "account": "good", "available": True, "windows": w(40)},
                      {"provider": "claude", "account": "c", "available": True, "windows": w(5)},
                      {"provider": "grok", "account": "x", "available": True, "windows": w(3)},
                      {"provider": "antigravity", "account": "g", "available": True, "windows": []}])); sys.exit()
with open(root + "/calls", "a") as f: f.write(json.dumps({"argv": a, "sid": os.environ.get("CLAUDE_CODE_SESSION_ID")}) + "\n")
ok = 'Notes {not json} then\n```json\n' + json.dumps({"summary": "PELICAN", "findings": [
    {"severity": "minor", "title": "small"}, {"severity": "Critical", "title": "big"}]}) + '\n```\n'
if a[0] == "codex":
    if "--sr-account=full" in a:
        print("ERROR: You've hit your usage limit."); sys.exit(1)
    open(a[a.index("-o") + 1], "w").write(ok)
elif a[0] == "claude":
    mode = os.environ.get("FAKE_CLAUDE", "ok")
    if mode == "hang": time.sleep(60)
    if mode == "late": print(ok, flush=True); time.sleep(60)
    if mode == "cut": print('{"summary": "example", "findings": []}\nReal answer: {"summary": "x", "findings": [{"tit')
    if mode == "crash": print(ok); sys.exit(3)
    if mode == "login":
        subprocess.run(["open", "https://example.com/login"]); print("Please sign in"); sys.exit(1)
    if mode == "edit": open(root + "/project/oops.txt", "w").write("x")
    if mode != "cut": print("I looked and it is fine" if mode == "prose" else ok)
elif a[0] == "grok" and len(open(root + "/calls").readlines()) <= int(os.environ.get("FAKE_GROK_FAILS", 0)):
    sys.exit("Couldn't create session: Grok's background service exited during startup (exit status: 1)")
else:
    mode = os.environ.get("FAKE_GEMINI", "ok")
    if mode == "deaf": print(json.dumps({"summary": "s", "findings": [], "not_checked": ["talk.wav: cannot play audio"]}))
    elif mode == "bare": print('{"findings": []}')
    else: print(json.dumps({"summary": "PELICAN", "verdict": "close", "findings": [],
                            "asks": [{"ask": "build a parrot", "status": "met", "evidence": "x"}]}))
'''


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "bin").mkdir()
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / "plan.md").write_text("# plan\n")
        sr = self.root / "bin/sr"
        sr.write_text(FAKE_SR)
        sr.chmod(0o755)
        self.sessions = self.root / "claude/projects/p"
        self.sessions.mkdir(parents=True)
        self.env = {"PATH": f"{self.root}/bin:{os.environ['PATH']}", "HOME": str(self.root), "FAKE_ROOT": str(self.root),
                    "CHECK_CHECK_CONFIG": f"{self.root}/cfg/config.json", "CHECK_CHECK_STATE": f"{self.root}/state",
                    "CLAUDE_CONFIG_DIR": f"{self.root}/claude", "CLAUDE_CODE_SESSION_ID": "now"}
        self.log([{"type": "user", "origin": {"kind": "human"}, "message": {"content": "build a parrot"}}])

    def log(self, events, name="now"):
        (self.sessions / f"{name}.jsonl").write_text("\n".join(map(json.dumps, events)))

    def cc(self, *args, stdin="", **env):
        return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, text=True,
                              cwd=self.project, env={**self.env, **env}, timeout=50)

    def configure(self, reviewers, checks, **host):
        r = self.cc("save-config", stdin=json.dumps({"reviewers": reviewers, "hosts": {"claude": {"checks": checks, **host}}}))
        self.assertEqual(r.returncode, 0, r.stderr)

    def results(self):
        run = max((self.root / "state/runs").iterdir(), key=lambda p: p.stat().st_mtime_ns)
        return run, {p.stem: json.loads(p.read_text()) for p in (run / "results").glob("*.json")}

    def calls(self):
        return [json.loads(l) for l in (self.root / "calls").read_text().splitlines()]


class Setup(Case):
    def test_first_run_is_reported_and_blocks_run(self):
        self.assertEqual(json.loads(self.cc("probe").stdout)["config_state"], "missing")
        r = self.cc("run", "--check", "plan", "--target", "plan.md")
        self.assertIn("First run", r.stderr)
        self.assertFalse((self.root / "calls").exists())

    def test_bare_clis_are_never_suggested_when_sr_is_installed(self):
        for exe in ("claude", "codex", "agy", "grok"):
            (self.root / "bin" / exe).write_text("#!/bin/sh\nexit 1\n")
            (self.root / "bin" / exe).chmod(0o755)
        (self.root / "bin/sr").write_text("#!/bin/sh\nexit 1\n")
        out = json.loads(self.cc("probe").stdout)
        self.assertEqual({r["via"] for r in out["reviewers"]}, {"sr"})
        self.assertIn("grok", [r["provider"] for r in out["reviewers"]])
        self.assertNotIn("grok", out["other_tools"])
        self.assertIn("do not switch", out["sr_error"])

    def test_second_host_keeps_the_first(self):
        self.configure({"codex": {"provider": "codex"}}, {"plan": ["codex"]})
        self.assertEqual(json.loads(self.cc("probe", CLAUDE_CODE_SESSION_ID="", CODEX_THREAD_ID="x").stdout)["config_state"],
                         "host_not_configured")
        self.cc("save-config", stdin='{"hosts": {"codex": {"checks": {}, "intent": "codex"}}}')
        self.assertEqual(set(json.loads((self.root / "cfg/config.json").read_text())["hosts"]), {"claude", "codex"})

    def test_bad_configuration_is_not_saved(self):
        r = self.cc("save-config", stdin='{"reviewers": {"x": {"provider": "nope"}}, "hosts": {"claude": {"checks": {"plan": ["y"]}}}}')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no reviewer 'y'", r.stderr)
        self.assertFalse((self.root / "cfg/config.json").exists())

    def test_saving_one_setting_keeps_the_rest(self):
        self.configure({"codex": {"provider": "codex", "model": "m"}}, {"plan": ["codex"], "code": ["codex"]}, intent="codex")
        r = self.cc("save-config", stdin='{"reviewers": {"codex": {"model": null}}, "hosts": {"claude": {"fix": "never", "checks": {"code": null}}}}')
        self.assertEqual(r.returncode, 0, r.stderr)
        cfg = json.loads((self.root / "cfg/config.json").read_text())
        self.assertEqual(cfg["hosts"]["claude"], {"checks": {"plan": ["codex"]}, "intent": "codex", "fix": "never"})
        self.assertEqual(cfg["reviewers"], {"codex": {"provider": "codex"}})

    def test_damaged_configuration_is_not_overwritten(self):
        self.configure({"codex": {"provider": "codex"}}, {"plan": ["codex"]})
        cfg = self.root / "cfg/config.json"
        cfg.write_text('{"reviewers": {')
        for args in (["probe"], ["save-config"]):
            self.assertIn("cannot read", self.cc(*args, stdin='{"reviewers": {"c": {"provider": "claude"}}, "hosts": {"claude": {}}}').stderr)
        self.assertEqual(cfg.read_text(), '{"reviewers": {')

    def test_provider_and_command_together_are_rejected(self):
        self.configure({"x": {"command": ["true"]}}, {"plan": ["x"]})
        self.assertIn("both provider and command", self.cc("save-config", stdin='{"reviewers": {"x": {"provider": "codex"}}}').stderr)

    def test_wrong_types_are_rejected(self):
        for rev, host in (({"provider": "codex", "timeout": "900"}, {}), ({"command": [1]}, {}),
                          ({"provider": "codex"}, {"checks": {"plan": "x"}}), ({"provider": "codex"}, {"history": "3"})):
            r = self.cc("save-config", stdin=json.dumps({"reviewers": {"x": rev}, "hosts": {"claude": host}}))
            self.assertIn("not saved", r.stderr, (rev, host))

    def test_smoke(self):
        self.configure({"codex": {"provider": "codex"}, "gemini": {"provider": "antigravity"}}, {"plan": ["codex"]})
        r = self.cc("smoke")
        self.assertEqual((r.returncode, "all reviewers work" in r.stdout), (0, True), r.stdout + r.stderr)


class Run(Case):
    def test_reviews_in_parallel_with_intent_and_quota_fallback(self):
        self.configure({"codex": {"provider": "codex"}, "gemini": {"provider": "antigravity"}, "claude": {"provider": "claude"}},
                       {"plan": ["codex", "claude"]}, intent="gemini")
        r = self.cc("run", "--check", "plan", "--target", "plan.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        run, res = self.results()
        self.assertEqual(set(res), {"plan.codex", "plan.claude", "intent.gemini"})
        self.assertEqual([(a["account"], a["status"]) for a in res["plan.codex"]["attempts"]], [("full", "quota"), ("good", "ok")])
        self.assertEqual([f["severity"] for f in res["plan.codex"]["findings"]], ["critical", "minor"])
        self.assertIn("build a parrot", (run / "session/session.md").read_text())
        self.assertNotIn("session.md", json.dumps(argv_of := [c["argv"] for c in self.calls() if c["argv"][0] != "antigravity"]))
        self.assertFalse([a for v in argv_of for a in v if a in (str(run), f"{run}/session")])
        self.assertNotIn("session.md", (run / "prompts/plan.codex.md").read_text())
        self.assertIn(f"REPORT {run}/report.md", r.stdout)
        argv = {c["argv"][0]: c["argv"] for c in self.calls()}
        self.assertIn("read-only", argv["codex"])
        self.assertEqual(argv["claude"][argv["claude"].index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(argv["antigravity"][argv["antigravity"].index("--mode") + 1], "plan")
        self.assertIn("command(*)", argv["antigravity"][argv["antigravity"].index("--settings") + 1])
        self.assertIn("plan.md", (run / "input/files.txt").read_text())
        self.assertEqual({c["sid"] for c in self.calls()}, {None})

    def test_grok_is_read_only(self):
        self.configure({"grok": {"provider": "grok", "model": "m", "effort": "high"}}, {"plan": ["grok"]})
        r = self.cc("run", "--check", "plan", "--target", "plan.md")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        argv = next(c["argv"] for c in self.calls() if c["argv"][0] == "grok")
        after = lambda flag: [argv[i + 1] for i, a in enumerate(argv) if a == flag]
        self.assertEqual((after("--sandbox"), after("--permission-mode")), (["read-only"], ["dontAsk"]))
        self.assertEqual(after("--tools"), ["read_file,grep,list_dir"])
        self.assertLessEqual({"Bash", "Edit", "Write", "WebFetch", "MCPTool"}, set(after("--deny")))
        self.assertEqual((after("--model"), after("--effort"), argv[1]), (["m"], ["high"], "--sr-account=x"))
        self.assertIn("Review a plan", Path(after("--prompt-file")[0]).read_text())

    def test_grok_that_did_not_start_is_tried_again(self):
        self.configure({"grok": {"provider": "grok"}}, {"plan": ["grok"]})
        run = lambda n: self.cc("run", "--check", "plan", "--target", "plan.md", FAKE_GROK_FAILS=n).returncode
        self.assertEqual((run("2"), len(self.calls())), (0, 3))
        (self.root / "calls").unlink()
        self.assertEqual((run("99"), len(self.calls())), (1, 4))
        self.assertEqual(self.results()[1]["plan.grok"]["status"], "error")

    def test_grok_as_host(self):
        env = {"CLAUDE_CODE_SESSION_ID": "", "GROK_AGENT": "1"}
        self.assertEqual(json.loads(self.cc("probe", **env).stdout)["host"], "grok")

    def claude_run(self, mode, **reviewer):
        self.configure({"claude": {"provider": "claude", **reviewer}}, {"plan": ["claude"]})
        r = self.cc("run", "--check", "plan", "--target", "plan.md", FAKE_CLAUDE=mode)
        run, res = self.results()
        return r, run, res["plan.claude"], (run / "report.md").read_text()

    def test_signed_out_cli_cannot_open_a_browser(self):
        r, run, res, report = self.claude_run("login")
        self.assertEqual((r.returncode, res["status"]), (1, "auth"))
        self.assertTrue((run / "browser-blocked.log").exists())
        self.assertIn("Please sign in", report)

    def test_timeout_is_not_a_pass(self):
        start = time.time()
        _, _, res, report = self.claude_run("hang", timeout=1)
        self.assertEqual(res["status"], "timeout")
        self.assertLess(time.time() - start, 20)
        self.assertIn("not approval", report)

    def test_prose_without_json_is_unparseable(self):
        self.assertEqual(self.claude_run("prose")[2]["status"], "unparseable")

    def test_answer_cut_short_after_an_example_is_not_a_clean_review(self):
        self.assertEqual(self.claude_run("cut")[2]["status"], "unparseable")

    def test_only_also_limits_the_intent_miner(self):
        self.configure({"codex": {"provider": "codex"}, "gemini": {"provider": "antigravity"}}, {"plan": ["gemini"]}, intent="gemini")
        self.cc("run", "--check", "plan", "--target", "plan.md", "--only", "codex")
        run, res = self.results()
        self.assertEqual(set(res), {"plan.codex"})
        self.assertIn("leaves out the intent miner", (run / "report.md").read_text())

    def test_check_name_cannot_be_a_path(self):
        self.configure({"codex": {"provider": "codex"}}, {"plan": ["codex"]})
        (self.root / "evil.md").write_text("x")
        r = self.cc("run", "--check", str(self.root / "evil"), "--only", "codex", "--target", "plan.md")
        self.assertIn("unknown check", r.stderr)
        self.assertFalse((self.root / "evil.codex.md").exists())

    def test_audit_alone_with_intent_file_is_redacted(self):
        self.configure({"gemini": {"provider": "antigravity"}}, {}, intent="gemini")
        (self.root / "asks.md").write_text("use sk-abcdefghijklmnopqrstu please")
        r = self.cc("run", "--intent-file", str(self.root / "asks.md"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.results()[0] / "session/session.md").read_text(), "use [redacted] please")

    def test_results_from_a_failed_run_are_kept_but_not_a_pass(self):
        for mode in ("crash", "late"):
            with self.subTest(mode):
                r, _, res, report = self.claude_run(mode, timeout=2)
                self.assertEqual((r.returncode, res["status"]), (1, "incomplete"))
                self.assertIn("critical: big", report)
                self.assertIn("not approval", report)

    def test_intent_audit_must_cover_the_requests(self):
        self.configure({"gemini": {"provider": "antigravity"}}, {}, intent="gemini")
        self.cc("run", "--target", "plan.md", FAKE_GEMINI="bare")
        self.assertEqual(self.results()[1]["intent.gemini"]["status"], "unparseable")

    def test_missing_intent_miner_is_reported(self):
        self.assertIn("No intent audit", self.claude_run("ok")[3])

    def test_git_failure_stops_the_run(self):
        self.configure({"codex": {"provider": "codex"}}, {"code": ["codex"]})
        subprocess.run(["git", "init", "-q"], cwd=self.project, check=True)
        (self.project / ".git/index").write_text("broken")
        r = self.cc("run", "--check", "code")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("git", r.stderr)
        self.assertFalse((self.root / "calls").exists())

    def test_reviewer_edits_are_reported(self):
        self.assertIn("oops.txt", self.claude_run("edit")[3])

    def test_no_reviews_inside_a_review(self):
        self.configure({"claude": {"provider": "claude"}}, {"plan": ["claude"]})
        self.assertIn("already inside", self.cc("run", "--check", "plan", CHECK_CHECK_ACTIVE="1").stderr)

    def test_diff_includes_new_files_and_custom_check(self):
        self.configure({"codex": {"provider": "codex"}}, {"code": ["codex"]})
        for c in (["init", "-q"], ["add", "plan.md"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
            subprocess.run(["git", *c], cwd=self.project, check=True)
        self.assertIn("nothing to review", self.cc("run", "--check", "code").stderr)
        (self.project / "plan.md").write_text("# changed\n")
        (self.project / "new file.txt").write_text("brand new\n")
        (self.root / "cfg/prompts").mkdir()
        (self.root / "cfg/prompts/tone.md").write_text("Check the tone")
        r = self.cc("run", "--check", "code", "--check", "tone", "--only", "codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        run, res = self.results()
        diff = (run / "input/changes.diff").read_text()
        self.assertIn("+# changed", diff)
        self.assertIn("+brand new", diff)
        self.assertEqual(set(res), {"code.codex", "tone.codex"})

    def test_data_and_media_come_with_facts(self):
        self.configure({"codex": {"provider": "codex"}}, {"data": ["codex"], "code": ["codex"], "media": ["codex"]})
        (self.project / "d").mkdir()
        (self.project / "d/a.csv").write_text("id,n\n1,5\n1,6\n")
        self.cc("run", "--check", "data", "--target", "d")
        run, _ = self.results()
        self.assertIn("2 rows, 2 columns", (run / "input/0-a.csv.facts.md").read_text())
        self.assertIn("0-a.csv.facts.md", (run / "prompts/data.codex.md").read_text())
        self.cc("run", "--check", "code", "--target", "d")
        self.assertFalse(list((self.results()[0] / "input").glob("*.facts.md")))
        (self.project / "talk.mp3").write_bytes(b"not really audio")
        r = self.cc("run", "--check", "media", "--target", "talk.mp3")
        self.assertIn("None of these reviewers can listen", r.stdout)
        self.assertIn("None of these reviewers can listen", (self.results()[0] / "report.md").read_text())

    def test_what_was_not_checked_is_reported(self):
        self.configure({"gemini": {"provider": "antigravity"}}, {"media": ["gemini"]})
        self.cc("run", "--check", "media", "--target", "plan.md", FAKE_GEMINI="deaf")
        self.assertIn("Not checked: talk.wav: cannot play audio", (self.results()[0] / "report.md").read_text())

    def test_custom_command(self):
        self.configure({"x": {"command": ["sh", "-c", "grep -q 'Review a plan' {prompt_file} && echo '{\"summary\": \"s\", \"findings\": []}'"]}},
                       {"plan": ["x"]})
        self.assertEqual(self.cc("run", "--check", "plan", "--target", "plan.md").returncode, 0)


class Session(Case):
    def test_claude_transcript(self):
        self.log([
            {"type": "user", "message": {"content": "first ask <system-reminder>hidden</system-reminder>key sk-abcdefghijklmnopqrstu"}},
            {"type": "user", "isMeta": True, "message": {"content": "skill text"}},
            {"type": "user", "origin": {"kind": "task-notification"}, "message": {"content": "robot"}},
            {"type": "attachment", "attachment": {"type": "queued_command", "origin": {"kind": "human"}, "prompt": "mid-turn ask"}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "q", "name": "AskUserQuestion", "input": {}},
                                                          {"type": "text", "text": "long " * 1000}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "q", "content": "use blue"},
                                                     {"type": "tool_result", "tool_use_id": "z", "content": "noise"}]}}])
        self.log([{"type": "user", "message": {"content": "older wish"}}], "before")
        out = self.cc("session").stdout
        for want in ("first ask", "mid-turn ask", "use blue", "older wish", "[redacted]", "[…]"):
            self.assertIn(want, out)
        for bad in ("hidden", "skill text", "robot", "noise", "sk-abc"):
            self.assertNotIn(bad, out)

    def test_codex_transcript(self):
        d = self.root / "codex/sessions/2026/01/01"
        d.mkdir(parents=True)
        msg = lambda role, t: {"type": "response_item", "payload": {"type": "message", "role": role, "content": [{"type": "input_text", "text": t}]}}
        write = lambda n, meta, *e: (d / f"rollout-{n}.jsonl").write_text("\n".join(map(json.dumps, [{"type": "session_meta", "payload": meta}, *e])))
        here = {"cwd": str(self.project)}
        write("abc", here, msg("user", "<environment_context>x</environment_context>"), msg("user", "codex ask"), msg("user", "<html> fix this page"), msg("assistant", "ok"))
        write("old", here, msg("user", "earlier ask"))
        write("sub", {**here, "source": "exec"}, msg("user", "headless prompt"))
        write("far", {"cwd": "/elsewhere"}, msg("user", "other project"))
        out = self.cc("session", CLAUDE_CODE_SESSION_ID="", CODEX_HOME=f"{self.root}/codex", CODEX_THREAD_ID="abc").stdout
        self.assertIn("codex ask", out)
        self.assertIn("<html> fix this page", out)
        self.assertIn("earlier ask", out)
        for bad in ("environment_context", "headless prompt", "other project"):
            self.assertNotIn(bad, out)

    def test_grok_transcript(self):
        logs = self.root / "transcripts"
        def log(name, *turns):
            (logs / name).mkdir(parents=True)
            (logs / name / f"{name}.jsonl").write_text("\n".join(json.dumps(
                {"role": r, "message": {"content": [{"type": "text", "text": t}]}}) for r, t in turns))
        ask = lambda t: f"<timestamp>Thursday</timestamp>\n<user_query>\n{t}\n</user_query>"
        log("now", ("user", ask("build a parrot")), ("assistant", "Done"), ("user", "<system_reminder>be brief</system_reminder>"))
        log("old", ("user", ask("use metric units")))
        log("review", ("user", ask(f"Review this. Files: {self.root}/state/runs/1/input")))
        out = self.cc("session", "--host", "grok", AGENT_TRANSCRIPTS=str(logs), GROK_SESSION_ID="now").stdout
        self.assertIn("## USER #1\nbuild a parrot\n", out)
        self.assertIn("- use metric units", out)
        for noise in ("Thursday", "user_query", "Review this", "be brief"):
            self.assertNotIn(noise, out)

    def test_missing_transcript_asks_for_a_file(self):
        self.configure({"codex": {"provider": "codex"}}, {"plan": ["codex"]}, intent="codex")
        r = self.cc("run", "--check", "plan", "--target", "plan.md", CLAUDE_CODE_SESSION_ID="gone")
        self.assertIn("--intent-file", r.stderr)


if __name__ == "__main__":
    unittest.main()
