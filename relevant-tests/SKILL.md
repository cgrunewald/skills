---
name: relevant-tests
description: Use when tests, builds or gates take most of the time, when a change is about to trigger the whole suite, or when deciding what to run, where to put a test, or what a gate should hold - "only run the tests that matter", "tests take forever", "the gate takes an hour", "which tests do I need", slow CI, queued landings, agents waiting for a build slot, flaky timeouts on a busy machine. Also when writing tests, fixtures or work specs that several agents will run in parallel. Shapes small tests that can run alone, builds, lints and tests only what a change affects with each language's own tools (Rust, Go, TypeScript, Python, Swift, Java, Elixir, Lean), and says what did not run.
---

# Build and run only what a change can affect

A change should cost the tests that can fail because of it. The rest still runs, beside the work and not in front of it.

Better tests come first, then the language's own tools, and a script of your own only for what those miss.

Two rules hold everywhere:

- **Not run is not passed.** Every report says what ran, on which commit, and what did not. "Tests pass" means all of them.
- **Speed never comes from weaker tests.** Do not delete, skip, ignore, loosen or retry a test to save time. Move it to another tier, make it cheaper with the same power to fail, or make the product faster.

## 1. Write better tests

The selection is only as good as the tests. One program that builds a whole world and checks forty things has to run for each of the forty.

- One reason to fail for each test, on the smallest input that shows it. Under a second for logic; anything over 10 s needs a reason.

- Put logic where it can be tested without the expensive thing: a pure function in a small package, not a method behind a server, a renderer or a generated world.
- Beside every sweep over all cases, write one cheap representative that fails for the same reason. The cheap one goes in the change tier, the sweep in the whole tier.
- A test reads only files of its own package. Anything else is declared. Never loop over a folder that others add to without an owner for that loop.
- Build an expensive fixture once and share it, keyed by its content.
- Wait for a condition, never for a time. Assert counts of work, not seconds: workers share machines.
- Give each test a timeout that is far above normal, so that a hang fails and a busy machine does not.

Examples and the reasons: [references/design.md](references/design.md). Commands for Rust, JavaScript, Go, Python, Swift and Lean: [references/recipes.md](references/recipes.md).

## 2. Build and test only what is affected, with the language's own tools

Lint and build count too: they are often slower than the tests. Use what the language has before you add anything.

| Language | Build and lint | Tests |
| --- | --- | --- |
| Rust | `cargo clippy -p a -p b --all-targets` | `cargo nextest run -p a -p b`, or `cargo test -p a -p b`. Cargo caches builds, not test results, and does not pick the dependents: name them |
| Go | `go build ./...`, `go vet ./...` | `go test ./...`: unchanged packages come from the cache |
| TypeScript, JavaScript | `tsc -b` with project references | `vitest run --changed BASE`, `jest --changedSince=BASE` |
| The same, in workspaces | `turbo run build lint --affected`, `nx affected -t build lint` | `turbo run test --affected`, `nx affected -t test`, `pnpm --filter "...[BASE]" test` |
| Python | `mypy` and `ruff` keep caches | `pytest --testmon` (plugin), or the test folders by name |
| Swift | SwiftPM and Xcode rebuild what changed | `swift test --filter`, `xcodebuild -only-testing:` |
| Java, Kotlin | `gradle build --build-cache` | `gradle test`: skips modules whose inputs did not change |
| Elixir | `mix compile` | `mix test --stale` |
| Lean | `lake build --wfail Module`: without the flag, `sorry` passes | the same: building is the test |
| Several languages | `bazel build` or the tool above for each | `bazel test`: cached by declared inputs |

All of them share one gap: a file that a test opens when it runs (a sample, a snapshot, a schema) is often invisible to them. Move it into the test's own package, or declare it.

In a repository with several languages, a change runs the checks of the languages it touches, and of those that read what it generates.

## 3. Pick the tier

| Tier | When | Holds | Budget |
| --- | --- | --- | --- |
| Loop | after each edit | the one test, file or module you are working on | 30 s |
| Change | once, before you hand over or merge | build, lint and tests of every package the change can affect | 5 min |
| Whole | on the merged main branch, in batches, in the background | everything, slow sweeps too | its own rhythm |

If the whole suite takes under about 5 minutes, it is the change tier. Stop here: selection would only add risk.

In a loop, run a slow command once with its output in a file, and read the file. Running it again with another `grep` costs the whole run. Do not run a tier that somebody else runs on the same content right after you.

## 4. Fill the gap: choose by rule or script

For when the language's tools do not pick the dependents (cargo), or tests read shared files. The rule:

1. List the changed files against the merge base, with uncommitted, new and deleted ones.
2. Each file's package, and every package that builds on it, at any distance. Users of a package's tests only count when the tests changed.
3. Add the tests that **read** a changed file when they run: samples, snapshots, schemas, generated code. The package graph does not know these.
4. Run **everything** for a lockfile, toolchain, build or test configuration, the runner or the selection itself, a file you cannot place, or a base you are not sure of.

`scripts/affected.py` in this skill does this for cargo, go, npm and pnpm, and for any language whose packages you declare:

```sh
affected.py list                                   # what, why, and what will NOT RUN
affected.py run -- cargo nextest run {cargo}       # {go}, {npm}, {pnpm}, {packages}
affected.py inputs                                 # files that tests name and nobody declared
```

Set it up once per project:

1. Copy the script into the project, so that everyone runs the same version.
2. Check out the last 20 or so commits in a scratch clone and run `affected.py --base HEAD^ list` on each. At first most of them say "everything", and name the files that nobody placed.
3. Write `affected.json` from that (`affected.py --help` has the form). `reads` is for shared files that tests open. `nothing` is for files that no test opens, such as prose. `nothing` is the dangerous one: a wrong line there hides failures, so search the tests for the name first.
4. Run `inputs`. It lists the shared files that a package names and the map does not give it, also when `nothing` has them. Put each under `reads`, or under `mentions` if nothing is opened. When the list is empty, add `inputs` to the gate. It cannot see a path that is put together at run time.
5. Compare the selection with what the whole suite said on a few changes that broke something. Each miss is an undeclared input.

If a selection is nearly always everything, the cause is design, not selection: see section 1.

## 5. Keep the net

Two changes can each pass and fail together, and a selection can miss. So the whole suite must run on merged main:

- **When:** after a fixed number of merges, and before every release. In its own checkout, so that nobody waits for it.
- **Who:** one named owner, the person or agent who merges. Not "the team".
- **Red:** stop merging. Repeat the failing test alone on the red commit. If it fails, bisect the merges since green with that one test, then fix or revert. If it passes, its fault is load, time or order, and that is a bug with an owner, not a pass.
- **Then:** ask why the change tier missed it, and declare the input or add the cheap test that would have caught it.

Do not narrow a gate before this exists.

A result may be reused only for identical content: same tree, command, toolchain. "Only a comment changed" is not identical.

## When it is slow, measure first

Do not guess. Time the build and the run apart, and list the slowest tests: usually a few of them, or the build, hold most of it. Then read [references/diagnose.md](references/diagnose.md): it goes from what you measured to what to change, including when the product is slow and not the test.

## Report

```
Ran: 3 of 13 packages (parser, planner, cli), 212 tests, all passed, on 4f2a91c + uncommitted.
Not run: the other 10 packages; 14 slow tests of planner (whole tier, last green on 88c01de, 6 merges ago).
```

## Excuses

| You think | But |
| --- | --- |
| "I'll run everything, to be safe" | It takes the machine from everyone else, and the whole tier does it anyway. |
| "It's only a data file" | Somebody's test reads it. Find out who, or run everything. |
| "My package passes, so it's done" | The packages that build on it have not run. |
| "It failed once and passed on the second try" | Then it can fail. Find what differs. |
| "It's slow, so I'll mark it ignored" | An ignored test that no tier runs is a deleted test. |
| "The gate hangs sometimes, I'll raise the limit" | Look at where it hangs first. |
