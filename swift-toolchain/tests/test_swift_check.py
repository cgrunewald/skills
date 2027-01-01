import pathlib, sys, tempfile, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import swift_check

GOOD = {"CONFIGURATION": "Debug", "SWIFT_OPTIMIZATION_LEVEL": "-Onone", "DEBUG_INFORMATION_FORMAT": "dwarf",
        "ONLY_ACTIVE_ARCH": "YES", "SWIFT_ENABLE_EXPLICIT_MODULES": "YES"}
PHASE = """
\t\tAA /* x */ = {
\t\t\tisa = PBXShellScriptBuildPhase;
\t\t\t%s
\t\t\tname = "%s";
\t\t\toutputPaths = (
%s\t\t\t);
\t\t\tshellScript = "echo; };";
\t\t};
"""


def targets(**changes):
    return [{"target": "App", "buildSettings": {**GOOD, **changes}}]


class Settings(unittest.TestCase):
    def lines(self, **changes):
        return list(swift_check.settings(targets(**changes)))

    def test_good_debug_settings_are_ok(self):
        self.assertEqual([s for s, _ in self.lines(COMPILATION_CACHE_ENABLE_CACHING="YES")], ["ok", "ok"])

    def test_names_the_setting_its_value_and_the_target(self):
        state, text = self.lines(SWIFT_OPTIMIZATION_LEVEL="-O")[0]
        self.assertEqual(state, "fix")
        self.assertIn("SWIFT_OPTIMIZATION_LEVEL = -O in App", text)

    def test_all_architectures_is_a_question(self):
        self.assertIn(("look", "ONLY_ACTIVE_ARCH"), [(s, t.split()[0]) for s, t in self.lines(ONLY_ACTIVE_ARCH="NO")])

    def test_release_says_nothing_about_debug(self):
        lines = self.lines(CONFIGURATION="Release", SWIFT_OPTIMIZATION_LEVEL="-O")
        self.assertIn("builds Release", lines[0][1])
        self.assertNotIn("-O", " ".join(t for _, t in lines))

    def test_caching_in_one_of_two_targets_is_not_on(self):
        both = targets(COMPILATION_CACHE_ENABLE_CACHING="YES") + targets()
        self.assertIn("caching is off", list(swift_check.settings(both))[-1][1])


class Phases(unittest.TestCase):
    def test_finds_those_without_outputs_and_those_always_out_of_date(self):
        text = (PHASE % ("", "Lint", "") + PHASE % ("", "Generate", '\t\t\t\t"$(SRCROOT)/out.swift",\n')
                + PHASE % ("alwaysOutOfDate = 1;", "Stamp", '\t\t\t\t"$(SRCROOT)/v",\n'))
        self.assertEqual(list(swift_check.phases(text)), ["Lint", "Stamp"])


class Package(unittest.TestCase):
    def lines(self, manifest, tracked=True, prebuilt=False):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "Package.swift").write_text(manifest)
            if prebuilt:
                (root / ".build/prebuilts/swift-syntax/603").mkdir(parents=True)
            return [f"{s} {t}" for s, t in swift_check.package(root, tracked)]

    def test_untracked_lock_matters_only_with_dependencies(self):
        self.assertEqual(self.lines("let package = Package()", tracked=False), [])
        self.assertIn("Package.resolved", self.lines('.package(url: "https://example.org/a", from: "1.0.0")', tracked=False)[0])

    def test_prebuilt_syntax(self):
        self.assertTrue(self.lines('"swift-syntax"', prebuilt=True)[0].startswith("ok"))
        self.assertTrue(self.lines('"swift-syntax"')[0].startswith("look"))


class Toolchain(unittest.TestCase):
    def test_engine_by_version(self):
        self.assertTrue(next(swift_check.toolchain("Apple Swift version 6.4.2 (x)"))[0] == "ok")
        self.assertTrue(next(swift_check.toolchain("Swift version 6.3 (x)"))[0] == "look")
        self.assertTrue(next(swift_check.toolchain(""))[0] == "fix")


if __name__ == "__main__":
    unittest.main()
