"""Unit tests: a base of the branch that cannot be compared with, and a partial copy without the content of files, are named in the first lines of the report."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from load_modules import TOOLS, load

load("ci/launch/review_checks.py")

ATTENTION = "ATTENTION: "
PERSON = ("-c", "user.name=a", "-c", "user.email=a@b.c")


class BaseCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))
        self.origin = self.root / "origin"
        self.origin.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit({"a.py": "def a():\n    return 1\n", "gone.py": "GONE = 1\n"})
        self.git("checkout", "-q", "-b", "work")

    def git(self, *arguments, folder=None):
        return subprocess.run(["git", *PERSON, *arguments], cwd=folder or self.origin, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            (self.origin / name).write_text(text, encoding="utf-8", newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "a")

    def run_checks(self, *arguments, folder=None, **settings):
        environment = {name: value for name, value in os.environ.items() if not name.startswith(("REVIEW_", "RACCODE_", "GIT_"))}
        return subprocess.run([sys.executable, str(TOOLS / "review_checks.py"), "--no-django", *arguments], cwd=folder or self.origin,
                              env=dict(environment, **settings), capture_output=True, text=True, encoding="utf-8", timeout=120)


class TestBaseThatCannotBeUsedCase(BaseCase):
    def setUp(self):
        super().setUp()
        self.commit({"b.py": "def b():\n    return 2\n"})

    def assert_told(self, asked, reason, folder=None):
        result = self.run_checks("--base", asked, folder=folder)
        second = result.stdout.splitlines()[1]
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(second.startswith("{}--base {} was not used: {}".format(ATTENTION, asked, reason)), result.stdout)
        self.assertTrue(second.endswith("Compared with main instead.") or folder is not None, second)


class TestBaseThatCannotBeUsed(TestBaseThatCannotBeUsedCase):
    """A report against another base does not read as an answer about the one that was named."""

    def test_a_name_git_does_not_know(self):
        self.assert_told("develop", "git knows no such commit, branch or tag here.")

    def test_a_commit_without_a_common_one(self):
        other = self.git("commit-tree", "-m", "b", self.git("rev-parse", "HEAD^{tree}"))
        self.assert_told(other, "it has no commit in common with HEAD.")

    def test_a_shallow_clone_names_the_way_out(self):
        self.git("clone", "-q", "--depth", "1", "-b", "work", self.origin.as_uri(), str(self.root / "copy"), folder=self.root)
        self.assert_told("main", "git knows no such commit, branch or tag here (a shallow clone: git fetch --unshallow", folder=self.root / "copy")

    def test_the_file_and_the_screen(self):
        result = self.run_checks("--base", "develop", "--output", str(self.root / "report.txt"))
        for text in (result.stdout, (self.root / "report.txt").read_text(encoding="utf-8")):
            self.assertIn("--base develop was not used", text.splitlines()[1])

    @unittest.skipIf(os.name == "nt", "Windows allows no quote in a file name")
    def test_a_name_with_a_quote(self):
        self.commit({'qu"ote.py': "def q():\n    return 1\n"})
        (self.origin / 'new"one.py').write_text("def w():\n    return 1\n", encoding="utf-8")
        report = self.run_checks("--base", "main", "--only", "UNUSED_NEW_CODE").stdout
        self.assertIn("in 3 changed files", report.splitlines()[0])
        self.assertIn('  qu"ote.py:1 ', report)
        self.assertIn('  new"one.py:1 ', report)

    def test_a_good_base_says_nothing(self):
        for asked in ("main", self.git("rev-parse", "main"), self.git("rev-parse", "main^{tree}")):
            result = self.run_checks("--base", asked)
            self.assertNotIn(ATTENTION, result.stdout)
            self.assertNotIn("--base", result.stderr)


if __name__ == "__main__":
    unittest.main()
