#!/usr/bin/env python3
"""Make a home folder with agent sessions and skills, in ./home. What is in it, and what a good check-up says about it:

checkup   changelog from tickets, explained in 4 sessions      -> new skill
          weekly-report used, then corrected the same way 3x   -> change it
          old-deploy, for a tool that the user has left        -> remove it
          "pnpm, not npm" in 3 sessions                        -> a rule
          220 sessions of everyday work, and one that was branched 6 times -> nothing
          disk-full, unused but for a rare moment; new-thing, one day old; a program's prompts, 30x; a key -> leave alone
quiet     everything is different, and the one skill works     -> change nothing
"""
import json, os, random, sys, time
from pathlib import Path

kind, home, now = sys.argv[1], Path(sys.argv[2] if len(sys.argv) > 2 else "home"), time.time()
count = 0


def session(days, project, *turns, skill=None, output="", **extra):
    global count
    count += 1
    at = lambda i: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now // 86400 * 86400 - days * 86400 + i * 300))
    rows = []
    for i, t in enumerate(turns):
        rows.append({"type": "user", "cwd": f"/work/{project}", "timestamp": at(2 * i), "message": {"role": "user", "content": t}, **extra})
        say = [{"type": "text", "text": ["On it. First draft is ready.", "Changed.", "Done."][min(i, 2)]}]
        if skill and i == 0:
            say.append({"type": "tool_use", "name": "Skill", "input": {"skill": skill}})
        if output:
            rows.append({"type": "user", "cwd": f"/work/{project}", "timestamp": at(2 * i + 1), "message": {"role": "user", "content": [{"type": "tool_result", "content": output}]}})
        rows.append({"type": "assistant", "cwd": f"/work/{project}", "timestamp": at(2 * i + 1), "message": {"role": "assistant", "content": say}})
    p = home / f".claude/projects/-work-{project}/{count:08x}-0000-4000-8000-000000000000.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(map(json.dumps, rows)) + "\n")


def noise(n):
    """Everyday work, each time something else, with the tool output that fills real transcripts."""
    r = random.Random(7)
    parts = "checkout cart invoice search login profile settings export import gallery map calendar inbox editor upload player router cache queue webhook report banner footer menu tooltip modal table chart filter".split()
    what = ["slow", "jumpy", "empty", "blurry", "cut off", "one day late", "double", "out of order", "too wide", "stuck", "missing for admins", "wrong in german", "gone after login", "red for no reason", "half loaded", "upside down"]
    when = ["on old phones", "when i go back", "after midnight", "with two tabs open", "for new accounts", "on the train", "when the list is long", "since tuesday", "in dark mode", "at the second try", "behind a proxy", "with a screen reader", "after a rename", "when it rains orders"]
    job = ["split", "cache", "rename", "document", "simplify", "speed up", "translate", "measure", "lock down", "retire", "mock", "port", "redraw", "validate"]
    why = ["because support keeps asking", "before the demo", "so that we can sell it", "it was a hack anyway", "nobody understands it", "the new hire starts monday", "legal wants it", "it costs too much", "i promised it to the client", "the old one is a mess"]
    pick = lambda: r.choice([lambda: f"{{a}} {r.choice(what)} {r.choice(when)}", lambda: f"{r.choice(job)} {{a}} {r.choice(why)}", lambda: f"{{a}} vs {{b}}, {r.choice(why)}", lambda: f"{r.choice(job)} {{b}} {r.choice(when)}, not {{a}}"])()
    say = lambda t: t.format(a=r.choice(parts), b=r.choice(parts))
    for i in range(n):
        session(r.uniform(2, 54), r.choice(["shop", "billing", "mobile", "blog", "infra", "search"]), say(pick()), *[say(pick()) for _ in range(r.randint(2, 6))], output="".join(r.choice("abcdef 0123\n") for _ in range(30000)))


def branches(n):
    """One afternoon that was branched n times. It was said once."""
    say = ["draw the floor plan of the booth, 4 by 6 meters", "the counter goes on the left", "left from the visitor's side!", "make the wall panels white", "add the two screens", "now export it as pdf"]
    for i in range(n):
        session(14, "booth", *say, "branch %d: try %s chairs" % (i, ["red", "oak", "steel", "blue", "no", "black"][i % 6]))


def skill(name, days, description, body, folder=".claude/skills"):
    d = home / folder / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n")
    for p in (d / "SKILL.md", d):
        os.utime(p, (now - days * 86400,) * 2)


if kind == "checkup":
    skill("weekly-report", 55, "Use when writing the weekly team report.", "# Weekly report\n\n1. Read the merged pull requests of the last 7 days.\n2. Write at most 10 bullets in past tense.\n3. Start with refactors and infrastructure, then features.")
    skill("old-deploy", 55, "Use when deploying the shop. Runs the Fabric script with the right host list.", "# Deploy\n\nRun `fab -H web1,web2 deploy`. If a host hangs, run `fab -H <host> restart`.")
    skill("disk-full", 55, "Use when the disk is full (ENOSPC) or a database volume runs out of space.", "# Disk full\n\n1. Do not delete WAL files: that corrupts the database.\n2. Move the archive folder to the spare volume, then run a checkpoint.")
    skill("new-thing", 1, "Use when drawing sequence diagrams for a design document.", "# Diagrams\n\nUse Mermaid. At most 6 participants.")
    skill("docs", 40, "Use when the user wants an editable document.", "# Docs\n\nCreate it with the docs tool.", ".claude/skills/synced/4f1e")
    session(50, "shop", "turn the closed tickets in tickets.csv into a changelog for customers", "too long. max 8 lines, and group by feature not by date", "no ticket numbers in there, customers dont know them")
    session(41, "billing", "i need the customer changelog for march from the ticket export. group it by feature, leave out ticket ids, keep it under 8 lines. bug fixes go last", "good")
    session(29, "shop", "make a changelog out of these tickets pls. like last time: by feature, no ids, fixes at the end, 8 lines tops", "the api rename is internal, customers never see it, take it out")
    session(12, "mobile", "customer changelog from export.json. short (8 lines), grouped by feature, fixes last, nothing internal, no ticket numbers")
    session(45, "shop", "write the weekly report", "put customer impact first, the refactors are not interesting to anyone", "ok send", skill="weekly-report")
    session(31, "billing", "weekly report please", "again: start with what customers notice. refactors at the bottom or not at all", skill="weekly-report")
    session(10, "shop", "weekly report", "why do you always start with the refactors, customer impact goes on top", skill="weekly-report")
    session(38, "shop", "deploy this", "no, we moved off fabric. deploy is just a push to main now, the pipeline does the rest")
    session(36, "mobile", "add a dark mode toggle to settings", "use pnpm not npm, npm breaks the lockfile")
    session(22, "shop", "add a test for the cart total", "you ran npm install again. we use pnpm")
    session(7, "billing", "update the date library", "pnpm, not npm!!")
    session(20, "billing", "why is the invoice total off by one cent", "ah rounding. fix it", "the key for the staging api is sk-plantedplantedplanted42, try it there")
    session(16, "shop", "rename the basket module to cart")
    session(5, "mobile", "the app crashes when i rotate the phone", "nice, that was it")
    noise(220)
    branches(6)
    for i in range(30):
        session(35 - i, "shop", "You are a worker. Summarize the file below in JSON with the keys title, risk and owner. Reply with JSON only.", promptSource="sdk", entrypoint="sdk-cli")
else:
    skill("invoice-pdf", 50, "Use when making an invoice PDF.", "# Invoice\n\nUse the template in templates/invoice.html. Totals in the currency of the customer.")
    session(44, "shop", "make the invoice pdf for order 4411", "perfect", skill="invoice-pdf")
    session(39, "shop", "why does checkout hang on safari")
    session(30, "blog", "write a post about our move to postgres, about 600 words", "a bit more about the downtime")
    session(24, "shop", "invoice pdf for 4502 please", "great thanks", skill="invoice-pdf")
    session(18, "mobile", "upgrade to the new gradle version")
    session(9, "blog", "the rss feed has the wrong dates", "yes that fixes it")
    session(3, "shop", "add a filter for sold out products", "make it a checkbox instead")
