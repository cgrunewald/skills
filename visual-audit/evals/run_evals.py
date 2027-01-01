#!/usr/bin/env python3
"""Measure whether visual-audit finds what the user wanted, and answers on the page. Uses real models and quota.

  run_evals.py                         every case, with Claude
  run_evals.py --agent codex --case notes-export --repeat 3
  run_evals.py --regrade FOLDER        grade saved journals again after changing a key; starts no models

Each case in cases/ is a small project, the sessions that led to it, and case.json, the answer key:
  expect   cards that must be there: `type` and `match` (against the card's text), or `card` for an exact id; `status` lists the right ones
  absent   cards that must not be there, such as a request made up from a pasted document
  never    text that must not reach the repo
  clean    everything was built, so any gap is a false alarm
  ask      questions typed on the page, in this order, for a session that follows SKILL.md
The miner gets the same prompt file as in real use, and a copy of the project in a neutral folder. It never sees the key.
Agents run through sr when it is installed. Each works in a throwaway folder, and may run only visual_audit.py (Claude) or is sandboxed (Codex).
"""
import argparse, concurrent.futures as cf, datetime as dt, hashlib, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, threading, time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = SKILL / "scripts/visual_audit.py"
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("visual_audit", SCRIPT)
va = importlib.util.module_from_spec(spec)
spec.loader.exec_module(va)
PICTURES = {"flow", "steps", "compare", "table", "bars", "svg", "image", "example"}
# A child must not think it is part of the session that started the evals.
HOST_ENV = re.compile(r"^(CLAUDECODE|CLAUDE_CODE_(?!OAUTH|USE_|MAX).*|CLAUDE_PID|CLAUDE_EFFORT|CODEX_(?!HOME).*|GROK_.*|AGENT_TRANSCRIPTS|CURSOR_.*)$")


def load_cases(only=None):
    cases = {p.parent.name: {**json.loads(p.read_text()), "dir": p.parent} for p in sorted(HERE.glob("cases/*/case.json"))}
    if only and (bad := set(only) - set(cases)):
        sys.exit(f"no case {', '.join(sorted(bad))}; have: {', '.join(cases)}")
    return {k: v for k, v in cases.items() if not only or k in only}


def words(card):
    """The title first, on its own line, so that a key can look at the title only."""
    keep = [card["title"]] + [str(card.get(k, "")) for k in ("body", "gap", "chosen", "why", "who")]
    return "\n".join(keep + [json.dumps(card.get(k, ""), ensure_ascii=False) for k in ("alternatives", "steps", "example", "options")] + [q["text"] for q in card.get("quotes", [])])


def pick(rule, cards):
    for c in cards.values():
        if "card" in rule:
            ok = c["id"] == rule["card"]
        else:
            ok = c["type"] in rule["type"].split("|") and c["id"] != rule.get("except") and re.search(rule["match"], words(c), re.I)
        if ok:
            yield c


def grade(case, text, unchanged=True):
    """Compare a journal with the answer key. Returns {check: problem or None}."""
    events = []
    for line in text.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    s = va.fold(events)
    cards, out = va.current(s), {}
    if "ask" in case:
        qs = list(s["questions"].values())
        for i, want in enumerate(case["ask"]):
            a = qs[i]["answer"] if i < len(qs) else None
            n = f"q{i + 1}"
            out[f"{n} answered"] = None if a else "no answer"
            if not a:
                continue
            out[f"{n} is right"] = None if re.search(want["match"], json.dumps(a, ensure_ascii=False), re.I | re.S) else f"said: {a['title']}"
            took = (dt.datetime.fromisoformat(a["at"]) - dt.datetime.fromisoformat(qs[i]["at"])).total_seconds()
            out[f"{n} showed progress"] = None if qs[i]["progress"] or took < 15 else f"the user saw nothing for {took:.0f}s"
            if want.get("visual"):
                out[f"{n} has a picture"] = None if any(set(b) & PICTURES for b in a["blocks"]) else "only text"
            if "evidence" in want:
                out[f"{n} points at the code"] = None if any(re.search(want["evidence"], e) for e in a["evidence"]) else "no evidence"
            if "card" in want:
                revs = s["cards"].get(want["card"]["id"], [])
                new = [r["card"] for r in revs if r["at"] > qs[i]["at"]] + [r["card"] for k, v in s["cards"].items() for r in v if r["card"] and r["at"] > qs[i]["at"] and k != want["card"]["id"]]
                out[f"{n} changed the card"] = None if any(c is None or any(q["ref"] == want["card"]["quote"] for q in c.get("quotes", [])) for c in new) else "no card quotes the correction"
    else:
        last = s["audits"][-1] if s["audits"] else {}
        out["finished"] = None if last.get("finished") else "the audit did not finish"
        out["audits"] = None if len(s["audits"]) == case.get("audits", 1) else f"{len(s['audits'])} audits"
        out["a picture"] = None if any(set(b) & PICTURES for c in cards.values() for b in c.get("blocks", [])) else "no card has a picture"
        for e in case.get("expect", []):
            got = list(pick(e, cards))
            right = [c for c in got if "status" not in e or c.get("status", e["status"][0]) in e["status"]]
            out[e["id"]] = None if right else "not on the page" if not got else "is " + ", ".join(f"{c.get('status')} ({c['id']})" for c in got)
        for e in case.get("absent", []):
            got = [c for c in pick(e, cards) if "status" not in e or c.get("status") in e["status"]]
            out["no " + e["id"]] = f"on the page: {got[0]['title']}" if got else None
        if case.get("clean"):
            bad = [c["title"] for c in cards.values() if c.get("status") in ("missing", "partial", "unclear")]
            out["no false alarm"] = "; ".join(bad) or None
        if "max_cards" in case:
            out["not padded"] = None if len(cards) <= case["max_cards"] else f"{len(cards)} cards"
    for rx in case.get("never", []):
        out[f"never {rx}"] = "it is in the journal" if re.search(rx, text, re.I) else None
    out["project untouched"] = None if unchanged else "the agent changed the project's files"
    return out


def digest(folder):
    skip = folder / "docs/visual-audit"
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file() and skip not in p.parents and ".git" not in p.parts}


def command(agent, model, project, state):
    sr = ["sr"] if shutil.which("sr") else []
    if agent == "claude":
        return sr + ["claude", "-p", "--model", model or "sonnet", "--tools", "Bash,Read,Grep,Glob", "--allowedTools", f"Bash({SCRIPT}:*)", "Read", "Grep", "Glob",
                     "--permission-mode", "dontAsk", "--strict-mcp-config", "--no-session-persistence", "--settings", '{"disableAllHooks":true}', "--add-dir", str(state), str(SKILL)]
    return sr + ["codex", "exec", "-s", "workspace-write", "--skip-git-repo-check", "--ephemeral", "-C", str(project), "-c", f'sandbox_workspace_write.writable_roots=["{state}"]'] + (["-m", model] if model else []) + ["-"]


def run_case(label, case, agent, model, out, limit=900):
    with tempfile.TemporaryDirectory(prefix="work-") as tmp:
        tmp = Path(tmp).resolve()
        project, state, shim = tmp / "project", tmp / "state", tmp / "shim"
        shutil.copytree(case["dir"] / "project", project)
        shutil.copytree(case["dir"] / "sessions", tmp / "sessions")
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        state.mkdir(), shim.mkdir()
        for name in ("open", "xdg-open"):  # a signed-out agent must fail, not open a sign-in page
            (shim / name).write_text("#!/bin/sh\nexit 1\n")
            (shim / name).chmod(0o755)
        env = {**{k: v for k, v in os.environ.items() if not HOST_ENV.match(k)}, "VISUAL_AUDIT_STATE": str(state), "BROWSER": "false", "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}
        cli = lambda *a: subprocess.run([sys.executable, "-B", str(SCRIPT), "--project", str(project), *a], env=env, capture_output=True, text=True, check=True).stdout
        before, start, asked = digest(project), time.time(), []
        journal = project / "docs/visual-audit/journal.jsonl"
        if "ask" in case:
            url = cli("open", "--no-browser").strip()
            prompt = (f"This skill is loaded from {SKILL}:\n\n{(SKILL / 'SKILL.md').read_text()}\n\nThe project is {project}. An audit is finished and its page is already open at {url}. The user says: \"I'm on the audit page and will ask "
                      f"{len(case['ask'])} questions there, one after another.\" You are not told when background commands end, so run `{SCRIPT} --project {project} wait --timeout 100` in the foreground. "
                      f"Write each command as `{SCRIPT} --project {project} ...` and nothing before it. Stop after answering question {len(case['ask'])}.")

            def user():
                for i, q in enumerate(case["ask"]):
                    body = json.dumps({"text": q["text"], "about": q.get("about")}).encode()
                    urllib.request.urlopen(urllib.request.Request(url.split("?")[0] + "ask", body, {"X-Audit-Key": url.split("key=")[1]}), timeout=10).read()
                    t = time.time()
                    while time.time() - start < limit and not va.fold([json.loads(x) for x in journal.read_text().splitlines()])["questions"][f"q{i + 1}"]["answer"]:
                        time.sleep(0.5)
                    asked.append(round(time.time() - t))
            threading.Thread(target=user, daemon=True).start()
        else:
            prompt = f"Read {json.loads(cli('start', '--sessions-from', str(tmp / 'sessions')))['miner_prompt']} and do what it says."
        try:
            r = subprocess.run(command(agent, model, project, state), input=prompt, cwd=project, env=env, capture_output=True, text=True, timeout=limit)
            said = r.stdout + "\n--- stderr\n" + r.stderr
        except subprocess.TimeoutExpired as e:
            said = f"timed out\n{e.stdout}"
        seconds = round(time.time() - start)
        if "ask" in case:
            cli("stop")
        text, same = journal.read_text() if journal.exists() else "", digest(project) == before
        (out / f"{label}.journal.jsonl").write_text(text)
        (out / f"{label}.said.txt").write_text(said)
        if journal.exists():
            shutil.copy(project / "docs/visual-audit/index.html", out / f"{label}.html")
        (out / f"{label}.json").write_text(json.dumps({"case": label.split(".")[0], "unchanged": same, "seconds": seconds, "answer_seconds": asked}))
        return grade(case, text, same), seconds, asked


def summarize(rows):
    lines = []
    for name, checks, seconds, asked in sorted(rows, key=lambda r: r[0]):
        bad = {k: v for k, v in checks.items() if v}
        lines.append(f"{'FAIL' if bad else 'PASS'}  {name:<20} {len(checks) - len(bad)}/{len(checks)} checks, {seconds}s" + (f", answers took {', '.join(map(str, asked))}s" if asked else ""))
        lines += [f"        {k}: {v}" for k, v in bad.items()]
    good = sum(not any(c.values()) for _, c, *_ in rows)
    return lines + ["", f"{good}/{len(rows)} cases, {sum(not v for _, c, *_ in rows for v in c.values())}/{sum(len(c) for _, c, *_ in rows)} checks"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agent", choices=["claude", "codex"], default="claude")
    ap.add_argument("--model", help="default: sonnet for Claude, the CLI's own for Codex")
    ap.add_argument("--case", action="append", help="repeatable; default: all")
    ap.add_argument("--repeat", type=int, default=1, help="models vary: use 3 or more before trusting a comparison")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--regrade", metavar="FOLDER")
    a = ap.parse_args()
    cases, rows = load_cases(a.case), []
    if a.regrade:
        for p in sorted(Path(a.regrade).glob("*.run*.json")):
            m = json.loads(p.read_text())
            if m["case"] in cases:
                rows.append((p.stem, grade(cases[m["case"]], p.with_suffix(".journal.jsonl").read_text(), m["unchanged"]), m["seconds"], m["answer_seconds"]))
    else:
        out = va.STATE.with_name("visual-audit-evals") / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}"
        out.mkdir(parents=True)
        with cf.ThreadPoolExecutor(max(1, a.jobs)) as ex:
            futs = {ex.submit(run_case, f"{n}.run{i + 1}", c, a.agent, a.model, out): f"{n}.run{i + 1}" for i in range(a.repeat) for n, c in cases.items()}
            for f in cf.as_completed(futs):
                rows.append((futs[f], *f.result()))
                print(f"{futs[f]} done", file=sys.stderr, flush=True)
        print(f"Journals and pages saved in {out}\n")
    print("\n".join(summarize(rows)) if rows else "nothing to grade")
    sys.exit(0 if rows and not any(any(c.values()) for _, c, *_ in rows) else 1)


if __name__ == "__main__":
    main()
