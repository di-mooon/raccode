"""`raccode tests` on small projects: pytest, unittest, Django with sqlite. Every test really starts pytest."""
import os
import unittest
from pathlib import Path
from unittest import mock

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, PRICE, found, has_modules, project, require_pytest, run_tests_command

from raccode.test_runs import project as checked

setUpModule = require_pytest


class OtherProjectsTest(unittest.TestCase):
    def test_unittest(self):
        tests = ("import unittest\nfrom shop.price import discount\n\n\nclass PriceTest(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(discount(200, 10), 180)\n\n"
                 "    def test_b(self):\n        self.assertEqual(discount(200, 10), 180)\n\n    def test_error(self):\n        with self.assertRaises(ValueError):\n            discount(1, 60)\n")
        with project(BASE, {"shop/price.py": PRICE, "tests/test_unit.py": tests}):
            code, answer = run_tests_command()
        self.assertEqual((code, answer["tests_run"], answer["failing_tests"]), (0, 4, []))
        self.assertEqual([line for _file, line, _message in found(answer, "CHANGE_NOT_RUN")], [10, 13, 17])

    def test_the_code_stands_beside_the_folder_of_pytest(self):
        tests = "from {}.price import discount\n\n\ndef test_a():\n    assert discount(200, 10) == 180\n"
        for name, code, path in (("the package beside", "shop", ".."), ("src", "src/shop", "../src")):
            before = {**BASE, "tests/pytest.ini": "[pytest]\npythonpath = {}\n".format(path), code + "/__init__.py": ""}
            with self.subTest(name), project(before, {code + "/price.py": PRICE, "tests/test_price.py": tests.format("shop")}):
                _code, answer = run_tests_command()
                self.assertEqual((answer["tests_run"], answer["failing_tests"], answer["faults_caught"] > 0), (1, [], True), answer)
                self.assertEqual([line for _file, line, _message in found(answer, "CHANGE_NOT_RUN")][-3:], [7, 13, 17])

    def test_django_keeps_the_databases_of_the_person(self):
        if not has_modules("django"):
            self.fail("no Django in RACCODE_TEST_PYTHON")
        settings = ("import os, sys\nBASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\nSECRET_KEY = 'x'\nINSTALLED_APPS = ['app']\n"
                    "DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'\nDATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', "
                    "'NAME': os.path.join(BASE, 'real.sqlite3'), 'TEST': {'NAME': os.path.join(BASE, 'test.sqlite3')}}}\nTESTING = 'test' in sys.argv\n")
        before = {"manage.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'conf.settings')\n", "conf/__init__.py": "", "conf/settings.py": settings,
                  "app/__init__.py": "", "app/models.py": "from django.db import models\n\n\nclass Item(models.Model):\n    price = models.IntegerField()\n",
                  "real.sqlite3": "my data", "test.sqlite3": "foreign test data"}
        now = {"app/service.py": "from .models import Item\n\n\ndef add(price):\n    if price < 0:\n        raise ValueError(price)\n    return Item.objects.create(price=price)\n",
               "app/tests.py": "from django.conf import settings\nfrom django.test import TestCase\nfrom app.models import Item\nfrom app.service import add\n\n\nclass ItemTest(TestCase):\n"
                               "    def test_add(self):\n        self.assertTrue(settings.TESTING)\n        add(5)\n        self.assertEqual(Item.objects.count(), 1)\n"}
        ini = {"pytest.ini": "[pytest]\nDJANGO_SETTINGS_MODULE = conf.settings\npython_files = tests.py\n"}
        probe = checked.Project._probe
        for name, more, has_plugin in (("without pytest-django", {}, False), ("the settings only in manage.py", {}, True), ("pytest.ini", ini, True)):
            if has_plugin and not has_modules("pytest_django"):
                continue
            options = {} if has_plugin else {"PYTEST_ADDOPTS": "-p no:django"}
            with self.subTest(name), project({**before, **more}, now) as folder, mock.patch.object(
                    checked.Project, "_probe", lambda self, seen=has_plugin: {**probe(self), "pytest_django": seen}):
                code, answer = run_tests_command("--base", "main", **options)
                self.assertEqual((code, answer["failing_tests"]), (0, []), answer)
                self.assertEqual([line for _file, line, _message in found(answer, "CHANGE_NOT_RUN")], [6])
                self.assertEqual(Path(folder, "real.sqlite3").read_text(encoding="utf-8"), "my data")
                self.assertEqual(Path(folder, "test.sqlite3").read_text(encoding="utf-8"), "foreign test data")
                self.assertEqual(sorted(path.name for path in Path(folder).glob("*.sqlite3*")), ["real.sqlite3", "test.sqlite3"])   # none of its own are left in the project


class NotMeasuredTest(unittest.TestCase):
    def test_one_folder_of_two_that_does_not_run(self):
        ini = "[pytest]\n"
        bad = {"b/pytest.ini": ini, "b/conftest.py": "import no_such_module\n", "b/part.py": "x = 1\n", "b/test_part.py": "def test_x():\n    pass\n"}
        good = {"a/pytest.ini": ini, "a/price.py": "x = 1\n", "a/test_price.py": "def test_x():\n    pass\n"}
        code_text = "def size(number):\n    return number + 1\n"
        with project({**good, **bad}, {"a/price.py": code_text, "b/part.py": code_text}):
            code, answer = run_tests_command()
            self.assertEqual((code, [file for file, _line, _message in found(answer, "CHANGE_NOT_RUN")]), (0, ["a/price.py"]), answer)
            self.assertIn("no_such_module", " ".join(gap["why"] for gap in answer["not_measured"] if gap["what"] == "b/part.py"))
        with project(bad, {"b/part.py": code_text}):
            self.assertEqual(run_tests_command()[0], 4)

    def test_no_python(self):
        with project(BASE, {"shop/price.py": PRICE}):
            code, answer = run_tests_command(python=os.path.abspath("no such python"))
        self.assertEqual((code, answer["measured"], answer["findings"]), (4, False, []))
        self.assertIn("does not answer", answer["not_measured"][0]["why"])

    def test_a_folder_of_tests_whose_conftest_does_not_load(self):
        bad = {"tests/live/conftest.py": "import no_such_module\n", "tests/live/test_live.py": "def test_x():\n    pass\n"}
        with project(BASE, {"shop/price.py": PRICE, **bad}):
            code, answer = run_tests_command()
        self.assertEqual(code, 0, answer)
        self.assertGreater(answer["tests_run"], 0)
        [why] = [gap["why"] for gap in answer["not_measured"] if gap["what"] == "tests/live/test_live.py"]
        self.assertIn("no_such_module", why)

    def test_a_broken_test_near_the_code_is_named_as_a_doubt(self):
        for number, (name, text, is_near) in enumerate((("did not load", "import no_such_module\nfrom shop import price\n\n\ndef test_x():\n    pass\n", True),
                                    ("failed", "from shop import price\n\n\ndef test_x():\n    assert not price\n", True),
                                    ("calls a command", "def test_x():\n    call('price')\n", True), ("about something else", "def test_x():\n    assert not 1\n", False))):
            file = "tests/test_bad{}.py".format(number)   # the texts of tests are kept by the name of the file
            with self.subTest(name), project(BASE, {"shop/price.py": PRICE, file: text}):
                code, answer = run_tests_command()
                messages = [message for _file, _line, message in found(answer, "CHANGE_NOT_RUN")]
                self.assertEqual((code, bool(messages)), (0, True), answer)
                self.assertEqual({"In doubt: 1 test" in message and file in message for message in messages}, {is_near}, messages)

    def test_a_test_file_that_does_not_load(self):
        with project(BASE, {"shop/price.py": PRICE, "tests/test_bad.py": "import no_such_module\n\n\ndef test_x():\n    pass\n"}):
            code, answer = run_tests_command()
        self.assertEqual(code, 0)
        self.assertIn("tests/test_bad.py", [gap["what"] for gap in answer["not_measured"]])


if __name__ == "__main__":
    unittest.main()
