---
name: python-toolchain
description: Use when setting up, testing, linting, type checking or profiling Python and it is slow, or several agents or worktrees share a machine - "pytest is slow", "mypy takes forever", "should we use ty or pyrefly", "uv sync removed my package", "uv.lock changed", "a venv per worktree", "how many xdist workers". Also before the first uv, pytest, ruff, mypy or pyright run in a project. Gives the fast set-up, the command for each moment, what each faster tool misses.
---

# Work with the Python toolchain

Use the project's own tools, in their fast mode. A faster tool with other answers is a second opinion, not a replacement. Which tests a change needs: see the skill `relevant-tests`.

Checked with uv 0.9 and 0.14, pytest 9.2, xdist 3.9, testmon 2.4, mypy 2.4, ruff 0.17, ty 1.5 and pyrefly 1.5.

## 1. Check first

```sh
ls uv.lock poetry.lock requirements*.txt tox.ini 2>/dev/null   # who owns the environment
grep -nE '^\[+tool\.' pyproject.toml          # which linter, type checker and test settings decide
uv run --frozen python -c 'import sys; print(sys.prefix)'   # this checkout's own .venv?
```

- The lock file decides: `uv.lock` means uv, `poetry.lock` means poetry. Do not bring uv into another project without asking.
- To try a tool without changing the project: `uvx ty check`, or `uv run --frozen --with pytest-testmon pytest --testmon`.
- `pyproject.toml`, the lock file and the type checker are for everyone. Ask before a change.

## 2. Command for each moment

| Moment | Command (with uv: `uv run --frozen` in front) |
| --- | --- |
| After an edit | `ruff check pkg/plan.py`, then `pytest tests/test_plan.py -k ferry -x` |
| A few failed | `pytest --lf -x` |
| Before you hand over | `ruff check`, `ruff format --check`, the project's type checker, `pytest` on what is affected |
| In full, and in CI | the same on everything, without `--lf`, `--testmon` or `-k` |

- `uv run` updates the environment first, and the lock file when `pyproject.toml` changed. `--frozen` uses the lock as it is. `--locked` fails when it is out of date: right for CI.
- Name the test file. `-k` alone still imports every test file.
- `--lf` with no failure on record runs **everything**. Add `--lfnf=none` to run nothing.

## 3. Faster engines

| Engine | Gives | Does not |
| --- | --- | --- |
| `ruff` | lint and format of a large package in about a second | replace every flake8 or pylint plugin |
| mypy's cache | a run with no change is nearly free | help much after a change in a module that many import: about half of a full run, or more |
| `dmypy run` | after the first run, an edit cost a few seconds of CPU time at most, where `mypy` needed half a minute | keep all errors: after an edit it reported 6 of 17. The final check is plain `mypy` |
| `mypy -n 4` | 4 processes, ready since 2.4 by the release notes | save CPU time. Not measured here |
| `ty`, `pyrefly` | a whole check for about a tenth of the CPU time of mypy without its cache. Both are stable since 2026 | agree with mypy: on a project where mypy reported 17 errors, pyrefly reported 356 and ty 1192 |
| `pytest --testmon` | only tests whose executed code changed. A comment runs none | see data files, environment variables, servers. Never the final run |
| `pytest -n 4` (xdist) | wall time, if tests are slow and the cores are free | save CPU time: a suite of short tests took more than twice as much |

The project's checker decides. Use `ty` or `pyrefly` for a quick look, and do not change code that the project's checker accepts. pyrefly reads mypy's settings. mypy's plugins run only in mypy.

## 4. Several agents on one machine

- **One `.venv` per worktree, one uv cache for all**, on the same disk. `uv sync --frozen` in a new worktree takes seconds, even for hundreds of MB: files are cloned or linked.
- Do not share a `.venv` between worktrees, and do not link it. The project is usually installed in it as a link to one checkout, so the others test the wrong code.
- uv's cache is safe for parallel use. Do not run `uv cache clean`: it is everyone's.
- Workers: never `-n auto` on a shared machine. `PYTEST_XDIST_AUTO_NUM_WORKERS=2` lowers it when the project's settings say `auto`.
- Each run needs its own database and ports. Build the name from `PYTEST_XDIST_WORKER` and the checkout.
- Memory: pyright took 1.5 GB on a large project. `dmypy` stays in memory: `dmypy stop` when you finish.

## 5. Traps

| Seen | Because |
| --- | --- |
| A package you added is gone | `uv pip install` is not in the lock file, and `uv sync` removes what is not. Use `--with`, or `uv add` if it is for the project |
| `uv.lock` changed and you did not ask for it | `uv run` or `uv sync` without `--frozen` |
| testmon runs nothing, and a test is broken | a data file, a template or the environment changed. Name those tests, without `--testmon` |
| testmon runs more than it should | `-k`, `-m` or a test's name turns testmon's selection off: add `--testmon-forceselect` |
| mypy checks everything again | other flags, Python version or settings: the cache no longer fits. Use the project's exact command |
| A checker reports missing imports | it found another Python: run it with `uv run`, or `ty check --python .venv` |

## 6. Measure, then fix the slowest

```sh
pytest --durations=20 --durations-min=0.1              # setup shown apart
pytest --co -q | tail -1                               # only collection: all the imports
python -X importtime -c 'import plan' 2>&1 | sort -t'|' -k2 -n | tail   # slowest imports
uv run --frozen --with pyinstrument pyinstrument -m pytest tests/test_plan.py
```

`py-spy` and Python 3.15's `python -m profiling.sampling` can look into a running program, but need sudo on macOS.

| Slowest is | Do |
| --- | --- |
| collection, or the start of one test | find the heavy import; move it into the function that needs it |
| setup | a fixture with `scope="session"`, if no test changes it |

On a busy machine compare CPU time (user + sys), not the clock.
