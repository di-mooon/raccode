"""An ordinary review does not execute the code of the project: only `raccode tests` runs the tests."""
import os
import subprocess
import sys
import unittest

from load_modules import REPO
from rc_test_projects import BASE, PRICE, PYTHON, TESTS, project, require_pytest

setUpModule = require_pytest
MARK = "import os\nopen(os.environ['RAN'], 'a').write(__name__ + ' ')\n"   # every file of the project says that it was executed


class OnlyWhenAskedTest(unittest.TestCase):
    def test_the_usual_review_runs_nothing_of_the_project(self):
        marked = {"shop/price.py": MARK + PRICE, "tests/test_price.py": MARK + TESTS, "tests/conftest.py": MARK, "conftest.py": MARK}
        with project(BASE, marked) as folder:
            ran = folder.parent / "ran.txt"
            environment = {**os.environ, "RAN": str(ran), "PYTHONPATH": os.path.join(REPO, "src"), "REVIEW_TESTS_WORKERS": "2", "REVIEW_TESTS_DISPOSABLE": "on",
                           "VIRTUAL_ENV": os.path.dirname(os.path.dirname(PYTHON))}

            def run(*arguments):
                return subprocess.run([sys.executable, "-B", "-m", "raccode", *arguments], env=environment, capture_output=True, text=True,
                                      encoding="utf-8", timeout=240, check=False)
            for arguments in (["--base", "main"], ["--base", "main", "--json"], ["--all"], ["--path", "shop"], ["--file", "shop/price.py"],
                              ["--file", "tests/test_price.py", "--json"], ["--only", "CHANGE_NOT_RUN", "--base", "main"]):
                with self.subTest(arguments):
                    result = run(*arguments)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertFalse(ran.exists(), result.stdout)
                    self.assertNotRegex(result.stdout, r"no test runs|every test that runs it stays green")
            result = run("tests", "--base", "main")   # the same project: the marks work
            self.assertIn("shop.price", ran.read_text(encoding="utf-8"), result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
