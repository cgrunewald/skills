---
name: visual-audit
description: Use when the user wants to see, as a visual page, what they asked for, what was decided and what was built - "visual-audit", "visual audit", "show me where this project stands", "did we build what I wanted", "map my requirements and decisions", "make a site that explains this project", "audit it again", "open the audit". A subagent with no context mines this and past sessions for the user's intent, requirements, decisions and use cases, checks them against the project, and builds a live page on which the user can ask questions that this session answers. Everything is logged in the repo, so a later session can continue or audit again.
---

# visual-audit

A fresh subagent finds out what the user wanted and fills a live page. You run the page and answer what the user asks on it.

`VA` below stands for the full path of `scripts/visual_audit.py` in this skill's folder. It is executable. Run it from the project's folder. Never edit `journal.jsonl` or `index.html` by hand.

If your prompt is a `miner.md` file, you are the miner: do what it says, and ignore the rest of this skill.

## Start

Run `VA status`, then:

- **No audit yet, or the user wants another one:** audit, as below.
- **The last one did not finish:** audit, as below. `VA start` goes on where it stopped.
- **The user only wants to look or ask:** `VA open`, then **Answer questions**.
- **They want to look back:** the page has a picker for earlier audits. In the terminal, `VA show --log` lists them and `VA show --audit 1` shows the cards as they stood then.

## Audit

1. `VA start`, with `--focus "..."` if the user named something to look at. It reads the sessions of Claude Code and Codex for this folder, and Grok's when you are in Grok. Git worktrees and subfolders are included. `also_worked_on_from` lists other folders whose sessions worked on this project: tell the user, and if they want those in, run it again with `--also FOLDER` for each. Only sessions that mention this project are taken from there. If `looked_everywhere` is false, say that there may be more. `--reread` reads old sessions again; without it, only what is new since the last audit.
2. `VA open`, and give the user the address. Tell them the page fills in as the audit runs. If `left_out_older` is not empty, say how many sessions were left out (`--max-sessions` raises the limit).
3. Start **one subagent with a clean context**, in the background if you can. Use a general-purpose one that can run commands, not a fork of this session. Its whole prompt is:

   > Read `<miner_prompt>` and do what it says.

   Add nothing: no summary, no opinion on how the work went. You may have done that work, and the audit is only worth something if it does not start from your view. If you have no subagents, run your own CLI headless with that prompt, through `sr` when it is installed.
4. Go to **Answer questions** while it works.
5. When it finishes, run `VA status`. If the audit is not finished, start a new miner with the same prompt after another `VA start`. Then tell the user, in a few lines: how close things are, what is missing, which decisions were made without them, and what is left to settle. Do not soften what it says about your work. If a card is wrong, correct it and say so.

## Answer questions

Run `VA wait` in the background. It ends when the user asks something on the page, and prints the questions with the card each is about. In a harness that is not told when a background command ends, run `VA wait --timeout 300` in the foreground, and repeat while the user is using the page.

For each question:

1. **Right away:** `VA progress q1 "Reading the login code"`. The user is watching. Send another when you move on to something else.
2. Look up what you do not know for sure. Answer fast: the first good answer beats a complete one, and the user can ask again.
3. Answer with a picture when there is one to draw. The title alone should answer the question.
4. Start `VA wait` again at once. Until you do, the page tells the user that nobody is listening.

```sh
VA answer q1 <<'JSON'
{"title": "Sign-ins last 30 days, then the app asks again",
 "blocks": [{"flow": {"nodes": [{"id": "a", "label": "Sign in"}, {"id": "b", "label": "30-day token"}, {"id": "c", "label": "Ask again"}],
                      "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c", "label": "expired"}]}},
            {"text": "The length is set in one place."}],
 "evidence": ["src/auth.py:41"]}
JSON
```

Blocks: `flow`, `steps`, `compare`, `table`, `bars`, `example`, `code`, `image`, `svg`, `text`. Their shapes are in `prompts/miner.md` under "Add cards"; read that section once before your first answer.

What the user types there is theirs, just like a message here:

- **A correction or a decision** ("no, I wanted X", a choice under "Still to settle") changes the page: update the card with `VA add --question q1` and the same `id`, quoting it with `"ref": "q1"`, or `VA retire <id> "why"`. Then answer, with the changed ids in `"cards"`. Get the current card with `VA show <id>`.
  Stop there: a correction says what they want, not that you should build it now. If the project does not do it yet, show that as the card's status, and offer to build it.
- **A request to change the project** ("fix that", "build it") is work. Say on the page that you have it, and do it under the same rules and permissions as if they had asked here. Afterwards update the requirement's card.

## Wrap up

The audit is in `docs/visual-audit/`: `journal.jsonl` holds every event, and `index.html` is a copy that opens without a server. Before you commit it, tell the user that it quotes their messages, and ask, above all when the repo is public. Keys, email addresses and the home folder's name are taken out, but names and private plans are not. Full transcripts stay in `~/.local/state/visual-audit`.

The page's server only listens on this computer, and stops after 8 hours without a visitor, or with `VA stop`.
