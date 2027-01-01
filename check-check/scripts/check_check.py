#!/usr/bin/env python3
"""check-check: have other models review work, read-only, and collect the results.

  probe                      what is installed, reachable and configured (JSON)
  save-config < config.json  validate and merge into the saved configuration
  smoke [--only a,b]         one tiny prompt per configured reviewer
  session [--out FILE]       write what the user asked for in this session
  run --check KIND ...       launch the reviewers and write a report
"""
import argparse, concurrent.futures as cf, datetime as dt, json, os, random, re, shutil
import signal, subprocess, sys, threading, time
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.dont_write_bytecode = True
from prepare import kind_of, prepare
HOME = Path.home()
CONFIG = Path(os.environ.get("CHECK_CHECK_CONFIG") or HOME / ".config/check-check/config.json")
STATE = Path(os.environ.get("CHECK_CHECK_STATE") or HOME / ".local/state/check-check")
USER_PROMPTS = CONFIG.parent / "prompts"
# provider -> executable when there is no wrapper
PROVIDERS = {"claude": "claude", "codex": "codex", "antigravity": "agy", "grok": "grok"}
# Installed, but only usable as a "command" reviewer.
OTHERS = ["gemini", "opencode", "ollama", "cursor-agent", "amp", "aider", "goose",
          "qwen", "crush", "droid", "copilot", "kimi", "llm", "lms"]
WRAPPERS = ["sr"]
SEVERITIES = ["critical", "major", "minor"]
QUOTA = re.compile(r"usage limit|rate.?limit|quota|limit reached|hit your .{0,20}limit|resource.?exhausted|\b429\b|at their limit", re.I)
AUTH = re.compile(r"not (logged|signed) in|sign.?in|log ?in\b|unauthori[sz]ed|\b401\b|authenticat|invalid api key", re.I)
SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|xox[abpr]-[\w-]{10,}|"
                    r"eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}|(?<=Bearer )[\w.~+/-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----)", re.S)
# Set by the host for its own session; a child must not report into it.
HOST_ENV = ["CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN",
            "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PID",
            "CLAUDE_EFFORT", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "GROK_AGENT", "GROK_SESSION_ID",
            "CURSOR_AGENT", "CURSOR_CONVERSATION_ID", "CURSOR_REQUEST_ID", "AGENT_TRANSCRIPTS"]


def die(msg):
    sys.exit("check-check: " + msg)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def detect_host():
    if os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_SESSION_ID"):
        return "claude"
    if any(k.startswith("CODEX_") and k != "CODEX_HOME" for k in os.environ):
        return "codex"
    if any(k.startswith(("ANTIGRAVITY_", "AGY_")) for k in os.environ):
        return "antigravity"
    if os.environ.get("GROK_AGENT"):  # set for the commands Grok runs
        return "grok"
    return "unknown"


def read_config():
    """The saved configuration, or None when there is none. A damaged one is never treated as absent."""
    try:
        cfg = json.loads(CONFIG.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        die(f"cannot read {CONFIG}: {e}. Fix or move it; it will not be overwritten")
    return cfg if isinstance(cfg, dict) else die(f"{CONFIG} is not an object")


# --- probe and configuration -------------------------------------------------

def sr_status(cached=False):
    if not shutil.which("sr"):
        return None
    try:
        r = subprocess.run(["sr", "status", "--json"] + (["--cached"] if cached else []), capture_output=True,
                           text=True, timeout=25, stdin=subprocess.DEVNULL, env=child_env())
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def config_state(cfg, host):
    if not cfg:
        return "missing"
    return "ready" if host in cfg.get("hosts", {}) else "host_not_configured"


def kinds():
    found = {p.stem for d in (SKILL / "prompts", USER_PROMPTS) if d.is_dir() for p in d.glob("*.md")}
    return sorted(found - {"common", "intent"})


def cmd_probe(_):
    host, cfg = detect_host(), read_config()
    has_sr, status = bool(shutil.which("sr")), sr_status()
    accounts = status or []
    reviewers = []
    for prov, exe in PROVIDERS.items():
        mine = [a for a in accounts if a.get("provider") == prov]
        path = shutil.which(exe)
        if path or mine:
            reviewers.append({"provider": prov, "via": "sr" if has_sr else "direct", "path": path,
                              "same_family_as_host": prov == host,
                              "accounts": [{"account": a["account"], "available": a.get("available"),
                                            "windows": a.get("windows", [])} for a in mine]})
    out = {"host": host, "config": str(CONFIG), "config_state": config_state(cfg, host), "current_config": cfg,
           "wrappers": {w: shutil.which(w) for w in WRAPPERS if shutil.which(w)}, "reviewers": reviewers,
           "other_tools": {t: shutil.which(t) for t in OTHERS if shutil.which(t)},
           "check_kinds": kinds()}
    if has_sr and status is None:
        out["sr_error"] = "sr is installed but `sr status --json` failed. Fix that first; do not switch to bare CLIs."
    if "gemini" in out["other_tools"]:
        out["note"] = "The bare gemini CLI can open a browser sign-in. Use the antigravity provider for Gemini models."
    print(json.dumps(out, indent=2))


def merge(old, new):
    """Update nested settings in place of replacing them; null removes one."""
    out = dict(old)
    for k, v in new.items():
        if v is None:
            out.pop(k, None)
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out


def is_strings(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def is_count(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def validate(cfg):
    revs, hosts = cfg.get("reviewers", {}), cfg.get("hosts", {})
    if not all(isinstance(x, dict) for d in (revs, hosts) for x in ([d] + list(d.values() if isinstance(d, dict) else []))):
        return ["reviewers and hosts must be objects of objects"]
    errs, known = [], set(kinds())
    for name, r in revs.items():
        if not re.fullmatch(r"[\w-]+", name):
            errs.append(f"reviewer name {name!r}: use letters, digits, - and _")
        if not is_count(r.get("timeout", 900)) or r.get("timeout") == 0:
            errs.append(f"{name}: timeout must be a whole number of seconds")
        errs += [f"{name}: {k} must be text" for k in ("model", "effort", "account") if not isinstance(r.get(k, ""), str)]
        if "command" in r and "provider" in r:
            errs.append(f"{name}: has both provider and command; set the old one to null")
        elif "command" in r:
            if not r["command"] or not is_strings(r["command"]):
                errs.append(f"{name}: command must be a non-empty list of strings")
        elif r.get("provider") not in PROVIDERS:
            errs.append(f"{name}: provider must be one of {', '.join(PROVIDERS)}, or give a command")
        elif r.get("via", "sr") not in ("sr", "direct"):
            errs.append(f"{name}: via must be sr or direct")
    for host, h in hosts.items():
        if not is_count(h.get("history", 3)):
            errs.append(f"{host}.history must be a whole number of earlier sessions")
        checks = h.get("checks", {})
        if not isinstance(checks, dict) or not all(map(is_strings, checks.values())):
            errs.append(f"{host}.checks must map each check to a list of reviewers")
            continue
        for kind, names in checks.items():
            if kind not in known:
                errs.append(f"{host}: unknown check {kind!r}; add {USER_PROMPTS / (kind + '.md')}")
            errs += [f"{host}.{kind}: no reviewer {n!r}" for n in names if n not in revs]
        if h.get("intent") and h["intent"] not in revs:
            errs.append(f"{host}.intent: no reviewer {h['intent']!r}")
        if h.get("fix", "ask") not in ("ask", "never", "confirmed"):
            errs.append(f"{host}.fix must be ask, never or confirmed")
    if not revs or not hosts:
        errs.append("need at least one reviewer and one host")
    return errs


def cmd_save_config(_):
    try:
        new = json.load(sys.stdin)
    except ValueError as e:
        die(f"not JSON: {e}")
    if not isinstance(new, dict):
        die("expected an object with reviewers and hosts")
    cfg = merge(read_config() or {}, {k: new[k] for k in ("reviewers", "hosts") if k in new})
    cfg["version"] = 1
    if errs := validate(cfg):
        die("configuration not saved:\n  " + "\n  ".join(errs))
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    tmp.replace(CONFIG)
    print(f"saved {CONFIG}")


# --- what the user asked for -------------------------------------------------

def clean(text):
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S)
    return SECRET.sub("[redacted]", text).strip()


def texts(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict)
                     and b.get("type") in ("text", "input_text", "output_text"))


def jsonl(path):
    with open(path, errors="replace") as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                pass


def parse_claude(path):
    """Yield (role, text). Messages sent mid-turn are queued_command attachments."""
    questions = set()
    for e in jsonl(path):
        if e.get("isSidechain") or e.get("isMeta"):
            continue
        t, msg = e.get("type"), e.get("message") or {}
        if t == "attachment":
            a = e.get("attachment") or {}
            if a.get("type") == "queued_command" and (a.get("origin") or {}).get("kind", "human") == "human":
                yield "user", texts(a.get("prompt"))
        elif t == "user":
            if (e.get("origin") or {}).get("kind", "human") != "human":
                continue
            if e.get("isCompactSummary"):
                yield "summary", texts(msg.get("content"))
                continue
            if isinstance(msg.get("content"), list):
                for b in msg["content"]:
                    if b.get("type") == "tool_result" and b.get("tool_use_id") in questions:
                        yield "user", "(answer to a question) " + texts(b.get("content"))
            yield "user", texts(msg.get("content"))
        elif t == "assistant":
            for b in msg.get("content") or []:
                if b.get("type") == "text":
                    yield "assistant", b["text"]
                elif b.get("type") == "tool_use":
                    i = b.get("input") or {}
                    if b.get("name") in ("AskUserQuestion", "ExitPlanMode"):
                        questions.add(b.get("id"))
                    elif b.get("name") in ("Write", "Edit", "NotebookEdit"):
                        yield "assistant", f"[{b['name']} {i.get('file_path') or i.get('notebook_path')}]"


# Context that Codex puts in user messages itself.
CODEX_INJECTED = re.compile(r"\s*(# AGENTS\.md instructions|<(environment_context|user_instructions|INSTRUCTIONS|permissions instructions|"
                            r"turn_aborted|skill|subagent_notification|guardian_\w+|node_repl_\w+|completed without visible text|"
                            r"no retained transcript)\b)")


def parse_codex(path):
    for e in jsonl(path):
        p = e.get("payload") or {}
        if e.get("type") == "response_item" and p.get("type") == "message" and p.get("role") in ("user", "assistant"):
            text = texts(p.get("content"))
            if p["role"] == "user" and CODEX_INJECTED.match(text):
                continue
            yield p["role"], text


def codex_meta(path):
    e = next(jsonl(path), {})
    return (e.get("payload") or {}) if e.get("type") == "session_meta" else {}


def parse_grok(path):
    for e in jsonl(path):
        text = texts((e.get("message") or {}).get("content"))
        if e.get("role") == "user":
            asks = re.findall(r"<user_query>\s*(.*?)\s*</user_query>", text, re.S)
            # Grok saves headless runs too. Its own reviews are not the user's words.
            if any(str(STATE / "runs") in a for a in asks):
                return
            yield from (("user", a) for a in asks)
        elif e.get("role") == "assistant":
            yield "assistant", text


def find_sessions(host, cwd):
    """Return (parser, current transcript or None, earlier ones, newest first)."""
    mtime = lambda p: p.stat().st_mtime
    if host == "claude":
        root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude") / "projects"
        sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
        cur = next(iter(root.glob(f"*/{sid}.jsonl")), None) if sid else None
        folder = cur.parent if cur else root / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))
        rest = sorted((p for p in folder.glob("*.jsonl") if p != cur), key=mtime, reverse=True)
        return parse_claude, cur, rest
    if host == "codex":
        root = Path(os.environ.get("CODEX_HOME") or HOME / ".codex") / "sessions"
        sid = os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")
        logs = sorted(root.rglob("*.jsonl"), key=mtime, reverse=True)[:300]
        cur = next((p for p in logs if sid and sid in p.name), None)
        rest = []
        for p in logs:
            m = codex_meta(p) if p != cur else {}
            if m.get("cwd") == str(cwd) and m.get("source") != "exec" and not m.get("parent_thread_id"):
                rest.append(p)
        return parse_codex, cur, rest
    if host == "grok" and os.environ.get("AGENT_TRANSCRIPTS"):  # this project's folder
        root, sid = Path(os.environ["AGENT_TRANSCRIPTS"]), os.environ.get("GROK_SESSION_ID")
        logs = sorted((p for p in root.glob("*/*.jsonl") if p.stem == p.parent.name), key=mtime, reverse=True)
        return parse_grok, next((p for p in logs if p.stem == sid), None), [p for p in logs if p.stem != sid]
    return None, None, []


def session_text(host, cwd, history=3, budget=120_000):
    parse, cur, earlier = find_sessions(host, cwd)
    if not cur:
        return None
    turns = [(r, clean(t)) for r, t in parse(cur)]
    turns = [(r, t) for r, t in turns if t]
    # Every user message is kept whole. Old assistant text goes first.
    room, kept = budget, []
    for role, t in reversed(turns):
        if role == "assistant":
            t = t if len(t) <= 1500 else t[:1500] + " […]"
            if len(t) > room:
                continue
            room -= len(t)
        kept.append((role, t))
    out, n = ["# Current session, oldest first", ""], 0
    for role, t in reversed(kept):
        if role == "user":
            n += 1
        head = {"user": f"USER #{n}", "assistant": "Assistant", "summary": "Summary of earlier turns"}[role]
        out += [f"## {head}", t, ""]
    shown = 0
    for p in earlier:
        if shown >= history:
            break
        asks = [clean(t) for r, t in parse(p) if r == "user"]
        asks = [a[:2000] for a in asks if a]
        if asks:
            shown += 1
            day = dt.date.fromtimestamp(p.stat().st_mtime)
            out += [f"# Earlier session in this project, {day} (user messages only)", ""]
            out += [f"- {a}" for a in asks[-20:]] + [""]
    return "\n".join(out)


def cmd_session(a):
    text = session_text(a.host or detect_host(), Path.cwd(), a.history)
    if text is None:
        die("could not find this session's transcript; pass --intent-file to run instead")
    if a.out:
        Path(a.out).write_text(text)
        print(a.out)
    else:
        print(text)


# --- launching reviewers -----------------------------------------------------

def child_env(shim=None):
    env = {k: v for k, v in os.environ.items() if k not in HOST_ENV}
    env.update(BROWSER="false", CHECK_CHECK_ACTIVE="1")
    if shim:
        env["PATH"] = f"{shim}{os.pathsep}{env.get('PATH', '')}"
    return env


def make_shim(run_dir):
    """A signed-out CLI must fail, not open a sign-in page on the user's screen."""
    shim = run_dir / "shim"
    shim.mkdir()
    for name in ("open", "xdg-open"):
        f = shim / name
        f.write_text(f'#!/bin/sh\necho "$0" >> "{run_dir}/browser-blocked.log"\nexit 1\n')
        f.chmod(0o755)
    return shim


# With no rule, headless Antigravity aborts the whole run when the model tries
# a command. An explicit deny is reported to the model, which carries on.
AGY_READ_ONLY = json.dumps({"permissions": {"allow": ["read_file(*)"], "deny": [
    "command(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"]}})


def command_for(r, account, prompt, prompt_file, out_file, folders, cwd):
    """Return (argv, stdin). Every built-in launch is read-only."""
    if "command" in r:
        sub = {"{prompt_file}": str(prompt_file), "{out_file}": str(out_file), "{project}": str(cwd)}
        argv = []
        for part in r["command"]:
            for k, v in sub.items():
                part = part.replace(k, v)
            argv.append(part)
        return argv, prompt
    prov, model, effort = r["provider"], r.get("model"), r.get("effort")
    argv = ["sr", prov] if r.get("via", "sr") == "sr" else [PROVIDERS[prov]]
    if account:
        argv.append(f"--sr-account={account}")
    if prov == "claude":
        argv += ["-p", "--tools", "Read,Grep,Glob", "--strict-mcp-config", "--no-session-persistence",
                 "--settings", '{"disableAllHooks":true}', "--add-dir", *map(str, folders)]
        argv += (["--model", model] if model else []) + (["--effort", effort] if effort else [])
        return argv, prompt
    if prov == "codex":
        argv += ["exec", "-s", "read-only", "--skip-git-repo-check", "--ephemeral", "-C", str(cwd), "-o", str(out_file)]
        argv += (["-m", model] if model else []) + (["-c", f'model_reasoning_effort="{effort}"'] if effort else [])
        return argv + ["-"], prompt
    if prov == "grok":
        argv += ["--prompt-file", str(prompt_file), "--verbatim", "--cwd", str(cwd), "--sandbox", "read-only",
                 "--permission-mode", "dontAsk", "--tools", "read_file,grep,list_dir", "--no-memory",
                 "--no-subagents", "--disable-web-search", "--output-format", "plain"]
        argv += [x for tool in ("Bash", "Edit", "Write", "WebFetch", "MCPTool") for x in ("--deny", tool)]
        return argv + (["--model", model] if model else []) + (["--effort", effort] if effort else []), None
    argv += ["--mode", "plan", "--sandbox", "--settings", AGY_READ_ONLY, "--output-format", "text"]
    argv += [x for f in folders for x in ("--add-dir", str(f))]
    argv += (["--model", model] if model else []) + (["--effort", effort] if effort else [])
    return argv + ["-p", prompt], None


# Grok 2.0's sandbox can fail to start while another Grok run is ending. No
# work was done yet, so trying again is safe.
GROK_START = re.compile(r"background service exited during startup")

LIVE, LIVE_LOCK = set(), threading.Lock()


def kill_group(p):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            pass


def launch(argv, stdin, out_file, log_file, cwd, env, timeout, codex_style):
    """Run one CLI in its own process group. Returns the exit code, or None on timeout."""
    with open(log_file, "ab") as log, open(log_file if codex_style else out_file, "ab") as out:
        p = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                             stdout=out, stderr=log, cwd=cwd, env=env, start_new_session=True)
        with LIVE_LOCK:
            LIVE.add(p)
        try:
            p.communicate(stdin.encode() if stdin is not None else None, timeout=timeout)
            return p.returncode
        except subprocess.TimeoutExpired:
            return None
        finally:
            kill_group(p)  # also reaps helpers the CLI left behind
            with LIVE_LOCK:
                LIVE.discard(p)


def acceptable(obj, kind):
    if not isinstance(obj, dict) or not isinstance(obj.get("findings"), list) or not obj.get("summary"):
        return False
    if not all(isinstance(f, dict) and f.get("title") for f in obj["findings"]):
        return False
    if kind != "intent":
        return True
    asks = obj.get("asks")
    return bool(obj.get("verdict") and isinstance(asks, list) and asks
                and all(isinstance(a, dict) and a.get("ask") and a.get("status") for a in asks))


def extract(text, kind):
    """The last JSON object in the reply that is a complete answer to the check."""
    found, rest, dec, i = None, "", json.JSONDecoder(), 0
    while (i := text.find("{", i)) != -1:
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        if acceptable(obj, kind):
            found, rest = obj, text[end:]
        i = end
    if '"findings"' in rest:  # an example, then a real answer that was cut short
        return None
    if found:
        fs = found["findings"]
        for f in fs:
            s = str(f.get("severity", "")).lower()
            f["severity"] = s if s in SEVERITIES else "minor"
        skipped = found.get("not_checked")
        found["not_checked"] = [str(x) for x in skipped if x] if isinstance(skipped, list) else [str(skipped)] if skipped else []
        found["findings"] = sorted(fs, key=lambda f: SEVERITIES.index(f["severity"]))
    return found


def used(account, r):
    group = ""
    if r["provider"] == "antigravity":
        group = "3p-" if re.match(r"claude|gpt|openai", r.get("model") or "") else "gemini-"
    return max([w.get("used_percent", 0) for w in account.get("windows", []) if w["name"].startswith(group)] or [50])


def accounts_for(r, status):
    """Accounts to try, most headroom first. A pinned account is the only one."""
    if "command" in r or r.get("via", "sr") != "sr":
        return [None]
    if r.get("account"):
        return [r["account"]]
    mine = [a for a in status or [] if a["provider"] == r["provider"] and a.get("available")]
    return [a["account"] for a in sorted(mine, key=lambda a: used(a, r))] or [None]


def tail(path, n=4000):
    try:
        return Path(path).read_text(errors="replace")[-n:]
    except OSError:
        return ""


def review(job, run_dir, cwd, env, status):
    name, r, kind, prompt = job["reviewer"], job["def"], job["check"], job["prompt"]
    stem = f"{kind}.{name}"
    prompt_file = run_dir / "prompts" / f"{stem}.md"
    prompt_file.write_text(prompt)
    res = {"reviewer": name, "check": kind, "status": "error", "attempts": [], "findings": []}
    # Only the intent miner is told about, and given, the transcript.
    folders = [run_dir / "input"] + ([run_dir / "session"] if kind == "intent" else [])
    start = time.time()
    deadline = start + r.get("timeout", 900)
    for n, account in enumerate(accounts_for(r, status)):
        raw, log = (run_dir / "results" / f"{stem}.{n}.{x}" for x in ("raw.txt", "log"))
        argv, stdin = command_for(r, account, prompt, prompt_file, raw, folders, cwd)
        codex_style = r.get("provider") == "codex" or any("{out_file}" in x for x in r.get("command", []))
        try:
            for wait in (1, 3, 6, None):
                code = launch(argv, stdin, raw, log, cwd, env, max(1, deadline - time.time()), codex_style)
                if not code or wait is None or not GROK_START.search(tail(log, 1500)) or tail(raw):
                    break
                time.sleep(wait + random.random())
        except OSError as e:
            log.write_text(str(e))
            code = 127
        text = tail(raw, 10**7)
        parsed = extract(text, kind)
        noise = "\n".join(l for l in (tail(log) + "\n" + text[-2000:]).splitlines() if "rmcp" not in l)
        if parsed:
            state = "incomplete" if code != 0 else "ok"  # it may have had more to say
        elif code is None:
            state = "timeout"
        elif QUOTA.search(noise):
            state = "quota"
        elif code and AUTH.search(noise):
            state = "auth"
        else:
            state = "error" if code else "unparseable"
        res["attempts"].append({"account": account, "status": state, "exit": code})
        res.update(status=state, raw=str(raw), log=str(log))
        if parsed:
            res.update({k: v for k, v in parsed.items() if k in ("findings", "summary", "asks", "verdict", "not_checked")})
        if state not in ("quota", "auth"):
            break
    res["seconds"] = round(time.time() - start)
    (run_dir / "results" / f"{stem}.json").write_text(json.dumps(res, indent=2))
    return res


def run_jobs(jobs, run_dir, cwd):
    env, results = child_env(make_shim(run_dir)), []
    status = sr_status() if any(j["def"].get("via", "sr") == "sr" and "command" not in j["def"] for j in jobs) else None

    def stop(*_):
        with LIVE_LOCK:
            live = list(LIVE)
        for p in live:
            kill_group(p)
        os._exit(130)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with cf.ThreadPoolExecutor(6) as ex:
        futs = {ex.submit(review, j, run_dir, cwd, env, status): j for j in jobs}
        for f in cf.as_completed(futs):
            try:
                r = f.result()
            except Exception as e:  # one broken reviewer must not lose the others' results
                j = futs[f]
                r = {"reviewer": j["reviewer"], "check": j["check"], "status": "error", "attempts": [], "findings": [],
                     "seconds": 0, "error": f"{type(e).__name__}: {e}"}
            results.append(r)
            print(f"[{r['seconds']}s] {r['check']} by {r['reviewer']}: {r['status']}, {len(r['findings'])} findings", flush=True)
    return sorted(results, key=lambda r: (r["check"] != "intent", r["check"], r["reviewer"]))


# --- run ---------------------------------------------------------------------

def git(cwd, *args, ok=(0,)):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace")
    if r.returncode not in ok:
        die(f"git {args[0]} failed: {r.stderr.strip()}")
    return r.stdout


def git_ok(cwd, *args):
    return shutil.which("git") and subprocess.run(["git", *args], cwd=cwd, capture_output=True).returncode == 0


def snapshot(cwd, cap=20_000):
    seen = {}
    for d, dirs, files in os.walk(cwd):
        dirs[:] = [x for x in dirs if x not in (".git", "node_modules", ".venv", "target", "__pycache__")]
        for f in files:
            p = os.path.join(d, f)
            try:
                s = os.lstat(p)
            except OSError:
                continue
            seen[p] = (s.st_mtime_ns, s.st_size)
            if len(seen) >= cap:
                return seen
    return seen


def diff_start(cwd, base):
    if base:
        return git(cwd, "merge-base", base, "HEAD").strip()
    if git_ok(cwd, "rev-parse", "--verify", "HEAD"):
        return "HEAD"
    return git(cwd, "hash-object", "-t", "tree", "/dev/null").strip()


def changed_files(cwd, base):
    top = git(cwd, "rev-parse", "--show-toplevel").strip()
    names = git(top, "diff", "--name-only", "--diff-filter=d", "-z", diff_start(cwd, base)) + git(top, "ls-files", "--others", "--exclude-standard", "-z")
    return [Path(top) / n for n in names.split("\0") if n]


def make_diff(cwd, base):
    """Changes since base (or the last commit), with new files. None outside git."""
    if not git_ok(cwd, "rev-parse", "--git-dir"):
        return die("--base needs a git repository") if base else None
    top, start = git(cwd, "rev-parse", "--show-toplevel").strip(), diff_start(cwd, base)
    diff = git(top, "diff", "--no-ext-diff", start)
    for f in git(top, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if f:  # 1 means "differs", which a new file always does
            diff += git(top, "diff", "--no-ext-diff", "--no-index", "--", "/dev/null", f, ok=(0, 1))
    return diff


def prompt_for(kind, ctx):
    path = next((d / f"{kind}.md" for d in (USER_PROMPTS, SKILL / "prompts") if (d / f"{kind}.md").is_file()), None)
    if not path:
        die(f"no prompt for check {kind!r}; known: {', '.join(kinds())}")
    return "\n\n".join([path.read_text().strip(), ctx, (SKILL / "prompts/common.md").read_text().strip()])


def cannot_hear(files, reviewers):
    """Only Gemini takes audio. Say so when nobody chosen can listen."""
    if any(kind_of(f) == "audio" for f in files) and not any(r.get("provider") == "antigravity" or "command" in r for r in reviewers):
        return "None of these reviewers can listen to audio. Only an antigravity (Gemini) reviewer can."


def report(results, run_dir, changed, no_intent, warning=None):
    out = [f"# check-check report", "", f"Run folder: {run_dir}", ""]
    if changed:
        out += [f"**Warning:** files changed while reviewers ran: {', '.join(changed[:10])}", ""]
    if warning:
        out += [f"**Warning:** {warning}", ""]
    failed = [r for r in results if r["status"] != "ok"]
    out += ["## Reviewers", ""]
    for r in results:
        tried = ", ".join(f"{a['account'] or 'default'}: {a['status']}" for a in r["attempts"])
        out.append(f"- {r['check']} by {r['reviewer']}: **{r['status']}** in {r['seconds']}s ({tried})")
        out += [f"  - Not checked: {x}" for x in r.get("not_checked", [])]
        if r["status"] != "ok":
            why = r.get("error") or " ".join((tail(r.get("log", ""), 400).strip() or tail(r.get("raw", ""), 400)).split())
            why = SECRET.sub("[redacted]", why) or "no output"
            out.append(f"  - Last output: {why}" + (f" (full log: {r['log']})" if r.get("log") else ""))
    if not any(r["check"] == "intent" for r in results):
        out.append("- No intent audit: " + no_intent)
    if failed:
        out += ["", f"{len(failed)} of {len(results)} reviews did not complete. Their silence is not approval."]
    for r in results:
        if r["status"] != "ok" and not r["findings"] and not r.get("asks"):
            continue
        out += ["", f"## {r['check']} by {r['reviewer']}" + ("" if r["status"] == "ok" else " (did not finish)"), "", str(r.get("verdict") or r.get("summary") or "")]
        for a in r.get("asks") or []:
            if isinstance(a, dict):
                out.append(f"- [{a.get('status')}] \"{a.get('ask')}\" — {a.get('evidence')}")
        for f in r["findings"]:
            out += ["", f"### {f['severity']}: {f.get('title')}", f"- Where: {f.get('location')}",
                    f"- Evidence: {f.get('evidence')}", f"- Suggestion: {f.get('suggestion')}"]
        if not r["findings"] and r["status"] == "ok":
            out += ["", "No findings."]
    return "\n".join(out) + "\n"


def load_host_config(host):
    cfg = read_config()
    if (state := config_state(cfg, host)) != "ready":
        die(f"not set up for {host} ({state}); follow First run in SKILL.md")
    if errs := validate(cfg):
        die("bad configuration:\n  " + "\n  ".join(errs))
    return cfg, cfg["hosts"][host]


def new_run_dir(label):
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    d = STATE / "runs" / f"{stamp}-{re.sub(r'[^A-Za-z0-9]+', '-', label)}-{os.getpid()}"
    for sub in ("prompts", "results", "input", "session"):
        (d / sub).mkdir(parents=True)
    d.chmod(0o700)
    return d


def cmd_run(a):
    host, cwd = a.host or detect_host(), Path.cwd()
    cfg, h = load_host_config(host)
    only = set(a.only.split(",")) if a.only else None
    if only and (bad := only - set(cfg["reviewers"])):
        die(f"no reviewer {', '.join(sorted(bad))}")
    if bad := set(a.check or []) - set(kinds()):
        die(f"unknown check {', '.join(sorted(bad))}; known: {', '.join(kinds())}")
    miner = None if a.no_intent else h.get("intent")
    no_intent = "skipped with --no-intent." if a.no_intent else "no intent miner is configured."
    if miner and only and miner not in only:  # --only also limits who gets the transcript
        miner, no_intent = None, f"--only leaves out the intent miner, {miner}."
    if not a.check and not a.target and not a.base and miner:
        a.target = ["."]
    run_dir = new_run_dir(cwd.name)
    ctx, named, inside = [f"Project folder: {cwd}"], [], []  # files given by name, files in given folders
    for i, t in enumerate(a.target or []):
        p = Path(t).resolve()
        if not p.exists():
            die(f"no such target: {t}")
        if p.is_file() and p.stat().st_size > 100_000_000:
            ctx.append(f"Review target: {p}")
            named.append(p)
        elif p.is_file():  # freeze it, so every reviewer sees the same text
            copy = run_dir / "input" / f"{i}-{p.name}"
            shutil.copyfile(p, copy)
            ctx.append(f"Review target: {p}\n(frozen copy to read: {copy})")
            named.append(copy)
        else:
            ctx.append(f"Review target folder: {p}")
            inside += sorted(map(Path, snapshot(p)))
    if a.base or not a.target:
        diff = make_diff(cwd, a.base)
        if diff:
            (run_dir / "input/changes.diff").write_text(diff)
            ctx.append(f"Changes under review: {run_dir / 'input/changes.diff'}")
            inside += changed_files(cwd, a.base)
        elif not a.target:
            die("nothing to review: no uncommitted changes here. Pass --target or --base")
    listing = sorted(os.path.relpath(p, cwd) for p in snapshot(cwd))
    (run_dir / "input/files.txt").write_text("\n".join(listing) + "\n")
    ctx.append(f"List of the project's files: {run_dir / 'input/files.txt'}")
    # In a code review, data and media in the folder are usually fixtures.
    files = named + (inside if set(a.check or []) & {"data", "media", "design"} else [])
    ctx += prepare(files, run_dir / "input")
    if a.focus:
        ctx.append(f"The user wants particular attention on: {a.focus}")
    ctx = "\n".join(ctx)
    jobs = []
    for kind in dict.fromkeys(a.check or []):
        names = h.get("checks", {}).get(kind)
        if not names and not only:
            die(f"check {kind!r} has no reviewers for {host}; configured: {', '.join(h.get('checks', {})) or 'none'}")
        for n in (sorted(only) if only else names):
            jobs.append({"reviewer": n, "def": cfg["reviewers"][n], "check": kind, "prompt": prompt_for(kind, ctx)})
    if miner:
        text = clean(Path(a.intent_file).read_text()) if a.intent_file else session_text(host, cwd, h.get("history", 3))
        if text is None:
            die("could not find this session's transcript. Write the user's requests, word for word, to a file and pass "
                "--intent-file, or pass --no-intent")
        (run_dir / "session/session.md").write_text(text)
        jobs.append({"reviewer": miner, "def": cfg["reviewers"][miner], "check": "intent",
                     "prompt": prompt_for("intent", ctx + f"\nWhat the user asked for: {run_dir / 'session/session.md'}")})
    if not jobs:
        die("nothing to do: pass --check")
    if warning := cannot_hear(files, [j["def"] for j in jobs]):
        print(f"WARNING {warning}", flush=True)
    print(f"{len(jobs)} reviews started, results in {run_dir}", flush=True)
    before = snapshot(cwd)
    results = run_jobs(jobs, run_dir, cwd)
    after = snapshot(cwd)
    changed = sorted(os.path.relpath(p, cwd) for p in before.keys() | after.keys() if before.get(p) != after.get(p))
    (run_dir / "report.md").write_text(report(results, run_dir, changed, no_intent, warning))
    print(f"REPORT {run_dir / 'report.md'}")
    return 0 if any(r["status"] == "ok" for r in results) else 1


def cmd_smoke(a):
    cfg = read_config() or die("not set up yet")
    names = a.only.split(",") if a.only else list(cfg["reviewers"])
    if bad := [n for n in names if n not in cfg["reviewers"]]:
        die(f"no reviewer {', '.join(bad)}")
    run_dir = new_run_dir("smoke")
    (run_dir / "input/note.txt").write_text("PELICAN\n")
    prompt = (f"Read the file {run_dir / 'input/note.txt'}. Reply with only this JSON, with the file's one word as "
              'the summary: {"summary": "WORD", "findings": []}')
    jobs = [{"reviewer": n, "def": {**cfg["reviewers"][n], "timeout": 120}, "check": "smoke", "prompt": prompt} for n in names]
    results = run_jobs(jobs, run_dir, run_dir / "input")
    bad = [r for r in results if r["status"] != "ok" or "PELICAN" not in str(r.get("summary"))]
    for r in bad:
        print(f"{r['reviewer']} failed ({r['status']}): see {r['log']}")
    print("all reviewers work" if not bad else f"{len(bad)} of {len(results)} failed")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe").set_defaults(fn=cmd_probe)
    sub.add_parser("save-config").set_defaults(fn=cmd_save_config)
    s = sub.add_parser("smoke")
    s.add_argument("--only")
    s.set_defaults(fn=cmd_smoke)
    s = sub.add_parser("session")
    s.add_argument("--out")
    s.add_argument("--host")
    s.add_argument("--history", type=int, default=3)
    s.set_defaults(fn=cmd_session)
    s = sub.add_parser("run")
    s.add_argument("--check", action="append", help="code, plan, tests, docs, data, design, media or your own; repeatable")
    s.add_argument("--target", action="append", help="file or folder to review; repeatable")
    s.add_argument("--base", help="review changes since this branch or commit (default: uncommitted changes)")
    s.add_argument("--focus", help="extra instruction for every reviewer")
    s.add_argument("--only", help="comma-separated reviewers to use instead of the configured ones")
    s.add_argument("--no-intent", action="store_true")
    s.add_argument("--intent-file", help="the user's requests, when the transcript cannot be found")
    s.add_argument("--host", help="override host detection")
    s.set_defaults(fn=cmd_run)
    a = ap.parse_args()
    if os.environ.get("CHECK_CHECK_ACTIVE") and a.cmd in ("run", "smoke"):
        die("already inside a check-check review; not starting another")
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
