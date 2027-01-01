# Find where the time goes

Measure on a quiet machine and on a busy one; if they differ by more than twofold, load is part of the answer. Write down the numbers before you change anything, and compare after.

## 1. Split the time

| Part | How to see it |
| --- | --- |
| Waiting | For a lock, a build slot, another agent, a poll interval. Compare the time from asking to starting with the time from starting to the end. |
| Building | Build the tests without running them (`--no-run`, `test -c`, `build-for-testing`), then run them. |
| Setup | Time a run with a filter that matches no test, then one trivial test. |
| Running | The runner's own list of slowest tests. |
| Repeating | How often the same command ran on the same content: loop, hand-over, gate, gate again after a merge. |

With several agents, waiting is often the largest part, and it is a symptom. Find what the queue is made of.

## 2. Go from the cause to the change

| You see | Do |
| --- | --- |
| Building takes most of it | Select packages, so that fewer are built. Fewer, larger test binaries. One build cache per checkout, kept warm. The same flags and profile in the loop and the gate: other flags build everything again. Split the package that everything builds on. |
| A few tests take most of it | Profile the slowest one before you move it (section 3). Then a cheap representative and the sweep in the whole tier. |
| The same fixture is built in many tests | Build it once per run, or keep it on disk under a hash of its inputs and its generator. |
| Many equal, short tests | More parallelism, if they do not share a port, a folder or a database. |
| Most of it is waiting for a slot | Find who holds it. Usually somebody runs the whole suite by hand, or the slot guards light work too. Keep a slot for what exhausts memory or the GPU, not for every test. |
| The same content is tested two or three times | Decide who runs which tier. Reuse a pass only for an identical tree. |
| It hangs, and nobody notices | A timeout per test and one for the command. A run that was cut off has failed. |
| Failures come and go under load | Section 4. |

## 3. Is the product slow?

Before you call a test slow, profile it. A test with a small input that takes minutes often found a real problem:

- something recomputed from nothing at every step, so the cost grows with the square of the input;
- large values copied where a reference would do;
- a debug build of code that does arithmetic. Optimise the hot dependencies in the test profile, and keep the checks (assertions, overflow) on.

Double the input. If the time goes up fourfold, fix the product. It makes every test that uses it faster, and the users' work too.

## 4. Failures that depend on load

1. Repeat the test alone, 20 times. Then 20 times with every core busy.
2. Fails only when busy: it asserts a time, or waits a fixed time for something. Wait for the condition. Count work (calls, steps, allocations) where you asserted seconds.
3. Fails only together with others: it shares a port, a folder, an environment variable, a global.
4. Would a user on a slow machine hit the same limit? Then the product's timeout is wrong, not the test's.

A real speed target belongs in a benchmark on a quiet machine, compared with the last result there.

## 5. Check the change

Run the old and the new arrangement on the same commits. Break the code on purpose once for each test that you made cheaper or moved: the cheap test must fail. Write down the time before and after, and the tests that left the change tier.
