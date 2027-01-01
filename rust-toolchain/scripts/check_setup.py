#!/usr/bin/env python3
"""Show whether the fast Rust set-up is in place, for the workspace you are in.

    check_setup.py [DIR] [--json]

Reads only: it changes no file, installs nothing and does not start the sccache server.
Each line is OK, NOTE, or FIX. FIX means: this costs time, or can give a wrong result.
The exit code is 0, or 2 if DIR is not a cargo workspace.

Cargo's config files are read with a small parser that knows [tables] and single-line
`key = value`. It cannot see --config arguments or `include`.
"""
import json
import os
import re
import shutil
import subprocess
import sys

TRUE = {"1", "true", "on", "yes"}

INSTALL = (("brew", "brew install sccache"), ("cargo-binstall", "cargo binstall sccache"), ("pacman", "sudo pacman -S sccache"),
           ("dnf", "sudo dnf install sccache"), ("apt-get", "sudo apt-get install sccache"), ("winget", "winget install Mozilla.sccache"))


def read_toml(text):
    """{'profile.dev': {'debug': '1'}} from the plain part of a TOML file."""
    tables, name = {}, ""
    for line in text.splitlines():
        line = line.strip()
        head = re.match(r"^\[\[?\s*(.+?)\s*\]\]?\s*(#.*)?$", line)
        if head and "=" not in line.split("]")[0]:
            name = head.group(1).replace('"', "").replace("'", "").replace(" ", "")
            tables.setdefault(name, {})
            continue
        pair = re.match(r"^([\w.\-\"'*]+)\s*=\s*(.+)$", line)
        if pair:
            key, value = pair.groups()
            quoted = re.match(r"^(\"[^\"]*\"|'[^']*')", value)
            value = quoted.group(1)[1:-1] if quoted else value.split("#")[0].strip()
            key = key.replace('"', "").replace("'", "")
            table = name
            if "." in key:
                table, key = ".".join(filter(None, [name, key.rsplit(".", 1)[0]])), key.rsplit(".", 1)[1]
            tables.setdefault(table, {})[key] = value
    return tables


def read_configs(start, env):
    """Cargo's config files, nearest first."""
    places, here = [], os.path.abspath(start)
    while True:
        places.append(os.path.join(here, ".cargo"))
        if os.path.dirname(here) == here:
            break
        here = os.path.dirname(here)
    places.append(env.get("CARGO_HOME") or os.path.join(os.path.expanduser("~"), ".cargo"))
    found, seen = [], set()
    for place in places:
        for name in ("config", "config.toml"):
            path = os.path.join(place, name)
            if os.path.isfile(path) and os.path.realpath(path) not in seen:
                seen.add(os.path.realpath(path))
                with open(path, encoding="utf-8", errors="replace") as handle:
                    found.append((path, read_toml(handle.read())))
                break
    return found


class Facts:
    """Everything the checks look at, so that tests can make it up."""

    def __init__(self, env, configs=(), manifest=None, meta=None, tools=None, stats=None, worktrees=1, nightly=False):
        self.env, self.configs, self.manifest = env, list(configs), manifest or {}
        self.meta, self.tools, self.stats = meta or {}, tools or {}, stats
        self.worktrees, self.nightly = worktrees, nightly

    def setting(self, table, key, *names):
        """(value, where) of a cargo setting: environment first, then config files."""
        for name in names:
            if self.env.get(name):
                return self.env[name], "$" + name
        for path, tables in self.configs:
            if key in tables.get(table, {}):
                return tables[table][key], path
        return None, None


def check_wrapper(f):
    value, where = f.setting("build", "rustc-wrapper", "RUSTC_WRAPPER", "CARGO_BUILD_RUSTC_WRAPPER")
    if not value:
        if f.tools.get("sccache"):
            yield "FIX", "sccache is installed and not used: export RUSTC_WRAPPER=sccache for your own commands"
        else:
            yield "FIX", ("sccache is not installed: each new worktree builds all dependencies again. Offer to install it: `%s`. "
                          "After a yes, follow references/sccache.md, Install" % install_command(f))
        return
    yield "OK", "compiler wrapper: %s (%s)" % (value, where)
    if "sccache" not in os.path.basename(value):
        return
    if f.env.get("CARGO_INCREMENTAL") == "1" and not f.env.get("SCCACHE_ALLOW_INCREMENTAL"):
        yield "FIX", "CARGO_INCREMENTAL=1 makes sccache refuse to build: unset it, the dev profile is incremental anyway"
    if f.env.get("SCCACHE_BASEDIRS_GIT_ROOT", "").lower() in TRUE or f.env.get("SCCACHE_BASEDIRS"):
        if "CARGO_MANIFEST_DIR" not in f.env.get("SCCACHE_BASEDIRS_VERBATIM_ENV_DEPS", ""):
            yield "FIX", ("SCCACHE_BASEDIRS* can hand you a crate whose env!(\"CARGO_MANIFEST_DIR\") names another worktree: "
                          "set SCCACHE_BASEDIRS_VERBATIM_ENV_DEPS=CARGO_MANIFEST_DIR,CARGO_MANIFEST_PATH")
    if f.stats is None:
        yield "NOTE", "sccache gave no statistics: run `sccache --show-stats`"
        return
    hits, misses, errors = f.stats
    if not hits + misses:
        yield "NOTE", "sccache: nothing counted yet, or no server runs. Build, then look at `sccache --show-stats`"
    else:
        yield "OK", "sccache: %d hits, %d misses since its server started" % (hits, misses)
    if errors:
        yield "FIX", ("sccache: %d write errors. Its server cannot write the cache, often because it was first started "
                      "in a sandbox: `sccache --stop-server`, then `--start-server` outside (tell others on this machine)" % errors)


def install_command(f):
    """The shortest way that this machine has. Package managers ship a ready program; cargo compiles it for minutes."""
    for tool, command in INSTALL:
        if f.tools.get(tool):
            return command
    return "cargo install sccache --locked"


def check_incremental(f):
    value, where = f.setting("build", "incremental", "CARGO_INCREMENTAL", "CARGO_BUILD_INCREMENTAL")
    if value is not None and value.lower() in {"0", "false"}:
        yield "NOTE", "incremental is off (%s): right for CI and throwaway checkouts, slow for repeated edits" % where
    elif value is None and f.env.get("CI"):
        yield "FIX", "$CI is set, so cargo 1.99 and later turn incremental off: unset CI for local edits"


def check_shared_folders(f):
    root = f.meta.get("workspace_root")
    if not root:
        return
    for key, label in (("target_directory", "target"), ("build_directory", "build")):
        folder = f.meta.get(key)
        if not folder:
            continue
        inside = os.path.realpath(folder).startswith(os.path.realpath(root) + os.sep)
        if inside or (key == "build_directory" and folder == f.meta.get("target_directory")):
            continue
        own = os.path.basename(root) in folder.split(os.sep)
        template, _ = f.setting("build", "build-dir", "CARGO_BUILD_BUILD_DIR")
        if own or (key == "build_directory" and "{workspace-path-hash}" in (template or "")):
            yield "OK", "%s folder is outside the workspace, in a place of its own: %s" % (label, folder)
        elif f.worktrees > 1:
            yield "FIX", ("%s folder %s is outside this worktree, and the repository has %d worktrees. If another one uses "
                          "the same folder, cargo can run ITS code and call it fresh. One folder for each worktree"
                          % (label, folder, f.worktrees))
        else:
            yield "NOTE", "%s folder is outside the workspace: %s. Never share it between checkouts" % (label, folder)


def check_profile(f):
    value, where = f.setting("profile.dev", "debug", "CARGO_PROFILE_DEV_DEBUG")
    if value is None and "debug" in f.manifest.get("profile.dev", {}):
        value, where = f.manifest["profile.dev"]["debug"], "Cargo.toml"
    if value is None and not f.nightly:
        value, where = "true", "cargo's default"
    if value in {"2", "true", "full"}:
        yield "NOTE", ("dev builds carry full debug info (%s). Without a debugger, "
                       "CARGO_PROFILE_DEV_DEBUG=line-tables-only keeps line numbers in backtraces" % where)
    elif value is not None:
        yield "OK", "dev debug info: %s (%s)" % (value, where)


def check_flags(f):
    used = [n for n in ("CARGO_ENCODED_RUSTFLAGS", "RUSTFLAGS", "CARGO_BUILD_RUSTFLAGS") if f.env.get(n)]
    in_files = [p for p, tables in f.configs if any("rustflags" in t for n, t in tables.items() if n == "build" or n.startswith("target."))]
    if used and in_files:
        yield "FIX", "$%s replaces the rustflags in %s: they are not added up, and everything is built a second time" % (used[0], in_files[0])
    elif used:
        yield "NOTE", "$%s is set: builds with and without it share nothing" % used[0]


def check_tests(f):
    counts = []
    for package in f.meta.get("packages", []):
        number = sum("test" in t.get("kind", []) for t in package.get("targets", []))
        if number > 5:
            counts.append((number, package["name"]))
    if counts:
        top = ", ".join("%s %d" % (name, number) for number, name in sorted(counts, reverse=True)[:3])
        yield "NOTE", "many integration-test programs, each linked apart: %s. One tests/it/main.rs with modules links once" % top
    if f.tools.get("cargo-nextest"):
        yield "OK", "cargo-nextest is there (it does not run doctests: cargo test --doc)"
    else:
        yield "NOTE", "no cargo-nextest: cargo test works, and runs one test program after the other"


CHECKS = [check_wrapper, check_incremental, check_shared_folders, check_profile, check_flags, check_tests]


def parse_stats(text):
    """(hits, misses, write errors) from `sccache --show-stats --stats-format=json`."""
    stats = json.loads(text)["stats"]
    total = lambda part: sum(part.get("counts", {}).values())
    return total(stats["cache_hits"]), total(stats["cache_misses"]), stats.get("cache_write_errors", 0)


def output(command, cwd):
    try:
        done = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def gather(folder, env):
    raw = output(["cargo", "metadata", "--no-deps", "--offline", "--format-version", "1"], folder)
    if raw is None:
        return None
    meta = json.loads(raw)
    with open(os.path.join(meta["workspace_root"], "Cargo.toml"), encoding="utf-8") as handle:
        manifest = read_toml(handle.read())
    facts = Facts(env, read_configs(folder, env), manifest, meta)
    facts.nightly = "nightly" in (output(["cargo", "-V"], folder) or "")
    facts.tools = {name: shutil.which(name) for name in ("sccache", "cargo-nextest", *(tool for tool, _ in INSTALL))}
    facts.worktrees = (output(["git", "worktree", "list", "--porcelain"], folder) or "worktree ").count("worktree ")
    wrapper, _ = facts.setting("build", "rustc-wrapper", "RUSTC_WRAPPER", "CARGO_BUILD_RUSTC_WRAPPER")
    if wrapper and "sccache" in os.path.basename(wrapper):
        try:
            facts.stats = parse_stats(output([wrapper, "--show-stats", "--stats-format=json"], folder) or "")
        except (ValueError, KeyError, AttributeError):
            facts.stats = None
    return facts


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 0
    folders = [a for a in argv if not a.startswith("--")]
    facts = gather(folders[0] if folders else ".", dict(os.environ))
    if facts is None:
        print("cargo metadata failed here: not a cargo workspace, no Cargo.lock, or cargo is missing", file=sys.stderr)
        return 2
    lines = [line for check in CHECKS for line in check(facts)]
    if "--json" in argv:
        print(json.dumps([{"level": level, "text": text} for level, text in lines], indent=1))
    else:
        for level, text in lines:
            print("%-5s %s" % (level, text))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
