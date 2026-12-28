"""`raccode tests` on Django projects with SQLite: whose name the test database has, whoever creates it, and which file stays whole."""
import os
import unittest
import zlib
from pathlib import Path
from unittest import mock

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, has_modules, project, require_pytest, run_tests_command

from raccode.test_runs import project as checked
from raccode.test_runs.process import database_suffix

setUpModule = require_pytest
START = ("import os\nos.environ['DJANGO_SETTINGS_MODULE'] = 'shop.settings'\nimport django\ndjango.setup()\nfrom django.test.runner import DiscoverRunner\n"
         "runner = DiscoverRunner(verbosity=0, interactive=False)\n")
AT_IMPORT = START + "made = runner.setup_databases()\n\n\ndef pytest_unconfigure():\n    runner.teardown_databases(made)\n"


class DjangoCase(unittest.TestCase):
    def assert_a_file_stays(self, files, faults=2):
        settings = "SECRET_KEY = 'x'\nDATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': 'real', 'TEST': {'NAME': 'keep.sqlite3'}}}\n"
        without = mock.patch.object(checked, "PROBE", checked.PROBE.replace("{name: has(name)", "{name: name != 'pytest_django' and has(name)"))
        with without, project({**BASE, "shop/settings.py": settings, "pytest.ini": "[pytest]\naddopts = -p no:django\n", **files},
                     {"shop/size.py": "def size(number):\n    if number > 10:\n        return 'big'\n    return 'small'\n",
                      "tests/test_size.py": "from shop.size import size\n\n\ndef test_size():\n    assert size(11) == 'big'\n    assert size(1) == 'small'\n"}) as folder:
            Path(folder, "keep.sqlite3").write_text("data", encoding="utf-8")
            code, answer = run_tests_command()
            self.assertEqual((code, answer["failing_tests"], answer["faults"]), (0, [], faults), answer["not_measured"])
            self.assertEqual({path.name: path.read_text(encoding="utf-8") for path in Path(folder).glob("*sqlite3*")}, {"keep.sqlite3": "data"})


class DjangoTest(DjangoCase):
    def test_the_database_whose_name_a_fault_put_there_is_not_removed(self):
        """Django without pytest-django deletes after the tests the database whose name the connection has now."""
        if not has_modules("django"):
            self.skipTest("no Django")
        settings = "SECRET_KEY = 'x'\nDATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': 'db.sqlite3', 'TEST': {'NAME': 'test.sqlite3'}}}\n"
        code_text = ("from django.db import connection\n\n\ndef look(name, is_other):\n    if is_other:\n        connection.settings_dict['NAME'] = name\n    return 5\n")
        tests = ("import os\nfrom django.db import connection\nfrom django.test import TestCase\nfrom shop.look import look\n\n\nclass LookTest(TestCase):\n    def test_look(self):\n"
                 "        self.assertEqual(look('kept_' + os.path.basename(connection.settings_dict['NAME']), False), 5)\n")
        without = mock.patch.object(checked, "PROBE", checked.PROBE.replace("{name: has(name)", "{name: name != 'pytest_django' and has(name)"))
        with without, project({**BASE, "shop/settings.py": settings, "pytest.ini": "[pytest]\naddopts = -p no:django\n",
                               "manage.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop.settings')\n"},
                              {"shop/look.py": code_text, "tests/test_look.py": tests}) as folder:
            suffix = database_suffix(os.path.realpath(folder), "")
            place = zlib.crc32(os.path.normcase(os.path.realpath(os.path.join(folder, "test.sqlite3"))).encode("utf-8"))
            kept = ["kept_{:08x}_test.sqlite3_{}{}".format(place, suffix, slot) for slot in range(4)]
            for name in kept:
                Path(folder, name).write_text("data", encoding="utf-8")
            code, answer = run_tests_command()
            self.assertEqual((code, answer["faults"], answer["failing_tests"]), (0, 2, []), answer["not_measured"])
            self.assertEqual(sorted(path.name for path in Path(folder).glob("*.sqlite3*")), kept)

    def test_copies_of_a_database_in_memory(self):
        """For processes that do not start as a copy of this one Django writes them into files with names of their own: own files are deleted, a foreign one is whole."""
        if not has_modules("django"):
            self.skipTest("no Django")
        test = ("import multiprocessing\nimport os\n\nimport django\n\nos.environ['DJANGO_SETTINGS_MODULE'] = 'shop.settings'\ndjango.setup()\n\n\ndef test_copies():\n"
                "    from django.test.runner import DiscoverRunner\n    multiprocessing.set_start_method('spawn', force=True)\n"
                "    runner = DiscoverRunner(verbosity=0, interactive=False, parallel=2)\n    made = runner.setup_databases()\n"
                "    assert os.path.exists('default_1.sqlite3')\n    runner.teardown_databases(made)\n    assert not os.path.exists('default_1.sqlite3')\n")
        settings = "SECRET_KEY = 'x'\nDATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': 'real'}}\n"
        for kept, failing in (("other", 0), ("default_1", 1)):
            without = mock.patch.object(checked, "PROBE", checked.PROBE.replace("{name: has(name)", "{name: name != 'pytest_django' and has(name)"))
            with self.subTest(kept), without, project({**BASE, "shop/settings.py": settings, "pytest.ini": "[pytest]\naddopts = -p no:django\n"},
                                             {"tests/test_copies.py": test, "shop/size.py": "def size(number):\n    return number > 10\n",
                                              "tests/test_size.py": "from shop.size import size\n\n\ndef test_size():\n    assert size(11)\n    assert not size(10)\n"}) as folder:
                Path(folder, kept + ".sqlite3").touch()   # an empty file is a database for SQLite: Django would fill it and delete it
                answer = run_tests_command()[1]
                self.assertGreater(answer["tests_run"], 0, answer)
                self.assertEqual(answer["failing_tests"], ["tests/test_copies.py::test_copies"][:failing], answer)
                self.assertEqual({path.name: path.stat().st_size for path in Path(folder).glob("*.sqlite3")}, {kept + ".sqlite3": 0})

    def test_a_python_the_tests_start_has_the_names_too(self):
        if not has_modules("django"):
            self.skipTest("no Django")
        early = ("import os\nos.environ['DJANGO_SETTINGS_MODULE'] = 'shop.settings'\nimport django\ndjango.setup()\nfrom django.test.runner import DiscoverRunner\n"
                 "runner = DiscoverRunner(verbosity=0, interactive=False)\nmade = runner.setup_databases()\nfrom django.db import connection\n"
                 "assert '_rc' in str(connection.settings_dict['NAME']), connection.settings_dict['NAME']\nrunner.teardown_databases(made)\n"
                 "import sitecustomize\nassert sitecustomize.own == 5\n")
        test = ("import subprocess\nimport sys\n\n\ndef test_program():\n    done = subprocess.run([sys.executable, 'early.py'], capture_output=True, text=True)\n"
                "    assert (done.returncode, done.stderr) == (0, '')\n")
        with mock.patch.dict(os.environ, PYTHONPATH="."):
            self.assert_a_file_stays({"early.py": early, "sitecustomize.py": "own = 5\n", "tests/test_program.py": test})

    def test_no_fault_on_a_server_nobody_can_look_at(self):
        """The database is SQLite under the name of another server: the command does not know how to read the list of its databases."""
        if not has_modules("django"):
            self.skipTest("no Django")
        settings = "SECRET_KEY = 'x'\nDATABASES = {'default': {'ENGINE': 'server', 'NAME': 'real', 'TEST': {'NAME': ':memory:'}}}\n"
        backend = "from django.db.backends.sqlite3 import base\n\n\nclass DatabaseWrapper(base.DatabaseWrapper):\n    vendor = 'strange'\n"
        with project({**BASE, "shop/settings.py": settings, "server/__init__.py": "", "server/base.py": backend,
                      "manage.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop.settings')\n"},
                     {"shop/size.py": "def size(number):\n    if number > 10:\n        return 'big'\n    return 'small'\n",
                      "tests/test_size.py": "from shop.size import size\n\n\ndef test_size():\n    assert size(11) == 'big'\n"}):
            code, answer = run_tests_command()
            why = " ".join(gap["why"] for gap in answer["not_measured"])
            self.assertEqual((code, answer["faults"]), (0, 0), answer)
            self.assertIn("(strange, this machine) does not tell its databases", why)
            self.assertIn("a person sets the environment variable REVIEW_TESTS_SHARED_SERVER=yes", why)


if __name__ == "__main__":
    unittest.main()
