#!/usr/bin/env python3
"""Say where a go command spent its time.

    go build -debug-actiongraph=graph.json ./...   then   slow.py graph.json
    go test  -debug-actiongraph=graph.json ./...   the same, with links and vet
    go test -json ./... > tests.json               then   slow.py tests.json

An action graph lists what was compiled, linked and vetted again. Work that
came from the cache is counted, not listed. Times are wall time of each command,
so they add up to more than you waited, and they grow on a busy machine.
"""
import argparse
import json
import sys


def graph_rows(actions):
    """Return (rows, reused): rows are (seconds, cpu seconds, kind, package)."""
    rows, reused = [], 0
    for action in actions:
        mode = action.get("Mode")
        if mode not in ("build", "link", "vet"):
            continue
        if not action.get("Cmd"):
            reused += 1
            continue
        cpu = (action.get("CmdUser") or 0) + (action.get("CmdSys") or 0)
        rows.append(((action.get("CmdReal") or 0) / 1e9, cpu / 1e9, mode, action.get("Package", "?")))
    return sorted(rows, reverse=True), reused


def test_rows(lines):
    """Return (tests, packages, cached) from `go test -json` lines."""
    tests, packages, cached = [], [], set()
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        package = event.get("Package", "?")
        if event.get("Action") == "output" and "\t(cached)" in event.get("Output", ""):
            cached.add(package)
        if event.get("Action") not in ("pass", "fail"):
            continue
        if event.get("Test"):
            tests.append((event.get("Elapsed") or 0, package, event["Test"]))
        else:
            packages.append((event.get("Elapsed") or 0, package))
    # The cache replays the old times of tests that did not run now.
    tests = [row for row in tests if row[1] not in cached]
    packages = [row for row in packages if row[1] not in cached]
    return sorted(tests, reverse=True), sorted(packages, reverse=True), cached


def report(text, top, out):
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, list):
        rows, reused = graph_rows(data)
        out.write("ran %d commands, %d steps had nothing to do or came from the cache\n" % (len(rows), reused))
        for mode in ("build", "link", "vet"):
            some = [row for row in rows if row[2] == mode]
            if some:
                out.write("%-5s %4d  %8.1f s  cpu %8.1f s\n" % (mode, len(some), sum(r[0] for r in some), sum(r[1] for r in some)))
        for real, cpu, mode, package in rows[:top]:
            out.write("%8.2f s  cpu %8.2f s  %-5s %s\n" % (real, cpu, mode, package))
        return 0
    tests, packages, cached = test_rows(text.splitlines())
    if not (tests or packages or cached):
        out.write("neither an action graph nor `go test -json` output\n")
        return 2
    out.write("%d packages ran, %d came from the cache\n" % (len(packages), len(cached)))
    for seconds, package in packages[:top]:
        out.write("%8.2f s  %s\n" % (seconds, package))
    out.write("slowest tests (a parent includes its subtests)\n")
    for seconds, package, test in tests[:top]:
        out.write("%8.2f s  %s %s\n" % (seconds, package, test))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", help="action graph or test output; - for standard input")
    parser.add_argument("-n", type=int, default=15, help="how many to list (default 15)")
    args = parser.parse_args(argv)
    if args.file == "-":
        text = sys.stdin.read()
    else:
        with open(args.file, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    return report(text, args.n, sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
