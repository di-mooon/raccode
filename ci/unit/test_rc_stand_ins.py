"""Unit tests of rules/stand_ins.py: what hides the call of a mock, and that what a walk remembers of earlier tests changes nothing."""
import sys
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest import mock

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode import core  # noqa: E402
from raccode.core import FindingList, is_test_file  # noqa: E402
from raccode.model.api import ProjectModel  # noqa: E402
from raccode.rules import stand_ins  # noqa: E402
from raccode.run import run_isolated  # noqa: E402

from test_review_checks__forms import form_layout, load_forms_module, strip_markers  # noqa: E402

SHOP = {"shop/__init__.py": "", "shop/pay.py": "def pay(order):\n    return order.total * 2\n\n\nclass Till:\n    def open(self):\n        return self.count() + 1\n\n    def count(self):\n        return 3\n"}
HEAD = """import functools
import unittest
from unittest.mock import DEFAULT, Mock, patch

import pytest

from shop import pay as shop_pay
from shop.pay import Till


"""
# what stands between the replacement and the call: each of these has once hidden the call
ROUNDABOUT = {
    "through return_value": "@patch('shop.pay.Till')\ndef test_open(made):\n    made.return_value.open.return_value = 7\n    assert made.return_value.open() == 7\n",
    "a helper gets the mock": "def check(fn):\n    assert fn(1) == 4\n\n\n@patch('shop.pay.pay', return_value=4)\ndef test_pay(replaced):\n    check(replaced)\n",
    "a fixture of a fixture": "@pytest.fixture\ndef replaced(mocker):\n    return mocker.patch('shop.pay.pay', return_value=4)\n\n\n@pytest.fixture\ndef quick(replaced):\n    yield replaced\n\n\ndef test_pay(quick):\n    assert quick(1) == 4\n",
    "the class is under the patch": "@patch('shop.pay.pay', return_value=4)\nclass TestPay(unittest.TestCase):\n    def test_pay(self, go):\n        self.assertEqual(go(1), 4)\n",
    "a loop": "def test_pay():\n    with patch('shop.pay.pay', return_value=4) as replaced:\n        for go in (replaced,):\n            assert go(1) == 4\n",
    "an import inside": "def test_pay():\n    with patch('shop.pay.pay', return_value=4):\n        from shop.pay import pay as go\n        assert go(1) == 4\n",
    "a helper imported inside": "def test_pay():\n    from tests.helpers import replace_pay\n    replace_pay()\n    assert shop_pay.pay(1) == 4\n",
    "called at once": "def test_pay():\n    assert patch('shop.pay.pay', return_value=4).start()(1) == 4\n",
    "a dictionary of mocks": "def test_pay():\n    with patch.multiple('shop.pay', pay=DEFAULT) as values:\n        values['pay'].return_value = 4\n        assert values['pay'](1) == 4\n",
    "partial": "def test_pay():\n    with patch('shop.pay.pay', return_value=4) as replaced:\n        go = functools.partial(replaced, 1)\n        assert go() == 4\n",
    "used without a call": "def test_pay():\n    with patch('shop.pay.pay') as replaced:\n        replaced.__len__.return_value = 4\n        assert len(replaced) == 4\n",
    "a walrus": "def test_pay(monkeypatch):\n    monkeypatch.setattr('shop.pay.pay', fake := Mock(return_value=4))\n    assert fake(1) == 4\n",
    "patch.multiple by keyword": "def test_pay():\n    with patch.multiple(target='shop.pay', pay=DEFAULT) as values:\n        values['pay'].return_value = 4\n        assert values['pay'](1) == 4\n",
    "two targets": "def test_open():\n    till = Till()\n    till.open = go = Mock(return_value=7)\n    assert go() == 7\n",
}
HELPERS = "from unittest.mock import patch\n\n\ndef replace_pay():\n    patch('shop.pay.pay', return_value=4).start()\n"
NAMED = {
    "the name the patch gives": "from unittest.mock import patch\n\n\n@patch('shop.pay.pay')\ndef test_pay(replaced):\n    replaced.return_value = 4\n    assert replaced(1) == 4\n",
    "create_autospec on an object": "from unittest.mock import create_autospec\n\nfrom shop.pay import Till\n\n\ndef test_open():\n    till = Till()\n    till.open = create_autospec(till.open, return_value=7)\n    assert till.open() == 7\n",
    "another name of the import": "from unittest.mock import patch\n\nfrom shop import pay as money\n\n\ndef test_pay():\n    with patch.object(money, 'pay', return_value=4):\n        assert money.pay(1) == 4\n",
    "a mock with a name of its own": "from unittest.mock import Mock\n\nfrom shop.pay import Till\n\n\ndef test_open():\n    till, seven = Till(), Mock(return_value=7)\n    till.open = seven\n    assert till.open() == 7\n",
    "a path put together": "from unittest.mock import patch\n\nfrom shop.pay import pay\n\n\ndef test_pay():\n    with patch(f'{__name__}.pay', return_value=4):\n        assert pay(1) == 4\n",
    "replaced in setUp": "import unittest\nfrom unittest.mock import Mock\n\nfrom shop.pay import Till\n\n\nclass TestTill(unittest.TestCase):\n    def setUp(self):\n        self.till = Till()\n        self.till.open = Mock(return_value=7)\n\n"
                         "    def test_open(self):\n        self.assertEqual(self.till.open(), 7)\n",
    "replaced in a fixture": "import pytest\n\nfrom shop.pay import Till\n\n\n@pytest.fixture\ndef till(mocker):\n    mocker.patch.object(Till, 'open', return_value=7)\n    return Till()\n\n\ndef test_open(till):\n    assert till.open() == 7\n",
    "a fixture that is named like a test": "import pytest\n\nfrom shop.pay import Till\n\n\n@pytest.fixture\ndef test_till(mocker):\n    mocker.patch.object(Till, 'open', return_value=7)\n    return Till()\n\n\ndef test_open(test_till):\n    assert test_till.open() == 7\n",
}
PASSED_OVER = {
    "a function of a library is replaced": "import time\nfrom unittest.mock import patch\n\n\ndef test_open():\n    with patch('time.time', return_value=6):\n        assert time.time() == 6\n",
    "a path put together, its end is not used": "from unittest.mock import patch\n\nfrom shop.pay import Till\n\n\n@patch(Till.__module__ + '.count')\ndef test_open(count):\n    count.return_value = 6\n    assert Till().open() == 7\n",
    "nothing is replaced": "from shop.pay import Till\n\n\ndef test_open():\n    till = Till()\n    till.name = 'a'\n    assert till.open() == 4\n",
    "what is replaced is not used by the test": "from unittest.mock import patch\n\nfrom shop.pay import Till\n\n\ndef test_open():\n    with patch.object(Till, 'count', return_value=6):\n        assert Till().open() == 7\n",
}

MANY_TESTS = """import unittest
from unittest.mock import Mock, patch

from shop.pay import Till, pay

DAY = Mock(return_value=3)


def new_till(rows=0):
    till = Till()
    till.rows = rows
    return till


def seven():
    return Mock(return_value=7)


class TestTill(unittest.TestCase):
    def setUp(self):
        self.till = new_till()

    def test_open(self):
        self.assertEqual(self.till.open(), 4)

    def test_open_replaced(self):
        self.till.open = Mock(return_value=7)
        self.assertEqual(self.till.open(), 7)  # first

    def test_open_again(self):
        self.assertEqual(new_till().open(), 4)

    def test_other(self):
        till = new_till()
        till.open = seven()
        self.assertEqual(till.open(), 7)  # second

    def test_after_the_other(self):
        self.assertEqual(new_till().open(), 4)

    @patch("shop.pay.Till.open", return_value=7)
    def test_of_the_class(self, opened):
        self.assertEqual(new_till().open(), 7)  # third

    def test_with_the_module(self):
        till = new_till(DAY())
        self.assertEqual(till.count(), 3)
"""

BUILDER = """from shop.pay import Till


class TillBuilder:
    def __init__(self, till=None):
        self.till = till

    def build(self):
        return self.till


def rows():
    found = Till().open()
    assert found
    return [1]


ROWS = rows()


def make_till():
    return TillBuilder().build()


def first_row():
    return ROWS[0]
"""
OF_A_BUILDER = """import unittest
from unittest.mock import Mock

import pytest

from shop.pay import Till
from tests.helpers import ROWS, first_row, make_till


class TestWithTill(unittest.TestCase):
    def setUp(self):
        self.till = Till()

    def test_made(self):
        till = make_till()
        box = Mock(return_value=till)
        self.assertIsNotNone(box())


class TestWithoutTill(unittest.TestCase):
    def test_made(self):
        till = make_till()
        box = Mock(return_value=till)
        self.assertIsNotNone(box())


@pytest.fixture
def two_rows():
    return list(ROWS)


def test_row():
    first_row()
    box = Mock(return_value=3)
    assert box() == 3


def test_rows(two_rows):
    first_row()
    box = Mock(return_value=3)
    assert box() == 3
"""


class StandInsTests(unittest.TestCase):
    def found(self, files):
        """The places of replaced-itself; the same with a walk that remembers nothing of the tests before."""
        with tempfile.TemporaryDirectory() as folder:
            for name, text in files.items():
                path = Path(folder, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            model = ProjectModel(folder, cache_dir=False)
            places = self.places(model, files)
            with mock.patch.object(stand_ins, "remembered", stand_ins.Remembered):
                self.assertEqual(self.places(model, files), places)
        return [line for _file, line, form in places if form == "replaced-itself"]

    def test_the_order_of_the_tests_changes_nothing(self):
        """A builder that keeps something under a name of the test, a module value that checks something when it is made."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "shop").mkdir()
            Path(folder, "tests").mkdir()
            for name, text in {**SHOP, "tests/__init__.py": "", "tests/helpers.py": BUILDER, "tests/test_shop.py": OF_A_BUILDER}.items():
                Path(folder, name).write_text(text, encoding="utf-8")
            model, plain, found = ProjectModel(folder, cache_dir=False), stand_ins.tests_opened, []
            for turn in (1, -1):
                stand_ins.remembered.cache_clear()
                with mock.patch.object(stand_ins, "tests_opened", lambda *args: list(plain(*args))[::turn]):
                    found.append(sorted((form, line) for form, line, _message, _fix in stand_ins.stand_ins_only(model, "tests/test_shop.py")))
            with mock.patch.object(stand_ins, "remembered", stand_ins.Remembered):
                found.append(sorted((form, line) for form, line, _message, _fix in stand_ins.stand_ins_only(model, "tests/test_shop.py")))
        self.assertTrue(found[0])
        self.assertEqual(found[1:], [found[0]] * 2)

    def test_the_line_of_a_function_given_to_patch(self):
        """Outside of the test the place stands where the function is given, inside of it on its own line."""
        answer = "def answer(order):\n    box = Mock(return_value=1)\n    assert box(order) == 1\n    return 7\n"
        head, use = "from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\n", "    with patch('shop.pay.pay', answer):\n        assert pay.pay(1) == 7\n"
        outside = head + answer + "\n\ndef test_open():\n" + use
        inside = head + "def test_open():\n" + "".join("    " + line + "\n" for line in answer.splitlines()) + use
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "shop").mkdir()
            for name, text in {**SHOP, "test_outside.py": outside, "test_inside.py": inside}.items():
                Path(folder, name).write_text(text, encoding="utf-8")
            model = ProjectModel(folder, cache_dir=False)
            for name, text, mark in (("test_outside.py", outside, "with patch"), ("test_inside.py", inside, "assert box")):
                with self.subTest(name):
                    self.assertEqual([line for _form, line, _message, _fix in stand_ins.stand_ins_only(model, name)], [text[:text.index(mark)].count("\n") + 1])

    def test_no_crash_hides_the_other_tests(self):
        """patch.multiple(target=...), and a class inside a class with the name of a method that keeps a function."""
        head = "from unittest.mock import DEFAULT, Mock, patch\n\nfrom shop.pay import Till, pay\n\n\nclass Hub:\n    class on_paid:\n        pass\n\n\n"
        last = "\n\ndef test_own():\n    box = Mock(return_value=3)\n    assert box() == 3\n"
        for name, code in {"by keyword": "def test_many():\n    with patch.multiple(target='shop.pay', pay=DEFAULT):\n        Till().open()\n",
                           "no target": "def test_many():\n    with patch.multiple(pay=DEFAULT):\n        Till().open()\n",
                           "a class for a method": "def test_many():\n    hub = Hub()\n    hub.on_paid(Mock())\n"}.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                Path(folder, "shop").mkdir()
                for file, text in {**SHOP, "test_shop.py": head + code + last}.items():
                    Path(folder, file).write_text(text, encoding="utf-8")
                found = [line for _form, line, _message, _fix in stand_ins.stand_ins_only(ProjectModel(folder, cache_dir=False), "test_shop.py")]
                self.assertEqual(found, [(head + code + last).count("\n")])

    def test_a_test_that_breaks_the_walk_takes_only_itself_away(self):
        own = "\n\ndef test_{0}():\n    box = Mock(return_value=3)\n    assert box() == 3\n"
        code = "from unittest.mock import Mock\n" + own.format("first") + own.format("broken") + own.format("last")
        plain = stand_ins.Walk.run

        def run(walk):
            if walk.test.name == "test_broken":
                raise IndexError("no such place")
            plain(walk)

        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "test_shop.py").write_text(code, encoding="utf-8")
            findings, model = FindingList(), ProjectModel(folder, cache_dir=False)
            with mock.patch.object(stand_ins, "project_model", lambda: model), mock.patch.object(stand_ins.Walk, "run", run), mock.patch.object(core, "silent_codes", set()), \
                    mock.patch.object(traceback, "print_exc") as told:
                run_isolated(stand_ins.check_stand_ins, ("test_shop.py", range(1, 100), findings), {})
        self.assertEqual([(finding[2], finding[3].split(" ")[0]) for finding in findings.findings], [(6, "TEST_PROVES_NOTHING"), (16, "TEST_PROVES_NOTHING"), (1, "CHECKS_SKIPPED")])
        self.assertIn("1 of the tests, the first is test_broken in line 9: IndexError: no such place", findings.findings[-1][4])
        told.assert_called_once()

    @staticmethod
    def places(model, files):
        return [(file, line, form) for file in sorted(files) if file.endswith(".py") and is_test_file(file) for form, line, _message, _fix in stand_ins.stand_ins_only(model, file)]

    def test_what_hides_the_call(self):
        for name, code in {**NAMED, **{name: HEAD + code for name, code in ROUNDABOUT.items()}}.items():
            with self.subTest(name):
                self.assertEqual(len(self.found({**SHOP, "tests/__init__.py": "", "tests/helpers.py": HELPERS, "tests/test_shop.py": code})), 1)

    def test_what_proves_something(self):
        for name, code in PASSED_OVER.items():
            with self.subTest(name):
                self.assertEqual(self.found({**SHOP, "tests/test_shop.py": code}), [])

    def test_what_the_walk_remembers(self):
        """The same setUp and the same helpers, with a mock and without one."""
        places = self.found({**SHOP, "tests/__init__.py": "", "tests/test_shop.py": MANY_TESTS})
        self.assertEqual(places, [MANY_TESTS[:MANY_TESTS.index(mark)].count("\n") + 1 for mark in ("  # first", "  # second", "  # third")])

    def test_only_the_tests_with_a_changed_line(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "shop").mkdir()
            for name, text in {**SHOP, "test_shop.py": MANY_TESTS}.items():
                Path(folder, name).write_text(text, encoding="utf-8")
            model, second = ProjectModel(folder, cache_dir=False), MANY_TESTS[:MANY_TESTS.index("  # second")].count("\n") + 1
            with mock.patch.object(stand_ins.Walk, "run", autospec=True, side_effect=stand_ins.Walk.run) as run:
                found = [line for _form, line, _message, _fix in stand_ins.stand_ins_only(model, "test_shop.py", {second - 1})]
        self.assertEqual((found, run.call_count), ([second], 1))

    def test_remembered_on_every_form(self):
        module, seen = load_forms_module("test_proves_nothing"), 0
        for index, form in enumerate(module.FORMS):
            if not form.rule_id.endswith(("/replaced-itself", "/own-stand-in")):
                continue
            existing, branch, _whole = form_layout("test_proves_nothing", module, index, form)
            with self.subTest(form.rule_id + " " + str(index)):
                seen += len(self.found({name: strip_markers(text)[0] for name, text in [*existing, *branch] if text is not None}))
        self.assertGreaterEqual(seen, 7)

    def test_nothing_is_read_while_both_are_off(self):
        off = {"TEST_PROVES_NOTHING/own-stand-in", "TEST_PROVES_NOTHING/replaced-itself"}
        with mock.patch.object(core, "silent_codes", off), mock.patch.object(stand_ins, "project_model") as model:
            stand_ins.check_stand_ins("tests/test_shop.py", {1}, None)
        model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
