"""Read the sessions that agent CLIs save, as numbered messages with who said them and when."""
import datetime as dt, glob, json, os, re, subprocess, time
from pathlib import Path

HOME = Path.home()
SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|xai-[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|"
                    r"xox[abpr]-[\w-]{10,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}|(?<=Bearer )[\w.~+/-]{16,}|(?<=://)[^/\s:@]+:[^/\s@]+(?=@)|"
                    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----)", re.S)
NAMED_SECRET = re.compile(r"((?:password|passwd|secret|api[_-]?key|access[_-]?token)[\"']?\s*[:=]\s*[\"']?)(?!\[redacted\])([^\s\"',;]{8,})", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")


def scrub(text):
    """What is kept goes into the repo, so take out keys, addresses and the home folder's name."""
    text = NAMED_SECRET.sub(r"\1[redacted]", SECRET.sub("[redacted]", text))
    return EMAIL.sub("[email]", text).replace(str(HOME), "~")


def texts(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict)
                     and b.get("type") in ("text", "input_text", "output_text"))


def jsonl(path):
    with open(path, errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                yield e


# Things Claude Code writes into the user's turn by itself.
CLAUDE_NOISE = re.compile(r"\s*(<(local-command-\w+|command-(name|message|args)|bash-(stdout|stderr)|task-notification)>|\[Request interrupted|Caveat: The messages below)")


def parse_claude(path):
    questions = {}
    for e in jsonl(path):
        if e.get("isSidechain") or e.get("isMeta"):
            continue
        t, at, msg = e.get("type"), e.get("timestamp"), e.get("message") or {}
        if t == "attachment":  # typed while the agent was working
            a = e.get("attachment") or {}
            if a.get("type") == "queued_command" and (a.get("origin") or {}).get("kind", "human") == "human":
                yield "user", texts(a.get("prompt")), at
        elif t == "user":
            # "sdk" prompts come from programs, such as another agent running claude -p.
            if (e.get("origin") or {}).get("kind", "human") != "human" or e.get("promptSource") == "sdk" or e.get("isCompactSummary"):
                continue
            content = msg.get("content")
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in questions:
                    yield from ((r, x, at) for r, x in choice(questions[b["tool_use_id"]], e.get("toolUseResult"), b))
            text = texts(content)
            m = re.match(r"\s*<command-(?:name|message)>.*?<command-args>(.*?)</command-args>", text, re.S)
            if m:
                text = m.group(1)
            if not CLAUDE_NOISE.match(text):
                yield "user", re.sub(r"</?bash-input>", "", text), at
        elif t == "assistant":
            for b in msg.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    yield "assistant", b["text"], at
                elif b.get("type") == "tool_use" and b.get("name") in ("AskUserQuestion", "ExitPlanMode"):
                    questions[b.get("id")] = b["name"]
                    plan = (b.get("input") or {}).get("plan")
                    if plan:
                        yield "assistant", "(plan shown to the user)\n" + plan, at


def choice(name, result, block):
    """A question with options: what was offered is the assistant's, what was picked is the user's."""
    if name == "AskUserQuestion" and isinstance(result, dict) and isinstance(result.get("answers"), dict):
        for q in result.get("questions") or []:
            offered = "; ".join(f"{o.get('label')}: {o.get('description', '')}" for o in q.get("options") or [])
            yield "assistant", f"(question with options) {q.get('question')}\nOptions: {offered}"
            picked = result["answers"].get(q.get("question"))
            if picked:
                yield "user", f"(picked) {picked if isinstance(picked, str) else json.dumps(picked)}"
    elif name == "ExitPlanMode":
        yield "user", "(rejected the plan) " + texts(block.get("content")) if block.get("is_error") else "(approved the plan)"
    else:
        yield "user", "(answer to a question) " + texts(block.get("content"))


CODEX_INJECTED = re.compile(r"\s*(# AGENTS\.md instructions|<(environment_context|user_instructions|INSTRUCTIONS|permissions instructions|"
                            r"turn_aborted|skill|subagent_notification|guardian_\w+|node_repl_\w+|completed without visible text|"
                            r"no retained transcript)\b)")


def parse_codex(path):
    for e in jsonl(path):
        p = e.get("payload") or {}
        if e.get("type") == "response_item" and p.get("type") == "message" and p.get("role") in ("user", "assistant"):
            text = texts(p.get("content"))
            if not (p["role"] == "user" and CODEX_INJECTED.match(text)):
                yield p["role"], text, e.get("timestamp")


def parse_grok(path):
    for e in jsonl(path):
        text = texts((e.get("message") or {}).get("content"))
        if e.get("role") == "user":
            yield from (("user", a, None) for a in re.findall(r"<user_query>\s*(.*?)\s*</user_query>", text, re.S))
        elif e.get("role") == "assistant":
            yield "assistant", text, None


def parse_plain(path):
    """One {"role", "text", "at"} per line: for the evals, and for any tool whose sessions you export yourself."""
    for e in jsonl(path):
        if e.get("role") in ("user", "assistant"):
            yield e["role"], str(e.get("text", "")), e.get("at")


# Headless runs by check-check and by this skill are not the user's sessions.
OWN_RUN = re.compile(r"You are the (intent )?miner\b|check-check/runs/|/visual-audit/[^\s]*miner\.md")


def messages(parse, path):
    """Number every message. Transcripts only grow, so a number keeps its meaning."""
    out, day = [], dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")
    for role, text, at in parse(path):
        text = scrub(re.sub(r"<system-reminder>.*?</system-reminder>", "", text or "", flags=re.S)).strip()
        if text:
            out.append({"n": len(out) + 1, "role": role, "text": text, "at": at or day})
    first = next((m["text"] for m in out if m["role"] == "user"), None)
    return [] if first is None or OWN_RUN.search(first[:3000]) else out


def detect_host():
    if os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_SESSION_ID"):
        return "claude"
    if os.environ.get("GROK_AGENT"):
        return "grok"
    if any(k.startswith("CODEX_") and k != "CODEX_HOME" for k in os.environ):
        return "codex"
    return "unknown"


def within(folder, project):
    return project == folder or project in folder.parents


def claude_root():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude") / "projects"


def claude_cwd(path):
    """Claude Code's folder names lose information ("a-b" and "a/b" look alike), so ask the transcript."""
    for i, e in enumerate(jsonl(path)):
        if e.get("cwd"):
            return Path(e["cwd"])
        if i > 200:
            break
    return None


def claude_files(cwd):
    root, slug = claude_root(), re.sub(r"[^A-Za-z0-9]", "-", str(cwd))
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    out = [(parse_claude, p) for p in (root / slug).glob("*.jsonl")]
    out += [(parse_claude, p) for p in root.glob(f"{glob.escape(slug)}-*/*.jsonl") if within(claude_cwd(p) or Path("/"), cwd)]
    return out + [(parse_claude, p) for p in root.glob(f"*/{sid}.jsonl")] if sid else out


def codex_files(cwd):
    root = Path(os.environ.get("CODEX_HOME") or HOME / ".codex") / "sessions"
    out = []
    for p in sorted(root.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:1000] if root.is_dir() else []:
        e = next(jsonl(p), {})
        m = (e.get("payload") or {}) if e.get("type") == "session_meta" else {}
        if m.get("cwd") and m.get("source") != "exec" and not m.get("parent_thread_id") and within(Path(m["cwd"]), cwd):
            out.append((parse_codex, p))
    return out


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def worktrees(cwd):
    return [Path(x[9:]) for x in git(cwd, "worktree", "list", "--porcelain").splitlines() if x.startswith("worktree ")]


def names_of(cwd):
    """What a transcript calls this project: its folder, and its owner/name on a git host."""
    m = re.search(r"([\w.-]+/[\w.-]+?)(?:\.git)?/?$", git(cwd, "remote", "get-url", "origin").strip().replace(":", "/"))
    return [str(cwd)] + ([m.group(1)] if m else [])


def mentions(path, names, enough=1):
    """Whether a transcript names this project that often. They can be gigabytes, so read in pieces and stop early."""
    names, found, keep = [n.encode() for n in names], 0, b""
    exact = [re.compile(rb"(?<![\w.-])" + re.escape(n) + rb"(?![\w-])") for n in names]
    with open(path, "rb") as f:
        while piece := f.read(8_000_000):
            data = keep + piece
            for n, rx in zip(names, exact):
                at = data.find(n)
                while at >= 0:
                    # A hit that touches the end is left for the next piece, which starts with it.
                    if at + len(n) < len(data) and rx.match(data, at):
                        found += 1
                        if found >= enough:
                            return True
                    at = data.find(n, at + 1)
            keep = data[-max(map(len, names)):]
    return False


def elsewhere(cwd, used, seconds=20):
    """Other folders whose sessions worked on this project, and whether there was time to look at all of them."""
    names, end, out = names_of(cwd), time.time() + seconds, {}
    first = git(cwd, "log", "--reverse", "--format=%ct").split("\n")[0]
    since = int(first) - 86400 if first else cwd.stat().st_ctime - 86400  # nothing older can be about it
    root = Path(os.environ.get("CODEX_HOME") or HOME / ".codex") / "sessions"
    logs = [(p.stat().st_mtime, p) for p in [*claude_root().glob("*/*.jsonl"), *root.rglob("*.jsonl")] if p not in used]
    for at, p in sorted(logs, reverse=True):
        if at < since:
            break
        if time.time() > end:
            return rank(out), False
        if not mentions(p, names, 10):  # a passing mention
            continue
        codex = root in p.parents
        m = (next(jsonl(p), {}).get("payload") or {}) if codex else {}
        where = m.get("cwd") if codex else claude_cwd(p)
        if where and m.get("source") != "exec" and not m.get("parent_thread_id") and messages(parse_codex if codex else parse_claude, p):
            out[str(where)] = out.get(str(where), 0) + 1
    return rank(out), True


def rank(folders):
    return [{"folder": k, "sessions": v} for k, v in sorted(folders.items(), key=lambda x: -x[1])]


def grok_files(_):
    root = os.environ.get("AGENT_TRANSCRIPTS")  # this project's folder, set only inside Grok
    return [(parse_grok, p) for p in Path(root).glob("*/*.jsonl") if p.stem == p.parent.name] if root else []


def find(cwd, also=(), plain=None):
    """Every session of this project, from every agent CLI, oldest first, and the files they are in."""
    if plain:
        files = [("files", parse_plain, p) for p in Path(plain).glob("*.jsonl")]
    else:
        tools = (("claude", claude_files), ("codex", codex_files), ("grok", grok_files))
        own = list(dict.fromkeys([cwd, *worktrees(cwd)]))
        files = [(tool, parse, p) for d in own for tool, get in tools for parse, p in get(d)]
        # Another folder can hold work on other things, which has no place in this repo.
        names = names_of(cwd)
        files += [(tool, parse, p) for d in also for tool, get in tools[:2] for parse, p in get(d) if mentions(p, names)]
    out, seen = [], set()
    for tool, parse, p in files:
        if p in seen:
            continue
        seen.add(p)
        ms = messages(parse, p)
        if ms:
            out.append({"id": short_id(p.stem), "tool": tool, "at": ms[0]["at"], "last": ms[-1]["at"], "messages": ms})
    return sorted(out, key=lambda s: str(s["at"])), seen


def short_id(stem):
    """Codex names end in the id; the others are the id."""
    m = re.search(r"([0-9a-f]{8})-[0-9a-f]{4}-([0-9a-f])[0-9a-f]{3}-[0-9a-f]{4}-([0-9a-f]{12})$", stem)
    if not m:
        return re.sub(r"[^A-Za-z0-9_-]", "-", stem)[:24]
    return m.group(3)[-8:] if m.group(2) == "7" else m.group(1)  # v7 ids start with the time, so they look alike
