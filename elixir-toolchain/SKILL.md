---
name: elixir-toolchain
description: Use when compiling, testing or type checking Elixir, Phoenix or an umbrella app and it is slow, recompiles too much, or several agents or worktrees share a machine - "mix compile recompiles everything", "one change recompiles 200 files", "compile-connected", "mix test is slow", "a new worktree compiles for minutes", "tests clash on the database", "dialyzer takes forever". Also before the first mix compile, mix test or dialyzer run in a project. Gives the fast set-up, the command for each moment, what mix test --stale misses, and how to find what causes a recompile.
---

# Work with the Elixir toolchain

Mix compiles only what changed, if the modules let it. Which tests a change needs, and when to run all: see the skill `relevant-tests`.

Checked with Elixir 1.18.4 and 1.20.5 on OTP 27. `mix help TASK` shows what your version has.

## 1. Check first

```sh
elixir --version; grep -n 'elixir:' mix.exs   # the version the project asks for?
ls apps 2>/dev/null; git worktree list            # umbrella? more than one checkout?
grep -n 'database' config/test.exs                # does the name use MIX_TEST_PARTITION?
mix xref graph --format stats --label compile-connected    # compiles first; the top files cause most recompiles
```

- Settings for your own commands go in the environment: `MIX_OS_DEPS_COMPILE_PARTITION_COUNT=4 mix deps.compile`, `ERL_FLAGS="+S 4:4"`.
- Changes to `mix.exs`, `config/` or the Elixir version are for everyone. Say what they gain, and ask.

## 2. Command for each moment

| Moment | Command |
| --- | --- |
| After an edit | `mix test test/plan_test.exs:42`, or `mix test --stale --max-failures 1` |
| Some failed | `mix test --failed` |
| Before you hand over | `mix format --check-formatted`, `MIX_ENV=test mix do compile --warnings-as-errors + test`, and the project's `credo` |
| In full, and in CI | the same with the whole suite, never only `--stale`; dialyzer if the project has it |

- `--stale` follows modules, not files that a test reads. A changed `priv/x.json` gave "No stale tests", while the full run failed. Name such tests yourself.
- `--stale` and `--failed` exit 0 when they ran nothing.
- `mix test --stale --dry-run` (1.19) lists what would run.
- In an umbrella: `mix do --app shop test`, then the apps that depend on it.

## 3. Faster engines

| Engine | Gives | Does not |
| --- | --- | --- |
| Elixir 1.19 and 1.20 | less compile time, say the release notes | not measured here. To upgrade is the project's decision |
| `MIX_OS_DEPS_COMPILE_PARTITION_COUNT` (1.19) | dependencies compile in several processes; the notes advise half the cores | help your own code, or matter once they are compiled. Fewer on a shared machine |
| `elixirc_options: [module_definition: :interpreted]` (1.20) | may compile large projects faster on many cores | give precise stack traces for compile errors. Not measured here |
| The compiler's own type checker (1.20: all constructs) | type errors and dead clauses at each compile, with no set-up | check `@spec`. Dialyzer does |

## 4. Several agents on one machine

- **One `_build` per worktree.** Do not link it or share it through `MIX_BUILD_ROOT`: Mix remembers the folder it compiled in, and compiles your whole app again each time another worktree uses it. Hex packages are already shared in `HEX_HOME`.
- **Start a new worktree from a compiled one.** Copy both folders (`cp -c` is a clone on macOS; on Linux, `cp -R --reflink=auto`):

  ```sh
  cp -cRp ../main/deps ../main/_build .
  MIX_ENV=test mix compile --no-check-cwd     # 1.19.2 and later
  ```

  The dependencies are reused in every version. The flag reuses your own app too, which otherwise compiles fully because the folder changed. Use it once for each `MIX_ENV`, before `mix test`, which does not accept it.
  The cost: modules that stored an absolute path when they compiled still point to the **old** worktree. If `grep -rnE '__DIR__|__ENV__|File.cwd|Path.expand' lib` finds such modules, leave the flag out.
- **A database per worktree.** Phoenix puts `MIX_TEST_PARTITION` in the name, and you may set it without `--partitions`: `MIX_TEST_PARTITION=_plan mix test`. If the name is fixed, ask to add it.
- **Cores.** The compiler and the tests use them all. `ERL_FLAGS="+S 4:4"` limits both; `mix test --max-cases 4` limits only the tests.
- **Dialyzer.** dialyxir keeps the PLTs of Erlang and Elixir in `MIX_HOME`, for all checkouts, and the project's in `_build`, which the copy brings along.

## 5. Traps that compile everything again

| Seen | Because |
| --- | --- |
| One file compiles many others | they use it at compile time: a macro, `use`, or a call in a module body. Worst when that file depends on more files ("compile-connected"): in one large library a comment in a small file compiled 337 of 816 files |
| Everything compiles | other compiler options in `mix.exs` (a comment or version there does not), a changed `config/`, Elixir or OTP; another `MIX_ENV`; `--force`; a new folder (section 4) |
| A changed data file is ignored | the module reads it when it compiles, and does not name it in `@external_resource` |

Why does this file compile again?

```sh
mix xref graph --label compile --sink lib/plan.ex --only-nodes     # who compiles again when plan.ex changes
mix xref graph --format cycles --label compile-connected           # cycles; --fail-above N makes it a gate
```

Repair: call functions inside functions, not in module bodies or attributes; keep macros in small modules that depend on nothing else.

## 6. Measure, then fix the slowest

```sh
mix compile --force --profile time      # each file, and how long it waited for others
mix test --slowest 20                   # tests, with setup; runs one at a time
mix test --profile-require time         # loading the test files; runs no tests
```

| Slowest is | Do |
| --- | --- |
| tests one after another | `async: true` where no global state is used: application environment, named processes, files |
| database tests | the Ecto sandbox with `async: true`. PostgreSQL only: MySQL can deadlock |
| one slow file to compile | split large macros or generated code; see who waits for it |
| one function | `mix profile.tprof -e 'Plan.run()'` |

On a busy machine compare CPU time (user + sys), not the clock.
