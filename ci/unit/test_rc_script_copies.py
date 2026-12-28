"""Copies of JavaScript and TypeScript: the lines of both copies, the place of the shared code by the direction of imports, names of modules, findings of a branch.

The tree-sitter packages are needed (the environment of raccode); without them the tests are skipped."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from load_modules import load

HAS_PARSER = all(importlib.util.find_spec(name) for name in (
    "tree_sitter", "tree_sitter_javascript", "tree_sitter_typescript"))
if HAS_PARSER:
    api = load("src/raccode/clones/api.py")
    from raccode import script_conventions, script_loaders, script_modules, script_unused
    from raccode.clones import proven, script_code
    from raccode.clones.report import CORE

FORM = """import { useState } from 'react';
import { saveMachine } from '%(api)s';

export function %(name)s({ onDone }) {
  const [name, setName] = useState('');
  const [error, setError] = useState(null);
  const submit = async (event) => {
    event.preventDefault();
    if (!name.trim() || name.length > 64) {
      setError('name');
      return;
    }
    const answer = await saveMachine({ name: name.trim() });
    answer.ok ? onDone(answer.machine) : setError(answer.reason);
  };
  return (
    <form onSubmit={submit} className="machine">
      <input value={name} onChange={(event) => setName(event.target.value)} />
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={!name}>Save</button>
    </form>
  );
}
"""
API = "export const saveMachine = (body) => fetch('/machines', body);\n"


@unittest.skipUnless(HAS_PARSER, "no tree-sitter packages: run with the python of the environment of raccode")
class ScriptProjects(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.git("init", "-q")

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", "-c", "core.autocrlf=false", *arguments],
                       check=True, capture_output=True)

    def write(self, files):
        for path, source in files.items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(source.encode("utf-8"))

    def commit(self, files):
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def modules(self, files=None):
        self.write(files or {})
        self.git("add", "-A")
        for module in (*CORE.modules, script_modules, script_code, script_unused, script_loaders, script_conventions):   # the checks keep files of one project per run
            for item in vars(module).values():
                if hasattr(item, "cache_clear"):
                    item.cache_clear()
        return script_modules.script_modules()

    def find(self, files=None, base=None):
        self.modules(files)
        found = []
        for index in api.project_indexes(None)[0]:
            if index.language is api.ScriptFiles:
                found += api.find_copies(index, base)[0]
        return found


class Copies(ScriptProjects):
    def test_lines_of_both_copies(self):
        """The copy is 62 lines lower: each side is named by its own lines."""
        for ending in ("\n", "\r\n"):
            with self.subTest(ending):
                found = self.find({
                    "src/shared/api.js": API,
                    "src/create/Create.jsx": (FORM % {"api": "../shared/api", "name": "Create"}).replace("\n", ending),
                    "src/edit/Edit.jsx": ("// about the page\n" * 62 + FORM % {"api": "../shared/api", "name": "Edit"}).replace("\n", ending)})
                self.assertEqual([(finding.pair.own.file, finding.pair.own.line, finding.pair.other.file,
                                   finding.pair.other.line) for finding in found],
                                 [("src/edit/Edit.jsx", 66, "src/create/Create.jsx", 4)])

    def test_the_place_follows_the_imports(self):
        """Both pages already import from shared: the shared code lives there, and shared is not advised to import from features."""
        page = "import { x } from '../../shared/%s';\nexport const %s = x;\n"
        found = self.find({
            "src/shared/api.js": API, "src/shared/Text.jsx": "export const x = () => <b />;\n",
            "src/features/a/one.js": page % ("Text", "one"), "src/features/b/two.js": page % ("Text", "two"),
            "src/features/a/A.jsx": FORM % {"api": "../../shared/api", "name": "PageA"},
            "src/features/b/B.jsx": FORM % {"api": "../../shared/api", "name": "PageB"}})
        self.assertEqual(len(found), 1)
        self.assertNotIn("from src/features", found[0].fix)
        self.assertIn("src/shared/", found[0].fix)

    def test_shared_code_does_not_import_a_feature(self):
        found = self.find({
            "src/shared/api.js": API, "src/shared/Old.jsx": FORM % {"api": "./api", "name": "Old"},
            "src/features/a/A.jsx": FORM % {"api": "../../shared/api", "name": "PageA"},
            "src/features/a/use.js": "import { Old } from '../../shared/Old';\nexport const use = Old;\n"})
        self.assertEqual([(finding.pair.own.file, finding.fix) for finding in found],
                         [("src/features/a/A.jsx", "use Old from src/shared/Old.jsx")])

    def test_a_branch_without_a_script_file(self):
        """The branch did not change the frontend: old copies of the frontend are not its findings."""
        self.commit({"src/shared/api.js": API, "src/a/A.jsx": FORM % {"api": "../shared/api", "name": "PageA"},
                     "src/b/B.jsx": FORM % {"api": "../shared/api", "name": "PageB"}})
        self.assertEqual(self.find({"app/views.py": "def view(request):\n    return None\n"}, "HEAD"), [])

    def test_what_the_code_proves(self):
        """A proven copy has a level of its own; the reason to keep both is named in words."""
        one, two = (FORM % {"api": "../shared/api", "name": name} for name in ("PageA", "PageB"))
        for reason, own, other, files in (
                ("", "src/a/A.jsx", "src/b/B.jsx", {}), ("", "src/a/index.jsx", "src/b/index.jsx", {}),
                ("same files", "src/a/View.jsx", "src/b/View.jsx", {}),
                ("a sample", "src/snippets/A.jsx", "src/b/B.jsx", {}), ("a sample", "src/a/A.jsx", "src/legacy/B.jsx", {}),
                ("another project", "src/external/A.jsx", "src/b/B.jsx", {}), ("is known", "src/a/A.jsx", "src/b/B.jsx", {"src/a/A.jsx": one.replace(
                    "export function", "// copied from b/B.jsx: the two pages are built apart\nexport function")}),
                ("1 place differs", "src/a/A.jsx", "src/b/B.jsx", {"src/a/A.jsx": one.replace("disabled={!name}", "disabled={!name || !onDone.ready}")})):
            with self.subTest(reason or "proven", own=own):
                found = self.find({"src/shared/api.js": API, own: one, other: two, **files})
                self.git("rm", "-rqf", "--cached", ".")
                for path in ("src/shared/api.js", own, other, *files):
                    Path(path).unlink(missing_ok=True)
                self.assertEqual(len(found), 1)
                self.assertIn(reason, found[0].doubt)
                self.assertEqual(found[0].rule_id, "DUPLICATE_FUNCTION/" + ("script-copy" if found[0].doubt else "proven-script-copy"))
                self.assertEqual("Decide whether" in found[0].message, bool(reason))

    def test_less_than_six_statements_are_not_proven(self):
        """Statements inside an if count; markup counts when it has code in it."""
        work = "import { read } from '../shared/api';\n\nexport function %s({ rows }) {\n%s}\n"
        lines = "  const known = read(\n    rows,\n    'name',\n    'price',\n    'state',\n  );\n  const total = known.reduce((sum, row) => sum + row.price * row.count, 0);\n"
        for proven_one, rest in (
                (False, "  if (!total) {\n    return null;\n  }\n  return [known, total];\n"),
                (True, "  if (!total) {\n    rows.sort();\n    return null;\n  }\n  return [known, total];\n"),
                (False, "  return (\n    <section>\n      <h1>Orders</h1>\n      <hr />\n      <p>All orders of the week</p>\n      <b>{total}</b>\n    </section>\n  );\n"),
                (True, "  return (\n    <section>\n      <b>{total}</b>\n      <i>{known.length}</i>\n      <Rows of={known} />\n    </section>\n  );\n")):
            with self.subTest(rest):
                found = self.find({"src/shared/api.js": "export const read = (...rows) => rows;\n", **{
                    "src/{0}/{0}.jsx".format(name): work % (name.title(), lines + rest) for name in ("east", "west")}})
                self.assertEqual([finding.doubt for finding in found], ["" if proven_one else proven.LITTLE_WORK])

    def test_copies_that_other_projects_take_file_by_file(self):
        one, two = (FORM % {"api": "../shared/api", "name": name} for name in ("PageA", "PageB"))
        files = {"src/shared/api.js": API, "src/a/A.jsx": one, "src/b/B.jsx": two}
        self.assertEqual([finding.doubt for finding in self.find(files)], [""])
        found = self.find({**files, "registry.json": json.dumps({"items": [{"name": "a", "files": [{"path": "src/a/A.jsx"}]}]})})
        self.assertEqual([finding.doubt for finding in found], ["one of the two is copied into other projects file by file"])

    def test_no_shared_code_in_a_folder_of_routes(self):
        """Every file of a folder of routes is a page: shared code is not sent there; the router does not see a -parts folder."""
        for packages, folder, is_routes in (({"next": "1"}, "src/pages/api", True), ({"react": "1"}, "src/pages/api", False), ({"next": "1"}, "src/shared", False),
                                            ({"@tanstack/router-plugin": "1"}, "src/routes/jobs", True), ({"@tanstack/router-plugin": "1"}, "src/routes/jobs/-parts", False)):
            with self.subTest(folder, packages=packages):
                modules = self.modules({"package.json": json.dumps({"dependencies": packages}), folder + "/one.js": "export const one = 1;\n", folder + "/two.js": "export const two = 2;\n"})
                self.assertEqual(modules.is_folder_of_routes(folder), is_routes)
                self.assertEqual(modules.common_place(folder + "/one.js", folder + "/two.js", "function", ()) == folder, not is_routes)

    def test_plain_scripts_cannot_import(self):
        work = "function %s(rows, limit) {\n  const names = [];\n  for (const row of rows) {\n    if (!row.name || row.name.length > limit) {\n      continue;\n    }\n" \
               "    names.push(row.name.trim().toLowerCase());\n  }\n  names.sort((one, two) => one.localeCompare(two));\n  window.count = names.length;\n  return names.join(', ');\n}\n"
        for ending, reason in (("", "plain script"), ("module.exports = { %s };\n", "")):
            with self.subTest(ending):
                found = self.find({"public/{}.js".format(name): work % name + (ending % name if ending else "") for name in ("one", "two")})
                self.assertEqual(len(found), 1)
                (self.assertIn if reason else self.assertEqual)(reason, found[0].doubt)

    def test_the_same_end_of_two_paths(self):
        for own, other, count in (("src/a/ui/View.jsx", "lib/b/ui/View.tsx", 2), ("a/View.jsx", "b/View.jsx", 1), ("a/ui/One.jsx", "b/ui/Two.jsx", 0), ("x.js", "a/x.js", 1)):
            self.assertEqual(proven.equal_tail(own, other), count, own)

    def test_a_base_class_with_a_method_of_this_name(self):
        """The shared code cannot go into the base class: a method with this name does something else there."""
        method = "  async stream(rows, options) {\n    const url = new URL('fill', this.base);\n    const answer = await this.send(url, { rows, limit: options.limit });\n" \
                 "    if (!answer.ok) {\n      throw new Error(answer.reason);\n    }\n    const parts = [];\n    for (const part of answer.parts) {\n" \
                 "      parts.push(part.text.trim());\n    }\n    this.count += parts.length;\n    return parts.join(options.separator);\n  }\n"
        base = "export class Model {\n%s}\n"
        kid = "import {{ Model }} from './Model';\nexport class {0} extends Model {{\n{1}}}\n"
        kids = {"src/{}.js".format(name): kid.format(name, method) for name in ("One", "Two")}
        self.assertEqual([finding.doubt for finding in self.find({"src/Model.js": base % "", **kids})], [""])
        doubts = [finding.doubt for finding in self.find({"src/Model.js": base % "  async stream(rows) {\n    return this.old(rows, 'x', this.url).then((all) => all.first);\n  }\n", **kids})]
        self.assertEqual(doubts, ["a class both extend has another method of this name"])

    def test_a_broken_import(self):
        """A piece of an import list is not parsed: the search goes on."""
        broken = "import { a, 'b' c, , } from './shared/api';\nexport { , } ;\n"
        found = self.find({"src/shared/api.js": API, "src/a/A.jsx": broken + FORM % {"api": "../shared/api", "name": "PageA"},
                           "src/b/B.jsx": FORM % {"api": "../shared/api", "name": "PageB"}})
        self.assertEqual(len(found), 1)


class Modules(ScriptProjects):
    def test_names_of_modules(self):
        modules = self.modules({
            "tsconfig.json": '{\n  // the paths\n  "compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["./src/*"]},},\n}\n',
            "package.json": json.dumps({"name": "root"}),
            "src/ui/index.ts": "export { Button } from './Button';\nexport * from './Input';\n",
            "src/ui/Button.tsx": "export const Button = 1;\n", "src/ui/Input.tsx": "export const Input = 1;\n",
            "packages/component_set/package.json": json.dumps({"name": "@a/component_set", "exports": {
                ".": {"types": "./dist/index.d.ts", "import": "./dist/index.js"}, "./dates/*": "./dist/src/dates/*.js", "./now": "./dist/src/time.js"}}),
            "packages/component_set/src/index.ts": "export const component_set = 1;\n", "packages/component_set/src/time.ts": "export const now = 1;\n",
            "packages/component_set/src/dates/short.ts": "export const short = 1;\n"})
        for name, path in (("@/ui", "src/ui/index.ts"), ("@/ui/Button", "src/ui/Button.tsx"), ("@a/component_set", "packages/component_set/src/index.ts"),
                           ("@a/component_set/now", "packages/component_set/src/time.ts"), ("@a/component_set/dates/short", "packages/component_set/src/dates/short.ts"),
                           ("./ui/Input", "src/ui/Input.tsx"), ("react", None)):
            with self.subTest(name):
                self.assertEqual(modules.resolved("src", name), path)
        for name, home in (("Button", "src/ui/Button.tsx"), ("Input", "src/ui/Input.tsx")):
            self.assertEqual(modules.home_of("src/app.ts", "@/ui", name)[0], home)


@unittest.skipUnless(HAS_PARSER, "no tree-sitter packages: run with the python of the environment of raccode")
class UnusedExports(ScriptProjects):
    ONE = "export function openMenu(menu) {\n  menu.open();\n}\n"

    def doubt(self, path, files, name="openMenu"):
        self.git("rm", "-rqf", "--cached", "--ignore-unmatch", ".")
        for old in [found for found in Path(".").rglob("*") if found.is_file() and ".git" not in found.parts]:
            old.unlink()
        self.modules({path: self.ONE, **files})
        rows = Path(path).read_text(encoding="utf-8").split("\n")
        return script_unused.export_doubt(path, next(place for place, row in enumerate(rows, 1) if name in row), name)

    def test_what_a_package_offers(self):
        entry = {"packages/menu/src/index.ts": "export * from './menu';\n"}
        for settings, files, is_offered in (
                ({"exports": {".": "./dist/index.js"}}, entry, True), ({"exports": {".": "./dist/index.js"}, "private": True}, entry, False),
                ({"exports": {"./*": "./src/*.ts"}}, {}, True), ({"main": "src/index.ts"}, {"packages/menu/src/index.ts": "export const x = 1;\n"}, False)):
            with self.subTest(settings):
                doubt = self.doubt("packages/menu/src/menu.ts", {"packages/menu/package.json": json.dumps({"name": "menu", **settings}), **files})
                self.assertEqual("published" in doubt, is_offered, doubt)

    def test_files_of_a_registry(self):
        items = json.dumps({"items": [{"name": "menu", "files": [{"path": "ui/menu.ts"}]}]})
        self.assertIn("registry.json", self.doubt("registry/ui/menu.ts", {"registry/registry.json": items}))
        self.assertEqual(self.doubt("registry/ui/other.ts", {"registry/registry.json": items}), "")
        self.assertEqual(self.doubt("registry/ui/menu.ts", {"registry/registry.json": "[1, 2]"}), "")

    def test_a_component_set_written_beside_the_own_components(self):
        """A folder beside ui that knows only ui and whose files almost nobody takes was put there by the same generator."""
        component_set = {"components.json": '{"aliases": {"components": "@/components", "utils": "@/lib/utils"}}', "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./*"]}}}',
               "lib/utils.ts": "export const cn = 1;\n", "lib/orders.ts": "export const orders = 1;\n", "components/ui/button.tsx": "export const Button = 1;\n",
               **{"components/chat/%s.tsx" % name: "import { Button } from '@/components/ui/button';\nimport { cn } from '@/lib/utils';\nexport const %s = [Button, cn];\n" % name
                  for name in ("code", "plan", "task")}}
        self.assertIn("component set", self.doubt("components/chat/menu.tsx", component_set))
        own = {**component_set, "components/chat/task.tsx": "import { orders } from '@/lib/orders';\nexport const task = orders;\n"}
        self.assertEqual(self.doubt("components/chat/menu.tsx", own), "")

    def test_the_other_half(self):
        used = {"src/main.ts": "import { registerHook } from './hooks';\nregisterHook();\n"}
        both = "export function registerHook() {}\nexport function unregisterHook() {}\n"
        self.assertIn("other half of registerHook", self.doubt("src/hooks.ts", {"src/hooks.ts": both, **used}, "unregisterHook"))

    def test_several_unused_helpers_of_one_file_stay_findings(self):
        """Neighbours with similar names that nobody calls either are no reason to doubt."""
        names = ("formatPrice", "formatWeight", "formatVolume")
        helpers = "".join("export function %s(value) {\n  return value.toFixed(2);\n}\n\n" % name for name in names)
        for name in names:
            with self.subTest(name):
                self.assertEqual(self.doubt("src/lib/format.ts", {"src/lib/format.ts": helpers}, name), "")


@unittest.skipUnless(HAS_PARSER, "no tree-sitter packages: run with the python of the environment of raccode")
class ReadByPlace(ScriptProjects):
    def test_who_reads_a_file_by_its_place(self):
        sample = "src/samples/row-basic.tsx"
        for reader, text, is_read in (
                ("site/preview.tsx", "const load = (name) => import(`../src/samples/${name}`);\n", True),
                ("site/preview.tsx", "const load = (name) => import(`../src/${name}`);\n", False),
                ("site/all.ts", "const all = import.meta.glob('../src/samples/*.tsx');\n", True),
                ("site/all.ts", "const all = import.meta.glob('../src/pages/*.tsx');\n", False),
                ("site/all.js", "const all = require.context('../src/samples', true, /tsx$/);\n", True),
                ("site/page.stories.tsx", "import text from '../src/samples/row-basic?raw';\n", True),
                ("site/build.mjs", "import { readdir } from 'fs';\nreaddir(join(root, 'src', 'samples'));\n", True),
                ("site/build.mjs", "import { readFile } from 'fs';\nreadFile(`${root}/src/samples/${name}.tsx`);\n", True),
                ("site/build.mjs", "import { readFile } from 'fs';\nreadFile(`${root}/src/${kind}/${name}.tsx`);\n", False),
                ("site/build.mjs", "console.log('src/samples');\n", False),
                ("src/samples/all.ts", "loadAll<{ default: Sample }>(\n  __dirname\n).forEach(add);\n", True),
                ("src/all.ts", "app.register(autoload, path.join(__dirname, 'samples'));\nautoload(app, path.join(__dirname, \"samples\"));\n", True),
                ("src/samples/name.ts", "const file = path.join(__dirname, 'a.txt');\nconsole.log(__dirname);\n", False),
                ("site/build.test.mjs", "import { readdir } from 'fs';\nreaddir(join(root, 'src/samples'));\n", False)):
            with self.subTest(text):
                self.git("rm", "-rqf", "--cached", "--ignore-unmatch", ".")
                for old in (*Path(".").glob("site/*"), *Path("src").rglob("all.ts"), *Path("src").rglob("name.ts")):
                    old.unlink()
                self.modules({sample: "export const RowBasic = () => null;\n", reader: text})
                self.assertEqual(script_loaders.is_read_by_place(sample), is_read)

    def test_a_script_that_lists_ordinary_modules_loads_none(self):
        self.modules({"src/ui/%s.ts" % name: "export const %s = 1;\n" % name for name in ("one", "two", "three")})
        self.modules({"src/main.ts": "import { one } from './ui/one';\nimport { two } from './ui/two';\n",
                      "build.mjs": "import { readdir } from 'fs';\nreaddir('src/ui');\n"})
        self.assertFalse(script_loaders.is_read_by_place("src/ui/three.ts"))

    def test_a_module_somebody_imports_is_no_sample(self):
        self.modules({"src/lib/dates.ts": "export const now = 1;\n", "src/main.ts": "import { now } from './lib/dates';\n",
                      "build.mjs": "import { readdir } from 'fs';\nreaddir('src/lib', { recursive: true });\n"})
        self.assertFalse(script_loaders.is_read_by_place("src/lib/dates.ts"))


@unittest.skipUnless(HAS_PARSER, "no tree-sitter packages: run with the python of the environment of raccode")
class PlacesOfFrameworks(ScriptProjects):
    def test_places_and_names(self):
        self.modules({"next/package.json": '{"dependencies": {"next": "16"}}', "expo/package.json": '{"dependencies": {"expo-router": "6"}}',
                      "next/packages/ui/package.json": "{}", "plain/package.json": "{}"})
        for path, is_loaded in (("next/src/app/share/opengraph-image.tsx", True), ("next/app/(shop)/global-error.tsx", True), ("next/app/robots.ts", True),
                                ("next/app/share/robots.ts", False), ("next/src/app/share/Card.tsx", False), ("next/src/lib/route.ts", False),
                                ("next/packages/ui/src/page.ts", False), ("expo/app/(tabs)/tasks/Summary.tsx", True), ("expo/src/ui/Summary.tsx", False),
                                ("plain/src/app/share/opengraph-image.tsx", False), ("plain/.commitlintrc.js", True)):
            with self.subTest(path):
                self.assertEqual(script_conventions.is_loaded_by_framework(path), is_loaded)


class NamesThatAreRead(ScriptProjects):
    def is_read(self, reader, path, imported=()):
        self.modules({"package.json": "{}", "src/run.ts": reader, path: "export const one = 1;\n",
                      "src/main.ts": "".join("import '%s';\n" % name for name in imported)})
        return script_loaders.is_read_by_place(path)

    def test_a_runner_of_its_own(self):
        for reader in ("readdirSync(folder).filter((name) => /Test\\.ts$/.test(name));\n", "readdirSync(folder).filter((name) => name.endsWith('Test.ts'));\n"):
            with self.subTest(reader):
                self.assertTrue(self.is_read(reader, "src/lib/datesTest.ts"))

    def test_other_files(self):
        self.assertFalse(self.is_read("readdirSync(folder).filter((name) => name.endsWith('Test.ts'));\n", "src/lib/dates.ts"))
        self.assertFalse(self.is_read("readdirSync(folder).filter((name) => name.endsWith('.ts'));\n", "src/lib/dates.ts"))

    def test_the_glob_of_an_option(self):
        self.assertTrue(self.is_read("start({ tables: [join(__dirname, '../**/*.table.{ts,js}')] });\n", "src/shop/row.table.ts"))
        self.assertFalse(self.is_read("start({ exclude: ['src/shop/*.ts'] });\n", "src/shop/row.ts"))


class SetsInOneModule(ScriptProjects):
    def test_parts_of_a_component(self):
        self.modules({"src/menu.tsx": "".join("export function Menu%s() {\n  return %s;\n}\n" % (name, "a(" * size + ")" * size) for size, name in enumerate(("", "Item", "Label", "Group"))),
                      "src/cards.tsx": "export function Card() {\n  return 1;\n}\nexport function CardList() {\n  return a(1);\n}\n"})
        self.assertTrue(script_unused.is_one_of_set("src/menu.tsx", "MenuGroup"))
        self.assertFalse(script_unused.is_one_of_set("src/cards.tsx", "CardList"))

    def test_functions_of_one_form(self):
        row = "export function %s(rows) {\n  return send('%s', rows);\n}\n"
        self.modules({"src/seven.ts": "".join(row % (name, name) for name in ("get", "put", "head", "patch", "list", "drop", "find")),
                      "src/six.ts": "".join(row % (name, name) for name in ("get", "put", "head", "patch", "list", "drop")) + "export function find(rows) {\n  return rows;\n}\n"})
        self.assertTrue(script_unused.is_one_of_set("src/seven.ts", "find"))
        self.assertFalse(script_unused.is_one_of_set("src/six.ts", "drop"))


class SetsOfParts(ScriptProjects):
    def is_part(self, of_ten, others=0, own=""):
        files = {"src/lib/cn.ts": "export const cn = 1;\n", "src/api.ts": "export const api = 1;\n"}
        for number in range(10):
            files["src/ui/part%d.ts" % number] = ("import { cn } from '../lib/cn';\n" if number < of_ten else "") \
                + ("import { api } from '../api';\n" if number < others else "") + "export const part%d = 1;\n" % number
        files["src/ui/part9.ts"] += own
        self.modules(files)
        return script_unused.is_part_of_set("src/ui/part9.ts")

    def test_one_helper_and_hardly_anything_else(self):
        self.assertTrue(self.is_part(9))

    def test_parts_that_use_the_project(self):
        for asked in (dict(of_ten=5), dict(of_ten=9, others=4), dict(of_ten=9, own="import { api } from '../api';\n")):
            with self.subTest(asked):
                self.assertFalse(self.is_part(**asked))


@unittest.skipUnless(HAS_PARSER, "no tree-sitter packages: run with the python of the environment of raccode")
class Catalogues(ScriptProjects):
    def crowds(self, unused, others=0, in_use=()):
        names = ["Icon%d" % number for number in range(unused)]
        self.modules({**{"src/icons/%s.tsx" % name: "export const %s = 1;\n" % name for name in names},
                      **{"src/icons/Used%d.tsx" % number: "export const Used%d = 1;\n" % number for number in range(others)},
                      "src/main.ts": "".join("import '%s';\n" % name for name in in_use)})
        return script_unused.crowds([("src/icons/%s.tsx" % name, 1, name) for name in names])

    def test_one_finding_for_a_folder(self):
        told, members = self.crowds(12, others=3)
        self.assertEqual(told, {("src/icons/Icon0.tsx", 1): "12 of 15 modules of src/icons/ are used nowhere"})
        self.assertEqual(len(members), 12)

    def test_few_or_less_than_half_are_told_one_by_one(self):
        for unused, others in ((9, 0), (12, 13)):
            with self.subTest(unused=unused):
                self.git("rm", "-rqf", "--cached", "--ignore-unmatch", ".")
                for old in Path(".").glob("src/icons/*"):
                    old.unlink()
                self.assertEqual(self.crowds(unused, others), ({}, set()))

    def test_one_finding_for_a_module(self):
        self.modules({"src/icons.tsx": "".join("export const Icon%d = 1;\n" % number for number in range(15))})
        told, members = script_unused.crowds([("src/icons.tsx", number + 1, "Icon%d" % number) for number in range(11)])
        self.assertEqual(told, {("src/icons.tsx", 1): "11 of 15 exports of this module are used nowhere"})
        self.assertEqual(len(members), 11)


class NoParserTests(unittest.TestCase):
    def test_project_without_the_parser_gets_one_note_and_no_crash(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "broken").mkdir()
            for name in ("tree_sitter", "tree_sitter_javascript", "tree_sitter_typescript"):
                (root / "broken" / (name + ".py")).write_text("raise ImportError('DLL load failed')\n", encoding="utf-8")
            work = root / "work"
            work.mkdir()
            for name in ("a", "b"):
                (work / (name + ".ts")).write_text("export const f = ({ size = 1 }) => size;\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=work, check=True)
            subprocess.run(["git", "add", "-A"], cwd=work, check=True)
            package = Path(importlib.util.find_spec("raccode").origin).parents[1]
            paths = os.pathsep.join([str(root / "broken"), str(package), os.environ.get("PYTHONPATH", "")])
            done = subprocess.run([sys.executable, "-m", "raccode", "--all", "--only", "OPTION_NEVER_PASSED"], cwd=work,
                                  env=dict(os.environ, PYTHONPATH=paths), capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn("CHECKS_SKIPPED", done.stdout)
        self.assertEqual(done.stdout.count("not checked: 2 script files"), 1, done.stdout + done.stderr)
        self.assertIn("tree_sitter (it is there and cannot start: DLL load failed)", done.stdout)


if __name__ == "__main__":
    unittest.main()
