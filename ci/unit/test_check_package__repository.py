"""Part of test_check_package.py: the check of this repository."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from load_modules import REPO


class TestMain(unittest.TestCase):
    def test_this_repository(self):
        result = subprocess.run([sys.executable, str(REPO / "ci" / "check_package.py")], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((result.returncode, result.stdout.splitlines()[0]), (0, "check-package: ok"), result.stdout + result.stderr)

    def test_a_violation_gives_code_1(self):
        with tempfile.TemporaryDirectory() as folder:
            command = [sys.executable, str(REPO / "ci" / "check_package.py"), "--root", folder]
            self.assertIn("no package", subprocess.run(command, capture_output=True, text=True, encoding="utf-8").stdout)
            package = Path(folder, "src", "raccode")
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("", encoding="utf-8")
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1)
        self.assertIn('the line __version__ = "X.Y.Z" is missing', result.stdout)


if __name__ == "__main__":
    unittest.main()
