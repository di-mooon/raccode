"""A part of test_review_checks__base.py: the base from the settings and the right base."""
import subprocess
import sys
import unittest

from load_modules import REPO, package_source
from test_review_checks__base import ATTENTION, TestBaseThatCannotBeUsedCase


class TestBaseOfTheSettings(TestBaseThatCannotBeUsedCase):
    def test_a_file_is_no_base(self):
        self.assert_told("HEAD:a.py", "it is a blob, not a commit.")

    def test_the_base_of_the_settings(self):
        words = '{}the base branch "develop" of the settings was not used: git knows no such commit, branch or tag here. Compared with main instead.'.format(ATTENTION)
        self.assertEqual(words, self.run_checks(BASE_BRANCH="develop").stdout.splitlines()[1])
        (self.origin / "raccode.toml").write_text('base-branch = "develop"\n', encoding="utf-8")
        environment = {name: value for name, value in package_source.package_environment(REPO).items() if not name.startswith(("RACCODE_", "GIT_", "BASE_"))}
        alone = subprocess.run([sys.executable, "-m", "raccode", "--no-django"], cwd=self.origin, env=environment, capture_output=True, text=True,
                               encoding="utf-8", timeout=120)   # the program that starts the checks gives the base itself
        self.assertEqual(words, alone.stdout.splitlines()[1])
        self.assertEqual(words, self.run_checks("--base", "other", BASE_BRANCH="develop").stdout.splitlines()[2])
        for arguments in (("--base", "main"), ("--all",)):
            self.assertNotIn(ATTENTION, self.run_checks(*arguments, BASE_BRANCH="develop").stdout)


if __name__ == "__main__":
    unittest.main()
