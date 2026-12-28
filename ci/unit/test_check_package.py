"""Tests of ci/check_package.py: each check on a temporary repository, the problems compared as exact texts."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import load

check_package = load("ci/check_package.py")

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]


def git(cwd, *arguments):
    done = subprocess.run(GIT + list(arguments), cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return done.stdout.decode("utf-8").strip()


class RepoCase(unittest.TestCase):
    """A temporary repository and an empty list of problems."""

    def setUp(self):
        check_package.violations.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def put(self, relative, text="", data=None):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if data is not None else text.encode("utf-8"))
        return path

    def got(self):
        return list(check_package.violations)


class TestDependenciesOfTheTests(RepoCase):
    def test_none_of_them_is_one_of_the_package(self):
        start = '[dependency-groups]\ndev = [\n    "pytest-django>=4.9,<5",\n    "django>=5.2,<7; python_version >= \'3.10\'",\n]\n[project]\nname = "x"\nkeywords = ["django"]\n# "django" only for the tests\ndependencies = [\n    "django-stubs>=6",\n'
        for text, expected in ((start + "]\n", []), (start + '    "Django>=5",\n]\n', ["django"]),
                               (start + "]\n[project.optional-dependencies]\nall = ['pytest_django[x]>=4']\n", ["pytest-django"])):
            with self.subTest(text):
                self.put("pyproject.toml", text)
                check_package.check_test_dependencies(self.root)
                self.assertEqual([line.split()[5] for line in self.got()], expected)
                check_package.violations.clear()


class TestCheckHookPython(RepoCase):
    def test_good_scripts(self):
        self.put("src/raccode/a.py", "def f():\n    return 1\n")
        self.put("src/raccode/b.txt", "def (:")
        self.assertTrue(check_package.check_hook_python(self.root))
        self.assertEqual(self.got(), [])

    def test_no_scripts_dir(self):
        self.assertTrue(check_package.check_hook_python(self.root))
        self.assertEqual(self.got(), [])

    def test_syntax_error(self):
        self.put("src/raccode/bad.py", "x = 1\ndef (:\n")
        self.assertTrue(check_package.check_hook_python(self.root))
        self.assertEqual(len(self.got()), 1)
        self.assertTrue(self.got()[0].startswith("src/raccode/bad.py:2: syntax error for Python 3.10: "), self.got())

    def test_compile_error_not_caught_by_parse(self):
        self.put("src/raccode/bad.py", "def f():\n    return 1\nreturn 2\n")
        check_package.check_hook_python(self.root)
        self.assertEqual(len(self.got()), 1)
        self.assertTrue(self.got()[0].startswith("src/raccode/bad.py:3: syntax error for Python 3.10: "), self.got())

    def test_syntax_error_without_line_number(self):
        error = SyntaxError("boom")
        self.put("src/raccode/bad.py", "x = 1\n")
        with mock.patch.object(check_package.ast, "parse", side_effect=error):
            check_package.check_hook_python(self.root)
        self.assertEqual(self.got(), ["src/raccode/bad.py:0: syntax error for Python 3.10: boom"])

    def test_not_utf8(self):
        self.put("src/raccode/bin.py", data=b"x = '\xff'\n")
        self.assertTrue(check_package.check_hook_python(self.root))
        self.assertEqual(self.got(), ["src/raccode/bin.py: not UTF-8; save it as UTF-8 without BOM"])

    def test_old_python_skips_check(self):
        self.put("src/raccode/bad.py", "def (:\n")
        with mock.patch.object(check_package.sys, "version_info", (3, 9, 0)):
            self.assertFalse(check_package.check_hook_python(self.root))
        self.assertEqual(self.got(), [])


class TestCheckUnreachableCode(RepoCase):
    def run_on(self, source):
        self.put("m.py", source)
        check_package.check_unreachable_code(self.root)
        return self.got()

    def test_reachable_code_is_fine(self):
        source = ("def f(x):\n    if x:\n        return 1\n    for i in x:\n        if i:\n            continue\n"
                  "        break\n    try:\n        pass\n    finally:\n        pass\n    raise ValueError\n")
        self.assertEqual(self.run_on(source), [])

    def test_after_each_terminator(self):
        cases = {
            "return": "def f():\n    return 1\n    x = 2\n",
            "raise": "def f():\n    raise ValueError\n    x = 2\n",
            "continue": "for i in []:\n    continue\n    x = 2\n",
            "break": "for i in []:\n    break\n    x = 2\n",
        }
        for word, source in cases.items():
            with self.subTest(word=word):
                check_package.violations.clear()
                line = 3
                self.assertEqual(self.run_on(source), [
                    "m.py:{}: code after {} in the same block never runs (line {}): move it or remove it".format(
                        line, word, 2)])

    def test_orelse_and_finalbody_blocks(self):
        source = ("def f(x):\n    if x:\n        pass\n    else:\n        return 1\n        y = 1\n"
                  "    try:\n        pass\n    finally:\n        raise KeyError\n        z = 1\n")
        self.assertEqual(self.run_on(source), [
            "m.py:6: code after return in the same block never runs (line 5): move it or remove it",
            "m.py:11: code after raise in the same block never runs (line 10): move it or remove it",
        ])

    def test_only_first_statement_after_is_reported_per_pair(self):
        self.assertEqual(len(self.run_on("def f():\n    return 1\n    a = 1\n    b = 2\n")), 1)

    def test_nested_function_after_return(self):
        self.assertEqual(len(self.run_on("def f():\n    if 1:\n        return 1\n        x = 1\n    return 2\n")), 1)

    def test_unreadable_or_broken_files_are_skipped(self):
        self.put("bad.py", "def (:\n")
        self.put("bin.py", data=b"\xff\xfe")
        self.put("ok.py", "x = 1\n")
        check_package.check_unreachable_code(self.root)
        self.assertEqual(self.got(), [])

    def test_fallback_skips_dot_git_and_scans_subdirectories(self):
        self.put("sub/deep/a.py", "def f():\n    return 1\n    x = 1\n")
        self.put(".git/hooks/h.py", "def f():\n    return 1\n    x = 1\n")
        check_package.check_unreachable_code(self.root)
        self.assertEqual(len(self.got()), 1)
        self.assertTrue(self.got()[0].startswith("sub/deep/a.py:3:"), self.got())

    def test_git_mode_checks_tracked_files_only(self):
        git(self.root, "init", "-q")
        self.put("tracked.py", "def f():\n    return 1\n    x = 1\n")
        self.put("untracked.py", "def f():\n    return 1\n    x = 1\n")
        self.put("other.txt", "x")
        git(self.root, "add", "tracked.py", "other.txt")
        check_package.check_unreachable_code(self.root)
        self.assertEqual(len(self.got()), 1)
        self.assertTrue(self.got()[0].startswith("tracked.py:3:"), self.got())

    def test_git_mode_with_no_python_files_does_not_fall_back(self):
        git(self.root, "init", "-q")
        self.put("untracked.py", "def f():\n    return 1\n    x = 1\n")
        check_package.check_unreachable_code(self.root)
        self.assertEqual(self.got(), [])

    def test_files_reported_in_sorted_order(self):
        self.put("b.py", "def f():\n    return 1\n    x = 1\n")
        self.put("a.py", "def f():\n    return 1\n    x = 1\n")
        check_package.check_unreachable_code(self.root)
        self.assertEqual([v.split(":")[0] for v in self.got()], ["a.py", "b.py"])


class TestRepeatedDefinitions(RepoCase):
    PACKAGE = "src/raccode/"

    def problems(self, **modules):
        """Violations with these files; the name of a file: ci__a -> ci/a.py, rules__a, core -> the package."""
        check_package.violations.clear()
        for name, text in modules.items():
            place = name.replace("__", "/") + ".py"
            self.put(place if place.startswith("ci/") else self.PACKAGE + place, text)
        check_package.check_repeated_definitions(self.root)
        return self.got()

    def test_second_definition_replaces_the_first(self):
        for text in ("def f():\n    return 1\n\n\ndef f():\n    return 2\n",
                     "class A:\n    pass\n\n\nclass A:\n    pass\n",
                     "LIMIT = 1\nOTHER = 2\nLIMIT = 3\n", "_LIMIT: int = 1\n_LIMIT = 3\n",
                     "def f():\n    pass\n\n\nf = None\n"):
            with self.subTest(text=text):
                self.assertIn("the second definition replaces the first without a word", "".join(self.problems(ci__a=text)))
        self.assertTrue(self.problems(ci__a="", ci__b="A = 1\nA = 2\n")[0].startswith("ci/b.py:2: A "))
        self.assertIn("files/ports.py:2: A ", self.problems(ci__b="", files__ports="A = 1\nA = 2\n")[0])

    def test_not_a_repetition(self):
        for text in ("if x:\n    A = 1\nelse:\n    A = 2\n",
                     "try:\n    import a\nexcept ImportError:\n    a = None\n",
                     "NAMES = {1}\nNAMES = NAMES | {2}\n", "path = 1\npath = 2\n",
                     "@overload\ndef f(a: int): ...\n\n\n@overload\ndef f(a: str): ...\n\n\ndef f(a): ...\n",
                     "class A:\n    def f(self):\n        pass\n\n\nclass B:\n    def f(self):\n        pass\n"):
            with self.subTest(text=text):
                self.assertEqual(self.problems(ci__a=text), [])

    def test_one_public_name_in_two_modules_of_the_checks(self):
        problems = self.problems(core="LIMIT = 1\n", rules__loops="from raccode.core import LIMIT\nLIMIT = 2\n")
        self.assertEqual(len(problems), 1)
        self.assertIn("rules/loops.py:2: LIMIT is already in the module " + self.PACKAGE + "core.py:1", problems[0])

    def test_names_that_may_repeat(self):
        self.assertEqual(self.problems(core="def main():\n    pass\n\n\ndef _own():\n    pass\n",
                                       cli="def main():\n    pass\n\n\ndef _own():\n    pass\n",
                                       files__a="CODE = 1\n", files__b="CODE = 2\n",
                                       ci__a="LIMIT = 1\n", ci__b="LIMIT = 2\n"), [])
        optional = "try:\n    import yaml\nexcept ImportError:\n    yaml = None\n"
        self.assertEqual(self.problems(core=optional, cli=optional, files__a="", files__b="", ci__a="", ci__b=""), [])


class TestCheckPackageVersion(RepoCase):
    MODULE = "src/raccode/rules/loops.py"

    def versions(self, package):
        self.put("src/raccode/__init__.py", '"""Checks."""\n__version__ = "{}"\n'.format(package))

    def problems(self, base=""):
        check_package.violations.clear()
        check_package.check_package_version(self.root, base)
        return self.got()

    def test_no_package(self):
        self.assertEqual(self.problems(), [])

    def test_version_line_is_missing(self):
        self.versions("1.0.0")
        self.assertEqual(self.problems(), [])
        self.put("src/raccode/__init__.py", "")
        self.assertIn('the line __version__ = "X.Y.Z" is missing', self.problems()[0])

    def test_changed_package_needs_a_higher_version(self):
        git(self.root, "init", "-q")
        self.versions("1.9.0")
        self.put(self.MODULE, "one = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")
        base = git(self.root, "rev-parse", "HEAD")
        self.assertEqual(self.problems(base), [])
        self.put(self.MODULE, "one = 2\n")
        self.assertIn("__version__ is not higher", self.problems(base)[0])
        self.versions("1.10.0")
        self.assertEqual(self.problems(base), [])


class TestHooksPath(unittest.TestCase):
    """core.hooksPath of the clone: the relative .githooks is fine; a full path into another folder or into none gives a warning."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / ".githooks").mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)

    def set_path(self, value):
        subprocess.run(["git", "-C", str(self.root), "config", "core.hooksPath", value], check=True)

    def test_unset_and_relative_are_quiet(self):
        self.assertEqual(check_package.check_hooks_path(self.root), "")
        self.set_path(".githooks")
        self.assertEqual(check_package.check_hooks_path(self.root), "")

    def test_missing_folder_warns(self):
        self.set_path(str(self.root / "gone" / ".githooks"))
        note = check_package.check_hooks_path(self.root)
        self.assertIn("no such folder", note)
        self.assertIn("git config core.hooksPath .githooks", note)

    def test_other_clone_warns(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.set_path(other.name)
        self.assertIn("another clone", check_package.check_hooks_path(self.root))

    def test_absolute_own_folder_warns(self):
        self.set_path(str(self.root / ".githooks"))
        self.assertIn("a full path", check_package.check_hooks_path(self.root))

    def test_not_a_repository_is_quiet(self):
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        self.assertEqual(check_package.check_hooks_path(Path(plain.name)), "")


@unittest.skipUnless(sys.version_info >= (3, 12), "before 3.12 compile() refuses these f-strings itself")
class FstringNewerThan310(unittest.TestCase):
    """f"{re.sub(r'\\[.*$', '', rest)}": Python 3.10 and 3.11 refuse it, a newer Python lets it pass. Each case was tried with a real
    Python 3.10."""

    def test_forms_python_310_refuses(self):
        for source, why in (("x = f\"{'\\n'.join(a)}\"\n", "a backslash"),
                            ('x = f"{d["k"]}"\n', "a string with the same quotes"),
                            ('x = f"{f"{y}"}"\n', "an f-string with the same quotes"),
                            ("x = f'''{f'''{y}'''}'''\n", "an f-string with the same quotes"),
                            ('x = f"""{a  # c\n}"""\n', "a comment"),
                            ('x = f"{a +\n b}"\n', "on several lines")):
            with self.subTest(source=source):
                self.assertIn(why, check_package.fstring_newer_than_310(source)[1])

    def test_forms_python_310_reads(self):
        for source in ("x = f\"{a!r} {b:>{w}} {c['k']}\"\n", "x = f'''{d[\"k\"]} {e}'''\n", "x = f\"{f'{y}'}\"\n",
                       'x = f"""{f"{y}"}"""\n', 'x = f"""{a +\n b}"""\n', 'x = f"a\\n{b}"\n', "x = f\"{x:{'>'}10}\"\n"):
            with self.subTest(source=source):
                self.assertIsNone(check_package.fstring_newer_than_310(source))


if __name__ == "__main__":
    unittest.main()
