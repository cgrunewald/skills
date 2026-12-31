# Review code

Read the changes, then enough of the surrounding code to judge them. Check:
- Correctness: edge cases, error paths, concurrency, resource cleanup, wrong assumptions about callers.
- Security: untrusted input, injection, secrets, permissions. Follow each value that comes from outside and say what someone hostile could do with it, not only that it can fail.
- Breakage: callers, saved data, public interfaces and configuration that the change affects.
- Tests: would they fail if the code were wrong?

For each bug, give the input or state that triggers it and what goes wrong. If only a folder is given, review the code in it.
