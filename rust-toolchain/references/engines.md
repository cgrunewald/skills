# Faster engines: what they give and what they lack

State at the start of 2027: stable 1.101, nightly 1.103. These move quickly, so look at the linked page before you rely on a detail. "Not run here" means: from the documentation.

## Order of worth

1. **Build less:** `check` in place of `build`, `-p` in place of `--workspace`.
2. **Less debug info.** Works on stable, no risk.
3. **sccache** for new worktrees.
4. **Linker:** on Linux, if linking is a large part.
5. **Cranelift and nightly:** only if the measurement says so.

An engine for your own loop goes on your own commands. The final check, CI and releases use the project's compiler, profile and linker.

## Debug info

```sh
export CARGO_PROFILE_DEV_DEBUG=line-tables-only
```

Backtraces keep file and line. If the project's `Cargo.toml` already says `0` or `false`, leave it. A debugger shows no variables. About 15 % less compiler time for a full build, and a third less disk in a program with about 200 crates; no clear gain after a small edit. Nightly cargo already has this default. `split-debuginfo` needs no change: cargo uses `unpacked` on macOS.

Ready to propose for a project, as the cargo book recommends it:

```toml
[profile.dev]
debug = "line-tables-only"
[profile.dev.package."*"]
debug = false
[profile.debugging]          # cargo build --profile debugging
inherits = "dev"
debug = true
```

## Optimise one dependency, not the build

Debug code of hashing, compression, parsing or image crates is slow enough to dominate tests. SHA-256 over 40 MB went from some 20 s to 1 s with:

```toml
[profile.dev.package.sha2]
opt-level = 3
```

To try it on one command: `cargo test --config 'profile.dev.package.sha2.opt-level=3'`. Dependencies are built once, so this costs little. Do the same for one hot crate of your own only if it seldom changes. `"*"` takes all dependencies: simple, and a slower first build. Generic code is compiled in the crate that uses it, and stays slow. Build scripts and proc macros have their own table, `build-override`, already at level 0: raise it only if a proc macro is what is slow.

## Cranelift

A code generator for debug builds, in place of LLVM. Nightly only, in rustup for Linux, macOS and x86-64 Windows. [Its page](https://github.com/rust-lang/rustc_codegen_cranelift).

```sh
# needs, with the user's consent:
#   rustup component add rustc-codegen-cranelift-preview --toolchain nightly
CARGO_TARGET_DIR=target/clif CARGO_PROFILE_DEV_CODEGEN_BACKEND=cranelift \
  cargo +nightly build -Zcodegen-backend -p NAME
```

- **Gain here:** about a fifth less compiler time for full builds of two programs (20 and 200 crates). **After a small edit: none that we could see.** The edit is the case you wait for, so measure it in your project first. Its authors wrote 5 to 12 % for a large editor, early in 2026.
- **Panics:** on macOS, `catch_unwind` in your code did not catch, and values were not dropped while a panic went up. A test that needs either fails or ends the whole test program. `#[should_panic]` worked. By its documentation Windows has the same gap, and Linux has support that is switched off (neither run here).
- `std::arch` SIMD is only partly there. The code is as slow as any debug code.
- A test that fails only with Cranelift is not yet a bug: run it with LLVM. A test that passes still has to pass with LLVM before you hand over.
- Code generation for dependencies only, own crates with LLVM, passed all those panic tests: `--config 'profile.dev.package."*".codegen-backend="cranelift"'` with `-Zcodegen-backend`.
- sccache caches it too.
- It is a second toolchain: a second full build and a second folder on disk.

## Parallel front end

Type and borrow checking on several threads. On by default in nightly since November 2026, with 2 threads; not on stable. [Announcement](https://blog.rust-lang.org/2026/11/16/enabling-parallel-frontend-on-nightly/).

```sh
RUSTFLAGS="-Zunstable-options --jobs-frontend=8" cargo +nightly check
```

The older `-Zthreads=8` is still accepted. The compiler team reports 20 to 45 % for one crate from scratch, and 3 to 5 % after an edit. It uses idle cores: with several agents there are none, so leave it. Not measured here.

Do not set `RUSTC_BOOTSTRAP=1` to get nightly flags on stable: other crates notice it and change.

## Linkers

| System | rustc uses | Worth trying |
| --- | --- | --- |
| Linux x86-64, glibc | its own LLD, since 1.90 | mold or wild, for large programs with much debug info |
| Linux, other targets | the system's linker, often the slow GNU one | mold, wild or LLD: the largest gain |
| macOS | Apple's linker | nothing |

The Linux rows are not run here. For one command:

```sh
mold -run cargo build                                       # Linux; no flags change, so nothing is rebuilt
RUSTFLAGS="-Clinker=clang -Clink-arg=--ld-path=wild" cargo build   # replaces the project's rustflags
```

On macOS we linked one program of some 30 crates with each. The LLD that comes with Rust took clearly more processor time than Apple's linker and was slower. mold 3.1, whose macOS support is a first beta, worked and was not faster. It must be called `ld64.mold`: as plain `mold` it says that it does not support macOS. wild does not list macOS as supported. We did not test a very large program.

A linker does nothing for `cargo check`, and little where the last step is short: see it in `--timings` first. Release builds keep the project's linker.

## nextest

`cargo nextest run` runs each test in its own process, from all test programs at once; `cargo test` runs one program after the other. It gains with many test programs, and a crash or a hang stops one test only. It runs no doctests (`cargo test --doc`). Tests that share something in one process, such as a `OnceLock` fixture, build it again for each test: then `cargo test` can be faster. Build and run have separate limits: `--build-jobs`, `--test-threads`.

## Locks, on nightly

`-Zfine-grain-locking` lets two `cargo check` in one folder run side by side. It works, and its tracking issue still lists open problems. Separate worktrees do not need it.
