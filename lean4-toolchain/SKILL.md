---
name: lean4-toolchain
description: Use when writing or repairing Lean 4 proofs, or building a Lean or mathlib project, and above all when it is slow or several agents share the machine - "prove this", "fill in the sorry", "which tactic", "grind or omega", "lake build takes forever", "mathlib is rebuilding", "deterministic timeout", "maxHeartbeats", "can we use native_decide", "is this really proved". Gives the quick edit loop, the proof engine for each kind of goal and what it makes you trust, shared build caches, and the check that no sorry or unwanted axiom is left.
---

# Lean 4: prove and build quickly

Time goes to loading imports for each attempt, rebuilding what imports your file, and the wrong engine for the goal. Checked with Lean 4.37; names move between versions.

## 1. Check first

In the folder of the lakefile, run this skill's `scripts/lean_doctor.py setup`. It changes nothing. Then:

| It says | Do |
| --- | --- |
| mathlib has no build output | `lake exe cache get` before any build (about 0.5 GB down, 7 GB unpacked). Never let `lake build` compile mathlib |
| artifact cache not written to | `export LAKE_ARTIFACT_CACHE=true` for your own commands. Setting `enableArtifactCache` in the lakefile changes it for everyone: ask |
| LEAN_NUM_THREADS is not set | set it to your share of the cores |
| files without the module system | say what it would give (section 5); do not convert unasked |

Never change the toolchain, run `lake update` or add a dependency as a side effect.

## 2. Command for each moment

**While editing:** keep one warm server. `lean-beam` comes with recent toolchains (4.36 has it). Its MCP server is `lean-beam-mcp --toolset core`; ask before you register it. In a shell:

```sh
B="$(lean --print-prefix)/bin/lean-beam"
"$B" --root "$PWD" serve                 # leave running in the background
"$B" sync Foo/Bar.lean                   # after each saved edit: errors and version
"$B" goals before Foo/Bar.lean 3 41 2    # version, line, column (from 0)
"$B" run-at Foo/Bar.lean 3 41 2 -- "grind"   # try without editing
"$B" --root "$PWD" stop                  # at the end. Never commit .beam/
```

The server loads the imports once, a fresh `lean` each time. `success: true` only means that the tactic ran: look at the goals left.

**Without it:** `lake lean Foo/Bar.lean`. It builds the imports first. `lake env lean` checks against old imports without a word, and fails when they are only in the artifact cache.

**Before handing over:** `lake build --wfail Foo.Bar` and the modules that import it, then `scripts/lean_doctor.py axioms Foo`.

**In full, on merged main:** `lake build --wfail`, and `lake test` if there is a driver. What to run when: the `relevant-tests` skill.

## 3. Pick the engine by the goal

| Goal | First | Then |
| --- | --- | --- |
| linear over `Int`, `Nat`, with `/`, `%` by numbers | `lia` | `omega` |
| the same with functions, lemmas, cases | `grind [lemma, Type]` | split by hand |
| polynomial equation | `grobner`; mathlib `ring` | `grind` |
| linear over a field | `grind`; mathlib `linarith` | `nlinarith [hints]` |
| `BitVec`, `UInt32`, `Bool`, fixed width | `bv_decide` (adds an axiom) | `grind` for algebra |
| small finite check | `decide`, `decide +kernel` | a smarter checker, proved correct |
| cases of a small type | `cases x <;> rfl` | `cases x <;> simp_all`, `grind [Type]` |
| rewriting to a normal form | `simp?`, then keep `simp only [...]` | |
| numerals; signs (mathlib) | `norm_num`; `positivity` | |

The engine matters more than tuning: one 8-bit identity took hundreds of times more work by `decide +kernel` than by `bv_decide`, and `grind` did at once, on 32 bits, a distributive law where the SAT solver ran out of time on 8.

Search with `exact?`, `apply?`, `rw?`, `grind?`, `try?`, or Loogle: paste the answer, never commit the question. In mathlib the first `exact?` of a process builds a large index, so ask in the warm server.

Measurements, hammers, dead names: [references/engines.md](references/engines.md).

## 4. What is really proved

- **Scaffold with `sorry`:** prove the end from stated lemmas, then fill them in. `lake build` still exits 0.
- **`#print axioms thm`** shows what a theorem rests on. `propext`, `Classical.choice` and `Quot.sound` are normal. `sorryAx` is a hole, here or in a lemma far below.
- **`native_decide` trusts the whole compiler**; `bv_decide` trusts it to check the SAT certificate. Both show as `name._native.…`. A project may forbid them, as mathlib does `native_decide`: use them only where it already does, or ask. `decide`, `lia`, `omega`, `grind` and `grobner` add nothing.
- **Never** weaken a statement or add an `axiom` without saying so.

## 5. Builds

- **Module system:** in files that start with `module`, editing a proof, a private definition or an unexposed body does not rebuild the importers: 1 of 17 files here, and all 17 without it.
- **Imports:** `import Mathlib` costs each process several times the CPU of one tactic file. `lake shake` finds imports you do not use.
- **What makes everything build again:** `leanOptions`, toolchain or manifest changes; an edit low in the import graph. `touch` does not. `lake build --no-build` names what is out of date.
- **Timeouts:** heartbeats count work, not seconds: a busy machine is not the cause. Do not raise `maxHeartbeats`: split the proof, `clear` hypotheses, or use `simp only`.

Measuring, generated files, precompiling: [references/builds.md](references/builds.md).

## 6. Several agents on one machine

- One worktree each. Two `lake build` in one folder both build everything.
- With the artifact cache on, a second worktree compiled 0 files of 17. Never run `lake cache clean`: it empties it for all.
- Mathlib in a new worktree: copy `.lake` from another one, as a clone (`cp -cR` on macOS, `cp -R --reflink=auto` on Linux). Or link one `.lake/packages`, and then nobody runs `lake update` or `lake clean`.
- `LEAN_NUM_THREADS` limits how many files a build compiles at once. When memory is short, run one Lean process with mathlib at a time: each shows 1 to 4 GB, much of it mapped files.
