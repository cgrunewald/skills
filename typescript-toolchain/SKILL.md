---
name: typescript-toolchain
description: Use when type checking, linting, testing, building or installing a TypeScript or JavaScript project, and when that is slow or gets in the way of other agents - "tsc is slow", "use tsgo", "TypeScript 7", "the types don't check in tests", "eslint takes forever", "npm install in every worktree", "port already in use", "which package manager", tsc -b, tsbuildinfo, typescript-eslint, oxlint, Biome, Vitest, Jest, pnpm, Turborepo, Nx, running .ts files in Node. Gives the fast set-up, the command for each moment, what each faster tool cannot do, and the traps.
---

# Work fast with the TypeScript toolchain

Three things cost the time: checking types, linting with types, installing. **Bundlers and test runners do not check types.** For which tests to run, see the skill `relevant-tests`.

Checked with TypeScript 7.1, Node 24 and Vitest 5. This field moves fast: `npm view PACKAGE version`.

## 1. Check first

```sh
python3 scripts/ts_check.py PROJECT      # from this skill's folder; reads only
```

`fix` lines are wrong, `look` lines are a choice. Changing `package.json`, a lockfile, a `tsconfig` or the linter reaches everyone: propose it with numbers, and wait for a yes. To try a tool yourself, install it in a scratch folder outside the project.

**The lockfile names the package manager. Use only that one.** `package-lock.json`: npm. `pnpm-lock.yaml`: pnpm. `yarn.lock`: yarn. `bun.lock`: bun. Two of them: ask. Never delete a lockfile to make an install pass.

## 2. The command for each moment

| Moment | Command |
| --- | --- |
| Editing | `npx --no -- tsc --noEmit --incremental -p tsconfig.json`, `npx --no -- vitest run src/plan.test.ts`, the linter on your files |
| Before handing over | `tsc` on the whole project (`tsc -b` with references), `vitest run --changed "$(git merge-base HEAD main)"`, the linter on the package |
| In full | the project's own scripts, as CI runs them: types, lint, all tests, the real build |

- `npx --no --` runs what the project installed or fails. Plain `npx tsc`, without TypeScript installed, fetches an unrelated package called `tsc`. `biome` is another trap: the real one is `@biomejs/biome`.
- A `tsconfig.json` that holds only `references` and `"files": []` checks nothing with `-p`. Use `tsc -b`.
- Coverage that is always on makes each small run slower: `--coverage.enabled=false` (Vitest), `--coverage=false` (Jest).

## 3. Faster engines

| Tool | Gives | Does not |
| --- | --- | --- |
| **TypeScript 7** (`typescript`, command `tsc`; was `tsgo`) | The native compiler: several times less processor time, same checks, emit, `-b`, `--watch` | Have the old JavaScript API or language-service plugins. typescript-eslint still needs 6: install both |
| **tsrs** | A Rust port of 7, faster still here, same errors | Count as settled: young. For the loop, not for the verdict |
| **oxlint** | Lint in under a second. `--type-aware` with `oxlint-tsgolint` runs nearly all typed rules | Run every ESLint plugin. Its default rules differ: compare before you replace |
| **Biome** | Lint and format in one; its own, partial type inference | Have the typed rules of typescript-eslint |
| **esbuild, swc, Vite, tsx** | Turn TS into JS fast | Check types. Add `tsc --noEmit` |
| **Node itself** (22.18, 24.3 and later) | Runs `node script.ts` | Check types, read `tsconfig.json`, run enums, parameter properties, decorators or `.tsx` |

Setting up 7 beside 6, moving from 6 to 7, project references, and finding slow types: [references/compilers.md](references/compilers.md).

What decides a merge are the project's own tools, not your faster one.

## 4. Several agents on one machine

- **Install per worktree, never share or link `node_modules`.** pnpm makes this cheap: files are hard links into one store. `virtualStoreType: global` makes another worktree nearly free here; it is a project setting, and some tools dislike packages outside the project. To try it: `PNPM_CONFIG_VIRTUAL_STORE_TYPE=global`.
- **Install only when the lockfile changed.** `npm ci` deletes `node_modules` and starts again: right for CI and a new worktree, a waste in a loop. Frozen and quick: `pnpm install --frozen-lockfile`, `yarn install --immutable`, `bun install --frozen-lockfile`.
- **Limit workers.** `vitest run --maxWorkers=4`, `jest --maxWorkers=4`, `tsc --checkers 2`, `turbo run --concurrency=4`, `NX_PARALLEL=3`. With `tsc -b`, `--builders` multiplies `--checkers`.
- **Ports.** Take a free one: port 0, or your own number with `vite --port 5183 --strictPort`. Without `--strictPort`, Vite moves to the next port, and you may test another agent's server. Stop your server by its process id, never with `pkill node`.
- **No remote cache without a yes.** It uploads build results. `turbo run test --cache=local:rw`; `NX_DISABLE_REMOTE_CACHE=true`.

## 5. Traps that do everything again

- **Two compilers, one `.tsbuildinfo`.** 6 and 7 each throw the other's file away, so each run is a cold one. Your own compiler gets its own `--tsBuildInfoFile`.
- **The same for `eslint --cache`** when the version or configuration changes. With typed rules the cache is also **wrong**: a file whose imports changed is not linted again. Use it for untyped rules.
- **A barrel file** (`index.ts` that exports everything) makes each test load the whole package.
- `vitest --changed` follows static imports, not files read at run time. `--sinceLastRun` misses new files.
- `turbo` and `nx` replay old results if an input is not declared. See `turbo run test --dry-run`.

## 6. Measure, then fix the slowest

1. `tsc --noEmit --incremental false --extendedDiagnostics`: many files mean a wrong `include`, a long check time means costly types.
2. Vitest's last line splits the time: `import` and `transform` point to barrels, `environment` to jsdom where node would do, `tests` to the tests. `vitest doctor` tries other settings on the whole suite. `--no-isolate` halved the time here, and broke 31 tests.
3. `TIMING=1 eslint .` lists the rules by cost.
4. Compare processor time (`/usr/bin/time -p`, user + sys), alternating the variants: load spoils the clock.

Report the type check, the lint and the tests as three results. "Tests pass" says nothing about types.
