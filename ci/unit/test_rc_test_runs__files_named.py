"""A part of test_rc_test_runs__files.py: whose file has the name of a test database, and what a killed run leaves."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from rc_test_projects import PYTHON, project
from test_rc_test_runs__files import FILES, NOW, SQLITE, FilesCase, one_database, setUpModule, settings_with, tree_of   # noqa: F401 setUpModule is for unittest

import raccode

BACKEND = ("import os\n\nfrom django.db.backends.sqlite3 import base, creation\n\n\nclass Creation(creation.DatabaseCreation):\n    def _get_test_db_name(self):\n"
           "        return {}\n\n\nclass DatabaseWrapper(base.DatabaseWrapper):\n    creation_class = Creation\n")


class NamedFilesTest(FilesCase):
    def test_one_name_in_two_folders_is_two_databases(self):
        databases = "{{alias: {{'ENGINE': '{}', 'NAME': BASE / place / 'real', 'TEST': {{'NAME': BASE / place / 't.sqlite3'}}}} for alias, place in (('default', 'a'), ('other', 'b'))}}"
        test = ("from django.test import TransactionTestCase\nfrom app.models import Item\nfrom app.service import add\n\n\nclass ItemTest(TransactionTestCase):\n"
                "    databases = ['default', 'other']\n\n    def test_add(self):\n        add(5)\n"
                "        self.assertEqual([Item.objects.using(alias).count() for alias in ('default', 'other')], [1, 0])\n")
        self.assert_measured({"conf/settings.py": settings_with(databases.format(SQLITE)), "a/x": "", "b/x": ""}, {"app/tests.py": test})

    def test_a_backend_that_puts_its_database_into_the_project(self):
        """The engine of the project builds the name: the command deletes such a file itself, by its own record of it."""
        self.assert_measured({"conf/settings.py": one_database("server", "'test.sqlite3'"), "server/__init__.py": "", "test.sqlite3": "foreign",
                              "server/base.py": BACKEND.format("os.path.basename(self.connection.settings_dict['TEST']['NAME'])")})

    def test_a_file_of_somebody_under_the_name_a_backend_gives(self):
        for kept in ("own.sqlite3", "own.sqlite3-journal", "own.sqlite3-wal"):
            files = {"conf/settings.py": one_database("server", "None"), "server/__init__.py": "", "server/base.py": BACKEND.format("'own.sqlite3'"), kept: "foreign"}
            for has_plugin, answer in self.run_both(files):
                self.assertEqual(answer["faults"], 0)
                if has_plugin:
                    self.assertEqual(answer["failing_tests"], ["app/tests.py::ItemTest::test_add"])
                else:
                    self.assertFalse(answer["measured"])
                    self.assertIn("own.sqlite3", " ".join(gap["why"] for gap in answer["not_measured"]))

    @unittest.skipIf(os.name == "nt", "only Unix has SIGKILL")
    def test_a_killed_run_leaves_nothing_in_the_project(self):
        test = NOW["app/tests.py"] + "        if 'SIGN' in os.environ:\n            import pathlib, time\n            pathlib.Path(os.environ['SIGN']).touch()\n            time.sleep(60)\n"
        source = str(Path(raccode.__file__).parents[1])
        launch = "import sys\nfrom raccode.test_runs import command, project\nproject.project_python = lambda: {!r}\nsys.exit(command.main(['--json']))\n".format(PYTHON)
        with tempfile.TemporaryDirectory() as place, project({**FILES, "conf/settings.py": one_database(SQLITE, "'test.sqlite3'"), "test.sqlite3": "foreign"},
                                                             {**NOW, "app/tests.py": "import os\n" + test}) as folder:
            sign, was = Path(place, "sign"), tree_of(folder)
            environment = {**os.environ, "PYTHONPATH": source, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": place}
            command = [sys.executable, "-c", launch]
            with subprocess.Popen(command, cwd=folder, env={**environment, "SIGN": str(sign)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
                end = time.monotonic() + 60
                while not sign.exists() and time.monotonic() < end:
                    time.sleep(0.05)
                process.send_signal(signal.SIGKILL)
            self.assertTrue(sign.exists())
            self.assertEqual(tree_of(folder), was)
            done = subprocess.run(command, cwd=folder, env=environment, capture_output=True, text=True, check=False)
            answer = json.loads(done.stdout)
            self.assertEqual((done.returncode, answer["failing_tests"], answer["faults"] > 0), (0, [], True), answer)
            self.assertEqual(tree_of(folder), was)


if __name__ == "__main__":
    unittest.main()
