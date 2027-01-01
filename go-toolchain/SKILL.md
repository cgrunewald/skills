---
name: go-toolchain
description: Use when building, testing or linting Go and it is slow, rebuilds or reruns too much, or several agents or worktrees share a machine - "go test is slow", "why isn't this cached", "every worktree compiles everything again", "the build cache is huge", "parallel golangci-lint is running", "should I use -count=1", "which package is slow to build". Also before the first go or golangci-lint run in a project. Gives the fast set-up, the command for each moment, what the test cache follows and misses, and how to find the slow package.
---

# Work with the Go toolchain

Go already builds and tests only what changed. Which tests a change needs: see the skill `relevant-tests`.

Checked with Go 1.27, golangci-lint 2.16 and gopls 0.25.

## 1. Check first

```sh
go version; go env GOCACHE GOFLAGS
go tool                # also lists tools the project pins in go.mod
git worktree list      # more than one? read section 4
```

- Use the commands and flags of the project's Makefile or CI first. Other flags are other cache entries.
- Set flags for your own commands with the environment: `export GOFLAGS="$(go env GOFLAGS) -trimpath"`. `go env -w` changes them for every project of this user: do not use it.
- A change to a Makefile, CI, `.golangci.yml` or `go.mod` (`go get -tool`) is for everyone. Say what it gains, and ask.

## 2. Command for each moment

| Moment | Command |
| --- | --- |
| After an edit | `go vet ./plan` (compiles the package and its tests, runs nothing), then `go test ./plan -run Ferry` |
| Before you hand over | `go build ./... && go test ./...`, with the project's flags, and `golangci-lint run --new-from-merge-base=main` |
| In full | `go vet ./... && go test -race ./...`, the whole lint, and tests without `-short` |

- Name packages, also for the current one: `go test .`. Plain `go test` never uses the cache for results.
- `go test` runs only some of the vet checks.
- `go fix -diff ./plan` shows rewrites to modern Go, and exits 1 when there are some. Without `-diff` it edits: a commit of its own.

## 3. Faster engines

There is no other, faster compiler for debug builds. What helps:

| Engine | Gives | Not for |
| --- | --- | --- |
| `-trimpath` | worktrees share compiled packages and test results: see section 4 | debuggers need path mapping; tests that find files with `runtime.Caller` get a module path and fail |
| `-ldflags=-w` | no debug data, so less to link for a large program | `go test` and `go run` leave it out already; a program you will debug |
| `gopls` | references, rename, and diagnostics without a build | the final check |
| `GOCACHEPROG` | a cache shared between machines, by a program you choose | one machine: the normal cache is already shared. Who can write to it can change your builds |

From the shell: `gopls references ./plan.Ferry` takes a name (older versions: `file.go:12:6`), and `gopls check file.go` shows diagnostics. `-remote=auto` (one server for many calls) failed here with `references`. `gopls mcp` serves agents and is still experimental. Each server holds the whole workspace in memory: one per checkout, not per agent.

## 4. Several agents on one machine

- **Share GOCACHE.** It is safe for parallel use: not one for each agent.
- **Use `-trimpath` in all worktrees.** Without it the folder is part of the key for your own packages, so each new worktree compiles them all and runs every test. With it, testing a new worktree of a large project took about 1% of the CPU time here. All must use the same flags, also whoever fills the cache. Without it, each worktree also adds its own copies, many GB for a large project.
- **Jobs.** `-p` is packages at once, `-parallel` is tests at once inside one package. Both follow the cores, so they multiply: `GOMAXPROCS=4 go test -p 4 ./...`. `-p` and GOMAXPROCS do not change the key of a result; `-parallel`, `-cpu` and `-timeout` do.
- **golangci-lint takes a lock for the whole machine** and fails at once with "parallel golangci-lint is running" (exit 3, not a lint finding). `--allow-serial-runners` waits for its turn. `--allow-parallel-runners` runs beside the others, each with its own memory: add `-j 2`.

## 5. Traps

| Seen | Because |
| --- | --- |
| Never cached | `-count=1`, `-shuffle=on`, no package named, or the test failed |
| Runs again after nothing changed | the test opens a file of the module written in the last 2 seconds, or whose time changed: a checkout, a generator, a test that writes into the module. Write to `t.TempDir()` |
| Runs again with the same code | other flags: `-run`, `-v`, `-short`, `-timeout`, `-race`, `-cover` and `-tags` each have their own entry |
| **Cached, but should not be** | the test reads a file outside the module, a server or the clock, which Go does not see. Use `-count=1` for that package only |
| Everything compiles | new `GOFLAGS`, `-gcflags=all=`, tags, Go version, `CGO_ENABLED`, or a new folder without `-trimpath` |
| A C library changed, the build did not | the cache does not follow those: `go build -a` |

Why did this test run again?

```sh
GODEBUG=gocachetest=1 go test ./plan 2>&1 | grep testcache
```

Do not run `go clean -cache` or `-testcache`: they hit everyone on the machine, and Go removes old entries itself.

## 6. Measure, then fix the slowest

```sh
go test -debug-actiongraph=graph.json ./...   # undocumented flag; go build has it too
scripts/slow.py graph.json                    # what was compiled, linked and vetted again, slowest first
go test -json ./... > tests.json; scripts/slow.py tests.json     # slowest packages and tests that ran
```

| Slowest is | Do |
| --- | --- |
| linking of many test programs | fewer, larger test packages; fewer dependencies in each |
| one test | add `-cpuprofile cpu.out`, then `go tool pprof -top cpu.out` |
| lint | `golangci-lint run -v` shows time and memory; `--enable-only` runs few linters in the loop |

On a busy machine compare CPU time (user + sys), not the clock.
