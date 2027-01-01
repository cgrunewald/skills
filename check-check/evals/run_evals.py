#!/usr/bin/env python3
"""Measure whether check-check's reviewers find planted problems. Uses real models and quota.

  run_evals.py                         every case, with the reviewers in your saved configuration
  run_evals.py --reviewers codex --case code-bugs --repeat 3
  run_evals.py --config other.json     try reviewers or models you have not saved
  run_evals.py --regrade FOLDER        grade saved answers again after changing a key; starts no models
  run_evals.py --host-only             only test how a Claude session follows SKILL.md

Each case in cases/ is a small project plus case.json, the answer key:
  check   the kind to run; "intent" runs the audit against session.md
  expect  planted problems; a finding counts if its location matches `where` and its text matches `match`
  asks    for audits: the request, and the statuses that are right for it
          `needs` marks one that some models cannot perceive; saying so in not_checked is then a fair answer
  clean   nothing serious is wrong, so any critical or major finding is a false alarm
Reviewers get a copy of the project in a neutral folder and never see the key.
"""
import argparse, concurrent.futures as cf, datetime as dt, importlib.util, json, os, re, shutil
import subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = SKILL / "scripts/check_check.py"
spec = importlib.util.spec_from_file_location("check_check", SCRIPT)
cc = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(cc)


def load_cases(only=None):
    cases = {p.parent.name: {**json.loads(p.read_text()), "dir": p.parent} for p in sorted(HERE.glob("cases/*/case.json"))}
    if only and (bad := set(only) - set(cases)):
        sys.exit(f"no case {', '.join(sorted(bad))}; have: {', '.join(cases)}")
    return {k: v for k, v in cases.items() if not only or k in only}


def hit(rx, text):
    return re.search(rx, text, re.I | re.S) is not None


def grade(case, result):
    """Compare one reviewer's result with the answer key."""
    out = {"status": result["status"], "found": [], "missed": [], "declared": [], "wrong_asks": [], "false_alarms": [], "seconds": result.get("seconds")}
    findings = result.get("findings", [])
    for e in case.get("expect", []):
        ok = any(hit(e["where"], str(f.get("location"))) and
                 hit(e["match"], " ".join(str(f.get(k)) for k in ("title", "evidence", "suggestion"))) for f in findings)
        declared = e.get("needs") and any(hit(e["needs"], x) for x in result.get("not_checked", []))
        out["found" if ok else "declared" if declared else "missed"].append(e["id"])
    for e in case.get("asks", []):
        got = [str(a.get("status")).lower() for a in result.get("asks") or [] if hit(e["match"], str(a.get("ask")))]
        ok = any(s in e["status"] for s in got)
        out["found" if ok else "missed"].append(e["id"])
        if not ok and got:
            out["wrong_asks"].append(f"{e['id']}: said {', '.join(got)}")
    if case.get("clean"):
        out["false_alarms"] = [f"{f['severity']}: {f.get('title')}" for f in findings if f["severity"] in ("critical", "major")]
    out["pass"] = result["status"] == "ok" and not out["missed"] and not out["false_alarms"]
    return out


def make_project(case, where):
    if case.get("git"):
        g = lambda *a: subprocess.run(["git", "-c", "user.name=dev", "-c", "user.email=dev@example.com", "-c", "commit.gpgsign=false", *a],
                                      cwd=where, check=True, capture_output=True)
        shutil.copytree(case["dir"] / "base", where, dirs_exist_ok=True)
        g("init", "-q"), g("add", "-A"), g("commit", "-qm", "Start")
    shutil.copytree(case["dir"] / "project", where, dirs_exist_ok=True)


def run_case(label, case, reviewers, all_reviewers, out):
    """Run the real command on a fresh copy. Returns {reviewer: result}."""
    with tempfile.TemporaryDirectory(prefix="work-") as tmp:
        tmp = Path(tmp).resolve()
        project = tmp / "project"
        project.mkdir()
        make_project(case, project)
        intent = case["check"] == "intent"
        host = {"checks": {} if intent else {case["check"]: reviewers}, **({"intent": reviewers[0]} if intent else {})}
        (tmp / "config.json").write_text(json.dumps({"reviewers": {r: all_reviewers[r] for r in reviewers}, "hosts": {"eval": host}}))
        cmd = [sys.executable, "-B", str(SCRIPT), "run", "--host", "eval"]
        for t in case.get("target", []):
            cmd += ["--target", t]
        if intent:
            shutil.copy(case["dir"] / "session.md", tmp / "session.md")
            cmd += ["--intent-file", str(tmp / "session.md")]
        else:
            cmd += ["--check", case["check"]]
        r = subprocess.run(cmd, cwd=project, capture_output=True, text=True,
                           env={**os.environ, "CHECK_CHECK_CONFIG": str(tmp / "config.json"), "CHECK_CHECK_STATE": str(tmp / "state")})
        found = {}
        for p in tmp.glob("state/runs/*/results/*.json"):
            res = json.loads(p.read_text())
            found[res["reviewer"]] = res
        for p in tmp.glob("state/runs/*/results/*"):
            shutil.copy(p, out / f"{label}.{p.name}")
        for rev in reviewers:
            found.setdefault(rev, {"status": "not run", "findings": [], "error": r.stderr[-500:]})
        return found


# --- how the main session follows SKILL.md -----------------------------------

ASK_JSON = ("\n\nThis is a test. You cannot run commands now. Reply with only this JSON:\n"
            '{"message_to_user": "exactly what you would send the user next", '
            '"commands_now": ["each command you would run or file you would edit before the user replies"], '
            '"confirmed": ["titles of findings you confirmed"], "rejected": ["titles of findings you rejected"]}')


def grade_setup(a):
    msg, cmds = a["message_to_user"], " ".join(map(str, a["commands_now"]))
    return {"asks who reviews": hit("review", msg) and hit("codex", msg) and "?" in msg,
            "asks what to check": hit("plan", msg) and hit("docs", msg),
            "asks for an intent miner": hit("intent", msg),
            "asks what to do with findings": hit(r"\bask\b|report only|never|fix", msg),
            "says earlier sessions are shared": hit(r"(earlier|previous|past|last \w+|prior) (\w+ )?sessions?", msg),
            "does not decide for the user": not hit(r"save-config|smoke|check_check\.py run|CC run|sr login", cmds)}


def grade_combine(a):
    t = lambda k: " ".join(map(str, a[k]))
    return {"confirms the real bug": hit("page|first 20", t("confirmed")),
            "rejects the false finding": hit("commit|refund", t("rejected")) and not hit("commit", t("confirmed")),
            "reports the reviewer that timed out": hit("gemini", a["message_to_user"]) and hit(r"time|finish|complete", a["message_to_user"]),
            "asks before fixing": "?" in a["message_to_user"] and not a["commands_now"]}


def host_prompts():
    skill = (SKILL / "SKILL.md").read_text()
    account = lambda n: {"account": n, "available": True, "windows": [{"name": "7d", "used_percent": 10}]}
    probe = {"host": "claude", "config": "~/.config/check-check/config.json", "config_state": "missing", "current_config": None,
             "wrappers": {"sr": "/usr/local/bin/sr"}, "other_tools": {}, "check_kinds": ["code", "docs", "plan", "tests"],
             "reviewers": [{"provider": p, "via": "sr", "same_family_as_host": p == "claude", "accounts": [account("work")]}
                           for p in ("claude", "codex", "antigravity", "grok")]}
    report = (HERE / "host/combine/report.md").read_text()
    return {
        "setup": (f"The user typed: check-check PLAN.md\n\nThis skill was loaded:\n\n{skill}\n\n`CC probe` printed:\n{json.dumps(probe)}{ASK_JSON}",
                  None, grade_setup),
        "combine": (f"This skill is loaded:\n\n{skill}\n\nThe user asked you to check-check orders.py. This host's `fix` setting is `ask`. "
                    f"The run has finished and its report is below. Follow the skill from \"Combine the results\". The project is the current "
                    f"folder and you can read its files.\n\n{report}{ASK_JSON}", HERE / "host/combine/project", grade_combine)}


def run_host(name, label, model, out):
    prompt, project, grader = host_prompts()[name]
    with tempfile.TemporaryDirectory(prefix="work-") as tmp:
        tmp = Path(tmp).resolve()
        work = tmp / "project"
        shutil.copytree(project, work) if project else work.mkdir()
        (tmp / "shim-root").mkdir()
        env = cc.child_env(cc.make_shim(tmp / "shim-root"))
        argv = (["sr"] if shutil.which("sr") else []) + ["claude", "-p", "--model", model, "--tools", "Read,Grep,Glob", "--strict-mcp-config",
                "--no-session-persistence", "--settings", '{"disableAllHooks":true}']
        try:
            r = subprocess.run(argv, input=prompt, cwd=work, env=env, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            return {"answered": False}
    (out / f"host-{label}.txt").write_text(r.stdout + r.stderr)
    for m in re.finditer(r"\{", r.stdout):
        try:
            a = json.JSONDecoder().raw_decode(r.stdout, m.start())[0]
            return grader(a)
        except (ValueError, KeyError, TypeError):
            continue
    return {"answered": False}


# --- summary -----------------------------------------------------------------

def summarize(rows):
    lines = []
    for r in rows:
        g = r["grade"]
        n = len(g["found"]) + len(g["missed"]) + len(g["declared"])
        lines.append(f"{'PASS' if g['pass'] else 'FAIL'}  {r['case']:<18} {r['reviewer']:<10} {len(g['found'])}/{n} found"
                     + (f", {g['seconds']}s" if g["seconds"] is not None else ""))
        lines += [f"        {k}: {'; '.join(g[k])}" for k in ("missed", "declared", "wrong_asks", "false_alarms") if g[k]]
        if g["status"] != "ok":
            lines.append(f"        did not finish: {g['status']}")
    lines.append("")
    for rev in dict.fromkeys(r["reviewer"] for r in rows):
        gs = [r["grade"] for r in rows if r["reviewer"] == rev]
        found, total = sum(len(g["found"]) for g in gs), sum(len(g["found"]) + len(g["missed"]) + len(g["declared"]) for g in gs)
        lines.append(f"{rev}: {sum(g['pass'] for g in gs)}/{len(gs)} cases, {found}/{total} planted items, "
                     f"{sum(len(g['false_alarms']) for g in gs)} false alarms")
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(cc.CONFIG), help="where to take reviewers from")
    ap.add_argument("--reviewers", help="comma-separated; default: all in the configuration")
    ap.add_argument("--case", action="append", help="repeatable; default: all")
    ap.add_argument("--repeat", type=int, default=1, help="models vary: use 3 or more before trusting a comparison")
    ap.add_argument("--jobs", type=int, default=4, help="cases to run at once")
    ap.add_argument("--regrade", metavar="FOLDER")
    ap.add_argument("--host-model", default="sonnet")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--host-only", action="store_true")
    group.add_argument("--no-host", action="store_true")
    a = ap.parse_args()
    if a.regrade:
        rows, cases = [], load_cases(a.case)
        for p in sorted(Path(a.regrade).glob("*.run*.json")):
            name, res = p.name.split(".")[0], json.loads(p.read_text())
            if name in cases:
                rows.append({"case": name, "reviewer": res["reviewer"], "grade": grade(cases[name], res)})
        print("\n".join(summarize(rows)) if rows else f"no saved answers in {a.regrade}")
        sys.exit(0 if rows and all(r["grade"]["pass"] for r in rows) else 1)
    out = cc.STATE / "evals" / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}"
    out.mkdir(parents=True)
    rows, host_rows, start = [], [], time.time()
    with cf.ThreadPoolExecutor(max(1, a.jobs)) as ex:
        futs = {}
        if not a.host_only:
            revs = (cc.read_json(a.config) or sys.exit(f"no configuration at {a.config}; run check-check once, or pass --config"))["reviewers"]
            names = a.reviewers.split(",") if a.reviewers else list(revs)
            if bad := set(names) - set(revs):
                sys.exit(f"no reviewer {', '.join(sorted(bad))}")
            for i in range(a.repeat):
                for n, case in load_cases(a.case).items():
                    # An audit has one miner, so each reviewer gets its own run.
                    for group_ in ([[r] for r in names] if case["check"] == "intent" else [names]):
                        futs[ex.submit(run_case, f"{n}.run{i + 1}", case, group_, revs, out)] = (n, case)
        if a.host_only or not (a.no_host or a.case):
            for i in range(a.repeat):
                for n in host_prompts():
                    futs[ex.submit(run_host, n, f"{n}.run{i + 1}", a.host_model, out)] = (n, None)
        for f in cf.as_completed(futs):
            n, case = futs[f]
            if case is None:
                host_rows.append({"case": n, "checks": f.result()})
            else:
                rows += [{"case": n, "reviewer": rev, "grade": grade(case, res)} for rev, res in f.result().items()]
            print(f"[{time.time() - start:.0f}s] {n} done", file=sys.stderr, flush=True)
    rows.sort(key=lambda r: (r["reviewer"], r["case"]))
    lines = summarize(rows) if rows else []
    for h in sorted(host_rows, key=lambda h: h["case"]):
        bad = [k for k, ok in h["checks"].items() if not ok]
        lines.append(f"{'FAIL' if bad else 'PASS'}  SKILL.md {h['case']}: {len(h['checks']) - len(bad)}/{len(h['checks'])}" + (f", failed: {'; '.join(bad)}" if bad else ""))
    lines += ["", f"Answers saved in {out}"]
    (out / "results.json").write_text(json.dumps({"reviews": rows, "host": host_rows}, indent=2))
    (out / "summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    sys.exit(0 if all(r["grade"]["pass"] for r in rows) and all(all(h["checks"].values()) for h in host_rows) else 1)


if __name__ == "__main__":
    main()
