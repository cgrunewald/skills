#!/usr/bin/env python3
"""The journal, the live page and the question queue of visual-audit. Needs only Python 3.9+.

Everything the page shows is in <project>/docs/visual-audit/journal.jsonl, one event per line, only ever added to.
index.html beside it is built from the journal. Transcripts stay outside the project, in the state folder.
"""
import argparse, datetime as dt, fcntl, hashlib, http.server, json, os, re, secrets, shlex, signal, subprocess, sys, threading, time
import urllib.parse, webbrowser
from contextlib import contextmanager
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions as S

SKILL = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("VISUAL_AUDIT_STATE") or Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "visual-audit")
STATUS = {"requirement": ["met", "partial", "missing", "changed", "unclear"], "decision": ["current", "reversed"],
          "usecase": ["works", "partial", "planned", "unclear"]}
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}


def die(msg):
    sys.exit("visual-audit: " + msg)


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


class Audit:
    def __init__(self, project):
        self.project = Path(project).resolve()
        self.dir = self.project / "docs/visual-audit"
        self.journal = self.dir / "journal.jsonl"
        self.state = STATE / f"{self.project.name}-{hashlib.sha256(str(self.project).encode()).hexdigest()[:10]}"
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._quoted = None

    # --- journal ---

    @contextmanager
    def lock(self):
        with open(self.state / "lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def events(self):
        try:
            lines = self.journal.read_text().splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                e = json.loads(line)
            except ValueError:
                continue  # a half-written line, or a merge marker
            if isinstance(e, dict) and "t" in e:
                out.append(e)
        return out

    def write(self, make):
        """Add the events that make(state) returns, under the lock, then rebuild the page."""
        with self.lock():
            new = make(fold(self.events()))
            self.dir.mkdir(parents=True, exist_ok=True)
            torn = self.journal.exists() and self.journal.stat().st_size and not self.journal.read_bytes().endswith(b"\n")
            with open(self.journal, "a") as f:
                f.write("\n" if torn else "")
                for e in new:
                    f.write(json.dumps({"at": now(), **e}, ensure_ascii=False) + "\n")
            self.build()
        return new

    def page(self, live=None):
        data = {**view(fold(self.events())), "project": self.project.name, "live": live}
        # "<" would let text in a card close the script element.
        blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
        return (SKILL / "assets/site.html").read_text().replace("/*DATA*/null", blob)

    def build(self):
        tmp = self.dir / f".index.{os.getpid()}.{threading.get_ident()}"
        tmp.write_text(self.page())
        tmp.replace(self.dir / "index.html")

    # --- state outside the project ---

    def read(self, name, default=None):
        try:
            return json.loads((self.state / name).read_text())
        except (OSError, ValueError):
            return default

    def save(self, name, value):
        tmp = self.state / f".{name}.{os.getpid()}.{threading.get_ident()}"
        tmp.touch(mode=0o600)
        tmp.write_text(json.dumps(value, ensure_ascii=False))
        tmp.replace(self.state / name)

    def message(self, ref):
        """The message a quote points at: <session>#<number> in a transcript, or q<number> on the page."""
        if re.fullmatch(r"q\d+", ref):
            q = fold(self.events())["questions"].get(ref)
            return {"role": "user", "text": q["text"], "at": q["at"]} if q else None
        sid, _, n = ref.partition("#")
        for again in (False, True):
            if again:  # the session may have grown since it was read
                o = self.read("options.json", {})
                self.extract(o.get("also", []), o.get("plain"))
            for m in (self.read("messages.json", {}).get(sid) or {}).get("messages", []):
                if str(m["n"]) == n:
                    return m
        return None

    def quoted(self):
        """Quotes that are in the journal already, by reference and words."""
        if self._quoted is None:
            s = fold(self.events())
            lists = [r["card"].get("quotes", []) for v in s["cards"].values() for r in v if r["card"]] + [q["answer"]["quotes"] for q in s["questions"].values() if q["answer"]]
            self._quoted = {(q["ref"], plain(q["text"])): q for qs in lists for q in qs}
        return self._quoted

    def extract(self, also=(), plain=None):
        found, self.files = S.find(self.project, [Path(a).expanduser().resolve() for a in also], plain)
        self.save("messages.json", {s["id"]: s for s in found})
        self.save("options.json", {"also": list(also), "plain": plain})
        return found


def fold(events):
    """Replay the journal."""
    s = {"audits": [], "cards": {}, "questions": {}, "covered": {}}
    for e in events:
        t, n = e["t"], len(s["audits"])
        if t == "start":
            s["audits"].append({"n": n + 1, "at": e["at"], "focus": e.get("focus"), "sessions": e.get("sessions", []), "covered": [], "notes": [], "finished": None, "summary": None})
        elif t == "card":
            s["cards"].setdefault(e["card"]["id"], []).append({"audit": n, "at": e["at"], "card": e["card"], "q": e.get("q")})
        elif t == "retire" and e["id"] in s["cards"]:
            s["cards"][e["id"]].append({"audit": n, "at": e["at"], "card": None, "why": e.get("why")})
        elif t == "covered":
            s["covered"][e["session"]] = max(e["upto"], s["covered"].get(e["session"], 0))
            if s["audits"] and e["session"] not in s["audits"][-1]["covered"]:
                s["audits"][-1]["covered"].append(e["session"])
        elif t == "note" and s["audits"]:
            s["audits"][-1]["notes"].append({"at": e["at"], "text": e["text"]})
        elif t == "finish" and s["audits"]:
            s["audits"][-1].update(finished=e["at"], summary=e.get("summary"))
        elif t == "ask":
            s["questions"][e["id"]] = {"id": e["id"], "at": e["at"], "audit": n, "text": e["text"], "about": e.get("about"), "progress": [], "answer": None}
        elif t == "progress" and e["q"] in s["questions"]:
            s["questions"][e["q"]]["progress"].append(e["text"])
        elif t == "answer" and e["q"] in s["questions"]:
            s["questions"][e["q"]]["answer"] = {"at": e["at"], "title": e["title"], "blocks": e["blocks"], "quotes": e.get("quotes", []), "evidence": e.get("evidence", []), "cards": e.get("cards", [])}
    return s


def view(s):
    return {"audits": s["audits"], "cards": [{"id": k, "revisions": v} for k, v in s["cards"].items()], "questions": list(s["questions"].values())}


def current(s, upto=None):
    """The cards as they stood at the end of audit `upto`, or now."""
    out = {}
    for cid, revs in s["cards"].items():
        revs = [r for r in revs if upto is None or r["audit"] <= upto]
        if revs and revs[-1]["card"]:
            out[cid] = revs[-1]["card"]
    return out


# --- what may go on the page -------------------------------------------------

class Bad(ValueError):
    pass


def need(ok, msg):
    if not ok:
        raise Bad(msg)


def text_field(o, key, limit, where, required=True):
    v = o.get(key)
    if v is None and not required:
        return
    need(isinstance(v, str) and v.strip(), f"{where}: `{key}` must be text")
    need(len(v) <= limit, f"{where}: `{key}` is {len(v)} characters; the page has room for {limit}")


def scrub_all(v):
    if isinstance(v, str):
        return S.scrub(v)
    if isinstance(v, list):
        return [scrub_all(x) for x in v]
    return {k: scrub_all(x) for k, x in v.items()} if isinstance(v, dict) else v


def plain(t):
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"')):
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", t).strip().lower()


def check_quotes(audit, quotes, where):
    need(isinstance(quotes, list), f"{where}: `quotes` must be a list")
    out = []
    for q in quotes:
        need(isinstance(q, dict) and isinstance(q.get("text"), str) and isinstance(q.get("ref"), str), f'{where}: each quote is {{"text": ..., "ref": "<session>#<number>"}}')
        old = audit.quoted().get((q["ref"], plain(q["text"])))
        if old:  # checked in an earlier audit, perhaps on a computer that had the transcript
            out.append(old)
            continue
        need(len(q["text"]) <= 400, f"{where}: quote is {len(q['text'])} characters; keep the part that matters, 400 at most")
        m = audit.message(q["ref"])
        need(m, f"{where}: there is no message {q['ref']}")
        pos, body = 0, plain(m["text"])
        parts = [plain(p) for p in re.split(r"\s*(?:\[?…\]?|\[?\.\.\.\]?)\s*", q["text"]) if plain(p)]
        need(parts, f"{where}: empty quote")
        for p in parts:
            pos = body.find(p, pos)
            need(pos >= 0, f"{where}: {q['ref']} does not say \"{p[:120]}\". Copy the words exactly, typos included; use … where you leave words out")
            pos += len(p)
        out.append({"text": q["text"].strip(), "ref": q["ref"], "who": m["role"], "at": m["at"]})
    return out


def inside(audit, name):
    p = (audit.project / name).resolve()
    return p if p == audit.project or audit.project in p.parents else None


def check_evidence(audit, evidence, where):
    need(isinstance(evidence, list) and all(isinstance(e, str) for e in evidence), f"{where}: `evidence` must be a list of \"path:line\"")
    for e in evidence:
        name, _, line = e.partition(":")
        p = inside(audit, name)
        need(name and p and p.exists(), f"{where}: evidence {name!r} is not a file in the project")
        if line:
            need(re.fullmatch(r"\d+(-\d+)?", line) and p.is_file(), f"{where}: write evidence as path, path:12 or path:12-20, not {e!r}")
            n = len(p.read_bytes().splitlines())
            need(0 < int(line.split("-")[0]) <= n, f"{where}: {name} has {n} lines, so {e} does not exist")
    return evidence


def check_blocks(audit, blocks, where):
    need(isinstance(blocks, list) and len(blocks) <= 12, f"{where}: `blocks` must be a list of at most 12")
    for i, b in enumerate(blocks):
        at = f"{where}, block {i + 1}"
        need(isinstance(b, dict) and len(b) == 1, f'{at}: a block has one key, its kind, such as {{"text": "..."}}')
        kind, v = next(iter(b.items()))
        rows = lambda x, n=40: isinstance(x, list) and 0 < len(x) <= n
        cell = lambda x: isinstance(x, (str, int, float))
        if kind == "text":
            text_field(b, "text", 900, at)
        elif kind == "steps":
            need(rows(v, 10) and all(isinstance(x, str) or isinstance(x, dict) and isinstance(x.get("title"), str) for x in v), f'{at}: steps are 1 to 10 texts, or {{"title", "detail"}}')
        elif kind == "flow":
            need(isinstance(v, dict) and rows(v.get("nodes"), 16) and isinstance(v.get("edges"), list), f"{at}: a flow has 1 to 16 `nodes` and a list of `edges`")
            need(all(isinstance(n, dict) and isinstance(n.get("id"), str) and isinstance(n.get("label"), str) and len(n["label"]) <= 48 for n in v["nodes"]), f'{at}: a node is {{"id", "label"}}, with a label of up to 48 characters')
            ids = {n["id"] for n in v["nodes"]}
            need(len(ids) == len(v["nodes"]), f"{at}: two nodes have the same id")
            for e in v["edges"]:
                need(isinstance(e, dict) and e.get("from") in ids and e.get("to") in ids, f"{at}: edge {json.dumps(e)} must go `from` one node id `to` another")
                need(isinstance(e.get("label", ""), str) and len(e.get("label", "")) <= 24, f"{at}: an edge label has up to 24 characters")
        elif kind == "compare":
            need(rows(v, 5) and all(isinstance(x, dict) and isinstance(x.get("name"), str) and isinstance(x.get("points"), list) and all(isinstance(p, str) for p in x["points"]) for x in v), f'{at}: compare is 1 to 5 of {{"name", "points": [text], "chosen": true|false}}')
        elif kind == "table":
            need(isinstance(v, dict) and rows(v.get("head"), 7) and rows(v.get("rows")) and all(isinstance(r, list) and len(r) == len(v["head"]) and all(map(cell, r)) for r in v["rows"]) and all(map(cell, v["head"])), f"{at}: a table has `head` (up to 7) and `rows` of the same width")
        elif kind == "bars":
            need(isinstance(v, dict) and rows(v.get("items"), 16) and all(isinstance(x, dict) and isinstance(x.get("label"), str) and isinstance(x.get("value"), (int, float)) and not isinstance(x.get("value"), bool) and x["value"] >= 0 for x in v["items"]), f'{at}: bars are {{"unit", "items": [{{"label", "value"}}]}} with values of 0 or more')
        elif kind == "code":
            need(isinstance(v, dict), f'{at}: code is {{"text", "file"}}')
            text_field(v, "text", 2500, at), text_field(v, "file", 200, at, False)
        elif kind == "example":
            need(isinstance(v, dict), f'{at}: an example is {{"input", "output"}}')
            text_field(v, "input", 700, at), text_field(v, "output", 1200, at)
        elif kind == "svg":
            need(isinstance(v, dict), f'{at}: svg is {{"markup", "alt"}}')
            text_field(v, "markup", 30000, at), text_field(v, "alt", 300, at)
            need(v["markup"].lstrip().startswith("<svg") and "http://www.w3.org/2000/svg" in v["markup"] and "viewBox" in v["markup"], f'{at}: start with <svg xmlns="http://www.w3.org/2000/svg" viewBox="...">')
            import xml.etree.ElementTree as ET
            try:
                need("<!" not in v["markup"], f"{at}: svg cannot hold a doctype")
                ET.fromstring(v["markup"])
            except ET.ParseError as x:
                raise Bad(f"{at}: the svg is not valid XML: {x}")
        elif kind == "image":
            need(isinstance(v, dict), f'{at}: image is {{"path", "alt"}}')
            text_field(v, "path", 300, at), text_field(v, "alt", 300, at)
            p = inside(audit, v["path"])
            need(p and p.is_file() and p.suffix.lower() in IMAGES, f"{at}: {v['path']} is not a png, jpg, gif or webp in the project")
        else:
            raise Bad(f"{at}: unknown kind {kind!r}; use text, steps, flow, compare, table, bars, code, example, svg or image")
    return blocks


FIELDS = {"goal": set(), "requirement": {"status", "gap", "replaced_by"}, "question": {"options"},
          "decision": {"status", "area", "chosen", "why", "alternatives", "by", "replaced_by"}, "usecase": {"status", "who", "steps", "example", "gap"}}
SHARED = {"id", "type", "title", "body", "quotes", "evidence", "blocks"}


def check_card(audit, card, known):
    need(isinstance(card, dict), "a card must be a JSON object")
    need(isinstance(card.get("id"), str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,47}", card["id"]), f"card id {card.get('id')!r}: use 2 to 48 lowercase letters, digits and hyphens")
    w, t = f"card {card['id']}", card.get("type")
    need(t in FIELDS, f"{w}: type must be one of {', '.join(FIELDS)}")
    need(known.get(card["id"], t) == t, f"{w}: is already a {known.get(card['id'])}; use another id")
    extra = set(card) - SHARED - FIELDS[t]
    need(not extra, f"{w}: a {t} has no {', '.join(sorted(extra))}; it can have {', '.join(sorted(SHARED | FIELDS[t]))}")
    text_field(card, "title", 160 if t == "goal" else 110, w), text_field(card, "body", 700, w, False)
    c = dict(card)
    c["quotes"], c["evidence"] = check_quotes(audit, c.get("quotes", []), w), check_evidence(audit, c.get("evidence", []), w)
    c["blocks"] = check_blocks(audit, c.get("blocks", []), w)
    user_said = any(q["who"] == "user" for q in c["quotes"])
    if t in STATUS:
        need(c.get("status") in STATUS[t], f"{w}: status must be one of {', '.join(STATUS[t])}")
    if "replaced_by" in c:
        need(c["replaced_by"] in known and c["replaced_by"] != c["id"], f"{w}: replaced_by must be the id of another card that is already on the page")
    text_field(c, "gap", 400, w, False)
    if t == "goal":
        need(c["id"] == "goal", "the goal card's id is \"goal\"; there is one")
        need(user_said, f"{w}: needs at least one quote of the user")
    elif t == "requirement":
        need(user_said, f"{w}: a requirement needs the user's own words. If only the assistant said it, it is not a requirement")
        need(c["status"] != "met" or c["evidence"], f"{w}: `met` needs evidence from the project")
        need(c["status"] not in ("partial", "missing", "unclear") or c.get("gap"), f"{w}: say what is absent or unknown in `gap`")
    elif t == "decision":
        need(c.get("area") in ("product", "technical"), f"{w}: area must be product or technical")
        need(c.get("by") in ("user", "assistant"), f"{w}: `by` is who decided, user or assistant")
        need(c["by"] != "user" or user_said, f"{w}: `by` is user, so quote the user deciding it")
        need(c["quotes"] or c["evidence"], f"{w}: needs a quote or evidence")
        text_field(c, "chosen", 110, w), text_field(c, "why", 500, w)
        alts = c.get("alternatives", [])
        need(isinstance(alts, list) and len(alts) <= 5 and all(isinstance(a, dict) and isinstance(a.get("name"), str) for a in alts), f'{w}: alternatives are up to 5 of {{"name", "why_not"}}')
        for a in alts:
            text_field(a, "name", 110, w), text_field(a, "why_not", 300, w, False)
    elif t == "usecase":
        text_field(c, "who", 80, w)
        need("steps" in c, f"{w}: needs steps")
        check_blocks(audit, [{"steps": c["steps"]}] + ([{"example": c["example"]}] if "example" in c else []), w)
        need(c["quotes"] or c["evidence"], f"{w}: needs a quote or evidence")
    else:
        opts = c.get("options", [])
        need(isinstance(opts, list) and all(isinstance(o, str) for o in opts) and len(opts) <= 5, f"{w}: options are up to 5 texts")
    return scrub_all(c)


def read_input():
    raw = sys.stdin.read()
    try:
        return json.loads(raw)
    except ValueError as e:
        die(f"the input is not valid JSON: {e}")


# --- commands: auditing ------------------------------------------------------

def session_files(audit, found, covered, newest):
    """Write what the miner reads. Long sessions are split so that each part fits in one read."""
    folder = audit.state / "transcripts"
    folder.mkdir(exist_ok=True, mode=0o700)
    for p in folder.glob("*.md"):
        p.unlink()
    fresh = [s for s in found if s["messages"][-1]["n"] > covered.get(s["id"], 0)]
    use, left = fresh[-newest:], fresh[:-newest]
    rows = []
    for s in use:
        start, ms = covered.get(s["id"], 0), s["messages"]
        parts, size = [[]], 0
        for i, m in enumerate(ms):
            if m["n"] <= start:
                continue
            # What the user reacted to matters most; the running commentary in between matters least.
            reply = i + 1 == len(ms) or ms[i + 1]["role"] == "user"
            cap = 8000 if m["role"] == "user" else 2500 if reply or m["text"].startswith("(") else 350
            t = m["text"] if len(m["text"]) <= cap else m["text"][:cap] + f" [… {len(m['text']) - cap} more characters]"
            block = f"## {'USER' if m['role'] == 'user' else 'Assistant'} {s['id']}#{m['n']}\n{t}\n"
            if size + len(block) > 45000 and parts[-1]:
                parts.append([])
                size = 0
            parts[-1].append(block)
            size += len(block)
        files = []
        for k, part in enumerate(parts):
            p = folder / f"{s['id']}-{k + 1}.md"
            p.write_text(f"# Session {s['id']} ({s['tool']}), {str(s['at'])[:10]}, part {k + 1} of {len(parts)}\n\n" + "\n".join(part))
            files.append(str(p))
        rows.append({"id": s["id"], "tool": s["tool"], "date": str(s["at"])[:10], "from": start + 1, "upto": ms[-1]["n"],
                     "asks": sum(m["role"] == "user" and m["n"] > start for m in ms), "files": files})
    return rows, left


def cmd_start(audit, a):
    plain_dir = a.sessions_from and str(Path(a.sessions_from).resolve())
    old = fold(audit.events())
    resumed = bool(old["audits"]) and not old["audits"][-1]["finished"] and not a.new
    found = audit.extract(a.also or [], plain_dir)
    if not found:
        die("found no sessions for this folder. Pass --also with the folder they ran in, or --sessions-from with exported ones")
    rows, left = session_files(audit, found, {} if a.reread and not resumed else old["covered"], a.max_sessions)
    focus = a.focus or (old["audits"][-1]["focus"] if resumed else None)
    if not resumed:
        audit.write(lambda s: [{"t": "start", "focus": scrub_all(a.focus), "sessions": [{k: r[k] for k in ("id", "tool", "date", "asks")} for r in rows]}])
    other, all_seen = ([], True) if plain_dir else S.elsewhere(audit.project, audit.files)
    n = len(fold(audit.events())["audits"])
    listing = "\n".join(f"- `{r['id']}`, {r['date']}, {r['asks']} user messages" + (f", new from #{r['from']}" if r["from"] > 1 else "") + "".join(f"\n  - {f}" for f in r["files"]) for r in rows)
    prompt = (SKILL / "prompts/miner.md").read_text()
    for k, v in {"{VA}": f"{shlex.quote(str(Path(__file__).resolve()))} --project {shlex.quote(str(audit.project))}", "{PROJECT}": str(audit.project), "{SESSIONS}": listing or "None are new. Check the cards on the page against the project as it is now.",
                 "{FOCUS}": f"The user wants this audit to look most closely at: {focus}" if focus else "", "{EXISTING}":
                 "This project was audited before. Run `VA show` first. Keep the id of a card when you update it, and change only what the new messages or the current files changed. Re-check every requirement that is not met, and spot-check the ones that are." if old["cards"] else ""}.items():
        prompt = prompt.replace(k, v)
    (audit.state / "miner.md").write_text(prompt)
    print(json.dumps({"audit": n, "resumed": resumed, "miner_prompt": str(audit.state / "miner.md"), "sessions_to_read": [{k: r[k] for k in ("id", "tool", "date", "asks")} for r in rows],
                      "already_read": len(found) - len(rows) - len(left), "left_out_older": [s["id"] for s in left], "also_worked_on_from": other, "looked_everywhere": all_seen,
                      "cards_already_on_page": len(current(old)), "unanswered_questions": [q["id"] for q in old["questions"].values() if not q["answer"]]}, indent=2))


def cmd_add(audit, a):
    cards = read_input()
    cards = cards if isinstance(cards, list) else [cards]
    if not cards:
        die("nothing to add")

    def make(s):
        if not s["audits"]:
            raise Bad("no audit yet; run start")
        known = {k: next(r["card"]["type"] for r in v if r["card"]) for k, v in s["cards"].items()}
        out = []
        for c in cards:  # cards may point at others in the same call
            if isinstance(c, dict) and isinstance(c.get("id"), str) and c.get("type") in FIELDS:
                known.setdefault(c["id"], c["type"])
        for c in cards:
            c = check_card(audit, c, known)
            out.append({"t": "card", "card": c, **({"q": a.question} if a.question else {})})
        return out
    new = audit.write(make)
    print("on the page: " + ", ".join(e["card"]["id"] for e in new))


def cmd_retire(audit, a):
    def make(s):
        need(a.id in current(s), f"no card {a.id} on the page")
        return [{"t": "retire", "id": a.id, "why": S.scrub(a.why)}]
    audit.write(make)


def cmd_note(audit, a):
    audit.write(lambda s: [{"t": "note", "text": S.scrub(a.text)[:300]}])


def cmd_covered(audit, a):
    got = audit.read("messages.json", {})
    upto = {}
    for f in (audit.state / "transcripts").glob("*.md"):  # only what was handed out, not what was said since
        for sid, n in re.findall(r"^## (?:USER|Assistant) (\S+)#(\d+)$", f.read_text(), re.M):
            if sid in got:
                upto[sid] = max(int(n), upto.get(sid, 0))
    bad = [s for s in a.session if s not in upto]
    need(not bad, f"no session {', '.join(bad)} in this audit")
    audit.write(lambda s: [{"t": "covered", "session": x, "upto": upto[x]} for x in a.session])


def cmd_finish(audit, a):
    def make(s):
        need(s["audits"] and not s["audits"][-1]["finished"], "no audit is running")
        need("goal" in current(s), "there is no goal card yet")
        last = s["audits"][-1]
        rest = [x["id"] for x in last["sessions"] if x["id"] not in last["covered"]]
        need(not rest or a.partial, f"not read yet: {', '.join(rest)}. Read them and run covered, or pass --partial and say why in the summary")
        return [{"t": "finish", "summary": S.scrub(a.summary)[:600]}]
    audit.write(make)
    print("audit finished")


def cmd_show(audit, a):
    s = fold(audit.events())
    if a.log:
        for x in s["audits"]:
            changed = [k for k, v in s["cards"].items() if any(r["audit"] == x["n"] for r in v)]
            print(f"audit {x['n']}  {x['at'][:16]}  {'finished' if x['finished'] else 'NOT FINISHED'}  {len(x['covered'])}/{len(x['sessions'])} sessions read, {len(changed)} cards added or changed"
                  + (f"\n  {x['summary']}" if x["summary"] else "") + "".join(f"\n  - {n['text']}" for n in x["notes"]))
        return
    cards = current(s, a.audit)
    if a.id:
        need(a.id in cards, f"no card {a.id}")
        print(json.dumps(cards[a.id], indent=1, ensure_ascii=False))
        return
    print(json.dumps({"cards": list(cards.values()), "questions_from_the_user": [
        {"id": q["id"], "text": q["text"], "about": q["about"], "answered_with": q["answer"] and q["answer"]["title"]} for q in s["questions"].values()]}, indent=1, ensure_ascii=False))


# --- commands: questions -----------------------------------------------------

def add_question(audit, text, about=None):
    text = S.scrub(text).strip()
    need(0 < len(text) <= 2000, "a question has 1 to 2000 characters")

    def make(s):
        need(about is None or about in s["cards"], f"no card {about}")
        return [{"t": "ask", "id": f"q{len(s['questions']) + 1}", "text": text, "about": about}]
    return audit.write(make)[0]["id"]


def cmd_ask(audit, a):
    print(add_question(audit, a.text, a.about))


def cmd_wait(audit, a):
    """Block until the page has questions nobody answered, then print them with what they are about."""
    end, parent, size = time.time() + a.timeout if a.timeout else None, os.getppid(), None
    while True:
        try:
            st = audit.journal.stat()
            sig = (st.st_size, st.st_mtime_ns)
        except OSError:
            sig = (0, 0)
        if sig != size:
            size = sig
            s = fold(audit.events())
            todo = [q for q in s["questions"].values() if not q["answer"]]
            if todo:
                cards = current(s)
                audit.save("working.json", {"ids": [q["id"] for q in todo], "at": time.time()})
                (audit.state / "waiting.json").unlink(missing_ok=True)
                print(json.dumps({"from": "the user, typed on the audit page", "questions": [{"id": q["id"], "text": q["text"], "about": cards.get(q["about"]), "asked": q["at"]} for q in todo],
                                  "next": "answer each with `VA answer <id>`, then start `VA wait` again"}, indent=1, ensure_ascii=False))
                return
        if end and time.time() > end:
            print(json.dumps({"questions": [], "next": "nothing was asked; start `VA wait` again to keep listening"}))
            break
        if os.getppid() != parent:  # the session that was listening is gone
            break
        audit.save("waiting.json", {"pid": os.getpid(), "at": time.time()})
        time.sleep(0.3)
    (audit.state / "waiting.json").unlink(missing_ok=True)


def cmd_progress(audit, a):
    def make(s):
        need(a.id in s["questions"], f"no question {a.id}")
        return [{"t": "progress", "q": a.id, "text": S.scrub(a.text)[:200]}]
    audit.write(make)


def cmd_answer(audit, a):
    v = read_input()

    def make(s):
        w = f"answer to {a.id}"
        need(a.id in s["questions"], f"no question {a.id}")
        need(isinstance(v, dict) and not set(v) - {"title", "blocks", "quotes", "evidence", "cards"}, f"{w}: an answer has title, blocks, quotes, evidence and cards")
        text_field(v, "title", 200, w)
        need(v.get("blocks"), f"{w}: needs blocks")
        need(isinstance(v.get("cards", []), list) and all(c in s["cards"] for c in v.get("cards", [])), f"{w}: `cards` lists ids of cards on the page")
        return [scrub_all({"t": "answer", "q": a.id, "title": v["title"], "blocks": check_blocks(audit, v["blocks"], w), "quotes": check_quotes(audit, v.get("quotes", []), w),
                           "evidence": check_evidence(audit, v.get("evidence", []), w), "cards": v.get("cards", [])})]
    audit.write(make)
    left = [q["id"] for q in fold(audit.events())["questions"].values() if not q["answer"]]
    print("on the page" + (f"; still unanswered: {', '.join(left)}" if left else ""))


# --- the live page -----------------------------------------------------------

def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, TypeError):
        return False


def session_state(audit):
    w = audit.read("waiting.json")
    if w and time.time() - w["at"] < 5 and alive(w["pid"]):
        return "listening"
    k = audit.read("working.json")
    if k and time.time() - k["at"] < 900:
        s = fold(audit.events())["questions"]
        if any(i in s and not s[i]["answer"] for i in k["ids"]):
            return "working"
        if time.time() - max([k["at"]] + [dt.datetime.fromisoformat(s[i]["answer"]["at"]).timestamp() for i in k["ids"] if i in s]) < 20:
            return "listening"  # answered a moment ago, about to listen again
    return "away"


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    audit = token = port = None
    seen = time.time()

    def log_message(self, *_):
        pass

    def send(self, code, body=b"", kind="text/plain; charset=utf-8"):
        body = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, given):
        """Other web pages can reach this port. They cannot know the token, and a renamed host is refused."""
        Handler.seen = time.time()
        host = self.headers.get("Host", "") in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")
        return host and secrets.compare_digest(str(given or "").encode(), self.token.encode())

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if not self.allowed(q.get("key")):
            return self.send(403, "Open the address that visual-audit printed.")
        if u.path == "/":
            return self.send(200, self.audit.page({"session": session_state(self.audit)}), "text/html; charset=utf-8")
        if u.path == "/events":
            return self.stream()
        if u.path == "/image":
            if q.get("path") in used_images(fold(self.audit.events())):
                p = inside(self.audit, q["path"])
                if p and p.is_file() and p.suffix.lower() in IMAGES:
                    return self.send(200, p.read_bytes(), IMAGES[p.suffix.lower()])
        self.send(404, "not found")

    def stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        last, beat = None, 0
        try:
            while True:
                try:
                    st = self.audit.journal.stat()
                    sig = (st.st_size, st.st_mtime_ns)
                except OSError:
                    sig = (0, 0)
                sig = (*sig, session_state(self.audit))
                if sig != last:
                    last = sig
                    data = {**view(fold(self.audit.events())), "project": self.audit.project.name, "live": {"session": sig[2]}}
                    self.wfile.write(b"data: " + json.dumps(data).encode() + b"\n\n")
                    self.wfile.flush()
                elif time.time() - beat > 10:
                    beat = time.time()
                    self.wfile.write(b": still here\n\n")
                    self.wfile.flush()
                Handler.seen = time.time()
                time.sleep(0.25)
        except OSError:
            pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0) if (self.headers.get("Content-Length") or "0").isdigit() else 0
        raw = self.rfile.read(min(n, 20000))
        if n > 20000:
            self.close_connection = True
        if not self.allowed(self.headers.get("X-Audit-Key")):
            return self.send(403, "wrong key")
        if self.path != "/ask":
            return self.send(404, "not found")
        try:
            v = json.loads(raw)
            need(isinstance(v, dict) and isinstance(v.get("text"), str), "send the question as text")
            self.send(200, json.dumps({"id": add_question(self.audit, v["text"], v.get("about"))}), "application/json")
        except ValueError as e:
            self.send(400, str(e))


def used_images(s):
    blocks = [b for revs in s["cards"].values() for r in revs if r["card"] for b in r["card"].get("blocks", [])]
    blocks += [b for q in s["questions"].values() if q["answer"] for b in q["answer"]["blocks"]]
    return {b["image"]["path"] for b in blocks if "image" in b}


def cmd_serve(audit, a):
    old = audit.read("server.json", {})
    Handler.audit, Handler.token = audit, old.get("token") or secrets.token_urlsafe(24)
    http.server.ThreadingHTTPServer.daemon_threads = True
    for port in (old.get("port") or 0, 0):  # the same address, so that an open tab reconnects
        try:
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            if not port:
                raise
    Handler.port = srv.server_address[1]
    audit.save("server.json", {"pid": os.getpid(), "port": Handler.port, "token": Handler.token, "ready": True})

    def idle():
        while time.time() - Handler.seen < a.idle:
            time.sleep(min(30, a.idle))
        srv.shutdown()
    threading.Thread(target=idle, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=srv.shutdown).start())
    srv.serve_forever()
    audit.save("server.json", {"port": Handler.port, "token": Handler.token})


def server_url(audit):
    """The address, if our server answers there."""
    s = audit.read("server.json", {})
    if not s.get("ready") or not alive(s.get("pid")):
        return None
    import urllib.request
    url = f"http://127.0.0.1:{s['port']}/?key={s['token']}"
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return url if opener.open(url, timeout=3).status == 200 else None
    except OSError:
        return None


def cmd_open(audit, a):
    url = server_url(audit)
    if not url:
        log = open(audit.state / "server.log", "w")
        subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--project", str(audit.project), "serve"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        for _ in range(50):
            time.sleep(0.1)
            if url := server_url(audit):
                break
        else:
            die(f"the page's server did not start; see {log.name}")
    if not a.no_browser:
        webbrowser.open(url)
    print(url)


def cmd_stop(audit, _):
    s = audit.read("server.json", {})
    if server_url(audit):  # answered with our token, so the pid is ours
        os.kill(s["pid"], signal.SIGTERM)
        print("stopped")
    else:
        print("not running")


def cmd_status(audit, _):
    s = fold(audit.events())
    last = s["audits"][-1] if s["audits"] else None
    print(json.dumps({"journal": str(audit.journal) if audit.journal.exists() else None, "audits": len(s["audits"]),
                      "last": last and {"at": last["at"], "finished": bool(last["finished"]), "read": f"{len(last['covered'])} of {len(last['sessions'])} sessions", "summary": last["summary"]},
                      "cards": len(current(s)), "unanswered_questions": [q["id"] for q in s["questions"].values() if not q["answer"]], "page": server_url(audit), "session": session_state(audit)}, indent=2))


def project_root(given):
    if given:
        return Path(given)
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(r.stdout.strip()) if r.returncode == 0 else Path.cwd()


def main():
    ap = argparse.ArgumentParser(prog="visual_audit.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", help="default: the git repository you are in, or this folder")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, text, *args):
        p = sub.add_parser(name, help=text)
        p.set_defaults(fn=fn)
        for names, kw in args:
            p.add_argument(*names, **kw)
    arg = lambda *n, **k: (n, k)
    cmd("status", cmd_status, "where things stand")
    cmd("start", cmd_start, "start an audit, or go on with one that did not finish", arg("--focus"), arg("--new", action="store_true", help="leave an unfinished audit and start another"),
        arg("--reread", action="store_true", help="read every session again, not only what is new"), arg("--also", action="append", metavar="FOLDER", help="another folder this project was worked on from"),
        arg("--sessions-from", metavar="FOLDER", help='read *.jsonl files of {"role", "text", "at"} instead'), arg("--max-sessions", type=int, default=20))
    cmd("add", cmd_add, "add or update cards (JSON on stdin)", arg("--question", help="the page question that led to this"))
    cmd("retire", cmd_retire, "take a card off the page", arg("id"), arg("why"))
    cmd("note", cmd_note, "log progress", arg("text"))
    cmd("covered", cmd_covered, "these sessions were read to the end", arg("session", nargs="+"))
    cmd("finish", cmd_finish, "end the audit", arg("summary"), arg("--partial", action="store_true"))
    cmd("show", cmd_show, "the cards and questions, as JSON", arg("id", nargs="?"), arg("--audit", type=int, help="as they stood after this audit"), arg("--log", action="store_true", help="the audits and their notes"))
    cmd("ask", cmd_ask, "put a question on the page", arg("text"), arg("--about"))
    cmd("wait", cmd_wait, "block until the user asks something on the page", arg("--timeout", type=float, default=0, help="seconds; 0 waits for as long as the session lives"))
    cmd("progress", cmd_progress, "show a line under a question while you work on it", arg("id"), arg("text"))
    cmd("answer", cmd_answer, "answer a question (JSON on stdin)", arg("id"))
    cmd("open", cmd_open, "serve the live page and open it", arg("--no-browser", action="store_true"))
    cmd("serve", cmd_serve, argparse.SUPPRESS, arg("--idle", type=float, default=8 * 3600))
    cmd("stop", cmd_stop, "stop the page's server")
    cmd("build", lambda audit, _: audit.write(lambda s: []), "rebuild index.html from the journal")
    a = ap.parse_args()
    try:
        a.fn(Audit(project_root(a.project)), a)
    except Bad as e:
        die(str(e) + "\nNothing was written.")


if __name__ == "__main__":
    main()
