"""A part of test_review_checks__modes.py: every kind of finding names its place in the check of one folder (--path)."""
import unittest

from test_review_checks__modes import ONLY_FOR_A_BRANCH, silent_kinds


class TestKindsInOneFolder(unittest.TestCase):
    maxDiff = None

    def test_one_folder(self):
        self.assertEqual(sorted(ONLY_FOR_A_BRANCH), silent_kinds("--path"))


if __name__ == "__main__":
    unittest.main()
