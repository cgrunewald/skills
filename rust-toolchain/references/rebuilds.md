# Why was it built again?

```sh
cargo build -v 2>&1 | grep Dirty
```

| `Dirty ...:` | Meaning, and what to do |
| --- | --- |
| `the file ... has changed` | the time stamp is newer. A tool that writes files without changing them (generators, formatters, `git checkout` back and forth) does this: make it write only on a difference |
| `the dependency X was rebuilt`, `info of dependency X changed` | follow X up to the first cause |
| `the precalculated components changed` | a build script without `cargo::rerun-if-changed` runs for any changed file of its package, a README too. Let it print the files it reads, one line each |
| `the env variable ... changed` | a build script or `env!` reads a variable that differs between shells |
| no `Dirty`, only `Compiling` | not a change but another build: other features, profile, flags, toolchain or target |

On nightly, `-Zbuild-analysis` keeps these reasons for past builds: `cargo report rebuilds`.

## Builds that live side by side

Cargo keeps one set of artifacts per combination, in the same target folder. Going back to the first costs nothing, but each new one builds all of it, and takes the disk space again:

- `check` and `build` share nothing. `clippy` uses the dependencies of `check`, and checks your own crates again.
- Tests build your library twice: with and without `cfg(test)`.
- Each value of `RUSTFLAGS`, of a profile setting, and each toolchain.
- `RUSTFLAGS` in the environment **replaces** `rustflags` from the config files. It is not added.

So choose one set of variables at the start of a session, and keep it.

## Features

`cargo check -p a` turns on what `a` needs, `cargo check --workspace` what all need together. A dependency with two feature sets is built twice, and everything above it. Ways out, cheapest first:

1. Use the same few selections: the same `-p` list in the loop, `--workspace` at the gate.
2. Nightly: `CARGO_RESOLVER_FEATURE_UNIFICATION=workspace cargo +nightly check -Zfeature-unification -p a`. One build of each dependency for any `-p`. Stable ignores the setting with a warning. It can turn on native features in wasm builds, and hides a feature that a crate forgot to ask for.
3. `cargo hakari`: the same on stable, with a generated crate that everyone depends on and somebody must keep up to date. Worth it from several hundred dependencies, when `-v` shows heavy crates built twice each day. Its authors name up to 1.7 times overall. We did not measure it.

See it: `cargo tree -e features -i NAME` shows who asks for what; compare two runs with `-v`.

## One folder for each worktree

Do not point two checkouts at one `CARGO_TARGET_DIR` or one `build.build-dir`. Cargo names workspace crates by their path **inside** the workspace, and decides by time stamps. We built worktree A, changed the code in worktree B, built B, and went back: cargo called A fresh and ran **B's code**, and the other way round. Tests then pass or fail for code that you do not have.

To move the large part to another disk, give each worktree its own place:

```sh
export CARGO_BUILD_BUILD_DIR='/big/disk/cargo/{workspace-path-hash}'   # cargo 1.91 and later
```

Programs still land in `target/`. Since cargo 1.100 the inside of the build folder has a new layout: find files with `--message-format=json`, not by path.

## Disk

- A debug target folder takes gigabytes, and nothing in it expires. Remove the target folder together with its worktree.
- Less debug info is the largest saving: for a program with about 200 crates, 4.5 GB full, 3.1 GB `line-tables-only`, 2.3 GB none.
- `cargo clean -p NAME` removes one package, `cargo clean --profile NAME` one profile. `--dry-run` shows the size.
- `cargo clean gc -Zgc` (nightly) cleans only the shared downloads in `CARGO_HOME`, never a target folder. Stable does that by itself once a day.
