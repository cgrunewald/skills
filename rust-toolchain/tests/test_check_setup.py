import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import check_setup as cs  # noqa: E402


def lines(check, *args, **kw):
    return list(check(cs.Facts(*args, **kw)))


def levels(found):
    return [level for level, _ in found]


class Toml(unittest.TestCase):
    def test_tables_keys_comments_and_dots(self):
        got = cs.read_toml('[profile.dev]\ndebug = 1 # less\n[profile.dev.package."*"]\nopt-level = 2\n'
                           '[build]\nrustc-wrapper = "sccache" # x\n[profile.dev.package]\nrowan.opt-level = 3\n')
        self.assertEqual(got["profile.dev"]["debug"], "1")
        self.assertEqual(got["profile.dev.package.*"]["opt-level"], "2")
        self.assertEqual(got["build"]["rustc-wrapper"], "sccache")
        self.assertEqual(got["profile.dev.package.rowan"]["opt-level"], "3")

    def test_array_value_is_not_a_table(self):
        self.assertEqual(cs.read_toml('[build]\nrustflags = ["-C", "x=y"]\n')["build"]["rustflags"], '["-C", "x=y"]')


class Wrapper(unittest.TestCase):
    def test_installed_and_unused_is_a_fix(self):
        self.assertEqual(levels(lines(cs.check_wrapper, {}, tools={"sccache": "/x"})), ["FIX"])

    def test_a_missing_sccache_is_offered_with_the_command_of_this_machine(self):
        for tools, command in (({"brew": "/x", "apt-get": "/x"}, "brew install sccache"), ({"apt-get": "/x"}, "sudo apt-get install sccache"),
                               ({}, "cargo install sccache --locked")):
            (level, text), = lines(cs.check_wrapper, {}, tools=tools)
            self.assertEqual(level, "FIX")
            self.assertIn("`%s`" % command, text)

    def test_config_file_counts_and_env_wins(self):
        configs = [("/c", {"build": {"rustc-wrapper": "sccache"}})]
        self.assertIn("/c", lines(cs.check_wrapper, {}, configs, stats=(1, 1, 0))[0][1])
        self.assertIn("$RUSTC_WRAPPER", lines(cs.check_wrapper, {"RUSTC_WRAPPER": "sccache"}, configs, stats=(1, 1, 0))[0][1])

    def test_incremental_forced_on(self):
        env = {"RUSTC_WRAPPER": "sccache", "CARGO_INCREMENTAL": "1"}
        self.assertIn("FIX", levels(lines(cs.check_wrapper, env, stats=(1, 1, 0))))
        env["SCCACHE_ALLOW_INCREMENTAL"] = "1"
        self.assertNotIn("FIX", levels(lines(cs.check_wrapper, env, stats=(1, 1, 0))))

    def test_basedirs_need_verbatim_manifest_dir(self):
        env = {"RUSTC_WRAPPER": "sccache", "SCCACHE_BASEDIRS_GIT_ROOT": "true"}
        self.assertIn("FIX", levels(lines(cs.check_wrapper, env, stats=(1, 1, 0))))
        env["SCCACHE_BASEDIRS_VERBATIM_ENV_DEPS"] = "CARGO_MANIFEST_DIR,CARGO_MANIFEST_PATH"
        self.assertNotIn("FIX", levels(lines(cs.check_wrapper, env, stats=(1, 1, 0))))

    def test_write_errors_are_a_fix(self):
        self.assertIn("FIX", levels(lines(cs.check_wrapper, {"RUSTC_WRAPPER": "sccache"}, stats=(0, 6, 6))))


class Folders(unittest.TestCase):
    def meta(self, target, build=None):
        return {"workspace_root": "/w/a", "target_directory": target, "build_directory": build or target}

    def test_inside_is_silent(self):
        self.assertEqual(lines(cs.check_shared_folders, {}, meta=self.meta("/w/a/target"), worktrees=4), [])

    def test_sibling_with_same_prefix_is_outside(self):
        self.assertEqual(levels(lines(cs.check_shared_folders, {}, meta=self.meta("/w/a-target"))), ["NOTE"])

    def test_outside_with_worktrees_is_a_fix(self):
        self.assertEqual(levels(lines(cs.check_shared_folders, {}, meta=self.meta("/shared"), worktrees=2)), ["FIX"])

    def test_shared_build_folder_alone_is_seen(self):
        found = lines(cs.check_shared_folders, {}, meta=self.meta("/w/a/target", "/shared"), worktrees=2)
        self.assertEqual(levels(found), ["FIX"])

    def test_outside_but_its_own_is_fine(self):
        self.assertEqual(levels(lines(cs.check_shared_folders, {}, meta=self.meta("/disk/a/target"), worktrees=2)), ["OK"])
        env = {"CARGO_BUILD_BUILD_DIR": "/disk/{workspace-path-hash}"}
        found = lines(cs.check_shared_folders, env, meta=self.meta("/w/a/target", "/disk/82/0c"), worktrees=2)
        self.assertEqual(levels(found), ["OK"])


class Rest(unittest.TestCase):
    def test_ci_turns_incremental_off(self):
        self.assertEqual(levels(lines(cs.check_incremental, {"CI": "true"})), ["FIX"])
        self.assertEqual(levels(lines(cs.check_incremental, {"CI": "true", "CARGO_INCREMENTAL": "1"})), [])

    def test_debug_info(self):
        self.assertEqual(levels(lines(cs.check_profile, {})), ["NOTE"])
        self.assertEqual(lines(cs.check_profile, {}, nightly=True), [])
        self.assertEqual(levels(lines(cs.check_profile, {}, manifest={"profile.dev": {"debug": "1"}})), ["OK"])

    def test_env_rustflags_replace_the_file(self):
        configs = [("/c", {"target.x": {"rustflags": "[]"}})]
        self.assertEqual(levels(lines(cs.check_flags, {"RUSTFLAGS": "-Cx"}, configs)), ["FIX"])
        self.assertEqual(levels(lines(cs.check_flags, {"RUSTFLAGS": "-Cx"})), ["NOTE"])
        self.assertEqual(lines(cs.check_flags, {}, configs), [])

    def test_many_test_programs(self):
        package = {"name": "p", "targets": [{"kind": ["test"]}] * 6}
        self.assertIn("p 6", lines(cs.check_tests, {}, meta={"packages": [package]})[0][1])

    def test_stats(self):
        text = json.dumps({"stats": {"cache_hits": {"counts": {"Rust": 3}}, "cache_misses": {"counts": {}}, "cache_write_errors": 2}})
        self.assertEqual(cs.parse_stats(text), (3, 0, 2))


if __name__ == "__main__":
    unittest.main()
