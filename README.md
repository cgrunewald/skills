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

## skill-miner

Find out which skills you should have. Say "what do I keep repeating?" or "which skills can I delete?".

- **Reads every session** of Claude Code, Codex and Grok on your computer, and counts how often each skill, plugin and command was really used. It needs seconds to minutes for gigabytes, and the next time it reads only what is new.
- **Leaves out what is not a habit:** prompts that programs typed, and sessions that were branched and so say the same thing again.
- **Proposes** skills to create, change, install, merge or remove, and says when a plain rule in `CLAUDE.md` or a lint check would do better.
- **Needs proof.** Quotes are compared with your sessions. A new skill needs the same need in three sessions. A skill that was used, or installed a short time ago, is not called dead weight.
- **Changes nothing until you pick.** Removed skills can be put back, and what you turned down is not proposed again.

What you typed goes to the model that reads it, with keys and email addresses taken out. The index stays in `~/.local/state/skill-miner`.

## skill-bench

Design and run evals for a skill. Say "write evals for this skill" or "does this skill help?".

- **Starts from failures**, not from what SKILL.md says: real corrections, pressure to skip a rule, traps, and a control where the right thing is to do nothing.
- **Tests the answer key first.** Every check needs a good example that passes and a bad one that it catches. This finds most mistakes before a model runs.
- **Compares** the skill with no skill, or with an older version, and says when the difference could be chance or when a case shows nothing.
- **Tests when the skill starts**, and when it should not, next to other skills that want the same prompts.

Runs go through Claude Code or Codex in a sandbox and use your quota. Both skills need Python 3.9 or later. Install them like check-check. Test them with `python3 -m unittest discover -s tests` in their folder (offline), and with `skill-bench/scripts/skill_bench.py run skill-miner` (real models).

## cut-release, install-on-iphone, visual-sweep

Three jobs that were asked for again and again, and were left half done.

- **cut-release:** takes one "cut a new release" through to the end: checks, version, release page, package tap, the copy on your machine. It stops when a check fails, and writes the procedure down if the project has none.
- **install-on-iphone:** gets an app onto your real phone. It looks at the phone before the long build, finds a certificate that the profile really holds, never uninstalls the old copy to get past an error, and reports built, installed and launched separately.
- **visual-sweep:** looks for faults in a 3D scene before you see it. When you report one, it finds the others like it and adds a check for that kind.

Each has an eval set for skill-bench. Install them like check-check.

## Ways of working

Written from about 500 real sessions; [what prompts work](docs/what-prompts-work.md) has the findings. They have no evals yet.

| Skill | One-liner |
|---|---|
| **`sharpen`** | The entry point. Upgrades a rough ask into the high-success shape before any code is written: exemplar anchor, scope bounds, authority asked once ("ship as I go?"), acceptance criteria, banned shortcuts, a verification plan on the real surface, and what runs in parallel. |
| **`loop-author`** | Writes the contract for an autonomous run (/loop, /goal, "keep going until") as a file, launched by a one-line pointer: work unit, spec and journal, gates, ship authority, standing rules, blocked rule, housekeeping, exit. Short forms for count targets ("till 250") and conditional chains ("once X, do Y"). |
| **`rca`** | Diagnose-before-fix rails: start from current state, inventory the failures, mechanism with primary evidence, bug versus by-design, a repro that fails before the fix and passes after, flake / PR-caused / broken-on-main triage, alert triage, banned band-aids, and a report that covers onset, path to live and the detection gap. |
| **`design-options`** | Bounded, numbered decision memos: what exists today, options at more than one layer (smallest change, deeper model change, new surface), one recommendation (combinations allowed), rejected options, and open decisions with defaults so the answer is one line. |
| **`find-exemplar`** | Check whether the requested behavior already exists, then find the sibling to call, extract from or mirror, at the right layer. Reports `Exemplar:` and `Deviations:`. Switches to exemplar-hunting the moment an approach is rejected as hacky, wrong-layer or overfitted. |
| **`handoff`** | Both ends of a context switch. Write: a paste-ready block (problem, root cause, decisions, standing rules, state with proof, next steps, key files). Resume: rebuild that block from the previous session's transcript, re-check it, and continue without offering a menu. Also the shape of a "where are we" answer. |
| **`persist-rule`** | Converts repeated corrections, repeated requests and "always/never" preferences into durable artifacts: an existing linter extended > test > CLAUDE.md > skill > loop standing rules. The check is shown failing on the offence before it is trusted. |
| **`tweet-reply-review`** | Review a draft or convert notes/essays into a tweet or thread in the author's live voice. Ranks internally, prints a plain-language call + the post. |
| **`beautify-page`** | Marketing/landing pages with anti-AI-slop craft: token plan, distinctive type/color, one signature, purposeful motion. Build, polish, or meta-prompt modes + paste-ready prompt pack. |
| **`visualize-data`** | Data → claim → chart → designed self-contained HTML. Newsroom / visual-essay / scale-poster / explainer registers, FT chart lookup, anti-dashboard slop. Research + paste prompts included. |
| **`omarchy-plugin`** | Author/review/publish Omarchy Quickshell plugins: clone-a-builtin, `qs.Ui` contract, QML untrusted-content (AutoText remote images), Process/argv secrets, marketplace listing. |
| **`overseer`** | One session runs the others: decode terse prompts, route them to the owning worktree session (Herdr) or a subagent, attach the standing rules to every brief, inspect the repo for its default branch, agent harness and standing worktrees, open or recycle a worktree session per feature, hold the proof and review bar, and report back in one numbered screen. Includes a prompt decoder, per-phase SDLC playbook, brief templates, and a read-only fleet snapshot script. |
| **`pr-to-green`** | A pushed change is not a finished one. Arms a background CI watch after every push, classifies each failure (this change, already red on the default branch, flake), fixes at the cause, and reports once with proof. On request, follows release and deploy through to observed working. Does not merge unless asked. |
| **`bug-bash`** | Use the real product as a signed-in user, write a bug list with evidence, fix each bug in its own worktree and PR in parallel, re-test after the fixes deploy, clean up the test data. |
| **`product-video`** | A recorded video of a product journey, made in the [Splice](https://github.com/cgrunewald/splice) editor, of one of four types: product demo, friction log, tutorial, or release clip (60 s or less). Scenario and beat budget storyboarded in Splice, a screen take with anchor lines and checks, then a separate narration take read from a full numbered transcript and cut line by line onto the beats — intro, face in frame, click zooms, callouts, fades and persona handoffs. Files live in the project's `docs/videos/<type>/` and run on local or staging. Includes templates, Splice recipes and validated scene files. |

Install them like check-check, or pick with `npx skills add cgrunewald/skills`.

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
