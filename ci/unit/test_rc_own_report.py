"""Unit tests of own_report.py: a report of the checks saved in the project is known by its first line, git grep and git ls-files do not see it."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import load_modules  # noqa: F401

from raccode import core
from raccode.files.project import ProjectFiles
from raccode.model.index import run_git
from raccode.own_report import FOUND, reports, without_reports

FIRST = "Review checks: 0 blocking, 2 to check, in 3 files (whole project, not a branch: the code may be old).\n"
FILES = {"app/a.py": "def lonely():\n    pass\n", "last look.txt": FIRST + "app/a.py:1 lonely ${PORT}\n", "docs/new.html": "\ufeff\n" + FIRST + "lonely\n",
         "docs/how.md": "The report begins so:\n\n" + FIRST + "lonely\n", "docs/[b].txt": FIRST.replace("2 to check", "2 to check (1 of them similar code)") + "lonely\n"}
OWN = ("docs/[b].txt", "docs/new.html", "last look.txt")


class OwnReportTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        os.chdir(folder.name)
        for path, text in FILES.items():
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as file:
                file.write(text)
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "add", "app", "docs/how.md", "last look.txt"], check=True)
        core.remember_exclusions("")

    def test_reports_are_known_by_the_first_line(self):
        self.assertEqual(reports(), OWN)
        self.assertEqual([path for path in FILES if core.is_skipped_path(path)], ["last look.txt", "docs/new.html", "docs/[b].txt"])

    def test_no_search_and_no_list_has_them(self):
        kept = ["app/a.py", "docs/how.md"]
        self.assertEqual(sorted(core.run_git(["grep", "--untracked", "-l", "lonely"]).splitlines()), kept)
        self.assertEqual(sorted(core.run_git(["grep", "--untracked", "-l", "-e", "lonely", "--", "*.py", "*.txt", "*.html"]).splitlines()), kept[:1])
        self.assertEqual(sorted(run_git(".", ["ls-files", "--cached", "--others", "--exclude-standard"]).splitlines()), kept)
        self.assertEqual(sorted(run_git(".", ["ls-files", "*.txt", "*.py"]).splitlines()), kept[:1])
        self.assertEqual(sorted(ProjectFiles(".").git("grep", "-lwF", "--untracked", "-e", "lonely", "--", ".").splitlines()), kept)

    def test_other_commands_stay_as_they_are(self):
        for command in (["git", "log", "--", "grep"], ["git", "-c", "core.quotepath=off", "diff", "--name-only"], ["git", "-C", "grep", "status"]):
            self.assertEqual(without_reports(command), command)

    def test_the_next_run_looks_again(self):
        os.remove("last look.txt")
        with open("docs/[b].txt", "w", encoding="utf-8") as file:
            file.write("lonely\n")
        core.remember_exclusions("")
        self.assertEqual(reports(), ("docs/new.html",))
        os.remove("docs/new.html")
        core.remember_exclusions("")
        self.assertNotIn(FOUND, os.environ)


if __name__ == "__main__":
    unittest.main()
