# The compilers

Checked with TypeScript 7.1.2, 6.0.3 and tsrs 7.1.2, except where it says so.

## Where TypeScript 7 stands

- `npm install -D typescript` gives it, and the command is `tsc`. `@typescript/native-preview` and `tsgo` were the preview; they are out of date.
- The same type checking as 6 by design. It can still report other errors: on one open-source project it found four where 6 found none. Look at them, do not silence them.
- It writes JavaScript and declarations, builds project references in parallel, and watches.
- The API is new and different (`typescript/sync`, `typescript/async`, since 7.1). `require('typescript')` no longer gives the compiler. Tools written for the old API need 6: at the time of writing typescript-eslint (`peerDependencies: typescript <6.1.0`), and webpack or Jest plug-ins that check types. Look at the peer dependencies, not at this list.
- Vue, Svelte and Astro files: 7.1 has "content mappers", which need `--runExternalCode` because they run code of the package. See what the framework supports. Not checked.

## 7 for checking, 6 for the tools that need it

```json
"devDependencies": {
  "@typescript/native": "npm:typescript@^7.1.2",
  "typescript": "npm:@typescript/typescript6@^6.0.2"
}
```

`tsc` is then 7, `tsc6` is 6, and `import 'typescript'` finds the API of 6. Do not install plain `typescript@6` beside an alias for 7: both bring a `tsc`, and it is luck which one you get. See with `npx --no -- tsc --version`.

For a check of your own, leave the project alone:

```sh
npm install --prefix "$SCRATCH/ts7" typescript@7
"$SCRATCH/ts7/node_modules/.bin/tsc" -p tsconfig.json --noEmit --incremental --tsBuildInfoFile "$SCRATCH/ts7/project.tsbuildinfo"
```

## From 5 or 6 to 7

Go to 6 first: it warns about what 7 refuses. Gone: `baseUrl`, `outFile`, `downlevelIteration`, `moduleResolution: node` and `classic`, `module: amd`, `umd`, `system`, `target: es5`, and `false` for `esModuleInterop`, `allowSyntheticDefaultImports` and `alwaysStrict`. Other defaults: `strict` is on, `types` is empty (name `node`, `vitest/globals` and so on), `rootDir` is the folder of the `tsconfig`. `ts_check.py` lists what a project still has.

## Options that save time

| Option | Effect |
| --- | --- |
| `incremental` | Keeps a `.tsbuildinfo` and checks only what a change affects. With no change, a fraction of the time. After an edit to a file that much depends on, little gain here. Works with `noEmit`. Keep the file out of git |
| `composite` and `references`, with `tsc -b` | Packages are built in order, and those without a change are skipped. Dependents read declarations, not sources |
| `skipLibCheck` | Does not check `.d.ts` files. It also skips your own hand-written ones |
| `isolatedDeclarations` | Exports must state their types. Then other tools can write declarations file by file, without a checker. For libraries and large workspaces; it does not make a plain `tsc --noEmit` faster. Gain not measured |
| `--noCheck` | Emits without checking. Only if another step checks |
| `--checkers N` | 4 by default. Fewer use less memory and processor time, more finish sooner on an idle machine. Fix the number in CI: in rare cases it changes which errors appear |
| `--builders N` | Projects built at once by `-b`. Multiplies with `--checkers` |

## Costly types

```sh
tsc -p . --noEmit --incremental false --extendedDiagnostics     # files, types, instantiations, time, memory
tsc -p . --noEmit --explainFiles | less                         # why is this file in the program?
tsc -p . --noEmit --incremental false --generateTrace "$SCRATCH/trace"
```

A `composite` project also needs `--composite false` beside `--incremental false`.

Look for the longest `checkSourceFile` and `checkExpression` entries in the trace (Perfetto or `chrome://tracing` opens it). What helps: a stated return type on exported functions, `interface extends` in place of large intersections, fewer very large unions, and less recursion in generic types.

## tsrs

`tsrs` follows each TypeScript release, function by function, and takes the same options. Its default mode aims at identical errors. `--fast` may add, drop or move some, according to its documentation, so leave it out when you compare. When `tsrs` is installed, a recent oxlint uses it for typed rules in place of `oxlint-tsgolint`.

## Lint with types

```sh
oxlint --type-aware src                   # needs oxlint-tsgolint (or tsrs) beside it
eslint --cache --cache-location node_modules/.cache/eslint/ src      # untyped rules only
```

With two promise rules (`no-floating-promises`, `no-misused-promises`), oxlint and typescript-eslint named the same 45 lines in one project. Compare your own rules the same way before you propose a change. `--type-check` adds compiler errors for the files that it lints; it does not replace `tsc`, which checks the whole program.
