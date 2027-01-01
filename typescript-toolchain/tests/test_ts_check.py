import json, pathlib, sys, tempfile, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import ts_check


class Project(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = pathlib.Path(self.folder.name).resolve()

    def write(self, path, content):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content))

    def package(self, name, version, **more):
        self.write(f"node_modules/{name}/package.json", {"name": name, "version": version, **more})

    def find(self, word):
        return [f"{s}: {t}" for s, t in ts_check.check(self.root) if word in t]


class Manager(Project):
    def test_one_lockfile_names_the_manager(self):
        self.write("package.json", {})
        self.write("pnpm-lock.yaml", "")
        self.assertEqual(self.find("package manager"), ["ok: package manager: pnpm"])

    def test_two_managers_is_wrong(self):
        self.write("package.json", {})
        self.write("pnpm-lock.yaml", "")
        self.write("package-lock.json", "{}")
        self.assertTrue(self.find("lockfiles of npm and pnpm")[0].startswith("fix"))

    def test_package_in_a_workspace_uses_the_lockfile_above(self):
        self.write("package.json", {"packageManager": "pnpm@12.0.0"})
        self.write("pnpm-lock.yaml", "")
        self.write("packages/a/package.json", {"name": "a"})
        self.assertIn(("ok", "package manager: pnpm"), list(ts_check.check(self.root / "packages/a")))

    def test_field_against_lockfile(self):
        self.write("package.json", {"packageManager": "yarn@4.0.0"})
        self.write("package-lock.json", "{}")
        self.assertTrue(self.find("names yarn")[0].startswith("look"))


class Compiler(Project):
    def setUp(self):
        super().setUp()
        self.write("package.json", {"devDependencies": {"typescript": "^7"}})

    def test_native(self):
        self.package("typescript", "7.1.2")
        self.assertTrue(self.find("native compiler")[0].startswith("ok"))

    def test_typed_lint_that_does_not_take_7(self):
        self.package("typescript", "7.1.2")
        self.package("typescript-eslint", "8.79.0", peerDependencies={"typescript": ">=4.8.4 <6.1.0"})
        self.assertTrue(self.find("typescript-eslint")[0].startswith("fix"))
        self.package("typescript-eslint", "9.0.0", peerDependencies={"typescript": ">=6 <8.0.0"})
        self.assertEqual(self.find("typescript-eslint"), [])

    def test_two_compilers_side_by_side(self):
        self.write("package.json", {"devDependencies": {"typescript": "npm:@typescript/typescript6@^6", "native": "npm:typescript@^7.1.2"}})
        self.package("typescript", "6.0.2")
        self.package("native", "7.1.2")
        self.assertIn("tsc 7.1.2, the native compiler, beside", self.find("native compiler")[0])

    def test_old_compiler(self):
        self.package("typescript", "6.0.3")
        self.assertTrue(self.find("JavaScript compiler")[0].startswith("look"))


class Configs(Project):
    def setUp(self):
        super().setUp()
        self.write("package.json", {})

    def test_reads_comments_and_what_it_extends(self):
        self.write("tsconfig.base.json", '{ // base\n "compilerOptions": {"incremental": true, "skipLibCheck": true, "x": "http://a", }, }')
        self.write("tsconfig.json", '{"extends": "./tsconfig.base"}')
        self.assertEqual(self.find("tsconfig.json"), ["ok: tsconfig.json: incremental, skipLibCheck"])

    def test_only_references(self):
        self.write("tsconfig.json", {"files": [], "references": [{"path": "a"}]})
        self.assertIn("tsc -b", self.find("tsconfig.json")[0])

    def test_options_that_7_refuses(self):
        self.write("tsconfig.json", {"compilerOptions": {"baseUrl": ".", "moduleResolution": "Node", "target": "es2022"}})
        self.assertIn("look: tsconfig.json: TypeScript 7 refuses its baseUrl, moduleResolution", self.find("refuses"))


class Scripts(Project):
    def test_nothing_checks_types(self):
        self.write("package.json", {"devDependencies": {"typescript": "7"}, "scripts": {"build": "vite build"}})
        self.assertTrue(self.find("no script checks types"))
        self.write("package.json", {"devDependencies": {"typescript": "7"}, "scripts": {"build": "tsc -b && vite build"}})
        self.assertFalse(self.find("no script checks types"))

    def test_eslint_cache_and_coverage(self):
        self.write("package.json", {"scripts": {"lint": "eslint src"}})
        self.write("vitest.config.ts", "export default { test: { coverage: { provider: 'v8', enabled: true } } }")
        self.assertTrue(self.find("script lint: eslint without --cache"))
        self.assertTrue(self.find("coverage is always on"))


if __name__ == "__main__":
    unittest.main()
