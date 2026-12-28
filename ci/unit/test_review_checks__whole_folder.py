"""A part of test_review_checks__whole.py: one folder of a project (--path)."""
import os
import tempfile
import unittest
from pathlib import Path

from test_review_checks__whole import WholeCase

COPIED = ("def finish{name}_order(order, user):\n    order.status = 'closed'\n    order.closed_by = user\n"
          "    order.save(update_fields=['status', 'closed_by'])\n    notify(order.owner, 'closed', order.closed_at)\n"
          "    audit(kind='close', order=order.id, user=user.id)\n    return order\n")


class TestOneFolder(WholeCase):
    def setUp(self):
        super().setUp()
        for name, text in (("shop/a/close.py", COPIED.format(name="")), ("depot/b.py", COPIED.format(name="_box"))):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text, encoding="utf-8")

    def places(self, *arguments, **settings):
        done = self.run_checks(*arguments, **settings)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return [line.split(" ")[2] + " " + line.split("[")[1].split("]")[0] for line in done.stdout.splitlines() if line.startswith("  ")], done.stdout

    def test_the_folder_and_the_copy_of_its_code_elsewhere(self):
        for folder, path in ((".", "depot"), ("depot", "."), (".", str(self.root / "depot"))):
            with self.subTest(folder=folder, path=path):
                places, text = self.places("--path", path, folder=folder)
                self.assertIn("in 1 files (all code of depot, not a branch", text)
                self.assertEqual(sorted(places), ["depot/b.py:1 UNUSED_NEW_CODE", "shop/a/close.py:1 DUPLICATE_FUNCTION"])

    def test_a_folder_that_is_not_in_git(self):
        with tempfile.TemporaryDirectory() as place:
            (Path(place) / "b.py").write_text(COPIED.format(name=""), encoding="utf-8")
            for arguments in (("--path", place), ("--path", str(Path(place) / "b.py"))):
                places, text = self.places(*arguments)
                self.assertEqual(places, ["b.py:1 UNUSED_NEW_CODE"])
                self.assertIn("Note: the folder is not in git: only this folder was read", text)
            self.assertEqual(os.listdir(place), ["b.py"])

    def test_what_does_not_fit(self):
        for arguments in (("--path", "nowhere"), ("--path", "shop", "--file", "shop/api.py")):
            done = self.run_checks(*arguments)
            self.assertEqual(done.returncode, 2)
            self.assertIn("--path", done.stderr)


if __name__ == "__main__":
    unittest.main()
