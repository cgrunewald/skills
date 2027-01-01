# Tests that can be selected

The examples are invented: a tool that plans delivery routes.

## Seams

A selection is as small as the packages are separate. If everything builds on `core`, each change in `core` runs everything.

- Split a package when most changes to it touch one part and most of its users need the other. Types and interfaces that seldom change go at the bottom; the work goes above them.
- Keep the expensive dependency (database, renderer, browser, network) in one package at the edge. Logic does not import it.
- Use the real lower layer in a few tests of the edge, not in every test above it.

## One representative beside the sweep

Before, one test that takes 20 minutes and runs for every change:

```python
def test_every_region_is_reachable():
    for region in load_all_regions("samples/"):      # 140 regions, 9 s each
        assert plan(region).unreachable == []
```

After:

```python
def test_a_split_region_is_reachable():              # change tier, 40 ms
    region = Region(roads=[("a", "b"), ("c", "d")], ferries=[("b", "c")])
    assert plan(region).unreachable == []

@pytest.mark.slow                                    # whole tier
def test_every_region_is_reachable():
    for region in load_all_regions("samples/"):
        assert plan(region).unreachable == [], region.name
```

The small case is the hard part of the large one: here, a crossing that only a ferry makes. Break the planner once to see that both fail. When the sweep finds something new, add its smallest form to the change tier.

## Inputs in the open

The dependency graph does not know that a test opens a file. So:

- Fixtures live in the package of the test that reads them.
- A folder that several packages use is declared, with its readers:

  ```json
  {"reads": {"samples/**": ["planner", "export"], "schema/api.json": ["server", "client"]}}
  ```

- A test that goes over a shared folder breaks when somebody adds a file there, and that person did not run it. Give the sweep an owner, and let the folder's check (is this sample valid?) be a small command that whoever adds one runs on that file.
- Generated code: the generator's package and the output's package both count as changed.
- Environment variables, installed tools and the network are inputs too. Fail with a clear message when one is missing. A test that returns early and reports a pass is the worst case.

## Fixtures built once

- In one process: a lazy value, shared and never changed.
- Across test programs: a file in the build folder, under a name that is a hash of everything it is made from, the generator's code included. Write to a temporary name and rename, since others build it at the same time.
- Never a fixed path that somebody must remember to delete.

## Time

- `wait_until(lambda: queue.empty(), timeout=60)`, not `sleep(2)`. The timeout is for hangs, so make it long.
- Pass a clock in where the product has deadlines, and move it by hand.
- "Replanning one stop touches at most 12 of 5,000 nodes" holds on every machine. "Takes under 50 ms" does not.

## Tiers by tag

- Mark slow tests in the code (a tag, a feature, a name) so that the runner can select them. The whole tier runs every tag.
- Choose by measured time, and measure again now and then: new tests start in the change tier.
- The change tier says how many tests of its packages it left out. If the change is in what a slow test guards, run that slow test now, by name.

## Work for several agents

- One unit of work owns its package and its fixtures. Its proof names its own tests and takes a minute or two.
- The worker runs the loop and the proof. Whoever merges runs the change tier, once, on the merged tree. The whole tier runs beside both.
- Merges are serial. Each minute in the merge gate is a minute for everybody in the queue, so look there first.
