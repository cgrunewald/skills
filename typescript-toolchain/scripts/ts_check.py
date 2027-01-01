#!/usr/bin/env python3
"""Shows how a JavaScript or TypeScript project is set up for speed. Reads only, needs no network. Python 3.9+.

  ts_check.py [FOLDER]     default: the current folder

Each line starts with  ok    nothing to do
                       look  a choice to make: read the line
                       fix   wrong, or slow without a reason
"""
import json, pathlib, re, subprocess, sys

LOCKS = {"package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn",
         "bun.lock": "bun", "bun.lockb": "bun"}
# Options that TypeScript 7 refuses, with the values it refuses (None: any value).
GONE_IN_7 = {"baseUrl": None, "outFile": None, "downlevelIteration": None, "moduleResolution": {"node", "node10", "classic"},
             "module": {"amd", "umd", "systemjs", "system", "none"}, "target": {"es3", "es5"}, "esModuleInterop": {False},
             "allowSyntheticDefaultImports": {False}, "alwaysStrict": {False}}


def jsonc(text):
    """JSON with comments and trailing commas. Strings are kept as they are."""
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
    return json.loads(re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', lambda m: m.group(1) or "", text))


def read(path):
    try:
        return jsonc(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def installed(root, name):
    """The package found as `name` from root: node_modules here or in a folder above."""
    for folder in [root, *root.parents]:
        found = read(folder / "node_modules" / name / "package.json")
        if found:
            return found
    return {}


def major(version):
    m = re.match(r"\D*(\d+)", version or "")
    return int(m.group(1)) if m else 0


def options(path, seen=()):
    """compilerOptions of a tsconfig, with those it extends by relative path."""
    if path in seen:
        return {}
    config, out = read(path), {}
    parents = config.get("extends") or []
    for parent in [parents] if isinstance(parents, str) else parents:
        if parent.startswith("."):
            target = path.parent / parent
            if target.is_dir():
                target = target / "tsconfig.json"
            elif not target.is_file():
                target = pathlib.Path(f"{target}.json")
            out.update(options(target.resolve(), (*seen, path)))
    out.update(config.get("compilerOptions") or {})
    return out


def manager(root):
    here = next((f for f in [root, *root.parents] if any((f / n).exists() for n in LOCKS)), None)
    named = ""
    for folder in [root, *root.parents]:
        named = str(read(folder / "package.json").get("packageManager") or "").split("@")[0]
        if named or folder == here:
            break
    if not here:
        yield "look", f"no lockfile: ask which package manager the project uses{f' (package.json names {named})' if named else ''}"
        return
    found = sorted({LOCKS[n] for n in LOCKS if (here / n).exists()})
    if len(found) > 1:
        yield "fix", f"lockfiles of {' and '.join(found)}: ask which one counts, and install nothing before that"
    elif named and named != found[0]:
        yield "look", f"the lockfile is {found[0]}'s, but package.json names {named}: ask"
    else:
        yield "ok", f"package manager: {found[0]}"


def compiler(root, deps):
    ts, other = installed(root, "typescript"), {}
    if not ts:
        yield ("fix", "typescript is declared but not installed") if "typescript" in deps else ("look", "no typescript in package.json")
        return
    for name, spec in deps.items():
        if name != "typescript" and re.match(r"npm:typescript@\D*[7-9]", str(spec)):
            other = installed(root, name)
    version = ts.get("version", "")
    if major(version) >= 7:
        yield "ok", f"tsc {version}, the native compiler"
        lint = installed(root, "typescript-eslint") or installed(root, "@typescript-eslint/parser")
        limit = re.search(r"<\s*(\d+)", (lint.get("peerDependencies") or {}).get("typescript", ""))
        if limit and int(limit.group(1)) < 7:
            yield "fix", "the installed typescript-eslint does not take TypeScript 7: see the two-compiler set-up in references/compilers.md"
    elif other:
        yield "ok", f"tsc {other.get('version')}, the native compiler, beside the API of {version}"
    elif installed(root, "@typescript/native-preview"):
        yield "look", f"tsc {version}, and the old preview package (tsgo): typescript 7 has replaced it"
    else:
        yield "look", f"tsc {version}, the JavaScript compiler: TypeScript 7 is several times faster"


def configs(root, native):
    for path in sorted(root.glob("tsconfig*.json")):
        config, opts, name = read(path), options(path.resolve()), path.name
        if not config:
            yield "fix", f"{name}: cannot be read"
            continue
        if config.get("references") and config.get("files") == [] and not config.get("include"):
            yield "look", f"{name}: only references. `tsc -p {name}` checks nothing, use `tsc -b`"
            continue
        gone = sorted(k for k, bad in GONE_IN_7.items() if k in opts and (
            bad is None or (opts[k].lower() if isinstance(opts[k], str) else opts[k]) in bad))
        if gone:
            yield ("fix" if native else "look"), f"{name}: TypeScript 7 refuses its {', '.join(gone)}"
        missing = [] if opts.get("incremental") or opts.get("composite") else ["incremental"]
        missing += [] if opts.get("skipLibCheck") else ["skipLibCheck"]
        if missing:
            yield "look", f"{name}: without {' and '.join(missing)}"
        else:
            yield "ok", f"{name}: incremental, skipLibCheck"


def scripts(root, package, deps):
    lines = package.get("scripts") or {}
    if "typescript" in deps and not any(re.search(r"\b(tsc|tsgo|tsrs|vue-tsc|svelte-check|type-check)\b|\bvp check\b", s) for s in lines.values()):
        yield "look", "no script checks types: bundlers and test runners do not"
    for name, line in lines.items():
        if re.search(r"\beslint\b", line) and "--cache" not in line:
            yield "look", f"script {name}: eslint without --cache"
    for path in [*root.glob("vite*.config.*"), *root.glob("jest.config.*")]:
        text = path.read_text(errors="replace")
        if re.search(r"coverage\s*:\s*\{[^}]*?\benabled\s*:\s*true|collectCoverage\s*:\s*true", text):
            yield "look", f"{path.name}: coverage is always on. Turn it off while editing (--coverage.enabled=false, --coverage=false)"


def node():
    try:
        version = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return [("look", "no node on the PATH")]
    numbers = tuple(int(n) for n in re.findall(r"\d+", version)[:2])
    strips = numbers >= (23, 6) or (22, 18) <= numbers < (23,)
    return [("ok", f"node {version} runs .ts files itself") if strips else ("look", f"node {version} does not run .ts files itself")]


def check(root):
    root = pathlib.Path(root).resolve()
    package = read(root / "package.json")
    if not package and not (root / "package.json").exists():
        yield "fix", f"no package.json in {root}"
        return
    deps = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})}
    yield from manager(root)
    found = list(compiler(root, deps))
    yield from found
    yield from configs(root, any("the native compiler" in text for _, text in found))
    yield from scripts(root, package, deps)
    yield from node()


if __name__ == "__main__":
    if set(sys.argv[1:]) & {"-h", "--help"} or len(sys.argv) > 2:
        sys.exit(__doc__.strip())
    for state, text in check(sys.argv[1] if len(sys.argv) > 1 else "."):
        print(f"{state:5} {text}")
