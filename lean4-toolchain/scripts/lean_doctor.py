#!/usr/bin/env python3
"""Look at a Lean 4 project the way an agent needs it. Changes nothing in it.

  lean_doctor.py setup                  is the fast set-up in place? (starts only `lean --version`)
  lean_doctor.py axioms Foo Foo.Bar     build these modules, then list every declaration under
                                        them that brings in sorry, native code or its own axiom
  lean_doctor.py axioms --allow native Foo

`axioms` looks at all modules of the library Foo that Foo imports. Modules it does not
import are not looked at: name them too. Exit 0: clean. 1: something found. 2: could not check.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

SKIP = {".lake", ".git", "node_modules", "build"}

PROBE = """import Lean
%(imports)s
open Lean
#eval show CoreM Unit from do
  let env ← getEnv
  let roots : List Name := [%(roots)s]
  let standard : List Name := [``propext, ``Classical.choice, ``Quot.sound]
  let names := env.header.moduleNames
  let mine := env.constants.fold (init := #[]) fun acc n c =>
    match env.getModuleIdxFor? n with
    | some i => if roots.any (·.isPrefixOf names[i]!) then acc.push (names[i]!, n, c) else acc
    | none => acc
  let mut indirect : Array (Name × Name × Array Name) := #[]
  let mut introduced : NameSet := {}
  for (m, n, c) in mine do
    let bad := (← collectAxioms n).filter (!standard.contains ·)
    if bad.isEmpty || c matches .axiomInfo _ then continue
    let direct := c.getUsedConstantsAsSet
    let here := bad.filter direct.contains
    for a in here do
      introduced := introduced.insert a
      IO.println s!"DOCTOR\\t{a}\\t{n}\\t{m}"
    if here.isEmpty then indirect := indirect.push (m, n, bad)
  -- what reaches these modules only through a declaration of another package
  for (m, n, bad) in indirect do
    for a in bad do
      unless introduced.contains a do IO.println s!"DOCTOR\\t{a}\\t{n}\\t{m}"
  IO.println s!"DOCTOR-END\\t{mine.size}\\t{indirect.size}"
"""


def sources(root):
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for f in files:
            if f.endswith(".lean") and f != "lakefile.lean":
                yield os.path.join(folder, f)


def strip_comments(text):
    """Remove block comments (they nest) and line comments. Strings are not parsed."""
    out, depth, i = [], 0, 0
    while i < len(text):
        two = text[i:i + 2]
        if two == "/-":
            depth, i = depth + 1, i + 2
        elif two == "-/" and depth:
            depth, i = depth - 1, i + 2
        elif depth:
            i += 1
        elif two == "--":
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def scan(root):
    """Counts and places that cost time or trust, from the text of the sources."""
    found = {"files": 0, "modules": 0, "import Mathlib": [], "maxHeartbeats": [],
             "sorry": [], "native_decide": []}
    for path in sorted(sources(root)):
        with open(path, encoding="utf-8", errors="replace") as f:
            code = strip_comments(f.read())
        name = os.path.relpath(path, root)
        found["files"] += 1
        found["modules"] += bool(re.match(r"\s*module\b", code))
        if re.search(r"^\s*(public\s+)?import\s+Mathlib\s*$", code, re.M):
            found["import Mathlib"].append(name)
        for key, pattern in (("maxHeartbeats", r"\bmaxHeartbeats\b"), ("sorry", r"\bsorry\b"),
                             ("native_decide", r"\bnative_decide\b|\bdecide\s*\+native\b")):
            if re.search(pattern, code):
                found[key].append(name)
    return found


def some(names):
    return ", ".join(names[:3]) + (" and %d more" % (len(names) - 3) if len(names) > 3 else "")


def setup(root):
    lines = []

    def say(good, text):
        lines.append(("ok    " if good else "look  ") + text)

    pin = os.path.join(root, "lean-toolchain")
    if os.path.exists(pin):
        with open(pin) as f:
            say(True, "toolchain " + f.read().strip())
    else:
        say(False, "no lean-toolchain file here: run this in the folder of the lakefile")
    prefix = ""
    if shutil.which("lean"):
        got = subprocess.run(["lean", "--print-prefix"], cwd=root, capture_output=True, text=True)
        prefix = got.stdout.strip() if got.returncode == 0 else ""
    if not prefix:
        say(False, "`lean` does not run here; elan may have to fetch the toolchain")
    elif os.path.exists(os.path.join(prefix, "bin", "lean-beam")):
        say(True, "lean-beam comes with this toolchain: use it for the edit loop")
    else:
        say(False, "no lean-beam in this toolchain: use `lake lean FILE`")

    config = ""
    for name in ("lakefile.toml", "lakefile.lean"):
        if os.path.exists(os.path.join(root, name)):
            with open(os.path.join(root, name), encoding="utf-8") as f:
                config += f.read()
    env = os.environ.get("LAKE_ARTIFACT_CACHE", "")
    on = env.lower() in ("1", "true", "yes", "on") or re.search(
        r"enableArtifactCache\s*:?=\s*true", config)
    say(bool(on), "Lake artifact cache is %s" % (
        "on" if on else "not written to: set LAKE_ARTIFACT_CACHE=true to share builds between worktrees"))
    threads = os.environ.get("LEAN_NUM_THREADS")
    say(bool(threads), "LEAN_NUM_THREADS=%s" % threads if threads else
        "LEAN_NUM_THREADS is not set: a build takes every core")

    packages = os.path.join(root, ".lake", "packages")
    if os.path.isdir(os.path.join(packages, "mathlib")):
        built = os.path.isdir(os.path.join(packages, "mathlib", ".lake", "build", "lib"))
        say(built, "mathlib is built" if built else
            "mathlib has no build output: run `lake exe cache get` before any build")

    s = scan(root)
    say(s["files"] == s["modules"], "%d of %d files use the module system" % (s["modules"], s["files"]))
    for key, why in (("import Mathlib", "import the parts you need"),
                     ("maxHeartbeats", "a proof that needs more is a proof to split"),
                     ("native_decide", "trusts the compiler"), ("sorry", "not proved")):
        if s[key]:
            say(False, "%s in %d files (%s): %s" % (key, len(s[key]), why, some(s[key])))
    print("\n".join(lines))
    return 0


def kind(axiom):
    if axiom == "sorryAx":
        return "sorry"
    if "._native." in axiom or axiom in ("Lean.ofReduceBool", "Lean.ofReduceNat", "Lean.trustCompiler"):
        return "native"
    return "axiom"


def parse(output):
    """(rows, number of declarations looked at, those that only use a bad one) or None if the probe did not finish."""
    rows, end = [], None
    for line in output.splitlines():
        # the first line of a message carries its position in front
        at = line.find("DOCTOR")
        if at < 0:
            continue
        parts = line[at:].split("\t")
        if parts[0] == "DOCTOR" and len(parts) == 4:
            rows.append((kind(parts[1]), parts[1], parts[2], parts[3]))
        elif parts[0] == "DOCTOR-END" and len(parts) == 3:
            end = (int(parts[1]), int(parts[2]))
    return None if end is None else (sorted(set(rows)), end[0], end[1])


def axioms(root, modules, allow):
    for m in modules:
        if not re.match(r"^[^\W\d]\w*(\.[^\W\d]\w*)*$", m):
            print("not a module name: " + m, file=sys.stderr)
            return 2
    build = subprocess.run(["lake", "build"] + ["+" + m for m in modules], cwd=root,
                           capture_output=True, text=True)
    if build.returncode:
        print(build.stdout + build.stderr, file=sys.stderr)
        return 2
    text = PROBE % {"imports": "\n".join("import " + m for m in modules),
                    "roots": ", ".join("`" + m for m in modules)}
    with tempfile.TemporaryDirectory() as tmp:
        probe = os.path.join(tmp, "Probe.lean")
        with open(probe, "w", encoding="utf-8") as f:
            f.write(text)
        # `lake lean`, not `lake env lean`: it also finds modules that are only in the artifact cache
        run = subprocess.run(["lake", "lean", probe], cwd=root, capture_output=True, text=True)
    result = parse(run.stdout)
    if run.returncode or result is None:
        print(run.stdout + run.stderr, file=sys.stderr)
        return 2
    rows, looked, users = result
    bad = [r for r in rows if r[0] not in allow]
    for k, axiom, name, module in bad:
        print("%-7s %s  (%s, by %s)" % (k, name, module, axiom))
    print("looked at %d declarations: %d findings; %d declarations rest on others that use more than "
          "the standard axioms" % (looked, len(bad), users))
    if looked == 0:
        print("nothing looked at: are these the right module names?", file=sys.stderr)
        return 2
    return 1 if bad else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("setup")
    a = sub.add_parser("axioms")
    a.add_argument("modules", nargs="+")
    a.add_argument("--allow", action="append", default=[], choices=["native", "axiom"])
    args = p.parse_args(argv)
    root = os.getcwd()
    return setup(root) if args.command == "setup" else axioms(root, args.modules, args.allow)


if __name__ == "__main__":
    sys.exit(main())
