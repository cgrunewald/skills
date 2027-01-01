#!/usr/bin/env python3
"""Shows how a Swift package or Xcode project is set up for fast debug builds. Builds nothing. Python 3.9+.

  swift_check.py [FOLDER]                            the package, and the script phases of Xcode projects
  swift_check.py [FOLDER] --scheme App [--destination 'id=...'] [--derived-data DIR]
                                                     also the build settings of each target. This asks xcodebuild,
                                                     which may fetch packages and writes a little to derived data

Each line starts with  ok    nothing to do
                       look  a choice to make: read the line
                       fix   slow without a reason
"""
import argparse, json, pathlib, re, subprocess, sys

# setting: (good values for a debug build, what another value costs)
DEBUG = {
    "SWIFT_OPTIMIZATION_LEVEL": ({"-Onone"}, "fix", "optimised Swift builds slowly, and every edit builds the module again"),
    "SWIFT_COMPILATION_MODE": ({"", "singlefile", "incremental"}, "fix", "whole-module builds compile all files after each edit"),
    "DEBUG_INFORMATION_FORMAT": ({"dwarf"}, "fix", "a dSYM for each build; debug builds do not need one"),
    "ONLY_ACTIVE_ARCH": ({"YES"}, "look", "builds every architecture, if the destination is a generic one"),
    "SWIFT_ENABLE_EXPLICIT_MODULES": ({"YES"}, "look", "somebody turned explicit modules off; compilation caching needs them"),
}


def run(*args, cwd):
    try:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=600)
    except FileNotFoundError:
        return subprocess.CompletedProcess(args, 127, "", f"{args[0]} not found")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", f"{args[0]} took over 10 minutes")


def toolchain(version):
    m = re.search(r"Swift version (\d+)\.(\d+)", version)
    if not m:
        yield "fix", "no swift on the PATH"
    elif (int(m.group(1)), int(m.group(2))) >= (6, 4):
        yield "ok", f"Swift {m.group(1)}.{m.group(2)}: swift build uses the Swift Build engine, as Xcode does"
    else:
        yield "look", f"Swift {m.group(1)}.{m.group(2)}: swift build uses the older native engine unless told otherwise"


def package(root, tracked):
    manifest = root / "Package.swift"
    if not manifest.exists():
        return
    text = manifest.read_text(errors="replace")
    if ".package(url:" in text.replace(" ", "").replace("\n", "") and not tracked:
        yield "look", "Package.resolved is not in git: each checkout may resolve to other versions"
    if re.search(r"unsafeFlags\(.*?-(O|whole-module-optimization)\b", text, re.S):
        yield "look", "Package.swift asks for optimisation: see that it is limited to .when(configuration: .release)"
    if "swift-syntax" in text:
        built = list(root.glob(".build/prebuilts/swift-syntax/*"))
        yield ("ok", "macros: swift-syntax comes prebuilt") if built else (
            "look", "macros: no prebuilt swift-syntax in .build yet. If a build compiles SwiftSyntax itself, see the traps in SKILL.md")


def phases(text):
    """Script phases of a project.pbxproj that run at every build."""
    for block in re.findall(r"isa = PBXShellScriptBuildPhase;.*?\n\t\t\};", text, re.S):
        name = re.search(r'\bname = "?([^";]+)', block)
        outputs = re.search(r"outputPaths = \((.*?)\);", block, re.S)
        lists = re.search(r"outputFileListPaths = \((.*?)\);", block, re.S)
        declared = any(m and m.group(1).strip() for m in (outputs, lists))
        if "alwaysOutOfDate = 1" in block or not declared:
            yield name.group(1) if name else "Run Script"


def settings(targets):
    """Lines for the output of xcodebuild -showBuildSettings -json."""
    found, debug, caching = {}, False, set()
    for target in targets:
        values = target.get("buildSettings", {})
        caching.add(values.get("COMPILATION_CACHE_ENABLE_CACHING") == "YES")
        if values.get("CONFIGURATION", "Debug") == "Release":
            continue
        debug = True
        for key, (good, state, cost) in DEBUG.items():
            value = values.get(key, "")
            if key in values and value not in good:
                found.setdefault((state, key, value, cost), []).append(target.get("target", "?"))
    for (state, key, value, cost), names in sorted(found.items()):
        yield state, f"{key} = {value} in {', '.join(sorted(names))}: {cost}"
    if not debug:
        yield "look", "the scheme builds Release: nothing said about debug settings"
    elif not found:
        yield "ok", "debug settings: no optimisation, one architecture, no dSYM"
    if caching == {True}:
        yield "ok", "compilation caching is on"
    else:
        yield "look", "compilation caching is off: it helps when you switch branches or build clean (see SKILL.md)"


def check(root, scheme=None, destination=None, derived=None):
    root = pathlib.Path(root).resolve()
    yield from toolchain(run("swift", "--version", cwd=root).stdout)
    yield from package(root, run("git", "ls-files", "--error-unmatch", "Package.resolved", cwd=root).returncode == 0)
    projects = sorted(root.glob("*.xcodeproj"))
    if not projects and not (root / "Package.swift").exists() and not list(root.glob("*.xcworkspace")):
        yield "fix", f"no Package.swift, project or workspace in {root}"
    for project in projects:
        names = list(phases((project / "project.pbxproj").read_text(errors="replace")))
        if names:
            yield "look", f"{project.name}: these script phases run at every build: {', '.join(names)}"
    if scheme:
        where = ["-destination", destination] if destination else []
        where += ["-derivedDataPath", derived] if derived else []
        out = run("xcodebuild", "-showBuildSettings", "-json", "-scheme", scheme, *where, cwd=root)
        try:
            yield from settings(json.loads(out.stdout))
        except ValueError:
            yield "fix", "xcodebuild gave no settings: " + (out.stderr.strip().splitlines() or ["no reason"])[-1]
    elif projects:
        yield "look", "build settings not checked: give --scheme (xcodebuild -list names them)"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", nargs="?", default=".")
    p.add_argument("--scheme")
    p.add_argument("--destination")
    p.add_argument("--derived-data")
    a = p.parse_args()
    for state, text in check(a.folder, a.scheme, a.destination, a.derived_data):
        print(f"{state:5} {text}")
