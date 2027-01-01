# Xcode: settings, caching, slow files

Checked with Xcode 27.2 and Swift 6.4, except where it says so.

## Debug settings worth checking

New projects have them. Old ones and generated ones often do not.

| Setting | For debug | Why |
| --- | --- | --- |
| `SWIFT_OPTIMIZATION_LEVEL` | `-Onone` | Optimised code compiles slowly and hides variables |
| `SWIFT_COMPILATION_MODE` | `singlefile` (incremental) | `wholemodule` compiles the module again after each edit |
| `ONLY_ACTIVE_ARCH` | `YES` | One architecture. It has no effect with a generic destination (`generic/platform=...`): name a device |
| `DEBUG_INFORMATION_FORMAT` | `dwarf` | `dwarf-with-dsym` runs dsymutil in each build |
| `SWIFT_ENABLE_EXPLICIT_MODULES` | `YES`, the default | Compilation caching needs them. Turned off years ago "for now"? Try again |

`xcodebuild -showBuildSettings -json -scheme App` prints what really applies, after xcconfig files and the command line.

**Signing.** In a simulator, `CODE_SIGNING_ALLOWED=NO` is enough for building and for most unit tests. Tests that need entitlements (keychain, app groups) fail without signing. On macOS, sign to run locally instead: `CODE_SIGN_IDENTITY=-`. Never add `-allowProvisioningUpdates` on your own: it changes the developer account.

## Compilation caching

The compiler's results are stored under a hash of their inputs. A build that has seen the same inputs takes them from there. It helps after `git switch`, after deleting derived data, and in another checkout. After an ordinary edit there is nothing to take, and storing is extra work.

- The store is a folder in derived data, so with `-derivedDataPath` each checkout has its own. `COMPILATION_CACHE_CAS_PATH` puts it in one place for all.
- Paths are part of the inputs. `SWIFT_ENABLE_PREFIX_MAPPING`, `CLANG_ENABLE_PREFIX_MAPPING`, `SWIFT_ENABLE_PROJECT_PREFIX_MAPPING` and `CLANG_ENABLE_PROJECT_PREFIX_MAPPING` replace them by placeholders. Set all four, in every checkout: with only the first two, a second checkout saved almost nothing here. The `PROJECT` ones need Xcode 27.
- Coverage reports cannot resolve mapped paths, according to Tuist's documentation. Leave the mappings out of coverage builds. Breakpoints with mapped paths: not checked.
- Bridging headers were reported to defeat the mapping in Xcode 26. Not checked in 27.
- It caches compilation. Linking, signing, asset catalogs and script phases run as before.
- It grows. `COMPILATION_CACHE_LIMIT_SIZE` exists as a setting; not checked. Look at the size of the folder, and delete a folder that you made.
- `COMPILATION_CACHE_ENABLE_DIAGNOSTIC_REMARKS=YES` writes hits and misses to the build log.
- Anyone who can write to the cache can change what others build. Share it only among agents that trust each other.

Do not use it for the release build or the check that decides a merge, unless the team has chosen to.

## Name the slow expression

```sh
xcodebuild build -scheme App -destination "$DEST" -derivedDataPath build/dd-slow \
  OTHER_SWIFT_FLAGS='$(inherited) -Xfrontend -warn-long-expression-type-checking=100 -Xfrontend -warn-long-function-bodies=100' \
  > slow.log 2>&1
grep -E 'warning: .* took [0-9]+ms' slow.log | sort -u

swift build --scratch-path .build-slow -Xswiftc -Xfrontend -Xswiftc -warn-long-expression-type-checking=100
```

- The flags change the command line, so everything builds again. Use another build folder, or you lose the warm one.
- `-Xfrontend -debug-time-function-bodies` prints every function with its time. It is a lot of output; the warnings are easier.
- The limits are milliseconds. Load makes everything slower. Take the worst few, not all above the limit.
- What helps: a type on the variable or closure, a long chain split in two, no mixed literals in one sum, large SwiftUI bodies split into views.

## Choosing tests

- `-only-testing:Target`, `Target/Suite`, `Target/Suite/test`. Repeat the flag for more, or give a file with one on each line: `-only-testing @tests.txt` (from the help, not tried).
- `test-without-building ... -enumerate-tests -test-enumeration-style flat` lists the identifiers without running them (not tried).
- `-testPlan NAME` picks a test plan. `-skip-testing:` excludes. What you skip goes into the report.
- `-retry-tests-on-failure` hides a test that can fail. Do not use it to get a pass.

## Reading a result bundle

```sh
xcrun xcresulttool get test-results summary --path r.xcresult      # JSON: counts, and failures with their text
xcrun xcresulttool get test-results tests --path r.xcresult        # every test, with its duration
xcrun xcresulttool get build-results --path r.xcresult             # errors and warnings of the build
```

The older `xcresulttool get object` is deprecated.
