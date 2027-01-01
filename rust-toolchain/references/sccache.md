# sccache: where it helps, and how to have it

Checked with sccache 0.23 and cargo 1.101 on macOS. Older versions lack some of the settings below: look with `sccache --version` and [its Rust notes](https://github.com/mozilla/sccache/blob/main/docs/Rust.md).

## Install

Ask first: it is a program on the user's machine, and the second step changes every Rust build there. One question covers both.

1. **Install.** `brew install sccache` (macOS, Linux), `cargo binstall sccache`, or the system's packages (`pacman`, `dnf`, `apt-get`, `winget install Mozilla.sccache`). `cargo install sccache --locked` always works and compiles for minutes. Old system packages lack settings named on this page: look at `sccache --version`.
2. **Turn it on** for the whole machine in `~/.cargo/config.toml` (`$CARGO_HOME/config.toml` if that is set). Read the file first and add to it: a second `[build]` or `[env]` table is an error.

   ```toml
   [build]
   rustc-wrapper = "/opt/homebrew/bin/sccache"   # the output of `command -v sccache`: editors often have another PATH

   [env]
   SCCACHE_IGNORE_SERVER_IO_ERROR = "1"   # a sandbox that cannot reach the server compiles without it, and does not fail
   SCCACHE_ALLOW_INCREMENTAL = "1"        # a shell with CARGO_INCREMENTAL=1 builds, and does not fail
   ```

   Only for this project: `.cargo/config.toml` there, without the full path. Others get it too, and then need sccache. Only for you: `export RUSTC_WRAPPER=sccache`.
3. **Start the server** outside any sandbox: `sccache --start-server`.
4. **Prove it:** build the same project in two fresh folders with `sccache --zero-stats` between them. The second must show hits for the dependencies. Tried this way on macOS, also in a sandbox without network and with `CARGO_INCREMENTAL=1`.

Tell the user what you changed, and how to undo it: remove those lines. Nothing has to be built again for that.

## What it caches

| Crate | sccache | cargo's incremental |
| --- | --- | --- |
| Dependencies from a registry or git | yes, and **across worktrees without any setting** | never used |
| Your own crates in the dev profile | no: they are incremental | yes, inside one target folder |
| Your own crates with `CARGO_INCREMENTAL=0` | yes | off |
| Programs, test programs, `cdylib`, `dylib` | never: they link | yes, apart from the link |
| Proc macros | with `SCCACHE_CACHE_PROC_MACROS=1` | dependencies: no |
| Dependencies with a build script that writes `OUT_DIR` | only at the same path, or with base folders, see below | no |

Measured on a program with some 30 crates, processor time for the first build in a second worktree: about half with the defaults, about a quarter when its own crates came from the cache too.

So the two do not compete. Keep incremental on where you edit, and let sccache bring the dependencies. Turn incremental off only where nobody edits: CI, a checkout that checks merged main once.

- `cargo check` and `cargo build` have separate entries. A cache filled by `build` does not help `check`.
- The values of `CARGO_*` variables are part of the key. Agents with different values, even for `CARGO_INCREMENTAL`, do not share. Use the same environment for all of them.
- `CARGO_INCREMENTAL=1` makes sccache stop with an error. The dev profile is incremental without it. If some tool sets it: `SCCACHE_ALLOW_INCREMENTAL=1`.
- Turning the wrapper on or off does not rebuild what is already in the target folder.

## See that it hits

```sh
sccache --zero-stats
cargo build -p NAME            # in a new worktree, or after cargo clean
sccache --show-stats           # hits, misses, and "Non-cacheable reasons"
```

`--show-stats` counts since the server started, for everyone on the machine. In a folder that is already built, cargo does not call the compiler, so there is nothing to count. Reasons that are normal: `incremental`, `crate-type (bin)`, `crate-type (proc-macro)`, `-`.

| You see | Cause |
| --- | --- |
| No requests at all | wrapper not set in this shell, or everything was fresh |
| Misses on each run | different toolchain, flags, profile, features or `CARGO_*` values |
| `Cache write errors` | the server cannot write its folder, see the sandbox |
| `couldn't connect`, `Operation not permitted` | no server, and this shell may not start or reach one |

## The server

The first compile starts a server in the background, **with the rights and environment of whoever came first**. It serves everyone on that port afterwards, and stops after 10 idle minutes.

- **Started in a sandbox** that cannot write the cache: it answers every request, stores nothing, and builds still succeed. Everybody on the machine gets misses. Start it outside first, `sccache --start-server`, or stop and start it again. Others lose nothing but their counters.
- **Sandbox without network:** the client cannot reach `127.0.0.1:4226` and the build fails. Either use a socket file that the sandbox allows (`SCCACHE_SERVER_UDS=/path/s.sock`, for the server and every client), or set `SCCACHE_IGNORE_SERVER_IO_ERROR=1`, which compiles without the cache.
- **Started inside a lock:** harmless with 0.23. The server closes what it inherits, so a `flock` ends with its holder (tried both with `--start-server` and with a first compile). It does outlive your command: a job runner that kills or waits for all children will kill it or wait.
- One cache folder, one server. Its documentation warns that two servers on one folder cause failed builds. For a test of your own, set both `SCCACHE_SERVER_PORT` and `SCCACHE_DIR`.
- The limit is 10 GiB. Change it with `SCCACHE_CACHE_SIZE=30G`, set when the server starts.

## Sharing your own crates between worktrees

Only for checkouts without incremental, all with the same environment:

```sh
export RUSTC_WRAPPER=sccache CARGO_INCREMENTAL=0
export SCCACHE_BASEDIRS_GIT_ROOT=true
export SCCACHE_BASEDIRS_VERBATIM_ENV_DEPS=CARGO_MANIFEST_DIR,CARGO_MANIFEST_PATH
```

The last line is not optional. Without it a crate with `env!("CARGO_MANIFEST_DIR")`, which is how many tests find their samples, comes from the cache with the path of **the other worktree**, and reads that worktree's files. We saw it happen; with the line, each worktree got its own path. Panic messages and debug info can still name the other worktree. A proc macro that reads files or variables by itself is not covered at all: do not use this for a release or for the final check.

`SCCACHE_ALLOW_INCREMENTAL=cache` also caches incremental crates, for the first build in a new worktree. A hit brings no incremental state, so the first edit after it is slower.
