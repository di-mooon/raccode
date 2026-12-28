"""The package on its own, and started by a program whose Python is another one."""
import importlib
import os
import re
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from load_modules import ON_ITS_OWN, REPO, package_source
from test_rc_project_config import WholeReportTestCase

core = importlib.import_module(package_source.PACKAGE + ".core")


class PackageTests(unittest.TestCase):
    def test_project_without_a_virtualenv_uses_the_python_that_is_passed(self):
        """Not the one of the environment where pipx put this package: it has no Django and no ruff of the project."""
        with mock.patch.object(core, "find_virtualenv_program", return_value=None):
            with mock.patch.dict(os.environ, RACCODE_PYTHON="/usr/bin/other-python"):
                self.assertEqual(core.project_python(), "/usr/bin/other-python")
            with mock.patch.dict(os.environ, RACCODE_PYTHON=""):
                self.assertEqual(core.project_python(), sys.executable)


class HelpTests(unittest.TestCase):
    def test_help_names_every_command(self):
        """Somebody who has only installed the package learns here that they exist."""
        tools = importlib.import_module(package_source.PACKAGE + ".__main__").TOOLS
        for command in ((), *((name,) for name in tools)):
            with self.subTest(command):
                done = subprocess.run([sys.executable, "-m", package_source.PACKAGE, *command, "--help"], env={**os.environ, "PYTHONPATH": str(REPO / "src")}, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.assertLessEqual(set(tools) if not command else set(command), set(re.findall(r"[\w-]+", done.stdout)))


class OnItsOwnTests(unittest.TestCase):
    """Nobody passes a command for a wrong finding, so the comment in the code allows one, in new lines too."""

    def test_comment_is_offered_and_counts(self):
        lines, new_lines = ["# review-check: allow N_PLUS_ONE two rows at most", "value = row.owner"], {1, 2}
        self.assertEqual(core.allow_comment_codes(lines, 2, new_lines), set())
        self.assertIn("mark-wrong N_PLUS_ONE a.py:2 ", core.allow_command("N_PLUS_ONE", "a.py:2"))
        with mock.patch.dict(os.environ, ON_ITS_OWN):
            self.assertEqual(core.allow_comment_codes(lines, 2, new_lines), {"N_PLUS_ONE"})
            offered = core.allow_command("N_PLUS_ONE", "a.py:2").split('"')[1]
            self.assertEqual(core.allow_comment_codes(["value = 1", "value = row.owner  " + offered], 2, new_lines), {"N_PLUS_ONE"})
            core.add_allow_comments(None, {"a.py": new_lines})   # adds nothing, or None.add would fail


class AfterAnEditTests(WholeReportTestCase):
    """raccode --file without any setting: the blocking findings with exit code 3, the file stays as it is."""
    TEXT = "import requests\n\nsession = requests.Session()\n\n\ndef load( url ):\n    return session.get(url)\n"

    def after_an_edit(self, **settings):
        self.write("shop/load.py", self.TEXT)
        environment = {name: value for name, value in os.environ.items() if name not in ("REVIEW_ON_EDIT", "RUFF_ON_EDIT")}
        environment.update(ON_ITS_OWN, PYTHONPATH=str(REPO / "src"), **settings)
        done = subprocess.run([sys.executable, "-m", package_source.PACKAGE, "--file", "shop/load.py"], cwd=self.root, env=environment, capture_output=True, text=True, encoding="utf-8")
        return done.returncode, done.stdout, (self.root / "shop/load.py").read_text(encoding="utf-8") == self.TEXT

    def test_findings_and_the_file(self):
        self.write("ruff.toml", "[lint]\nselect = ['E9']\n")
        code, output, is_untouched = self.after_an_edit()
        self.assertEqual((code, is_untouched), (3, True), output)
        self.assertRegex(output, r'\[HTTP_WITHOUT_TIMEOUT\](?s:.*)A finding that is wrong for this line: the comment "# noqa: <CODE>"')
        self.assertEqual(self.after_an_edit(REVIEW_ON_EDIT="off"), (0, "", True))

    @unittest.skipUnless(shutil.which("ruff"), "needs ruff")
    def test_ruff_only_when_it_is_asked_for(self):
        self.write("ruff.toml", "[lint]\nselect = ['E9']\n")
        code, output, is_untouched = self.after_an_edit(RUFF_ON_EDIT="on")
        self.assertEqual((code, is_untouched), (3, False), output)


if __name__ == "__main__":
    unittest.main()
