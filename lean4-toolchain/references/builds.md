# Builds: measure, then fix

## Find the slow thing

1. **Which file?** `lake build -v` prints a time for each built module. The longest chain of imports counts, not the sum.
2. **Loading or proving?** `lake lean Foo/Bar.lean -- --profile` ends with totals by kind: `import`, `tactic execution`, `type checking`, `typeclass inference`, `simp`.
3. **Which proof?** `lake lean Foo/Bar.lean -- -Dtrace.profiler=true -Dtrace.profiler.threshold=300` prints a tree of every step above 300 ms. With `-Dtrace.profiler.output=prof.json` it writes a file for the Firefox Profiler.
4. **Did it get better?** On a shared machine compare heartbeats, not seconds: `count_heartbeats in` before a theorem (mathlib).

| You see | Do |
| --- | --- |
| `import` is most of it | narrower imports (`lake shake`), a warm server |
| one tactic | another engine, fewer hypotheses, `simp only`, an extracted lemma |
| `type checking` | the proof term is big: many case splits, or `decide` on something large |
| `typeclass inference` | give the instance or the type; avoid unfolding deep structures |
| `interpretation` | your own tactic or `#eval` is slow: make it faster, or precompile it, see below |
| a file of several minutes | split it, so that the parts build at the same time |

## Why did it rebuild?

Lake compares contents, not times. Next to each `.olean` is a `.trace` with its inputs and the command: compare it with the one from before. Seen here in 17 modules:

| Change in the lowest file | Rebuilt without `module` | With `module` |
| --- | --- | --- |
| comment at the end | 1 | 1 |
| a proof | 17 | 1 |
| a new private definition | 17 | 1 |
| the body of a definition | 17 | 1, because it was not exposed |

`leanOptions` in the lakefile rebuilds everything, `weakLeanArgs` nothing. To try an option, pass it to one file: `lake lean F.lean -- -Dname=value`.

## The module system

`module` at the top; `public import` for what users of the file need, `import` for what only proofs need; `public section` or `public` for the interface; `@[expose]` only where importers must unfold a body. A module can only import modules, so start at the bottom of the import graph. The reference has [the recipe](https://lean-lang.org/doc/reference/latest/The-Module-System/Common-Errors-and-Patterns): first everything `public`, then narrow it.

`lake shake` needs a finished build. `--explain` says why an import stays, `--fix` edits the files. Build after it: an import can matter for notation or instances.

## Caches

- **Lake's artifact cache** is shared by all projects on the same toolchain. By default Lake reads from it and does not write. `LAKE_ARTIFACT_CACHE=true` also writes; `LAKE_CACHE_DIR` moves it. Outputs may then be missing in `.lake/build`: tools that look there need `LAKE_RESTORE_ARTIFACTS=true`. The reference still calls it experimental.
- **Mathlib's** `lake exe cache get` keeps its downloads in `~/.cache/mathlib` (`MATHLIB_CACHE_DIR`) for all projects, but unpacks about 7 GB into each. `lake exe cache get Mathlib.Tactic.Ring` gets one module and what it imports. Its `--lake-cache` only covers commits of the master branch, not release tags.
- A mathlib tag fits exactly one toolchain. Move both together.

## Precompiled modules

`precompileModules = true` compiles a library to native code and loads it while later files are checked. It can only help where those files run your own heavy tactics or `#eval`, does nothing for ordinary proofs, and adds a link step. A small trial here saved no CPU time to speak of: measure yours before you keep it. Put such tactics in a library of their own and set it there.

## Generated Lean files

- Generate many files of moderate size, not one of thousands of lines, and write a file only when its content changes.
- Put proofs about generated data next to it only if they are generated too. Otherwise each new generation destroys work.
- Large literal tables cost elaboration: give the types, and avoid `deriving` what nobody uses.
- Check in the gate that the generated files fit their source: generate again and compare.

## A second opinion on the proofs

`lake env leanchecker Foo.Bar` replays the compiled module through the kernel. It finds code that put something in the environment by a trick; it does **not** complain about extra axioms or native code, nor, by its documentation, about `sorry` (that one was not tried). Ordinary projects do not need it. Against an untrusted author, `lake check` and `lake comparator` do more: they build in a sandbox, refuse other axioms, and with `--paranoid` run several independent kernels. They need `bubblewrap`, so Linux (not checked here).
