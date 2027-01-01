# Proof engines

Lean 4.37.1, without mathlib. The unit is heartbeats, what `maxHeartbeats` limits (200000 by default): they do not depend on how busy the machine is. They count memory allocations, so they compare roughly, and time in the SAT solver is not in them.

## Measured

| Goal | Engine | Heartbeats |
| --- | --- | --- |
| 3 integers, 4 linear facts | `lia` / `omega` | 113 / 173 |
| `Nat` with `-`, `/`, `%` | `lia` / `omega` | 187 / 452 |
| 3 different numbers in 0..2, their sum | `lia` / `omega` | 272 / 722 |
| 4 different numbers in 0..3, their sum | `lia` / `omega` | 6424 / 3989 |
| chain of 12 `<` | `lia` / `omega` | 189 / 307 |
| `x ≤ y → y ≤ x → f x + 1 > f y` | `grind` | 79 |
| the same | `lia`, `omega` | fail |
| 64-bit `(a &&& b) + (a ^^^ b) = a \|\|\| b` | `bv_decide` | 185 |
| the same | `grind` | fails |
| the same, 8 bits | `decide +kernel` | 82467 |
| the same, 8 bits | `bv_decide` / `native_decide` | 105 / 62 |
| `x*(y+z) = x*y+x*z`, 8 bits | `bv_decide` | no answer in its 60 s limit |
| the same, 32 bits | `grind` | 136 |
| `(x+y+z)^8 = (x+y+z)^4*(z+y+x)^4` | `grobner` / `grind` | 149 / 154 |
| `x+y=3 → x*y=2 → x^2+y^2=5` | `grobner` | 146 |
| property of primes below 60 | `decide` / `decide +kernel` / `native_decide` | 1658 / 511 / 99 |
| 8 x 8 constructors | `decide` over a list / `cases <;> simp_all` | 229 / 516 |

So: `lia` usually does less work than `omega`, but not always. Try both on a slow goal, and keep the one that wins.

## Which adds what to the trusted base

| Engine | Axioms seen with `#print axioms` |
| --- | --- |
| `decide`, `decide +kernel`, `rfl` | none of its own; `+kernel` skips the elaborator's check, not the kernel's |
| `simp`, `omega`, `lia`, `grind`, `grobner`, `linarith`, `ring`, `norm_num` | at most `propext`, `Classical.choice`, `Quot.sound` |
| `bv_decide` | the same, and one `name._native.bv_decide.ax_…` for each use |
| `native_decide`, `decide +native` | one `name._native.native_decide.ax_…` for each use |
| `sorry` | `sorryAx` |

Before Lean 4.29 the native ones showed as `Lean.ofReduceBool` and `Lean.trustCompiler`.

Without `native_decide`: make the check smaller, use `decide +kernel`, or write an efficient checker, prove it correct once, and run that in the kernel.

## Notes on each

- **`grind`** combines congruence closure, lemma instantiation, case splits, `lia`, linear arithmetic and ring solving. It is not for goals whose cases explode: use `bv_decide`. It unfolds only what you name: `grind [f]`. To split on a type, name it: `grind [K.rank, K]`. Mark lemmas with `@[grind]` only with care; each one costs every later call. `grind?` prints a smaller call to keep. `grind +verbose` explains a failure. The limit on splits is `branches` since 4.37 (it was `splits`).
- **`lia`** is the integer part of `grind`, `grobner` the ring part, `grind_linarith` and `grind_order` the others. Each fails sooner than `grind` when the goal is not its own.
- **`bv_decide`** gives a counterexample when the goal is false: read it. It needs `import Std.Tactic.BVDecide`. `bv_decide?` stores the certificate in a file, so that the solver does not run again; commit that file. Unknown functions become free variables. Multiplication of two variables is hard for it.
- **`decide`** needs a `Decidable` instance. There is none for `∀ k : K` over an inductive type without mathlib's `Fintype`: quantify over a list of the constructors, or use `cases`. "Maximum recursion depth" means: `+kernel`, or another way.
- **`simp`** in the middle of a proof breaks when a lemma is added somewhere. Keep `simp only [...]` there; plain `simp` is fine as the last step.
- **`aesop`** (mathlib) for logic, sets and membership. Where `grind` closes the same goal, prefer the quicker of the two.
- **`try?`** runs several engines and lists those that worked. A good first question.

## Names that are gone

`cutsat` is now `lia`. `simp_arith` is `simp +arith`; on one small integer goal it burned the whole heartbeat limit, so prefer `lia`. `polyrith` is gone, its service was shut down: use `grobner`.

## Hammers and other provers (not run here)

They are dependencies: adding one changes the manifest, so ask first. At the end of 2026 LeanHammer, Duper, lean-auto and lean-smt were all kept up to date with Lean 4.37.

- **LeanHammer** (`hammer`): picks lemmas, calls an external prover, rebuilds the proof with Duper. By default the lemma selection asks a remote server, so the goal leaves the machine.
- **lean-smt** (`smt`): calls cvc5 and replays its proof. Look at `#print axioms` afterwards.
- **Duper**: superposition for first-order goals, given the lemmas.

Use them to find a proof, and try to keep a proof in core tactics, so that the project does not depend on them.

## Searching

A first `exact?` with `Mathlib.Tactic` imported cost about 6 s of CPU for the index; a second one in the same process next to nothing.

- In the file: `exact?`, `apply?`, `rw?`, `grind?`, `simp?`, `try?`.
- By shape or name, all of mathlib: `curl -s 'https://loogle.lean-lang.org/json?q=Nat.Prime,%20%22infinite%22'`. It follows the newest mathlib, not yours: check that the lemma exists.
- In words: LeanSearch, Lean Finder, LeanExplore (not checked here).
- Plain `grep` in `.lake/packages/mathlib/Mathlib` is quick and has your version.

Remote search sends your query out. In a private project, search for the general shape, not for its own names.

## Servers for agents

| | |
| --- | --- |
| `lean-beam`, `lean-beam-mcp` | comes with the toolchain, version always fits. Tries tactics, shows goals, lists `sorry` (`todo`). Called experimental by its authors. `save` writes build output from the server; it is not the final check |
| [lean-lsp-mcp](https://github.com/oOo0oOo/lean-lsp-mcp) | separate (`uvx lean-lsp-mcp`), for older toolchains or for its search tools, some of which are remote and limited in rate. Not run here |
| [repl](https://github.com/leanprover-community/repl) | for scripts that check thousands of snippets. Needs a build that fits the toolchain. Not run here |

After you change an imported file: `lean-beam save` on it, then `refresh` on the one that imports it. After a `lake build` from outside or a change to the lakefile, stop the server and start it again.
