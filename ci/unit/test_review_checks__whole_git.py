"""A part of test_review_checks__whole.py: only the own branch, errors of git, difficult files."""
import os
import subprocess
import sys
import unittest

from load_modules import REPO
from test_review_checks__whole import FILES, WholeCase, review_checks


class TestFilesThatAreHardToRead(WholeCase):
    """No Python file is passed over in silence: it is read, or the report names it."""
    files = {"shop/__init__.py": ""}

    def commit(self):
        for command in (["add", "-A"], ["-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-qm", "b"]):
            subprocess.run(["git", *command], cwd=self.root, check=True, capture_output=True)

    def test_encodings(self):
        code = FILES["shop/api.py"] + "\n\nLABEL = 'Цена'\n"
        contents = {"marked": b"\xef\xbb\xbf" + code.encode("utf-8"), "named": ("# -*- coding: cp1251 -*-\n" + code).encode("cp1251"), "wide": code.encode("utf-16"),
                    "second_line": ("#!/usr/bin/python\r\n# vim: set fileencoding=koi8-r :\r\n" + code.replace("\n", "\r\n")).encode("koi8-r"),
                    "wrong": code.encode("cp1251"), "unknown": ("# coding: klingon\n" + code).encode("utf-8"), "old_mac": code.replace("\n", "\r").encode("utf-8"),
                    "lazy": ("lazy from json import loads\n" + code).encode("utf-8")}
        for name, content in contents.items():
            (self.root / "shop" / (name + ".py")).write_bytes(content)
        (self.root / "shop/old.py").write_text("def show(price):\n    print 'price', price\n", encoding="utf-8")
        self.commit()
        report = self.report("--all", REVIEW_MAX_OUTPUT_LINES="1000")
        for name in contents:
            self.assertRegex(report, r"shop/{}\.py:\d+ \[HTTP_WITHOUT_TIMEOUT".format(name))
        self.assertRegex(report, r"Note: not checked: 1 Python file that Python 3\.\d+ cannot parse: shop/old\.py \(line 2: ")

    def test_a_mark_changes_nothing(self):
        """Windows editors write a byte order mark: the same places are found in every kind of file."""
        texts = {"web/screen.ts": "export async function load(ids: number[]) {\n  for (const id of ids) {\n    await fetch('/api/orders/' + id);\n  }\n}\n",
                 "web/list.jsx": "export async function load(ids) {\n  for (const id of ids) {\n    await fetch('/api/orders/' + id);\n  }\n}\n",
                 "web/package.json": '{"name": "web", "dependencies": {"react": "*"}}\n',
                 "compose.yml": "services:\n  app:\n    image: shop:latest\n    privileged: true\n",
                 "pyproject.toml": '[project]\nname = "shop"\nversion = "1"\ndependencies = ["django"]\n',
                 "tools/copy.ps1": "$items = @()\nforeach ($name in 1..5) {\n    $items += $name\n}\nInvoke-WebRequest http://shop.example/a.exe -OutFile a.exe\n",
                 "Dockerfile": "FROM python:latest\nCOPY . /app\n"}
        found = []
        for mark in (b"", b"\xef\xbb\xbf"):
            for name, text in texts.items():
                (self.root / name).parent.mkdir(exist_ok=True)
                (self.root / name).write_bytes(mark + text.encode("utf-8"))
            self.commit()
            found.append(self.report("--all", REVIEW_MAX_OUTPUT_LINES="1000", REVIEW_ALL_CODES="on", RACCODE_OPS="on"))
        self.assertEqual(found[0], found[1])

    def test_a_form_feed(self):
        """Old modules part their sections with it: the lines keep their numbers."""
        entry = review_checks.index_script_source("// prices\n\x0c\nexport const LONGEST_NAME = 'the longest name';\n")
        self.assertEqual([constant[:2] for constant in entry["constants"]], [["LONGEST_NAME", 3]])

    def test_the_reader(self):
        for content, text in ((b"# coding: cp1251\nA = '\xd6'", "# coding: cp1251\nA = 'Ц'"), (b"A = '\xd6'\r\n", "A = '\ufffd'\n"), ("A = 'Ц'\r".encode("utf-16"), "A = 'Ц'\n"),
                              (b"import os\nimport re\n# coding: cp1251\nA = '\xd6'", "import os\nimport re\n# coding: cp1251\nA = '\ufffd'")):
            with self.subTest(content):
                (self.root / "a.py").write_bytes(content)
                self.assertEqual(review_checks.read_text(str(self.root / "a.py")), text)


SCREEN = "export function show(el: HTMLElement, html: string) {\n  el.innerHTML = html;\n}\n"


class TestOnlyTheBranch(WholeCase):
    """A review of a branch says nothing about files the branch did not change."""
    files = {"shop/__init__.py": "", "web/screen.ts": SCREEN}

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", "-c", "core.autocrlf=false", *arguments],
                       cwd=self.root, check=True, capture_output=True)

    def write(self, name, text):
        (self.root / name).write_bytes(text.encode("utf-8"))

    def setUp(self):
        super().setUp()
        self.git("branch", "-M", "main")
        self.git("checkout", "-q", "-b", "feature")
        self.write("shop/api.py", FILES["shop/api.py"])
        self.git("add", "-A")
        self.git("commit", "-qm", "feature")

    def others_change_the_screen(self, name="refs/remotes/origin/main"):
        """main went on in the remote repository; the local one stays behind"""
        self.git("checkout", "-q", "--detach", "main")
        self.write("web/screen.ts", SCREEN + SCREEN.replace("show", "show_all"))
        self.git("commit", "-qam", "others")
        self.git("update-ref", name, "HEAD")
        self.git("checkout", "-q", "feature")

    def test_the_local_main_is_behind_the_merged_one(self):
        self.others_change_the_screen()
        self.git("merge", "-q", "-m", "m", "origin/main")
        report = self.report("--base", "main")
        self.assertIn("in 1 changed files (base origin/main, the local main is older)", report)
        self.assertIn("shop/api.py:7", report)
        self.assertNotIn("web/screen.ts", report)

    def test_the_fetched_main_is_not_merged_yet(self):
        self.others_change_the_screen()
        self.assertIn("in 1 changed files (base main)", self.report("--base", "main"))

    def test_a_branch_merged_already_is_still_reviewed(self):
        self.git("update-ref", "refs/remotes/origin/main", "feature")
        self.assertIn("in 1 changed files (base main)", self.report("--base", "main"))

    def test_other_line_ends_change_nothing(self):
        self.write("web/screen.ts", SCREEN.replace("\n", "\r\n"))
        self.assertIn("in 1 changed files (base main)", self.report("--base", "main"))
        self.write("web/screen.ts", (SCREEN + "export const wide = 1;\n").replace("\n", "\r\n"))
        report = self.report("--base", "main")
        self.assertIn("in 2 changed files (base main)", report)
        self.assertNotIn("inner-html", report)

    def test_a_file_git_does_not_know_is_named(self):
        self.assertNotIn("git does not know yet", self.report("--base", "main"))
        self.write("web/new.ts", "export const wide = 1;\n")
        self.assertIn("Note: 1 file git does not know yet is checked as new: web/new.ts", self.report("--base", "main"))

    def test_the_search_of_copies_takes_the_same_base(self):
        long = "def load(rows, rate):\n    total = 0\n    for row in rows:\n        if row.price > rate:\n            total += row.price * rate\n" \
               "        else:\n            total -= row.discount\n    return round(total, 2)\n"
        self.write("shop/a.py", long)
        self.write("shop/b.py", long)
        self.git("add", "-A")
        self.git("commit", "-qm", "two old copies")
        self.git("branch", "-f", "main")
        self.git("checkout", "-q", "main")
        self.write("shop/a.py", long.replace("total, 2", "total, 3"))
        self.git("commit", "-qam", "one of them goes on in main")
        self.git("checkout", "-q", "feature")
        environment = dict(os.environ, PYTHONPATH=str(REPO / "src"))
        found = subprocess.run([sys.executable, "-m", "raccode", "clones", ".", "--changed", "main", "--no-cache"], cwd=self.root,
                               env=environment, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual((found.returncode, found.stderr), (0, ""))
        self.assertNotIn("DUPLICATE_FUNCTION", found.stdout)


class TestGitFails(WholeCase):
    """A git that cannot answer leaves no files to check: the report must not read like a clean project."""

    LEFT_OUT = "not checked, not on the disk (a sparse checkout): 1 file: shop/models.py."

    def leave_out(self, path):
        """What a sparse checkout does: git knows the file, the folder does not have it."""
        subprocess.run(["git", "update-index", "--skip-worktree", path], cwd=self.root, check=True)
        (self.root / path).unlink()

    def lose(self, path):
        """The clone knows the file, but has neither its content nor the file itself."""
        self.leave_out(path)
        return self.lose_content(path)

    def lose_content(self, path):
        name = subprocess.run(["git", "rev-parse", "HEAD:" + path], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()
        lost = self.root / ".git/objects" / name[:2] / name[2:]
        lost.chmod(0o666)
        lost.unlink()
        return name

    def assert_not_checked(self, result, reason):
        first = result.stdout.splitlines()[0]
        self.assertEqual(4, result.returncode, result.stdout)
        self.assertTrue(first.startswith("Review checks: NOT CHECKED, "), first)
        self.assertIn(reason, first)
        self.assertNotIn("No findings", result.stdout)

    def test_a_lost_file_of_a_whole_project(self):
        name = self.lose("shop/models.py")
        result = self.run_checks("--all")
        if result.returncode == 0:   # git 2.43 lists the names without a look at the contents: the file is not on the disk, and that is told
            self.assertIn(self.LEFT_OUT, result.stdout.splitlines()[1])
            return
        self.assert_not_checked(result, name)
        result = self.run_checks("--all", "--output", "report.txt")
        self.assert_not_checked(result, name)
        self.assertIn(name, (self.root / "report.txt").read_text(encoding="utf-8").splitlines()[0])

    def test_a_file_that_a_sparse_checkout_left_out(self):
        """In every clone, not only in a partial one, for a whole project and for a branch."""
        for path in ("shop/models.py", "shop/api.py"):
            with (self.root / path).open("a", encoding="utf-8") as file:
                file.write("\n\nLIMIT = 7\n")
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-qam", "b"], cwd=self.root, check=True)
        self.leave_out("shop/models.py")
        for asked in (["--all"], ["--base", "HEAD~1"]):
            self.assertIn(self.LEFT_OUT, self.report(*asked).splitlines()[1])
        self.assertIn(self.LEFT_OUT, self.copies("shop", "--changed", "HEAD~1").stdout.splitlines()[0])   # from a folder inside: api.py is there

    def copies(self, *arguments):
        environment = dict(os.environ, PYTHONPATH=str(REPO / "src"))
        return subprocess.run([sys.executable, "-m", "raccode", "clones", *arguments, "--no-cache"], cwd=self.root, env=environment, capture_output=True,
                              text=True, encoding="utf-8", timeout=120)

    def test_the_search_of_copies_tells_why_it_ended(self):
        (self.root / "shop/models.py").write_text("x = 1\n", encoding="utf-8")
        name = self.lose_content("shop/models.py")
        found = self.copies(".", "--changed", "HEAD")
        self.assertEqual((4, ""), (found.returncode, found.stderr))
        self.assertRegex(found.stdout, r"^Copies: NOT SEARCHED: git diff failed: .*{}".format(name))

    def test_a_lost_file_of_a_branch(self):
        (self.root / "shop/models.py").write_text("x = 1\n", encoding="utf-8")
        name = self.lose_content("shop/models.py")
        self.assert_not_checked(self.run_checks(), name)
        hook = self.run_checks("--file", "shop/models.py", "--json", REVIEW_ON_EDIT="on")
        self.assertEqual(0, hook.returncode)
        self.assertIn('"unchecked": "git diff failed', hook.stdout)

    def test_a_broken_repository(self):
        (self.root / ".git/HEAD").write_text("", encoding="utf-8")
        self.assert_not_checked(self.run_checks(), "git cannot read this repository")

    def test_a_broken_index(self):
        (self.root / ".git/index").write_bytes(b"no index")
        self.assert_not_checked(self.run_checks("--all"), "git ")
        self.assertEqual(4, self.run_checks("--find", "order").returncode)


if __name__ == "__main__":
    unittest.main()
