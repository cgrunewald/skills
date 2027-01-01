---
name: rust-toolchain
description: Use when you build, check, lint or test Rust and it takes long, when you start work in a Rust project or a new worktree, or when several agents build Rust on one machine - "cargo build is slow", "use sccache", "is sccache working", "faster debug builds", "Cranelift", "mold", "why does cargo rebuild everything", "Blocking waiting for file lock", "target folder is huge", "which cargo command". Checks the set-up, gives the command for each moment, says what faster compilers and linkers can and cannot do, and names the traps that rebuild everything or run another worktree's code.
---

# Use the Rust toolchain well

To choose *which* packages to test, use `relevant-tests`. This skill makes each cargo command cheap.

**Ask first:** installing a tool, or changing `Cargo.toml`, `.cargo/config.toml`, `rust-toolchain.toml` or anything in the home directory. Others get that change too. Variables and flags on your own commands need no question.

## 1. Check first

```sh
python3 scripts/check_setup.py /path/to/workspace     # in this skill; reads only
```

It prints `OK`, `NOTE` or `FIX`. Then set once per session, **the same for every agent**:

```sh
export RUSTC_WRAPPER=sccache                          # if `sccache --version` works
export CARGO_PROFILE_DEV_DEBUG=line-tables-only       # unless the project sets less
```

The second line makes cargo build everything once more, so set it before the first build.

- **sccache missing?** Offer it at once, and once: "Each new worktree builds all dependencies again. May I install sccache (`brew install sccache`) and turn it on for all Rust builds of this machine?" The script prints the command for this machine. After a yes, do [the steps](references/sccache.md#install): install, turn on, prove that it hits. Until then, or after a no, go on without.
- **Is it used?** `sccache --zero-stats`, build in a fresh target folder, `sccache --show-stats`. Dependencies must show as hits the second time.
- Leave `CARGO_INCREMENTAL` alone. sccache brings the dependencies, incremental your own crates. Use `CARGO_INCREMENTAL=0` only where nobody edits.

Details, sandboxes, sharing your own crates: [references/sccache.md](references/sccache.md).

## 2. The command for each moment

| Moment | Command |
| --- | --- |
| After an edit | `cargo check -p NAME`, with `--tests` if you changed tests |
| Does it work? | `cargo nextest run -p NAME FILTER`, or `cargo test -p NAME --lib FILTER` |
| Before handing over | `cargo clippy -p NAME -p ITS_USERS --all-targets`, then their tests, then `cargo test --doc -p NAME` (nextest runs no doctests) |
| Whole, by the one who merges | `--workspace --all-targets`, with the project's own toolchain, profile and flags |

- `clippy` does all that `check` does: run one of them. `check` and `build` share nothing: about to run tests? Skip `check`.
- Write the output to a file and read that.

## 3. Faster engines

For your own loop only. The final check, CI and releases use the project's compiler, profile and linker.

| Engine | Use it | Not for |
| --- | --- | --- |
| Less debug info | always: about 15 % less compiler time, a third less disk | a debugger |
| Cranelift, nightly only | if you wait for full debug builds: about a fifth less compiler time here, **nothing after a small edit** | tests with `catch_unwind` or cleanup after a panic (broken on macOS, and on Windows by its documentation), SIMD |
| Parallel front end | already on in nightly, 2 threads | raising it while other agents build |
| Linker | Linux: mold or wild if linking dominates. x86-64 Linux already uses LLD | macOS: Apple's was as good or better |

Installing a nightly component needs the user's yes.

How to use each: [references/engines.md](references/engines.md).

## 4. Several agents on one machine

- **One target folder for each worktree.** Two worktrees with one `CARGO_TARGET_DIR` or `build.build-dir` is the worst trap: cargo can call a crate fresh and run **the other worktree's code**. sccache is the safe way to share.
- **"Blocking waiting for file lock on build directory"**: another cargo works in the same folder and profile, often rust-analyzer. Wait. If it is the editor, tell the user about `rust-analyzer.cargo.targetDir`.
- **Jobs:** each cargo takes all cores. With N agents, set `CARGO_BUILD_JOBS` to cores / N, and `--test-threads` too.
- **Start the sccache server outside any sandbox**: `sccache --start-server`. Started inside one, it may store nothing, and everybody silently gets misses.
- Remove the target folder with its worktree.

## 5. Traps that build everything again

Ask cargo: `cargo build -v 2>&1 | grep Dirty` names the file, variable or dependency.

- Another `RUSTFLAGS`, profile variable, toolchain or `--target` is a second full build. `RUSTFLAGS` also replaces the project's `rustflags`.
- `-p a`, `-p b` and `--workspace` can turn on different features, and build shared dependencies again. Keep to a few selections.
- A build script without `cargo::rerun-if-changed` runs after any change in its package.
- Generators that write the same content again.
- `CI=1` in your shell turns incremental off (cargo 1.99 and later).
- `cargo clean` as a first try. Read the reason; then `cargo clean -p NAME`.

More, with reasons: [references/rebuilds.md](references/rebuilds.md).

## 6. Measure, then fix the slowest thing

`cargo build --timings` writes `target/cargo-timings/`. Measure the case you wait for: change a function body, then build. `touch` alone flatters.

| You see | Do |
| --- | --- |
| Dependencies dominate a new worktree | sccache; then fewer features and dependencies |
| One of your crates holds up the rest | split it |
| The last step, linking, dominates | less debug info; fewer test programs; then a linker |
| Many files in `tests/` | each links a program. One `tests/it/main.rs` with modules: a quarter of the work here, with 15 files |
| The tests run slowly, not the build | optimise only the hot dependency: `[profile.dev.package.NAME] opt-level = 3`. Hashing ran about 20 times faster here |
| Build scripts or first runs slow on macOS | the system scans each new program. The user can exempt a terminal (Privacy settings, Developer Tools), which lowers security |

Compare alternately, several times. On a busy machine compare processor time (`user` + `sys`): wall time doubles with nothing changed.
