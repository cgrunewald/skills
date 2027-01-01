# Commands

`affected.py` stands for your copy of `scripts/affected.py`. Check a flag with `--help` when it is refused: tools change.

## Rust

```sh
cargo nextest run -p planner -E 'test(ferry)'        # loop; or: cargo test -p planner ferry
affected.py run -- cargo nextest run {cargo}         # change; nextest skips doc tests: cargo test --doc -p planner
affected.py run -- cargo clippy {cargo} --all-targets -- -D warnings
cargo nextest run --workspace --run-ignored all      # whole
cargo test --no-run --timings                        # build time by crate (HTML report)
```

- Each file in `tests/` is a program of its own, linked separately. Put them in one: `tests/it/main.rs` with modules.
- Nextest lists slow tests and can stop hangs: `slow-timeout = { period = "60s", terminate-after = 5 }` in `.config/nextest.toml`. It starts a process for each test, so a fixture in a `LazyLock` is built again for each: keep it on disk, or use `cargo test` for that program.
- Arithmetic in tests: `[profile.dev.package."*"] opt-level = 2`, and the same for your own hot crate.
- `-p a` and `--workspace` can turn on different features, and then shared dependencies are built twice. A separate target folder per checkout ends the wait for the lock, and costs disk.

## JavaScript and TypeScript

```sh
npx vitest run src/plan.test.ts -t ferry             # loop
npx vitest run --changed "$(git merge-base HEAD main)"   # change, in one package: follows imports, not files read at run time
npx jest --changedSince=main                         # the same for jest
affected.py run -- pnpm {pnpm} --if-present test     # change, in workspaces; npm: npm test {npm} --if-present
npx playwright test e2e/login.spec.ts                # browser tests by file; the whole set is the whole tier
```

- `tsc --noEmit` is a separate check: a test runner does not check types.
- Start the server once for the whole run, not in each file.

## Go

```sh
go test ./plan -run Ferry                            # loop
affected.py run -- go test {go}                      # change
go test ./...                                        # whole: packages with the same inputs come from the cache
go test -json ./... > out.json                       # time per test
```

- Go's cache already skips unchanged packages, and it follows files opened inside the module and environment variables that tests read. `-count=1` turns it off; do not use it out of habit. Files outside the module and the network are not followed.
- `if testing.Short() { t.Skip() }` for sweeps: `-short` in the change tier, without it in the whole tier.
- Build tags give other packages and other tests. Select with the same tags: `GOFLAGS=-tags=integration affected.py ...`.

## Python

```sh
pytest tests/test_plan.py -k ferry                   # loop
affected.py run -- pytest {packages}                 # change, if packages are named after their test folders
pytest -m "not slow"                                 # change tier without sweeps
pytest --durations=20                                # slowest tests, setup shown apart
```

- No graph to read: declare packages and `needs` in `affected.json`.
- `scope="session"` for an expensive fixture, and only if no test changes it. With `pytest-xdist`, each worker builds its own: keep it on disk under a lock.

## Swift and Xcode

```sh
swift test --filter PlannerTests                     # loop, in a package
xcodebuild build-for-testing -scheme App -destination "$DEST" -derivedDataPath build/dd
xcodebuild test-without-building -scheme App -destination "$DEST" -derivedDataPath build/dd \
  -only-testing:AppTests/PlannerTests                # build once, then run what you need
```

- Move logic out of the app into a Swift package. `swift test` on the Mac takes seconds; a simulator takes minutes.
- UI tests are the whole tier, with one short path in the change tier.
- One derived data folder per checkout. A new one is a clean build.

## Lean

- `lake build Planner.Ferry` builds one module and what it imports. Building is the test, and lake builds only what changed, so a small import graph is the whole matter: import what you use, not an umbrella file.
- Keep slow proofs in files that few others import.

## Other languages

Declare the packages in `affected.json` and use `{packages}`, or write the same rules into a small script: package, dependents, readers, everything when in doubt.
