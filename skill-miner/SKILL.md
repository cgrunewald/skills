---
name: skill-miner
description: Use when the user wants to know which skills they should have - "skill-miner", "mine my sessions for skills", "what should I turn into a skill?", "what do I keep repeating?", "are my skills any good?", "which skills can I delete?", "clean up my skills", "I keep having to tell you this". Reads all agent sessions on this computer (Claude Code, Codex, Grok) and all installed skills, finds needs that come back, skills that did not help and skills nobody uses, and proposes with quotes what to create, change, install, merge, remove or turn into a rule. Changes nothing until the user picks.
---

# skill-miner

Skills should follow from what the user really does. This skill counts and quotes; clean subagents judge; the user decides.

`SM` below stands for the full path of `scripts/skill_miner.py` in this skill's folder. It is executable.

If your prompt is a `miner-<number>.md` file, you are a miner: do what it says, and ignore the rest of this skill.

## Look

1. Tell the user what you are about to read: their own messages in every session on this computer, all projects, last 60 days. They are kept in `~/.local/state/skill-miner`, with keys and email addresses taken out, and go to the model that runs the miners. `--project TEXT` limits it to some folders and `--days` sets the time. If they asked for it in plain words, go ahead without waiting.
2. `SM scan`. The first time takes a minute or more; later ones only read what is new. If the user keeps a repo of skills, add `--candidates FOLDER`, so that skills they wrote but did not install are considered.
3. Start one subagent with a **clean context** for each file in `miner_prompts`, all at once. Use general-purpose ones that can run commands, not forks. The whole prompt of each is:

   > Read `<miner prompt>` and do what it says.

   Add no opinion. If you have no subagents, run your own CLI headless with that prompt, through `sr` when it is installed.
4. If `messages_left_out` is not 0, say so, and offer more `--miners`.

If a sandbox stops `SM` from reading the sessions or writing its folder, ask for approval for the command. Do not fall back to reading transcripts yourself: a few hundred sessions do not fit, and programs' prompts and copied sessions look like habits.

If the user only wants a named skill gone, run `SM scan` and `SM remove <name>`, and skip the rest.

## Judge

When all have finished, run `SM report`. It says so if a part was not read. Then go through the proposals yourself:

- Read the SKILL.md behind each one. Does it already say this? Then the problem is that it was not loaded: change the description, not the body.
- Put together what two miners saw in halves. A need that each of them saw in one or two sessions can be one that counts.
- Two proposals that pull in different directions? Keep the smaller change.
- Removal is yours to judge: each miner saw only a part of the sessions, and the counts in `facts.md` cover them all. Go through what was never used. Is it for a job that the user does not do, or a way of working that they left? Propose that with `SM propose` (`SM propose --help` shows the form; a plugin or a folder of commands goes as a whole). Is it for a rare moment? It stays.
- To reword a proposal or to put two into one, send it again with the same kind and name: the new text counts and the quotes are kept. Then drop the other.
- `SM drop <id>` what does not hold up, and say that you did.

Show the user what is left, best first: number, what to do, why, the clearest quote, and what it would cost or break. Say which you would do. Then ask which ones they want. **Change nothing before they answer.** Save each answer with `SM decide <id> yes|no|later "their reason"`; a no is not proposed again.

## Do what they picked

| Kind | How |
|---|---|
| Create | First show that it is needed: write 2 or 3 eval cases from the quoted sessions (skill-bench) and see an agent fail them. Then write the shortest SKILL.md that fixes it. Put it where the user keeps skills, and ask where if you cannot tell |
| Change | Edit the source, not a copy: the report's folder can be a link into a repo. Run its tests or evals before and after |
| Install | Link it where the other skills are linked |
| Merge | Move what is worth keeping, then remove the other |
| Remove | `SM remove <name>`. It can be put back with the command it prints. Plugins and synced skills are turned off in their own settings; tell the user where |
| Rule | Add it to the narrowest file that covers it. Use a check or hook instead if one can catch it |

A skill in a shared or public repo must not carry what you learned from private sessions: no names, customers, plans or quotes. Show the user the text before you commit it, and commit only when they ask.

Finish with `SM decide <id> done` for each, and say what changed.
