"""TEST_PROVES_NOTHING/constants-only: only tests the branch adds are named, not moved ones and not those of a whole project."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from load_modules import REPO

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
KEPT = "from shop import pay\n\n\ndef test_pay():\n    assert pay.pay(1) == 1\n"
ONLY_READS = "\n\ndef test_retries():\n    assert pay.RETRIES == 3\n"


class ConstantTestsTest(unittest.TestCase):
    def named(self, before, after, whole=False):
        """The places the rule names in a branch that turns the files `before` into `after`."""
        with tempfile.TemporaryDirectory() as folder:
            def git(*arguments):
                subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false", *arguments], cwd=folder, check=True, capture_output=True)

            git("init", "-q", "-b", "main")
            for files, message in ((before, "base"), (after, "branch")):
                for name in ("tests/test_shop.py", "tests/test_other.py", "shop/test.py"):
                    path = Path(folder, name)
                    path.parent.mkdir(exist_ok=True)
                    if name in files:
                        path.write_text(files[name], encoding="utf-8")
                    elif path.exists():
                        path.unlink()
                Path(folder, "shop").mkdir(exist_ok=True)
                Path(folder, "shop", "pay.py").write_text("RETRIES = 3\n\n\ndef pay(order):\n    return order\n", encoding="utf-8")
                git("add", "-A")
                git("commit", "-q", "--allow-empty", "-m", message)
            done = subprocess.run([sys.executable, "-m", "raccode", "--base", EMPTY_TREE if whole else "HEAD~1", "--no-django", "--only", "TEST_PROVES_NOTHING"], cwd=folder,
                                  capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONPATH": str(REPO / "src"), "REVIEW_ALL_CODES": "on"})
            self.assertIn(done.returncode, (0, 1), done.stderr)
            return [line.strip() for line in done.stdout.splitlines() if "runs no code of the project" in line]

    def test_a_test_the_branch_adds(self):
        found = self.named({"tests/test_shop.py": KEPT}, {"tests/test_shop.py": KEPT + ONLY_READS})
        self.assertEqual(1, len(found), found)
        self.assertIn("test_retries", found[0])

    def test_a_moved_test_is_not_new(self):
        self.assertEqual([], self.named({"tests/test_shop.py": KEPT + ONLY_READS}, {"tests/test_shop.py": KEPT, "tests/test_other.py": "from shop import pay\n" + ONLY_READS}))
        self.assertEqual([], self.named({"tests/test_shop.py": KEPT + ONLY_READS}, {"tests/test_other.py": KEPT + ONLY_READS}))

    def test_a_test_moved_out_of_a_deleted_file_that_is_no_test_file_by_its_name(self):
        self.assertEqual([], self.named({"shop/test.py": KEPT + ONLY_READS}, {"tests/test_shop.py": KEPT + ONLY_READS}))

    def test_a_whole_project_is_not_asked(self):
        self.assertEqual([], self.named({}, {"tests/test_shop.py": KEPT + ONLY_READS}, whole=True))


if __name__ == "__main__":
    unittest.main()
