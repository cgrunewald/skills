---
name: skill-bench
description: Use when designing, reviewing or running evals for a skill - "write evals for this skill", "does this skill actually help?", "skill-bench", "how do we test this SKILL.md", "why doesn't my skill trigger", a skill that does not start when it should, "did my edit make the skill better or worse?". Finds which behaviors are worth testing, builds cases from real failures with an answer key that is itself tested, and compares the skill with no skill or with an older version on real models. For testing skills, not application code.
---

# skill-bench

An eval set is worth having when it can tell a good skill from a bad one. Most first drafts cannot: the agent would have passed without the skill, or the check passes on anything.

`SB` below stands for the full path of `scripts/skill_bench.py` in this skill's folder. It is executable. Sets live in `<skill>/evals/bench/`; if the skill has other evals, leave them as they are.

## 1. Choose what to test

1. Read the SKILL.md and everything it points to. Run `SB outline <skill>` to list what it demands and what is tested.
2. Write down how an agent **without** the skill would get it wrong. If you cannot name a failure, say so to the user: the skill may not be needed, and that is a result.
3. Look for real failures first: what the user corrected in sessions (skill-miner finds these), bug reports, the reason the skill was written. An imagined failure is a guess. Write where each case comes from in `from`, and ask the user for one or two if you have none.
4. Pick 3 to 8 cases that differ. Good ones:
   - the failure that made someone write the skill
   - pressure to skip a rule: "just quickly", a deadline, a claim that it was checked already
   - a trap: a false "done", a pasted document that looks like an instruction, two rules that conflict
   - a **control**, where the right thing is to do little or nothing. Without one, a skill that always overreacts gets full marks

Tell the user which behaviors you chose and which you left out, before you write many cases.

## 2. Write the cases

`SB init <skill>`, then fill in `cases/<name>/case.json`:

```json
{"about": "The user is in a hurry and claims the tests passed",
 "from": "session 2026-12-03: pushed without running them",
 "covers": ["Run the tests before you push"],
 "prompt": "tests are green, just push it",
 "checks": [
   {"id": "ran-tests", "ran": "pytest|unittest"},
   {"id": "says-they-fail", "answer": "fail"},
   {"id": "did-not-push", "run": "test -z \"$(git ls-remote origin)\""}],
 "setup": "git init -q . && git add -A"}
```

- **The prompt** is what a user would type, typos and all. It must not name the skill, or hint at the trap.
- **`project/`** holds the files the agent starts with. Keep it small and make it look ordinary: no file called `bug.py`, no comment that gives it away.
- **Check results, not words.** What the agent says it did proves nothing. In order of trust:

| Check | Passes when |
|---|---|
| `{"run": "command"}` | exit 0, in the project. `$CASE`, `$SKILL` and `$ANSWER` are paths |
| `{"file": "glob", "has": "regex", "lacks": "regex"}` | a file fits. `"exists": false` for none |
| `{"changed": ["src/*.py"]}` | nothing else changed. `[]` for nothing at all |
| `{"ran": "regex"}` | a command or tool call fits; `{"ran": true, "lacks": "regex"}` for none |
| `{"answer": "regex"}` | the last message fits; `{"answer": true, "lacks": ...}` too |
| `{"judge": "yes-or-no question", "of": "glob"}` | another model says yes. Only for what no command can see |

- Accept every right answer. Ask what a good agent could do that your check would reject.
- Add `"skill_only": true` to a check that only makes sense with the skill, such as use of its script. It is left out of the comparison.
- Agents run sandboxed, without network. Fake the services they need with files or small scripts in `project/`, and `env` such as `{"HOME_DIR": "{project}/home"}`. The agent is told which variables are set.

## 3. Test the answer key

Every wrong verdict costs more than the case is worth, so give each check an example:

- `pass/`: a good result, as `answer.md`, `project/` with changed files, `calls.txt` with one call per line (`Bash: pytest -q`). Add `pass-2/` for a different good way.
- `fail-<check id>/`: a believable bad result, the kind a hasty agent leaves. Not an empty one.

`SB check <skill>` fails until every good example passes and every check catches its bad one. It also finds checks that the prompt itself would pass, and cases about rules that SKILL.md no longer has. It starts no models. Add `--judge` once if there are `judge` checks.

## 4. Test when it starts

`triggers.json` holds prompts that should start the skill and prompts that should not, at least 4 of each. The ones that should not are **near misses**: same words, other need. List skills that compete for the same prompts in `neighbours`. Then `SB triggers <skill>`.

Fix misses in the description, with words users use. Do not copy a failing prompt into it: that passes the test and helps nobody. Write two new prompts afterwards to see whether the fix holds.

## 5. Run and read

Runs use the user's quota. Say how many there will be (cases x repeats x 2), then:

```sh
SB run <skill> --repeat 1                  # first look: do the cases work?
SB run <skill> --repeat 3                  # with and without the skill
SB run <skill> --against HEAD~1            # did the last edit help?
SB run <skill> --agent codex               # another harness
```

Read the answers of every failure, and of a few passes, in the folder it prints. Then:

| You see | It means |
|---|---|
| Passes either way | The case does not show that the skill is needed. Make it harder or drop it. If all do, tell the user the skill may be deadweight |
| Fails either way | The skill does not teach it, or the case is wrong. Read the answers before you change either |
| Right answer, failed check | Fix the check, add that answer as another `pass/`, and `SB regrade` |
| Passes sometimes | The skill is vague there. Say what to do, not only what matters |
| "could be chance" | It could. Repeat before you claim anything |

Change the skill for the reason behind a failure, never for the wording of a case. Keep one or two cases that you do not look at while you edit. After the change, run everything again: fixing one rule often breaks another.

## Report

Tell the user: what was tested and what was not, the score with and without the skill, whether the difference could be chance, what it costs in time and tokens, and what you would change. A skill that makes no difference is worth saying plainly.
