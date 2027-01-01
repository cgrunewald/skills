---
name: swift-toolchain
description: Use when building, testing or type checking Swift or an Xcode project from the command line, and when that is slow or gets in the way of other agents - "swift build is slow", "xcodebuild takes forever", "why did it rebuild everything", "the expression is too complex", "database is locked", "which simulator", "share the build cache between worktrees", swift test, build-for-testing, test-without-building, derived data, compilation caching, explicit modules, macros and swift-syntax, xcresult, xcbeautify. Gives the fast set-up, the command for each moment, and the traps, for SwiftPM and Xcode.
---

# Work fast with the Swift toolchain

The cheapest Swift test runs in a package, without a simulator. Put logic there. For which tests to run, see the skill `relevant-tests`.

Checked with Xcode 27.2 and Swift 6.4. When a flag is refused, read `--help`.

## 1. Check first

```sh
python3 scripts/swift_check.py PROJECT                 # from this skill's folder; builds nothing
python3 scripts/swift_check.py PROJECT --scheme App    # also the debug build settings
xcrun simctl list devices booted                       # whose simulators are running?
```

`fix` lines cost time without a reason, `look` lines are a choice. Changing `Package.swift`, the project or a scheme reaches everyone: propose it, with numbers, and wait for a yes. Until then, pass it on your own command line (`xcodebuild ... NAME=VALUE`). Do not run `defaults write` or `xcode-select`, and install nothing, without being asked.

## 2. The command for each moment

**A package**

```sh
swift build                                            # does it compile?
swift test --filter PlannerTests                       # while editing; --filter is a regular expression
swift test --skip-build --filter PlannerTests          # the same binary again, nothing edited
swift test                                             # before handing over
```

**An app.** Build once, then run what you need:

```sh
DEST='platform=iOS Simulator,id=UDID'; DD=build/dd     # one derived data folder per checkout, ignored by git
xcodebuild build-for-testing -scheme App -destination "$DEST" -derivedDataPath $DD -quiet
xcodebuild test-without-building -scheme App -destination "$DEST" -derivedDataPath $DD \
  -only-testing:AppTests/PlannerTests -resultBundlePath build/r1.xcresult -quiet
xcrun xcresulttool get test-results summary --path build/r1.xcresult
```

- After an edit, run `build-for-testing` again. `--skip-build` and `test-without-building` test the **old** binary and pass, even when the source no longer compiles.
- **A filter that matches nothing passes**, with both tools. Read the number of tests, not the exit code. A Swift Testing function needs its parentheses: `-only-testing:AppTests/PlannerTests/adds` runs nothing, `.../adds()` runs it.
- `xcodebuild -scheme NAME` builds a package too. Use that only for what needs a simulator.

**Output.** Send it to a file and search for `error:`. One compile error prints thousands of characters. `swift build -q` hides the reason. With `| xcbeautify --quieter`, keep the exit code: `set -o pipefail`. The result bundle is the reliable record of tests; its path must be new each time.

**In full:** the scheme's whole test plan, and a Release build, without the shortcuts of section 3.

## 3. Faster engines

| What | State | Use it |
| --- | --- | --- |
| Swift Build in SwiftPM | Default since 6.4. `--build-system native` is deprecated | Go back only to see whether the engine is at fault. Products have moved: `swift build --show-bin-path` |
| Compilation caching (Xcode) | Opt-in, off by default | Switching branches, clean builds, new worktrees. Not for the edit loop |
| The same for `swift build` | Not in 6.4, documented for later | See whether `--help` has `--enable-build-caching` |
| Prebuilt swift-syntax for macros | Automatic | If a build compiles SwiftSyntax itself, see section 5 |

Caching for your own commands, shared by several checkouts:

```sh
xcodebuild ... COMPILATION_CACHE_ENABLE_CACHING=YES COMPILATION_CACHE_CAS_PATH=/one/shared/folder \
  SWIFT_ENABLE_PREFIX_MAPPING=YES SWIFT_ENABLE_PROJECT_PREFIX_MAPPING=YES \
  CLANG_ENABLE_PREFIX_MAPPING=YES CLANG_ENABLE_PROJECT_PREFIX_MAPPING=YES
```

Here a clean build then took about a quarter of the processor time, in a second checkout too. All four mappings are needed for that: without the two `PROJECT` ones, another path found almost nothing. Limits, and settings for debug builds: [references/xcode.md](references/xcode.md).

## 4. Several agents on one Mac

- **One build folder per checkout.** A second `swift build` in the same `.build` waits for the first. A second `xcodebuild` in the same derived data fails with "database is locked". Do not share the folder; share the compilation cache.
- **Limit the jobs.** The default is one per core, for each agent: `swift build -j 4`, `xcodebuild -jobs 4`, `nice` for long builds.
- **Your own simulator.** Two runs on one device install over each other's app. Create one, use its id, and delete it:

  ```sh
  UDID=$(xcrun simctl create my-task "iPhone 17" | tail -1)   # names: xcrun simctl list devicetypes
  xcrun simctl shutdown $UDID; xcrun simctl delete $UDID
  ```

  Never `simctl shutdown all` or `erase all`.
- **Parallel testing clones simulators.** On a shared Mac pass `-parallel-testing-enabled NO`. Swift Testing gains nothing from clones: it is parallel inside one process.
- **Delete only your own** `-derivedDataPath`, never the shared `~/Library/Developer/Xcode/DerivedData`.

## 5. Traps that build everything again

- **Different settings, same folder.** Another destination, sanitizer, coverage or `SETTING=VALUE` makes another build. Use one command line in the loop and the gate.
- **Cleaning "to be safe".** Look at the error first.
- **Script phases without outputs** run at each build; `swift_check.py` names them.
- **An edit low in the graph** builds all that imports it. Keep that package small.
- **swift-syntax from source.** The prebuilt library exists only for some versions: see `Package.resolved`.
- **Packages that change by themselves.** `--disable-automatic-resolution` (SwiftPM) and `-onlyUsePackageVersionsFromResolvedFile` (Xcode) fail instead of moving a version. They save little time.

## 6. Measure, then fix the slowest

1. Time a build with no edit, one after an edit, and one test. If the first is long, it is scripts or package resolution, not the compiler.
2. `xcodebuild ... -showBuildTimingSummary` adds up the time by task.
3. Slow type checking: the same reference has the flags that name the expression. Give it a type, or split it.
4. Compare processor time (`/usr/bin/time -p`, user + sys), alternating the variants: load spoils the clock.

Report which scheme, destination and configuration ran, and what did not.
