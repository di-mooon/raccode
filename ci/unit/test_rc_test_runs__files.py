"""`raccode tests` and SQLite test databases that are files: after the run the project has nothing new, and foreign files are whole."""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import project, require_pytest, run_tests_command

from raccode.test_runs import inside
from raccode.test_runs import project as checked

setUpModule = require_pytest

SQLITE = "django.db.backends.sqlite3"
FILES = {"manage.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'conf.settings')\n", "conf/__init__.py": "", "app/__init__.py": "",
         "app/models.py": "from django.db import models\n\n\nclass Item(models.Model):\n    price = models.IntegerField()\n",
         "pytest.ini": "[pytest]\nDJANGO_SETTINGS_MODULE = conf.settings\npython_files = tests.py\n"}
NOW = {"app/service.py": "from .models import Item\n\n\ndef add(price):\n    if price < 0:\n        raise ValueError(price)\n    return Item.objects.create(price=price)\n",
       "app/tests.py": "from django.test import TransactionTestCase\nfrom app.models import Item\nfrom app.service import add\n\n\nclass ItemTest(TransactionTestCase):\n"
                       "    def test_add(self):\n        add(5)\n        self.assertEqual(Item.objects.get().price, 5)\n"}


def settings_with(databases):
    return ("from pathlib import Path\nBASE = Path(__file__).resolve().parent.parent\nSECRET_KEY = 'x'\nINSTALLED_APPS = ['app']\n"
            "DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'\nDATABASES = {}\n").format(databases)


def one_database(engine, name):
    return settings_with("{{'default': {{'ENGINE': '{}', 'NAME': BASE / 'real.sqlite3', 'TEST': {{'NAME': {}}}}}}}".format(engine, name))


def tree_of(folder):
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in Path(folder).rglob("*")
            if path.is_file() and ".git" not in path.relative_to(folder).parts}


class FilesCase(unittest.TestCase):
    def run_both(self, before, now=None):
        """(whether pytest-django is there, the answer of the command, the folder of the project) with it and without it; the tree of the project is the same before and after."""
        probe = checked.Project._probe
        for has_plugin in (True, False):
            options = {} if has_plugin else {"PYTEST_ADDOPTS": "-p no:django"}
            with self.subTest(has_plugin=has_plugin), project({**FILES, **before}, {**NOW, **(now or {})}) as folder, mock.patch.object(
                    checked.Project, "_probe", lambda self, seen=has_plugin: {**probe(self), "pytest_django": seen}):
                was = tree_of(folder)
                _code, answer = run_tests_command("--base", "main", **options)
                self.assertEqual(tree_of(folder), was)
                yield has_plugin, answer

    def assert_measured(self, before, now=None):
        for _has_plugin, answer in self.run_both(before, now):
            self.assertEqual((answer["failing_tests"], answer["faults"] > 0), ([], True), answer)


class FilesTest(FilesCase):
    def test_no_file_of_the_command_stays_in_the_project(self):
        for name in ("'test.sqlite3'", "str(BASE / 'test.sqlite3')", "BASE / 'test.sqlite3'", "'file:test.sqlite3?mode=rwc'"):
            with self.subTest(name):
                self.assert_measured({"conf/settings.py": one_database(SQLITE, name), "test.sqlite3": "foreign", "test.sqlite3-journal": "foreign journal"})


class NotesTest(unittest.TestCase):
    """Records of files outside the folder of the command, without starting pytest."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.place = Path(folder.name).resolve()
        (self.place / "files").mkdir()

    def guard(self, slot):
        guard = inside.load_beside("databases")
        guard.use(mock.Mock(own_database="rcabc_" + slot, database_key="", database_files=str(self.place / "files"), is_guard=False, servers=None))
        return guard

    def test_what_is_free(self):
        guard, own, foreign = self.guard("0"), self.place / "own", self.place / "foreign"
        foreign.touch()
        self.assertEqual([guard._is_free(str(path)) for path in (own, foreign, self.place / "files/x")], [True, False, True])
        guard._add_file(str(own))
        own.touch()
        next_run = self.guard("1")
        self.assertTrue(next_run._is_free(str(own)))   # another run of the same command
        guard._forget_file(str(own))
        self.assertTrue(next_run._is_free(str(own)))   # the file is still there, and so is the record of it
        own.unlink()
        guard._forget_file(str(own))
        self.assertEqual(guard.files_made(str(self.place / "files")), set())
        own.touch()   # now somebody else made it
        self.assertFalse(next_run._is_free(str(own)))

    @unittest.skipIf(os.name == "nt", "not everybody can make a link in Windows")
    def test_a_link_to_nothing_is_somebodys(self):
        (self.place / "link").symlink_to(self.place / "nothing")
        self.assertFalse(self.guard("0")._is_free(str(self.place / "link")))


if __name__ == "__main__":
    unittest.main()
