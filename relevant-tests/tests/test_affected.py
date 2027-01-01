"""Offline. Each test makes a small repository. The cargo and go tests are skipped where those tools are missing."""
import json, os, pathlib, shutil, subprocess, sys, tempfile, unittest

TOOL = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "affected.py"
ENV = {k: v for k, v in os.environ.items() if k not in ("BH_CHANGED", "GIT_DIR", "GIT_INDEX_FILE")}
ENV.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        self.git("init", "-q", "-b", "main", ".")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, env=ENV, check=True, capture_output=True)

    def write(self, files):
        for path, text in files.items():
            f = self.root / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text if isinstance(text, str) else json.dumps(text))

    def commit(self, files):
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        self.git("checkout", "-qB", "work")

    def tool(self, *args, ok=True):
        p = subprocess.run([sys.executable, str(TOOL), *args], cwd=self.root, env=ENV, capture_output=True, text=True)
        if ok:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p

    def selected(self, *args):
        """The names, or None when everything is selected."""
        out = self.tool(*args, "list").stdout
        if "affected: everything" in out:
            return None
        return {l.strip().split(": ")[0] for l in out.splitlines() if l.startswith("  ")}


class Js(Repo):
    def setUp(self):
        super().setUp()
        pkg = lambda name, **needs: {"name": name, "dependencies": {n: "*" for n in needs}}
        self.commit({"package.json": {"workspaces": ["packages/*"]}, "samples/one.json": "1", "docs/a.md": "a",
                     "packages/core/package.json": pkg("core"), "packages/core/a.ts": "1",
                     "packages/store/package.json": pkg("store", core=1), "packages/web/package.json": pkg("web", store=1),
                     "packages/cli/package.json": pkg("cli"), "packages/cli/a.test.ts": "read('samples/one.json')",
                     "affected.json": {"nothing": ["docs/**"]}})

    def test_dependents_at_any_distance_are_selected_and_no_others(self):
        self.write({"packages/core/a.ts": "2"})
        self.assertEqual(self.selected(), {"core", "store", "web"})

    def test_a_leaf_selects_itself_and_says_what_did_not_run(self):
        self.write({"packages/web/new.ts": "1"})
        self.assertEqual(self.selected(), {"web"})
        self.assertIn("NOT RUN: cli, core, store", self.tool("list").stdout)

    def test_a_file_nobody_places_selects_everything(self):
        self.write({"samples/two.json": "2"})
        self.assertIsNone(self.selected())

    def test_all_files_nobody_places_are_named_at_once(self):
        self.write({"samples/two.json": "2", "LICENSE": "x"})
        self.assertIn("who reads LICENSE, samples/two.json", self.tool("list").stdout)

    def test_a_declared_input_selects_its_readers(self):
        self.commit({"affected.json": {"reads": {"samples/**": ["cli"]}}})
        self.git("branch", "-f", "main")
        self.write({"samples/two.json": "2"})
        self.assertEqual(self.selected(), {"cli"})

    def test_files_no_test_reads_select_nothing_and_the_command_does_not_run(self):
        self.write({"docs/a.md": "b"})
        self.assertEqual(self.selected(), set())
        p = self.tool("run", "--", "false", "{npm}")
        self.assertIn("did NOT RUN", p.stderr)

    def test_lockfile_deleted_package_and_unknown_base_select_everything(self):
        self.write({"package-lock.json": "{}"})
        self.assertIsNone(self.selected())
        (self.root / "package-lock.json").unlink()
        self.assertIsNone(self.selected("--base", "no-such-ref"))
        shutil.rmtree(self.root / "packages/cli")
        self.assertIsNone(self.selected())

    def test_run_fills_in_the_flags_and_keeps_the_exit_code(self):
        self.write({"packages/store/a.ts": "2"})
        self.assertEqual(self.tool("run", "--", "echo", "{npm}").stdout.strip(), "-w store -w web")
        self.assertEqual(self.tool("run", "--", "sh", "-c", "echo {pnpm}; exit 3", ok=False).returncode, 3)
        self.write({"package-lock.json": "{}"})
        self.assertEqual(self.tool("run", "--", "echo", "{npm}").stdout.strip(), "--workspaces")

    def test_a_given_list_of_changes_is_used_instead_of_git(self):
        self.write({"packages/core/a.ts": "2", "list": "packages/cli/a.test.ts\n"})
        self.assertEqual(self.selected("--changed", str(self.root / "list")), {"cli"})

    def test_undeclared_inputs_are_named_until_the_map_has_them(self):
        p = self.tool("inputs", ok=False)
        self.assertEqual(p.returncode, 1)
        self.assertIn("cli names samples/one.json", p.stdout)
        self.write({"affected.json": {"nothing": ["samples/**"]}})
        self.assertEqual(self.tool("inputs", ok=False).returncode, 1)
        for key in ("reads", "mentions"):
            self.write({"affected.json": {key: {"samples/**": ["cli"]}}})
            self.tool("inputs")

    def test_a_command_for_a_tool_without_packages_is_refused(self):
        self.assertIn("no package here for {cargo}", self.tool("run", "--", "echo", "{cargo}", ok=False).stderr)


class Map(Repo):
    def test_packages_of_any_language_can_be_declared(self):
        self.commit({"affected.json": {"packages": {"api": {"path": "svc/api", "needs": ["lib"]}, "lib": {"path": "svc/lib"}, "job": {"path": "job"}}},
                     "svc/lib/a.py": "1", "svc/api/a.py": "1", "job/a.py": "1"})
        self.write({"svc/lib/a.py": "2"})
        self.assertEqual(self.tool("run", "--", "echo", "{packages}").stdout.strip(), "api lib")


@unittest.skipUnless(shutil.which("cargo"), "no cargo")
class Cargo(Repo):
    def setUp(self):
        super().setUp()
        def crate(name, deps="", dev=""):
            line = lambda d: "".join(f'{n} = {{ path = "../{n}" }}\n' for n in d.split())
            return {f"crates/{name}/Cargo.toml": f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n[dependencies]\n'
                                                f"{line(deps)}[dev-dependencies]\n{line(dev)}", f"crates/{name}/src/lib.rs": ""}
        self.commit({"Cargo.toml": '[workspace]\nmembers = ["crates/*"]\nresolver = "2"\n', **crate("geom"), **crate("plan", "geom"),
                     **crate("kit", dev="geom"), **crate("app", "kit")})

    def test_a_dev_dependency_selects_its_user_but_not_who_builds_on_that(self):
        self.write({"crates/geom/src/lib.rs": "//"})
        self.assertEqual(self.selected(), {"geom", "plan", "kit"})

    def test_a_change_to_integration_tests_stays_in_its_crate(self):
        self.write({"crates/geom/tests/a.rs": "//"})
        self.assertEqual(self.selected(), {"geom"})
        self.assertEqual(self.tool("run", "--", "echo", "{cargo}").stdout.strip(), "-p geom")


@unittest.skipUnless(shutil.which("go"), "no go")
class Go(Repo):
    def test_imports_and_test_imports(self):
        self.commit({"go.mod": "module example.com/m\n\ngo 1.20\n", "a/a.go": "package a\n", "b/b.go": 'package b\n\nimport _ "example.com/m/a"\n',
                     "c/c.go": "package c\n", "c/c_test.go": 'package c\n\nimport _ "example.com/m/b"\n', "d/d.go": 'package d\n\nimport _ "example.com/m/c"\n'})
        self.write({"a/testdata/x": "1"})
        self.assertEqual(self.tool("run", "--", "echo", "{go}").stdout.strip(), "./a")
        self.write({"a/a.go": "package a // 2\n"})
        self.assertEqual(self.tool("run", "--", "echo", "{go}").stdout.strip(), "./a ./b ./c")


if __name__ == "__main__":
    unittest.main()
