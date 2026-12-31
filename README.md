# skills

Skills for Claude Code, Codex and other agents that read `SKILL.md` files.

## check-check

Have other models check your agent's work. Say "check-check" and your session launches the reviewers you chose (Codex, Gemini, Claude or any command-line tool), then combines what they find for you to review and, if you want, fix.

- **Checks** plans, code, tests, docs, or anything you describe in a prompt file.
- **Audits intent.** One reviewer reads what you asked for in the session and reports what was missed, changed or added without asking.
- **Read-only.** The built-in reviewers cannot edit your files. Your own session makes any fixes.
- **Sets itself up.** The first run finds the tools you have and asks who reviews, what to check and what to do with findings.
- **Uses [sr](https://github.com/cgrunewald/sr)** when installed, and moves to another account when one is out of quota.

Reviewers can read your project's files, and the intent miner gets your messages from this session and, unless you turn it off, the last three in the project. Both go to the providers you pick.

### Install

You need Python 3.9 or later, and at least one signed-in CLI: `claude`, `codex` or `agy` (Antigravity, for Gemini models).

```sh
git clone https://github.com/cgrunewald/skills.git
cd skills
ln -s "$PWD/check-check" ~/.claude/skills/check-check   # Claude Code
ln -s "$PWD/check-check" ~/.codex/skills/check-check    # Codex
```

### Test

```sh
cd check-check
python3 -m unittest discover -s tests   # offline, starts no models
evals/run_evals.py                      # real models: do they find planted problems?
```

The evals use your saved setup and your quota. Models vary, so add `--repeat 3` before comparing them.

## License

[MIT](LICENSE)
