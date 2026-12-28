"""`raccode tests`: tests that failed or did not load: what the report says about them and what is still measured."""
import unittest

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, PRICE, found, has_modules, project, require_pytest, run_tests_command

from raccode.test_runs.texts import imports_by_text

setUpModule = require_pytest
FRESH = "def used():\n    return 1\n\n\ndef renew():\n    return 2\n"
GOOD = "from shop.fresh import used\n\n\ndef test_used():\n    assert used() == 1\n"


def messages(answer):
    return " ".join(message for _file, _line, message in found(answer, "CHANGE_NOT_RUN"))


class InDoubtTest(unittest.TestCase):
    def answer(self, tests, code=None, before=None):
        with project({**BASE, **(before or {})}, {"shop/fresh.py": FRESH, "tests/test_good.py": GOOD, **(code or {}), **tests}):
            return run_tests_command()[1]

    def test_a_fixture_brings_the_code(self):
        answer = self.answer({"tests/conftest.py": "import pytest\nfrom shop import fresh\n\n\n@pytest.fixture\ndef made():\n    return fresh\n",
                              "tests/test_far.py": "def test_far(made):\n    assert False\n    made.renew()\n", "tests/test_other.py": "def test_other():\n    assert False\n"})
        self.assertIn("In doubt: 1 test fails and may reach this code when it works: tests/test_far.py::test_far.", messages(answer))

    def test_a_request_brings_the_code(self):
        if not has_modules("django"):
            self.skipTest("no Django")
        code = {"shop/urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('new/', views.new)]\n",
                "shop/views.py": "from django.http import HttpResponse\n\nfrom shop.fresh import renew\n\n\ndef new(request):\n    return HttpResponse(str(renew()))\n"}
        settings = {"shop/settings.py": "SECRET_KEY = 'x'\nROOT_URLCONF = 'shop.urls'\nALLOWED_HOSTS = ['*']\nDATABASES = {}\n",
                    "manage.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop.settings')\n"}
        tests = {"tests/test_page.py": "from django.test import Client, SimpleTestCase\n\n\nclass PageTest(SimpleTestCase):\n    def test_new(self):\n        self.assertTrue(False)\n        self.client.get('/new/')\n\n"
                                       "    def test_own(self):\n        self.assertTrue(False)\n        Client().get('/new/')\n\n    def load(self):\n        return self.client.get('/new/')\n\n"
                                       "    def test_helper(self):\n        self.assertTrue(False)\n        self.load()\n\n"
                                       "    def test_sum(self):\n        self.assertEqual(1, 2)\n"}
        answer = self.answer(tests, code, settings)
        self.assertEqual(answer["failing_tests"],
                         ["tests/test_page.py::PageTest::test_" + name for name in ("helper", "new", "own", "sum")])
        self.assertIn("In doubt: 3 tests fail and may reach this code when they work: tests/test_page.py::PageTest::test_helper, tests/test_page.py::PageTest::test_new, tests/test_page.py::PageTest::test_own.", messages(answer))

    def test_a_file_that_cannot_be_read(self):
        answer = self.answer({"tests/test_torn.py": "from shop.fresh import used\n\n\ndef test_x(:\n", "tests/test_far.py": "from shop.fresh import used\n\n\ndef test_a():\n    assert used() == 2\n"})
        self.assertIn("In doubt: 1 test file does not load and 1 test fails and may reach this code when they work: tests/test_torn.py, tests/test_far.py::test_a.", messages(answer))

    def test_a_module_of_the_same_name_elsewhere_is_no_doubt(self):
        for name, text, is_near in (("foreign", "from django.db import fresh\nfrom other.fresh import a", False), ("own", "from shop.fresh import a", True), ("from the package", "from shop import (\n    price,\n    fresh as f,\n)", True)):
            with self.subTest(name):
                self.assertEqual(imports_by_text(text + "\ndef test_x(:\n", ["shop/fresh.py"]), is_near)


class ConftestTest(unittest.TestCase):
    def test_far_files_that_do_not_load_are_named(self):
        far = {"tests/far/test_{}.py".format(number): "def test_a():\n    assert True\n" for number in range(32)}
        with project({**BASE, "tests/far/test_lost.py": "import missing_package\n\n\ndef test_x():\n    pass\n", "tests/apart/conftest.py": "import missing_package\n",
                      "tests/apart/test_a.py": "def test_a():\n    pass\n", **far}, {"shop/fresh.py": FRESH, "tests/test_good.py": GOOD}):
            _code, answer = run_tests_command()
        self.assertEqual(answer["tests_run"], 34)
        self.assertEqual({gap["what"] for gap in answer["not_measured"]}, {"tests/far/test_lost.py", "tests/apart/test_a.py"})

    def test_one_folder_does_not_take_the_others_with_it(self):
        for name, text in {"no module": "import missing_package\n", "importorskip": "import pytest\npytest.importorskip('missing_package')\n", "exit": "import sys\nsys.exit(3)\n",
                           "a plugin": "pytest_plugins = ['missing_package']\n", "a wrong name": "def pytest_no_such_hook():\n    pass\n",
                           "the hook fails": "def pytest_configure(config):\n    raise ValueError('no server')\n", "BaseException": "raise KeyboardInterrupt\n"}.items():
            with self.subTest(name), project(BASE, {"shop/price.py": PRICE, "tests/test_price.py": "from shop.price import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n",
                                                    "tests/it'. x/conftest.py": text, "tests/it'. x/test_far.py": "def test_far():\n    pass\n"}):
                code, answer = run_tests_command()
                self.assertEqual(code, 0, answer["not_measured"])
                gaps = [gap["why"] for gap in answer["not_measured"] if gap["what"] == "tests/it'. x/test_far.py"]
                self.assertEqual(len(gaps), 1, answer["not_measured"])
                self.assertIn("conftest.py does not load", gaps[0])


if __name__ == "__main__":
    unittest.main()
