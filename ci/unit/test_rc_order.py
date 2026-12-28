"""Unit tests of order: a folder gives its files in any order (different disks do), and the answer and the notes are the same."""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode.graph import engine  # noqa: E402
from raccode.rules import leftovers  # noqa: E402
from raccode.standards import ps_facts  # noqa: E402

LISTDIR, SCANDIR = os.listdir, os.scandir


class Entries(list):
    def __enter__(self):
        return self

    def __exit__(self, *_error):
        return None

    def close(self):
        return None

    def __iter__(self):
        return self

    def __next__(self):
        if not self:
            raise StopIteration
        return self.pop(0)


def in_order(is_backwards):
    """Every listing of a folder by name, or by name from the end."""
    def scandir(*folder):
        with SCANDIR(*folder) as entries:
            return Entries(sorted(entries, key=lambda entry: entry.name, reverse=is_backwards))
    return mock.patch.multiple(os, listdir=lambda *folder: sorted(LISTDIR(*folder), reverse=is_backwards), scandir=scandir)


class OrderTests(unittest.TestCase):
    def both(self, ask):
        found = []
        for is_backwards in (False, True):
            with in_order(is_backwards):
                found.append(ask())
        self.assertEqual(found[0], found[1])
        return found[0]

    def test_two_manifests_in_one_folder(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "A.psd1").write_text("@{\nModuleVersion = '1.0'\nPowerShellVersion = '5.1'\n}")
            Path(root, "B.psd1").write_text("@{\nModuleVersion = '1.0'\nPowerShellVersion = '7.2'\n}")

            def ask():
                ps_facts.manifest_wants_7.cache_clear()
                return ps_facts.manifest_wants_7(root, root)
            self.assertFalse(self.both(ask))

    def test_two_environments_of_one_project(self):
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home, "envs")
            for name in ("shop-a", "shop-b"):
                (folder / name).mkdir(parents=True)
                (folder / name / ".project").write_text(home)
            with mock.patch.dict(os.environ, WORKON_HOME=str(folder)):
                found = self.both(lambda: list(engine.named_environments(home)))
            self.assertEqual([os.path.basename(path) for path in found if path.startswith(str(folder))], ["shop-a", "shop-b"])

    def test_places_of_the_note(self):
        unread = [("shop/b.py", 9, "two"), ("shop/a.py", 30, "three"), ("shop/a.py", 4, "one"), ("shop/b.py", 9, "two")]
        notes = [], []
        for told, places in zip(notes, (unread, unread[::-1])):
            leftovers.note_unread(types.SimpleNamespace(unread=places), told)
        self.assertEqual(notes[0], notes[1])
        self.assertIn("3 functions: shop/a.py:4 one(), shop/a.py:30 three(), shop/b.py:9 two()", notes[0][0])


if __name__ == "__main__":
    unittest.main()
