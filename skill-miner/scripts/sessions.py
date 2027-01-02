"""Read the sessions that agent CLIs save, as numbered messages with who said them and when."""
import datetime as dt, json, os, re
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


# Most of a transcript is tool output and bookkeeping. Look for these before parsing a line: it is many times faster.
WANTED = re.compile(rb'"type": ?"(?:user|assistant|session_meta|message|function_call|custom_tool_call)"|"queued_command"|"role": ?"(?:user|assistant)"')


def jsonl(path, longest=2_000_000):
    with open(path, "rb") as f:
        for line in f:
            if len(line) > longest or not WANTED.search(line):
                continue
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
            if picked and "user did not answer" not in str(picked):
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
OWN_RUN = re.compile(r"You are the (intent )?miner\b|check-check/runs/|/(?:visual-audit|skill-miner)/[^\s]*miner[^\s/]*\.md")


def messages(parse, path):
    """Number every message. Transcripts only grow, so a number keeps its meaning."""
    out, day = [], dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")
    for role, text, at in parse(path):
        text = scrub(re.sub(r"<system-reminder>.*?</system-reminder>", "", text or "", flags=re.S)).strip()
        if text:
            out.append({"n": len(out) + 1, "role": role, "text": text, "at": at or day})
    first = next((m["text"] for m in out if m["role"] == "user"), None)
    return [] if first is None or OWN_RUN.search(first[:3000]) else out


def short_id(stem):
    """Codex names end in the id; the others are the id."""
    m = re.search(r"([0-9a-f]{8})-[0-9a-f]{4}-([0-9a-f])[0-9a-f]{3}-[0-9a-f]{4}-([0-9a-f]{12})$", stem)
    if not m:
        return re.sub(r"[^A-Za-z0-9_-]", "-", stem)[:24]
    return m.group(3)[-8:] if m.group(2) == "7" else m.group(1)  # v7 ids start with the time, so they look alike
