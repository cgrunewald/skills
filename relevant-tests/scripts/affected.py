#!/usr/bin/env python3
"""Which packages a change can affect, and running a test command on those only. Python 3.9+, git.

  affected.py list                          the selection, and why
  affected.py run -- cargo test {cargo}     run the command on the selection
  affected.py inputs                        paths a package names outside itself that nothing declares

Options before the command:
  --base REF      compare with REF (default: the last commit in common with the main branch)
  --changed FILE  take the changed paths from FILE, one per line (default: $BH_CHANGED if set)
  --map FILE      default: affected.json in the repository root

Placeholders, each replaced by the selection in that tool's own flags, or by its flag for everything:
  {cargo}  -p a -p b | --workspace      {go}    ./a ./b | ./...
  {npm}    -w a -w b | --workspaces     {pnpm}  --filter a --filter b | -r
  {packages}  names of packages that the map declares | all of them

The graph comes from cargo, go and the package.json workspaces. affected.json adds what they cannot know:
  {"everything": ["tools/runner/**"],                     a change here selects all packages
   "nothing":    ["docs/**"],                             no test reads these
   "reads":      {"samples/**": ["render", "export"]},    files outside a package that its tests read
   "mentions":   {"samples/**": ["cli"]},                 `inputs` found the name, but the package opens nothing there
   "packages":   {"api": {"path": "services/api", "needs": ["shared"]}}}   for other languages

A file that nothing places selects everything. So does any doubt about the base.
"""
import argparse, collections, json, os, pathlib, re, shlex, subprocess, sys

EVERYTHING = [
    "Cargo.toml", "Cargo.lock", "rust-toolchain*", ".cargo/**", ".config/nextest.toml", "go.mod", "go.sum", "go.work*",
    "package.json", "package-lock.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "yarn.lock", "bun.lock*", "tsconfig*.json",
    "vitest.*", "jest.config.*", "playwright.config.*", "turbo.json", "nx.json", ".npmrc", ".nvmrc", ".node-version",
    "pyproject.toml", "uv.lock", "requirements*.txt", "conftest.py", ".python-version", "pytest.ini", "tox.ini",
    "Package.swift", "Package.resolved", "lakefile*", "lake-manifest.json", "lean-toolchain", ".tool-versions", "mise.toml",
    "Makefile", "justfile", "Dockerfile*", ".github/**", "affected.json",
]
Package = collections.namedtuple("Package", "eco name path needs test_needs")  # needs: what its build uses; test_needs: only its tests


def sh(*args, cwd=None):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True).stdout


def matches(path, pattern):
    """`**` crosses folders, `*` does not. A pattern without a slash is a file in the root."""
    rx = re.escape(pattern).replace(r"\*\*", "\0").replace(r"\*", "[^/]*").replace("\0", ".*")
    return re.fullmatch(rx, path) is not None


def cargo(root):
    if not (root / "Cargo.toml").exists():
        return
    meta = json.loads(sh("cargo", "metadata", "--no-deps", "--format-version=1", "--offline", cwd=root))
    for p in meta["packages"]:
        by = lambda test: frozenset(d["name"] for d in p["dependencies"] if d.get("path") and (d["kind"] == "dev") == test)
        yield Package("cargo", p["name"], os.path.relpath(os.path.dirname(p["manifest_path"]), os.path.realpath(root)), by(False), by(True))


def go(root):
    if not (root / "go.mod").exists():
        return
    text, at, decode = sh("go", "list", "-e", "-json", "./...", cwd=root), 0, json.JSONDecoder()
    while text[at:].strip():
        at += len(text[at:]) - len(text[at:].lstrip())
        p, at = decode.raw_decode(text, at)
        rel = os.path.relpath(p["Dir"], os.path.realpath(root))
        yield Package("go", p["ImportPath"], rel, frozenset(p.get("Imports") or []),
                      frozenset((p.get("TestImports") or []) + (p.get("XTestImports") or [])))


def workspaces(root):
    globs = []
    if (root / "pnpm-workspace.yaml").exists():
        globs = re.findall(r"^\s*-\s*['\"]?([^'\"#\n]+?)['\"]?\s*$", (root / "pnpm-workspace.yaml").read_text(), re.M)
    elif (root / "package.json").exists():
        globs = json.loads((root / "package.json").read_text()).get("workspaces") or []
        globs = globs.get("packages", []) if isinstance(globs, dict) else globs
    seen = set()
    for g in (g for g in globs if not g.startswith("!")):
        for m in sorted(root.glob(g.rstrip("/") + "/package.json")):
            if "node_modules" in m.parts or m in seen:
                continue
            seen.add(m)
            p = json.loads(m.read_text())
            # A dev dependency is often part of the build (bundlers, shared config), so it counts as one.
            needs = frozenset(n for k in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies") for n in p.get(k) or {})
            yield Package("js", p.get("name") or m.parent.name, m.parent.relative_to(root).as_posix(), needs, frozenset())


def packages(root, map_):
    out = [p for find in (cargo, go, workspaces) for p in find(root)]
    for name, p in map_.get("packages", {}).items():
        out.append(Package("map", name, p["path"].rstrip("/"), frozenset(p.get("needs", [])), frozenset()))
    return out


def home(path, pkgs):
    """The packages in the deepest folder that holds the file."""
    best, found = -1, []
    for p in pkgs:
        if p.path == ".":
            # A package in the root does not own every stray file below it.
            own = re.match(r"(src|tests|benches|examples)/|build\.rs$" if p.eco == "cargo" else r"testdata/|[^/]+\.go$", path)
            depth = 0 if own and p.eco in ("cargo", "go") else -1
        else:
            depth = len(p.path) if path.startswith(p.path + "/") else -1
        if depth > best:
            best, found = depth, [p]
        elif depth == best and depth >= 0:
            found.append(p)
    return found


def only_tests(p, path):
    """Files of a package that nothing else can build on."""
    rel = path if p.path == "." else path[len(p.path) + 1:]
    if p.eco == "cargo":
        return re.match(r"(tests|benches|examples)/", rel) is not None
    return p.eco == "go" and (rel.endswith("_test.go") or rel.startswith("testdata/"))


def select(files, pkgs, map_):
    """(selected, why): a dict of package -> reason, or None for everything, with the reason."""
    built, tested, lost = {}, {}, []
    for f in files:
        if any(matches(f, g) for g in EVERYTHING + map_.get("everything", [])):
            return None, f"{f} is part of the build or the runner"
        placed = False
        for g, names in map_.get("reads", {}).items():
            if matches(f, g):
                placed = True
                for n in names:
                    hit = [p for p in pkgs if p.name == n]
                    if not hit:
                        return None, f"the map names {n}, which is not a package"
                    for p in hit:
                        tested.setdefault(p, f"its tests read {f}")
        for p in home(f, pkgs):
            placed = True
            (tested if only_tests(p, f) else built).setdefault(p, f"{f} changed")
        if not placed and not any(matches(f, g) for g in map_.get("nothing", [])):
            lost.append(f)
    if lost:
        return None, "nothing says who reads " + ", ".join(lost[:8]) + (f" and {len(lost) - 8} more" if len(lost) > 8 else "")
    todo = list(built)
    while todo:
        q = todo.pop()
        for p in pkgs:
            if p.eco == q.eco and q.name in p.needs and p not in built:
                built[p] = f"builds on {q.name}"
                todo.append(p)
    for p in pkgs:
        hit = sorted(q.name for q in built if q.eco == p.eco and q.name in p.test_needs)
        if hit:
            tested.setdefault(p, f"its tests build on {hit[0]}")
    return {**tested, **built}, ""


def changed_files(root, a):
    """(files, how), or (None, why) when the base is in doubt."""
    listed = a.changed or ("" if a.base else os.environ.get("BH_CHANGED", ""))
    if listed:
        return sorted({l for l in pathlib.Path(listed).read_text().splitlines() if l}), f"listed in {listed}"
    try:
        if a.base:
            base = sh("git", "rev-parse", "--verify", a.base + "^{commit}", cwd=root).strip()
        else:
            main = next(b for b in ("origin/HEAD", "origin/main", "origin/master", "main", "master")
                        if subprocess.run(["git", "rev-parse", "-q", "--verify", b], cwd=root, capture_output=True).returncode == 0)
            base = sh("git", "merge-base", "HEAD", main, cwd=root).strip()
        names = sh("git", "diff", "--name-only", "--no-renames", "-z", base, cwd=root) + sh(
            "git", "ls-files", "--others", "--exclude-standard", "-z", cwd=root)
    except (subprocess.CalledProcessError, StopIteration):
        return None, "no base to compare with"
    return sorted({n for n in names.split("\0") if n}), f"since {base[:10]}"


FLAGS = {"cargo": ("cargo", "-p {name}", "--workspace"), "go": ("go", "{dir}", "./..."), "npm": ("js", "-w {name}", "--workspaces"),
         "pnpm": ("js", "--filter {name}", "-r"), "packages": ("map", "{name}", None)}


def fill(command, chosen, pkgs):
    """The command with its placeholder filled in, or None when it has nothing to run on."""
    used = [k for k in FLAGS if any("{" + k + "}" in w for w in command)]
    if len(used) != 1:
        sys.exit("affected: the command needs exactly one of " + " ".join("{" + k + "}" for k in FLAGS))
    eco, one, every = FLAGS[used[0]]
    if not any(p.eco == eco for p in pkgs):
        sys.exit(f"affected: no package here for {{{used[0]}}}; declare some in affected.json, or run the command on everything")
    mine = [p for p in pkgs if p.eco == eco and (chosen is None or p in chosen)]
    if not mine:
        return None, []
    if chosen is None and every:
        words = [every]
    else:
        words = [w.format(name=p.name, dir="." if p.path == "." else "./" + p.path) for p in mine for w in one.split(" ")]
    out = []
    for w in command:
        if w == "{" + used[0] + "}":
            out += words
        else:
            out.append(w.replace("{" + used[0] + "}", " ".join(shlex.quote(x) for x in words)))  # inside sh -c "..."
    return out, mine


def undeclared(root, pkgs, map_):
    """String literals in a package that name a path of the repository outside it, and that the map does not give it."""
    tracked = [f for f in sh("git", "ls-files", "-z", cwd=root).split("\0") if f]
    tops = {f.split("/")[0] for f in tracked if "/" in f}
    folders = {"/".join(f.split("/")[:i]) for f in tracked for i in range(1, f.count("/") + 1)}
    found, files = {}, set(tracked)
    for f in tracked:
        own = home(f, pkgs)
        if not own or not re.search(r"\.(rs|go|[cm]?[jt]sx?|py|swift|lean)$", f) or not (root / f).is_file():
            continue
        for lit in re.findall(r"""["'`]([\w@./-]+/[\w@./*-]*)["'`]""", (root / f).read_text(errors="replace")):
            lit = lit.split("*")[0]
            for start in {os.path.dirname(f), own[0].path, "."}:
                to = os.path.normpath(os.path.join(start, lit.lstrip("/"))).strip("/")
                if to.split("/")[0] not in tops or not (to in files or to in folders):
                    continue
                there = home(to if to in files else to + "/x", pkgs)
                if set(there) & set(own):
                    break
                probe = [to] if to in files else [x for x in tracked if x.startswith(to + "/")]
                ok = all(any(matches(x, g) and {p.name for p in own} & set(n) for k in ("reads", "mentions") for g, n in map_.get(k, {}).items())
                         or any(matches(x, g) for g in EVERYTHING + map_.get("everything", []))
                         or any(t.eco == p.eco and t.name in p.needs | p.test_needs for t in home(x, pkgs) for p in own) for x in probe)
                if not ok:
                    found.setdefault((own[0].name, to), f)
                break
    return [(name, to, f) for (name, to), f in sorted(found.items())]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base"); p.add_argument("--changed"); p.add_argument("--map")
    p.add_argument("what", choices=["list", "run", "inputs"]); p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args()
    root = pathlib.Path(sh("git", "rev-parse", "--show-toplevel").strip())
    path = pathlib.Path(a.map) if a.map else root / "affected.json"
    map_ = json.loads(path.read_text()) if path.exists() else {}
    try:
        pkgs = packages(root, map_)
    except subprocess.CalledProcessError as e:
        sys.exit(f"affected: cannot read the package graph, so run everything: {shlex.join(e.cmd)}\n{e.stderr.strip()}")
    if a.what == "inputs":
        found = undeclared(root, pkgs, map_)
        for name, to, f in found:
            print(f"{name} names {to} ({f}), and nothing declares it")
        sys.exit(1 if found else 0)
    files, how = changed_files(root, a)
    chosen, why = (None, how) if files is None else select(files, pkgs, map_)
    say = lambda *x: print(*x, file=sys.stderr if a.what == "run" else sys.stdout, flush=True)
    say(f"affected: {len(files or [])} changed files, {how}")
    if chosen is None:
        say(f"affected: everything ({len(pkgs)} packages), because {why}")
    else:
        for q in sorted(chosen, key=lambda q: (q.eco, q.name)):
            say(f"  {q.name}: {chosen[q]}")
        rest = [q.name for q in pkgs if q not in chosen]
        say(f"affected: {len(chosen)} of {len(pkgs)} packages. NOT RUN: {', '.join(rest) or 'none'}")
    if a.what == "list":
        return
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    filled, _ = fill(command, chosen, pkgs)
    if filled is None:
        say("affected: no package for this command, so it did NOT RUN: " + shlex.join(command)); return
    say("affected: " + shlex.join(filled))
    sys.exit(subprocess.run(filled, cwd=root).returncode)


if __name__ == "__main__":
    main()
