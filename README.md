# skills

Skills for Claude Code, Codex and other agents that read `SKILL.md` files.

## check-check

Have other models check your agent's work. Say "check-check" and your session launches the reviewers you chose (Codex, Gemini, Grok, Claude or any command-line tool), then combines what they find for you to review and, if you want, fix.

- **Checks** code, plans and technical designs, tests, docs, data, screens and graphics, images, video, audio, or anything you describe in a prompt file.
- **Measures what models cannot.** Data files are profiled over every row, and video and audio get timing facts and still frames, so that reviewers do not have to guess.
- **Says what was not checked**, such as audio that no chosen model can hear.
- **Audits intent.** One reviewer reads what you asked for in the session and reports what was missed, changed or added without asking.
- **Read-only.** The built-in reviewers cannot edit your files. Your own session makes any fixes.
- **Sets itself up.** The first run finds the tools you have and asks who reviews, what to check and what to do with findings.
- **Uses [sr](https://github.com/cgrunewald/sr)** when installed, and moves to another account when one is out of quota.

Reviewers can read your project's files, and the intent miner gets your messages from this session and, unless you turn it off, the last three in the project. Both go to the providers you pick.

### Which reviewer for what

Seen in read-only use at the end of 2026:

| | Code, text, data | Images, PDF | Video | Audio |
|---|---|---|---|---|
| Gemini (Antigravity) | yes | yes | yes | yes |
| Codex | yes, but leaves out security | yes | yes | no |
| Claude | yes | yes | still frames only | no |
| Grok | yes | images; no scanned PDFs | still frames only | no |

### Install

You need Python 3.9 or later, and at least one signed-in CLI: `claude`, `codex`, `grok` or `agy` (Antigravity, for Gemini models). Install `ffmpeg` to review video and audio. Excel and Parquet files are not measured; export them to CSV first.

```sh
git clone https://github.com/cgrunewald/skills.git
cd skills
ln -s "$PWD/check-check" ~/.claude/skills/check-check   # Claude Code
ln -s "$PWD/check-check" ~/.codex/skills/check-check    # Codex
# Grok finds the Claude Code link. Without one, use ~/.grok/skills/check-check
```

### Test

```sh
cd check-check
python3 -m unittest discover -s tests   # offline, starts no models
evals/run_evals.py                      # real models: do they find planted problems?
```

The evals use your saved setup and your quota. Models vary, so add `--repeat 3` before comparing them.

## visual-audit

See what you asked for, what was decided and what was built, on one page that answers back. Say "visual-audit".

- **Starts clean.** A subagent that knows nothing about the work reads this and past sessions, then checks your requests against the files, not against what the agent claimed.
- **Shows** your words beside what was built, product and technical decisions with the options not taken, use cases with examples, and what is still to settle.
- **Cannot make up a quote.** Quotes are compared with the transcript, and evidence has to be a file and line that exist.
- **Answers.** Ask on the page, and the session you are in answers there with diagrams, tables and code. Corrections change the page.
- **Picks up where it stopped.** Every card, question and audit is a line in `docs/visual-audit/journal.jsonl`. The next audit reads only what is new, and the page can show earlier ones.

It reads the sessions of Claude Code and Codex for the project, including its worktrees, and Grok's when you run it in Grok. It names other folders you worked on the project from, and adds them when you say so. The page runs on your computer only. The journal quotes your messages, so look at it before you commit it to a public repo. Keys, email addresses and your home folder's name are taken out.

You need Python 3.9 or later on macOS or Linux. Install it like check-check, with `visual-audit` in place of `check-check`.

```sh
cd visual-audit
python3 -m unittest discover -s tests   # offline, starts no models
evals/run_evals.py                      # real models: do they find what the user wanted, and answer on the page?
```

## relevant-tests

Write small tests, build and run only what a change can affect, and still find out when something else broke. For projects where tests and gates take most of an agent's time.

- **Better tests first:** small ones that fail for one reason and can run alone.
- **The language's own tools next:** what builds, lints and tests only what changed in Rust, Go, TypeScript, Python, Swift, Java, Elixir and Lean.
- **Fills the gap:** `scripts/affected.py` chooses by the package graph and by the files that tests read, and runs everything when in doubt. For cargo, go, npm and pnpm workspaces, and for packages you declare.
- **Says what did not run.** Not run is never reported as passed.
- **Keeps the net.** The whole suite still runs on the merged main branch, with an owner and a rule for when it is red.
- **Helps you find** where the time goes.

You need Python 3.9 or later and git. Install it like check-check, with `relevant-tests` in place of `check-check`. Test it with `cd relevant-tests && python3 -m unittest discover -s tests`.

It works on its own, and with the gates of [beads-harness](https://github.com/cgrunewald/beads-harness).

## Toolchain skills

One for each language: how to check that the fast set-up is in place, which command fits which moment, which faster engines exist and when not to use them, and how several agents share a machine.

- **rust-toolchain:** the right cargo command for each moment, sccache that really hits, what Cranelift and faster linkers bring and what they do not, and the traps that rebuild everything or run another worktree's code. `scripts/check_setup.py` checks the set-up and changes nothing.
- **go-toolchain:** one cache for all worktrees, what the test cache follows and misses, and linting beside other agents. `scripts/slow.py` lists the slowest compiles, links and tests.
- **python-toolchain:** uv, pytest, ruff and the project's type checker in their fast mode, with one environment per worktree, and what testmon, xdist, dmypy, ty and pyrefly miss.
- **elixir-toolchain:** keeps Mix from compiling everything again, also in a new worktree, and finds the file that causes it. Covers `mix test --stale` and its gaps, and a database per worktree.
- **swift-toolchain:** the command for each moment in packages and Xcode projects, a compilation cache shared between checkouts, and the traps that make a run pass without testing anything. `scripts/swift_check.py` shows settings that slow down a debug build.
- **typescript-toolchain:** type check, lint, test and install fast, and what each faster tool (TypeScript 7, tsrs, oxlint, Biome, pnpm's global store) cannot do. `scripts/ts_check.py` shows the package manager, compiler and slow settings of a project.
- **lean4-toolchain:** a warm server in place of a whole build for each attempt, the right proof engine for each kind of goal, and build caches that several worktrees share. `scripts/lean_doctor.py` checks the set-up and lists every declaration that rests on `sorry`, native code or an extra axiom.

Install them like check-check.

## License

[MIT](LICENSE)
