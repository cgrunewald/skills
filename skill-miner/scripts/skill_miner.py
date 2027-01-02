#!/usr/bin/env python3
"""Look at every agent session on this computer and every installed skill, and keep a list of what to change. Needs only Python 3.9+.

Nothing leaves this computer and nothing goes into a project: the index, the proposals and removed skills are in the state folder.
"""
import argparse, collections, concurrent.futures as cf, datetime as dt, fcntl, hashlib, json, os, re, shlex, shutil, subprocess, sys, time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions as S

SKILL = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("SKILL_MINER_HOME") or Path.home())  # the tests and evals use a made-up one
OWN_HOME = HOME == Path.home()
STATE = Path(os.environ.get("SKILL_MINER_STATE") or Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / "skill-miner")
CLAUDE = Path((OWN_HOME and os.environ.get("CLAUDE_CONFIG_DIR")) or HOME / ".claude")
CODEX = Path((OWN_HOME and os.environ.get("CODEX_HOME")) or HOME / ".codex")
GROK = HOME / ".grok"
DAY = 86400
KINDS = {"create": "New skills", "change": "Skills to change", "install": "Skills to install", "merge": "Skills to merge", "delete": "Skills to remove", "rule": "Better as a rule than a skill"}


def die(msg):
    sys.exit("skill-miner: " + msg)


class Bad(ValueError):
    pass


def need(ok, msg):
    if not ok:
        raise Bad(msg)


def read(name, default=None):
    try:
        return json.loads((STATE / name).read_text())
    except (OSError, ValueError):
        return default


def save(name, value):
    p = STATE / name
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = p.with_name(f".{p.name}.{os.getpid()}")
    tmp.touch(mode=0o600)
    tmp.write_text(json.dumps(value, ensure_ascii=False))
    tmp.replace(p)


when = lambda at: dt.datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
day = lambda t: dt.date.fromtimestamp(t).isoformat() if t else "never"
plain = lambda t: re.sub(r"\s+", " ", t.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')).strip().lower()


# --- sessions ----------------------------------------------------------------

INSTALLED = re.compile(r"(?:\.(?:claude|codex|agents|grok)/(?:[\w.-]+/)*?skills|plugins/cache/[\w./-]+?/skills)/(?:\.system/|synced/[\w-]+/)?([\w-]+)/SKILL\.md")
WRITES = re.compile(r"\b(rm|cp|mv|ln|tee|apply_patch|mkdir)\b|(?<![0-9&])>{1,2}\s*[^&\s]")
DULL = set("cd ls cat sed grep rg find echo head tail wc pwd sleep true test awk sort uniq printf export set mkdir rm cp mv for do done if then fi else while tr cut xargs which touch chmod ps kill date".split())

CODE = set("import from def class return if elif else for while with try except raise assert print break continue pass const let var function async await case esac local in not and or timeout sudo wait exit python python3 node bash sh zsh".split())


def shapes(command):
    """"git push -u origin x && gh pr create ..." -> {"git push", "gh pr create"}"""
    out = set()
    command = re.sub(r"<<-?\s*['\"]?(\w+)['\"]?.*?^\s*\1\s*$", "", command, flags=re.S | re.M)
    for part in re.split(r"&&|\|\||[;|\n]", command):
        w = [x for x in part.split() if not re.match(r"^\w+=", x)]
        if not w or w[0] in DULL or not re.fullmatch(r"[a-z][\w.-]*", w[0]):
            continue
        sub = []
        for x in w[1:3]:
            if not re.fullmatch(r"[a-z][a-z-]+", x):
                break
            sub.append(x)
        if sub and w[0] not in CODE:  # "git push" says something, "python3" does not
            out.add(" ".join([w[0]] + sub[:2 if w[0] == "gh" else 1]))
    return out


def scan_file(job):
    """One transcript -> what the user said, which skills were used, and what kinds of commands ran."""
    tool, path, size, mtime = job
    path, used, ran, cwd = Path(path), [], set(), [None]

    def look(e):
        cwd[0] = cwd[0] or e.get("cwd")
        at, calls = e.get("timestamp"), []
        p = e.get("payload") or {}
        if e.get("type") == "session_meta":
            cwd[0] = p.get("cwd")
            if p.get("source") == "exec" or p.get("parent_thread_id"):
                raise StopIteration
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        for b in msg.get("content") or [] if isinstance(msg.get("content"), list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                i = b.get("input") if isinstance(b.get("input"), dict) else {}
                if b.get("name") == "Skill":
                    used.append({"skill": str(i.get("skill")), "at": at, "by": "agent"})
                elif b.get("name") == "Read":
                    calls.append("cat " + str(i.get("file_path")))
                elif b.get("name") == "Bash":
                    calls.append(str(i.get("command")))
        if p.get("type") in ("function_call", "custom_tool_call"):
            calls.append(str(p.get("arguments") or p.get("input") or ""))
        for c in calls:
            ran.update(shapes(c))
            if not WRITES.search(c):
                used.extend({"skill": n, "at": at, "by": "agent"} for n in set(INSTALLED.findall(c)))
        text = S.texts(msg.get("content")) if e.get("type") == "user" and not e.get("isMeta") else ""
        for n in re.findall(r"<command-name>/?([\w:-]+)</command-name>", text[:2000]):
            used.append({"skill": n, "at": at, "by": "user"})

    def tapped(p):
        for e in S_JSONL(p):
            try:
                look(e)
            except StopIteration:
                return
            yield e
    S_JSONL, S.jsonl = S.jsonl, tapped
    try:
        ms = S.messages({"claude": S.parse_claude, "codex": S.parse_codex, "grok": S.parse_grok}[tool], path)
    finally:
        S.jsonl = S_JSONL
    keep = []
    for i, m in enumerate(ms):
        if m["role"] == "user":
            keep.append({"n": m["n"], "at": m["at"], "text": m["text"][:6000], "after": ms[i - 1]["text"][-400:] if i and ms[i - 1]["role"] == "assistant" else ""})
    # Reading the same skill again within a session is one use.
    once = {}
    for u in used:
        u["skill"] = S.scrub(u["skill"])
        if u["skill"] not in once or u["by"] == "user":
            once[u["skill"]] = u
    return {"v": 2, "size": size, "mtime": mtime, "tool": tool, "id": S.short_id(path.stem), "cwd": S.scrub(str(cwd[0] or "")), "file": str(path), "messages": keep, "skills": list(once.values()) if ms else [], "ran": sorted(ran)}


def transcripts():
    for p in (CLAUDE / "projects").glob("*/*.jsonl"):
        yield "claude", p
    for p in (CODEX / "sessions").rglob("*.jsonl"):
        yield "codex", p
    for p in GROK.glob("agent-host/projects/*/agent-transcripts/*/*.jsonl"):
        if p.stem == p.parent.name:
            yield "grok", p


def read_all(todo, jobs):
    try:
        ex = cf.ProcessPoolExecutor(jobs)
    except (OSError, ImportError, NotImplementedError):  # the sandboxes of agents do not allow the locks that this needs
        for name, job in todo:
            yield name, scan_file(job)
        return
    with ex:
        futs = {ex.submit(scan_file, job): name for name, job in todo}
        for f in cf.as_completed(futs):
            yield futs[f], f.result()


def index(since, jobs=4):
    """Read what is new or has grown; the rest comes from the last time."""
    todo, out = [], []
    for tool, p in transcripts():
        st = p.stat()
        if st.st_mtime < since:
            continue
        name = f"index/{hashlib.sha256(str(p).encode()).hexdigest()[:20]}.json"
        old = read(name)
        if old and old.get("v") == 2 and (old["size"], old["mtime"]) == (st.st_size, st.st_mtime):
            out.append(old)
        else:
            todo.append((name, (tool, str(p), st.st_size, st.st_mtime)))
    todo.sort(key=lambda x: -x[1][2])
    if todo:
        start = time.time()
        print(f"Reading {len(todo)} sessions, {sum(j[2] for _, j in todo) / 1e9:.1f} GB ({len(out)} are known)", file=sys.stderr)
        for i, (name, got) in enumerate(read_all(todo, jobs)):
            save(name, got)
            out.append(got)
            if time.time() - start > 10:
                start = time.time()
                print(f"  {i + 1} of {len(todo)}", file=sys.stderr, flush=True)
    return once_each(out)


def once_each(sessions):
    """A session that was branched or resumed elsewhere starts with a copy of the other one. Count what was said once."""
    said, used, out = set(), set(), []
    for s in sorted(sessions, key=lambda s: s["mtime"]):
        ms = [m for m in s["messages"] if (m["at"], m["text"]) not in said]
        said |= {(m["at"], m["text"]) for m in s["messages"]}
        us = [u for u in s["skills"] if not u["at"] or (u["skill"], u["at"]) not in used]
        used |= {(u["skill"], u["at"]) for u in s["skills"]}
        if ms:
            out.append({**s, "messages": ms, "skills": us, "ran": s["ran"] if len(ms) > len(s["messages"]) / 2 else []})
    return sorted(out, key=lambda s: str(s["messages"][0]["at"]))


# --- skills ------------------------------------------------------------------

def frontmatter(p):
    try:
        text = p.read_text(errors="replace")
    except OSError:
        return None
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    d = re.search(r"^description:[ \t]*(.*(?:\n[ \t]+.*)*)", m.group(1), re.M) if m else None
    return {"description": re.sub(r"\s+", " ", re.sub(r"^[>|][+-]?\s", "", d.group(1)).strip()).strip("\"'") if d else "", "words": len(text.split())}


def repo_of(p):
    r = subprocess.run(["git", "-C", str(p), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def inventory(projects=()):
    """Every skill an agent on this computer can see: {name: {...}}. A skill installed in two places is one skill."""
    out, real = {}, {}

    def add(folder, owner, where, group=None):
        for p in sorted(folder.glob("*/SKILL.md")) if folder.is_dir() else []:
            d, key = p.parent, p.resolve()
            if d.name.startswith("."):
                continue
            if key in real:
                real[key]["places"].append(str(d))
                continue
            fm = frontmatter(p)
            if fm is None:
                continue
            name = f"{group}:{d.name}" if group else d.name
            if name in out and owner == "synced":  # the same one again, for another account
                out[name]["places"].append(str(d))
                continue
            if name in out:  # a different skill with the same name
                name = f"{name}@{where}"
            born = d.lstat()
            out[name] = real[key] = {"name": name, "owner": owner, "where": where, "places": [str(d)], "source": str(key.parent), "repo": repo_of(key.parent) if owner == "yours" else None,
                                     "installed": getattr(born, "st_birthtime", born.st_mtime), **fm}
        for d in folder.iterdir() if folder.is_dir() and owner == "yours" else []:
            if d.is_symlink() and not d.exists():
                out.setdefault(d.name, {"name": d.name, "owner": owner, "where": where, "places": [str(d)], "source": os.readlink(d), "repo": None, "installed": d.lstat().st_mtime, "description": "", "words": 0, "broken": True})
    add(CLAUDE / "skills", "yours", "claude")
    for d in sorted((CLAUDE / "skills/synced").glob("*")):
        add(d, "synced", "claude.ai", "anthropic-skills")
    add(CODEX / "skills", "yours", "codex")
    add(HOME / ".agents/skills", "yours", "agents")
    add(GROK / "skills", "yours", "grok")
    add(CODEX / "skills/.system", "built in", "codex")
    enabled = {}
    for f in (CLAUDE / "settings.json", CLAUDE / "settings.local.json"):
        try:
            enabled.update(json.loads(f.read_text()).get("enabledPlugins") or {})
        except (OSError, ValueError):
            pass
    try:
        plugins = json.loads((CLAUDE / "plugins/installed_plugins.json").read_text()).get("plugins") or {}
    except (OSError, ValueError):
        plugins = {}
    for full, installs in plugins.items():
        if enabled.get(full) and installs:
            add(Path(installs[0]["installPath"]) / "skills", "plugin", full, full.split("@")[0])
    for p in sorted((CLAUDE / "commands").rglob("*.md")):  # /group:name. Agents carry these descriptions too
        group = p.parent.name if p.parent != CLAUDE / "commands" else None
        if fm := frontmatter(p):
            name = f"{group}:{p.stem}" if group else p.stem
            out.setdefault(name, {"name": name, "owner": "command", "where": str(p.parent), "places": [str(p)], "source": str(p), "repo": None, "installed": getattr(p.stat(), "st_birthtime", p.stat().st_mtime), **fm})
    for c in projects:
        for d in (".claude/skills", ".agents/skills"):
            if (Path(c) / d).is_dir() and Path(c) != HOME:
                add(Path(c) / d, "project", str(c))
    return out


def find_skill(skills, name):
    """An agent may say "rca", "plugin:rca" or the folder's name."""
    if name in skills:
        return name
    tail = [k for k in skills if k.split("@")[0].split(":")[-1] == name.split(":")[-1]]
    return tail[0] if len(tail) == 1 or tail and ":" not in name else None


def candidates(folders, skills):
    """Skills in a folder of skills that are not installed."""
    have = {s["source"] for s in skills.values()}
    out = {}
    for f in folders or []:
        for p in sorted(Path(f).expanduser().resolve().glob("*/SKILL.md")):
            if str(p.parent) not in have and (fm := frontmatter(p)):
                out[p.parent.name] = {"name": p.parent.name, "source": str(p.parent), **fm}
    return out


# --- what stands out ---------------------------------------------------------

PUSHBACK = re.compile(r"\b(no,|nope|stop|don'?t|do not|never|always|again|i (?:already )?(?:said|told|asked)|like i said|instead|wrong|not what|why (?:did|are|is|do) you|you (?:forgot|missed|didn'?t|should)|we use|"
                      r"use .{1,30} not |from now on|every time|remember|still (?:not|doesn|broken|fail|see|get)|undo|revert)", re.I)


def tokens(t):
    return re.findall(r"[a-z0-9][a-z0-9'-]*", re.sub(r"https?://\S+|[~/][\w./-]{6,}|`[^`]*`", " ", t.lower()))


def repeats(sessions, least=3):
    """Requests that were typed nearly the same way in several sessions."""
    items, by = [], collections.defaultdict(list)
    for s in sessions:
        for m in s["messages"]:
            w = tokens(m["text"][:1500])
            if 3 <= len(w) <= 90 and not m["text"].startswith("("):
                grams = {" ".join(w[i:i + 2]) for i in range(len(w) - 1)}
                for g in grams:
                    by[g].append(len(items))
                items.append((s, m, grams))
    parent = list(range(len(items)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, (_, _, grams) in enumerate(items):
        near = collections.Counter(j for g in grams if len(by[g]) < 400 for j in by[g] if j < i)
        for j, n in near.items():
            if n / (len(grams) + len(items[j][2]) - n) >= 0.5:
                parent[root(i)] = root(j)
    groups = collections.defaultdict(list)
    for i, (s, m, _) in enumerate(items):
        groups[root(i)].append((s, m))
    out = []
    for g in groups.values():
        ids = {s["id"] for s, _ in g}
        if len(ids) >= least:
            out.append({"sessions": len(ids), "projects": len({s["cwd"] for s, _ in g}), "times": len(g), "text": min((m["text"] for _, m in g), key=len)[:300], "refs": [f"{s['id']}#{m['n']}" for s, m in g][:8]})
    return sorted(out, key=lambda x: (-x["sessions"], -x["times"]))


def usage(sessions, skills):
    """{name: {sessions, by_user, last, pushback}}. Pushback is what the user objected to soon after a skill was used."""
    out, unknown = {}, collections.Counter()
    for s in sessions:
        for u in s["skills"]:
            name = find_skill(skills, u["skill"])
            if not name:
                unknown[u["skill"]] += 1
                continue
            o = out.setdefault(name, {"sessions": 0, "by_user": 0, "last": 0, "pushback": []})
            o["sessions"] += 1
            o["by_user"] += u["by"] == "user"
            t = when(u["at"]) if u["at"] else s["mtime"]
            o["last"] = max(o["last"], t)
            later = [m for m in s["messages"] if u["at"] and when(m["at"]) > t][:3]
            o["pushback"] += [{"ref": f"{s['id']}#{m['n']}", "text": m["text"][:300]} for m in later if PUSHBACK.search(m["text"][:400])]
    return out, unknown


# --- commands ----------------------------------------------------------------

def cmd_scan(a):
    now = time.time()
    since = now - a.days * DAY
    sessions = index(since, a.jobs)
    sessions = [{**s, "messages": [m for m in s["messages"] if when(m["at"]) >= since]} for s in sessions]
    sessions = [s for s in sessions if s["messages"]]
    if a.project:
        sessions = [s for s in sessions if any(x in s["cwd"] for x in a.project)]
    if not sessions:
        die("no sessions in that time")
    cwds = sorted({s["cwd"].replace("~", str(HOME), 1) for s in sessions if s["cwd"]})
    skills = inventory(cwds)
    more = candidates(a.candidates, skills)
    use, unknown = usage(sessions, skills)
    first = min(when(s["messages"][0]["at"]) for s in sessions)
    for n, s in skills.items():
        s.update({"uses": 0, "last": None, "by_user": 0, "pushback": []})
        if n in use:
            s.update(uses=use[n]["sessions"], last=use[n]["last"], by_user=use[n]["by_user"], pushback=use[n]["pushback"])
        s["watched"] = int((now - max(first, s["installed"])) / DAY)
    save("scan.json", {"at": now, "days": a.days, "first": first, "skills": skills, "candidates": more, "sessions": [s["id"] for s in sessions], "reviewed": []})
    save("messages.json", {f"{s['id']}#{m['n']}": {"text": m["text"], "at": m["at"], "session": s["id"], "cwd": s["cwd"]} for s in sessions for m in s["messages"]})
    facts = write_facts(sessions, skills, more, unknown, a.days)
    prompts, left = write_parts(sessions, a.miners, a.budget)
    print(json.dumps({"sessions": len(sessions), "messages": sum(len(s["messages"]) for s in sessions), "by_tool": dict(collections.Counter(s["tool"] for s in sessions)), "from": day(first),
                      "skills": dict(collections.Counter(s["owner"] for s in skills.values())), "never_used_here": sum(not s["uses"] for s in skills.values()), "not_installed": len(more),
                      "facts": str(facts), "miner_prompts": prompts, "messages_left_out": left}, indent=2))


def write_facts(sessions, skills, more, unknown, days):
    L = [f"# Facts about the last {days} days", "", f"{len(sessions)} sessions in {len({s['cwd'] for s in sessions})} folders. Numbers such as `a1b2c3d4#12` are messages: `SM say a1b2c3d4#12` prints one whole.", "", "## Skills an agent can see", "",
         "`uses` counts sessions that loaded the skill. A skill that was installed a short time ago has had little chance to be used.", "", "| Skill | Owner | Uses | Last | Installed for | Words | What it says it is for |", "|---|---|---|---|---|---|---|"]
    for s in sorted(skills.values(), key=lambda s: (-s["uses"], s["owner"], s["name"])):
        L.append(f"| {s['name']} | {s['owner']} | {s['uses']}{' (' + str(s['by_user']) + ' by the user)' if s['by_user'] else ''} | {day(s['last'])} | {int((time.time() - s['installed']) / DAY)} days | {s['words']} | {'BROKEN LINK to ' + s['source'] if s.get('broken') else s['description'][:260].replace('|', '/')} |")
    cost = sum(len(s["description"]) for s in skills.values() if s["owner"] != "project")
    L += ["", f"The descriptions together are about {cost // 4} tokens, and agents carry them in every session.", ""]
    if more:
        L += ["## Skills the user has but did not install", ""] + [f"- **{c['name']}**: {c['description'][:300]}" for c in more.values()] + [""]
    if unknown:
        L += ["## Used, but not among the installed ones now", "", ", ".join(f"{k} ({v})" for k, v in unknown.most_common(30)), ""]
    bad = [s for s in skills.values() if s["pushback"]]
    if bad:
        L += ["## What the user objected to soon after a skill was used", "", "It may have nothing to do with the skill. Read the message.", ""]
        L += [f"- {s['name']} `{p['ref']}`: {plain(p['text'])[:220]}" for s in bad for p in s["pushback"][:5]] + [""]
    L += ["## Asked for in nearly the same words, in several sessions", ""]
    L += [f"- {r['sessions']} sessions, {r['projects']} folders: \"{plain(r['text'])[:260]}\" ({', '.join(r['refs'])})" for r in repeats(sessions)[:50]] or ["Nothing."]
    ran = collections.Counter(c for s in sessions for c in s["ran"])
    L += ["", "## Commands agents ran, by number of sessions", "", ", ".join(f"`{k}` {v}" for k, v in ran.most_common(60) if v > 2), ""]
    p = STATE / "work/facts.md"
    shutil.rmtree(STATE / "work", ignore_errors=True)
    p.parent.mkdir(parents=True, mode=0o700)
    p.write_text("\n".join(L))
    return p


def write_parts(sessions, miners, budget):
    """Give each miner whole folders of work, so that it sees what repeats there. Newest messages win when there are too many."""
    blocks, room, left = collections.defaultdict(list), miners * budget, 0
    for s in sorted(sessions, key=lambda s: str(s["messages"][-1]["at"]), reverse=True):
        text = [f"## Session {s['id']}, {str(s['messages'][0]['at'])[:10]}, {s['tool']}" + (f", used {', '.join(u['skill'] for u in s['skills'])}" if s["skills"] else "")]
        for m in s["messages"]:
            t = m["text"] if len(m["text"]) <= 1200 else m["text"][:900] + f" [… {len(m['text']) - 1100} more characters] " + m["text"][-200:]
            short = len(tokens(t)) < 12 and m["after"]
            text.append(f"`{s['id']}#{m['n']}` " + (f"(the agent had said: …{plain(m['after'])[-160:]}) " if short else "") + t)
        size = sum(map(len, text))
        if size > room:
            left += len(s["messages"])
            continue
        room -= size
        blocks[s["cwd"]].append(("\n\n".join(text), size))
    bins = [[0, []] for _ in range(min(miners, (miners * budget - room) // budget + 1))]
    for cwd, bs in sorted(blocks.items(), key=lambda x: -sum(b[1] for b in x[1])):
        chunk, size = [], 0
        for b, n in bs + [(None, 0)]:
            if chunk and (b is None or size + n > budget * 1.1):  # one big folder can need several miners
                to = min(bins, key=lambda x: x[0])
                to[0] += size
                to[1].append(f"# Folder {cwd or 'unknown'}\n\n" + "\n\n".join(reversed(chunk)))
                chunk, size = [], 0
            if b:
                chunk.append(b)
                size += n
    prompts = []
    decided = [p for p in load().values() if p.get("decision")]
    for i, (_, texts) in enumerate([b for b in bins if b[1]]):
        files, part, size = [], [], 0
        pieces = [x for t in texts for x in re.split(r"(?=^## Session )", t, flags=re.M)]
        for x in pieces + [None]:
            if part and (x is None or size + len(x) > 45000):
                f = STATE / f"work/miner-{i + 1}-part-{len(files) + 1}.md"
                f.write_text("".join(part))
                files.append(str(f))
                part, size = [], 0
            if x:
                part.append(x if x.endswith("\n") else x + "\n\n")
                size += len(x)
        text = (SKILL / "prompts/miner.md").read_text()
        for k, v in {"{SM}": shlex.quote(str(Path(__file__).resolve())), "{FACTS}": str(STATE / "work/facts.md"), "{FILES}": "\n".join(f"- {f}" for f in files), "{N}": str(i + 1),
                     "{DECIDED}": "The user already decided these. Do not propose them again unless something new happened since:\n\n" + "\n".join(f"- {p['kind']} {p['skill']}: {p['decision']['answer']}" + (f", \"{p['decision']['why']}\"" if p["decision"].get("why") else "") for p in decided) if decided else ""}.items():
            text = text.replace(k, v)
        p = STATE / f"work/miner-{i + 1}.md"
        p.write_text(text)
        prompts.append(str(p))
    return prompts, left


def load():
    return {p["id"]: p for p in read("proposals.json", [])}


class Lock:
    def __enter__(self):
        STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.f = open(STATE / "lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *_):
        self.f.close()


def scan_now():
    s = read("scan.json")
    if not s:
        die("run scan first")
    return s


def group_of(skills, name):
    """All skills of a plugin, or all commands of a folder."""
    return [v for k, v in skills.items() if v["owner"] in ("plugin", "command") and ":" in k and k.split(":")[0] == name]


def check_proposal(p, scan, said):
    need(isinstance(p, dict), "a proposal is a JSON object")
    kind, name = p.get("kind"), p.get("skill")
    need(kind in KINDS, f"kind must be one of {', '.join(KINDS)}")
    need(isinstance(name, str) and name, "`skill` is the name of the skill")
    w, skills = f"{kind} {name}", scan["skills"]
    allowed = {"kind", "skill", "title", "why", "evidence", "draft", "into", "sure"}
    need(not set(p) - allowed, f"{w}: unknown {', '.join(sorted(set(p) - allowed))}; it can have {', '.join(sorted(allowed))}")
    for k, n in (("title", 120), ("why", 700)):
        need(isinstance(p.get(k), str) and 0 < len(p[k].strip()) <= n, f"{w}: `{k}` is text of up to {n} characters")
    need(p.get("sure") in ("high", "medium", "low"), f"{w}: `sure` is high, medium or low")
    out, ev = dict(p), []
    for q in p.get("evidence", []):
        need(isinstance(q, dict) and isinstance(q.get("text"), str) and isinstance(q.get("ref"), str), f'{w}: evidence is a list of {{"ref": "a1b2c3d4#12", "text": "exact words"}}')
        m = said.get(q["ref"])
        need(m, f"{w}: there is no message {q['ref']}")
        need(len(q["text"]) <= 300, f"{w}: keep a quote under 300 characters")
        pos, body = 0, plain(m["text"])
        for part in [plain(x) for x in re.split(r"…|\.\.\.", q["text"]) if plain(x)] or [None]:
            need(part, f"{w}: empty quote")
            pos = body.find(part, pos)
            need(pos >= 0, f"{w}: {q['ref']} does not say \"{part[:100]}\". Copy the words exactly")
            pos += len(part)
        ev.append({"ref": q["ref"], "text": q["text"], "at": m["at"], "cwd": m["cwd"]})
    seen = len({q["ref"].split("#")[0] for q in ev})
    known = find_skill(skills, name)
    s = skills.get(known) if known else None
    if kind == "create":
        need(re.fullmatch(r"[a-z0-9][a-z0-9-]{1,47}", name), f"{w}: a name has lowercase letters, digits and hyphens")
        need(not s, f"{w}: {known} exists already; propose a change to it")
        need(name not in scan["candidates"], f"{w}: the user has this skill but did not install it; propose install")
        need(seen >= 3, f"{w}: quotes from {seen} session{'s' * (seen != 1)}. A skill needs the same need in at least 3, or it is not a habit yet")
        need(isinstance(p.get("draft"), str) and len(p["draft"]) >= 200, f"{w}: needs `draft`: the description line, and the steps or rules the skill would have")
    elif kind == "rule":
        need(seen >= 2, f"{w}: a rule needs quotes from at least 2 sessions")
        need(p.get("draft"), f"{w}: needs `draft`: the rule in one or two sentences, and where it belongs")
    elif kind == "install":
        need(name in scan["candidates"], f"{w}: not among the skills that the user has and did not install")
        need(seen >= 2, f"{w}: needs quotes from at least 2 sessions in which it would have helped")
    else:
        group = group_of(skills, name) if kind == "delete" else []
        need(s or group, f"{w}: no such skill")
        if kind == "change":
            need(ev, f"{w}: needs a quote that shows the problem")
            need(p.get("draft"), f"{w}: needs `draft`: what to add, cut or reword, in the skill's own words")
            need(s["owner"] in ("yours", "project", "command"), f"{w}: it belongs to {s['owner']} ({s['where']}), and an update would undo the change. Propose a rule, or a skill of the user's own")
        else:
            into = find_skill({**skills, **{k: 1 for k in scan["candidates"]}}, p["into"]) if p.get("into") else None
            need(not p.get("into") or into and into != known, f"{w}: `into` must be another skill that exists")
            need(kind != "merge" or into, f"{w}: needs `into`")
            if kind == "delete":
                parts = group or [s]
                need(not (s and s["owner"] == "plugin"), f"{w}: one skill of a plugin cannot be removed. Name the plugin, {known and known.split(':')[0]}, if none of its skills are worth having")
                if not all(x.get("broken") for x in parts) and not into:
                    uses, watched = sum(x["uses"] for x in parts), min(x["watched"] for x in parts)
                    need(uses == 0, f"{w}: it was used in {uses} sessions. Say what takes its place in `into`, or propose a change")
                    need(watched >= 21, f"{w}: there are only {watched} days to judge by. Too early to say that it is not used")
    if s:
        out["skill"] = known
    out["evidence"] = ev
    return json.loads(S.scrub(json.dumps(out, ensure_ascii=False)))


def cmd_propose(a):
    try:
        ps = json.load(sys.stdin)
    except ValueError as e:
        die(f"the input is not valid JSON: {e}")
    ps = ps if isinstance(ps, list) else [ps]
    with Lock():
        scan, said, have = scan_now(), read("messages.json", {}), load()
        new = []
        for p in ps:
            p = check_proposal(p, scan, said)
            same = next((h for h in have.values() if (h["kind"], h["skill"]) == (p["kind"], p["skill"]) and not h.get("done")), None)
            if same and same.get("decision") and not [q for q in p["evidence"] if when(q["at"]) > same["decision"]["at"]]:
                raise Bad(f"{p['kind']} {p['skill']}: the user said {same['decision']['answer']} to this, and nothing new has happened since")
            if same:  # two miners saw the same thing: keep both sets of evidence
                refs = {q["ref"] for q in p["evidence"]}
                p["evidence"] += [q for q in same["evidence"] if q["ref"] not in refs]
            p["id"] = same["id"] if same else f"p{max([int(k[1:]) for k in have] + [0]) + 1}"
            p["at"], have[p["id"]] = time.time(), p
            new.append(f"{p['id']} {p['kind']} {p['skill']}" + (" (joined with the one that was there)" if same else ""))
        save("proposals.json", list(have.values()))
    print("\n".join(new))


def cmd_drop(a):
    with Lock():
        have = load()
        need(a.id in have and not have[a.id].get("decision"), f"{a.id} is not an open proposal")
        have.pop(a.id)
        save("proposals.json", list(have.values()))


def cmd_reviewed(a):
    with Lock():
        s = scan_now()
        s["reviewed"] = sorted({*s["reviewed"], a.miner})
        save("scan.json", s)


def cmd_say(a):
    said = read("messages.json", {})
    for r in a.ref:
        need(r in said, f"no message {r}")
        print(f"{r} {said[r]['at'][:10]} {said[r]['cwd']}\n{said[r]['text']}\n")


def cmd_decide(a):
    with Lock():
        have = load()
        need(a.id in have, f"no proposal {a.id}")
        have[a.id]["decision"] = {"answer": a.answer, "why": a.why, "at": time.time()}
        have[a.id]["done"] = a.answer == "done"
        save("proposals.json", list(have.values()))


def cmd_report(a):
    scan, have = scan_now(), load()
    if a.json:
        print(json.dumps(list(have.values()), indent=1, ensure_ascii=False))
        return
    skills, used = scan["skills"], [s for s in scan["skills"].values() if s["uses"]]
    miners = len(list((STATE / "work").glob("miner-?.md")) + list((STATE / "work").glob("miner-??.md")))
    L = ["# Skill check-up", "", f"{len(scan['sessions'])} sessions since {day(scan['first'])}. {len(skills)} skills installed, {len(used)} of them used."]
    if len(scan["reviewed"]) < miners:
        L.append(f"**Not complete:** {len(scan['reviewed'])} of {miners} parts of the sessions were read.")
    open_ = [p for p in have.values() if not p.get("decision") or p["decision"]["answer"] == "later"]
    for kind, title in KINDS.items():
        ps = sorted((p for p in open_ if p["kind"] == kind), key=lambda p: (["high", "medium", "low"].index(p["sure"]), -len(p["evidence"])))
        if ps:
            L += ["", f"## {title}"]
        for p in ps:
            s, g = skills.get(p["skill"]), group_of(skills, p["skill"])
            n = len({q["ref"].split("#")[0] for q in p["evidence"]})
            L += ["", f"### {p['id']}. {p['skill']}: {p['title']}", "", p["why"] + (f" Goes into **{p['into']}**." if p.get("into") else ""), "",
                  f"Sure: {p['sure']}." + (f" Seen in {n} session{'s' * (n != 1)}." if n else "") + (f" Used in {s['uses']} sessions, last {day(s['last'])}, watched for {s['watched']} days." if s else f" {len(g)} parts, used in {sum(x['uses'] for x in g)} sessions, watched for {min(x['watched'] for x in g)} days." if g else "")]
            L += [f"- \"{q['text']}\" ({str(q['at'])[:10]}, {q['cwd'].split('/')[-1]})" for q in p["evidence"][:5]]
            if p.get("draft"):
                L += ["", "```", p["draft"].strip(), "```"]
    if not open_:
        L += ["", "Nothing to change."]
    done = [p for p in have.values() if p not in open_]
    if done:
        L += ["", "## Decided earlier", ""] + [f"- {p['kind']} {p['skill']}: {p['decision']['answer']}" + (f", {p['decision']['why']}" if p["decision"].get("why") else "") for p in done]
    (STATE / "report.md").write_text("\n".join(L) + "\n")
    print("\n".join(L) + f"\n\nSaved in {STATE / 'report.md'}")


def cmd_remove(a):
    """Take a skill out so that it can be put back. A link is unlinked and its source stays; a folder is moved."""
    scan = scan_now()
    name, group = find_skill(scan["skills"], a.skill), group_of(scan["skills"], a.skill)
    need(name or group, f"no skill {a.skill}")
    s = scan["skills"][name] if name else {**group[0], "places": [group[0]["where"]]}
    name = name or a.skill
    need(s["owner"] in ("yours", "command"), {"plugin": f"{name} comes with the plugin {s['where']}. Turn the plugin off with /plugin", "synced": f"{name} is synced from claude.ai. Turn it off there, in the settings",
                                 "built in": f"{name} is built into {s['where']}", "project": f"{name} belongs to the project {s['where']}; remove it in that repo"}.get(s["owner"], ""))
    to = STATE / "removed" / f"{re.sub('[@:]', '-', name)}-{dt.datetime.now():%Y%m%d-%H%M%S}"
    undo = []
    for place in map(Path, sorted(s["places"], key=lambda x: not Path(x).is_symlink())):
        if place.is_symlink():
            undo.append(f"ln -s {shlex.quote(os.readlink(place))} {shlex.quote(str(place))}")
            place.unlink()
        elif place.exists():
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(place), to)
            undo.insert(0, f"mv {shlex.quote(str(to))} {shlex.quote(str(place))}")
    need(undo, f"{name} is already gone")
    with open(STATE / "removed.log", "a") as f:
        f.write(f"{dt.datetime.now():%F %T} {name}: {' && '.join(undo)}\n")
    print(f"{name} is out. To put it back:\n  {' && '.join(undo)}")


def main():
    ap = argparse.ArgumentParser(prog="skill_miner.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    arg = lambda *n, **k: (n, k)

    def cmd(name, fn, text, *args):
        p = sub.add_parser(name, help=text)
        p.set_defaults(fn=fn)
        for names, kw in args:
            p.add_argument(*names, **kw)
    cmd("scan", cmd_scan, "read the sessions and the skills, and write the miners' prompts", arg("--days", type=int, default=60), arg("--project", action="append", metavar="TEXT", help="only folders with this in their path"),
        arg("--candidates", action="append", metavar="FOLDER", help="a folder of skills that the user has but may not have installed"), arg("--miners", type=int, default=4),
        arg("--budget", type=int, default=160_000, help="characters for each miner"), arg("--jobs", type=int, default=4))
    cmd("say", cmd_say, "print messages whole", arg("ref", nargs="+"))
    cmd("propose", cmd_propose, "add proposals (JSON on stdin)")
    sub.choices["propose"].description = ('One object or a list: {"kind": "create|change|install|merge|delete|rule", "skill": name, "title": "up to 120 characters", "why": "up to 700", '
                                          '"evidence": [{"ref": "a1b2c3d4#12", "text": "exact words"}], "draft": "new text, for create, change and rule", "into": "another skill, for merge or a replaced one", "sure": "high|medium|low"}. '
                                          'The same kind and skill again replaces the text and keeps the quotes.')
    cmd("drop", cmd_drop, "take back an open proposal", arg("id"))
    cmd("reviewed", cmd_reviewed, "a miner has read all its files", arg("miner"))
    cmd("report", cmd_report, "what to change, with the evidence", arg("--json", action="store_true"))
    cmd("decide", cmd_decide, "remember the user's answer", arg("id"), arg("answer", choices=["yes", "no", "later", "done"]), arg("why", nargs="?"))
    cmd("remove", cmd_remove, "take a skill out, so that it can be put back", arg("skill"))
    a = ap.parse_args()
    try:
        a.fn(a)
    except Bad as e:
        die(f"{e}\nNothing was written.")


if __name__ == "__main__":
    main()
