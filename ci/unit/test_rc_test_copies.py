"""Unit tests of clones/test_copies.py: a test of the branch that repeats a test of the project (DUPLICATE_TEST)."""
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from load_modules import REPO

SOURCES = str(REPO / "src")
sys.path.insert(0, SOURCES)
from raccode.clones import test_copies  # noqa: E402

HELPER = '''
    def {0}(user):
        order = make(user, 10, "x")
        order.pay(user.card, amount=order.total)
        order.refresh()
        order.check(user, order.total, order.card)
        return order
'''
OLD = '''
    import pytest

    from shop.orders import make, total


    @pytest.fixture
    def user():
        return make("ann")


    def test_empty(user):
        """Nothing was bought."""
        rows = []
        result = total(user, rows)
        assert result == 0
        assert total(user, None) == 0
'''
MORE = "".join("        assert total(None, {0}) == {0}\n".format(number) for number in (7, 8, 9))   # a shorter test is no repeat for another folder
IMPORTS = "\n    from shop.orders import make, total\n\n\n"


class Branch(unittest.TestCase):
    def start(self):
        """A new empty project: nothing of the one before may be in its base."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.git("init", "-q", "-b", "main")

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", *arguments], check=True, capture_output=True, cwd=self.folder)

    def write(self, files):
        for path, source in files.items():
            (self.folder / path).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / path).write_text(textwrap.dedent(source), encoding="utf-8")

    def told(self, before, after, gone=()):
        """[(file, sub-rule)] of the branch that writes after over before."""
        self.start()
        self.write({"shop/orders.py": "def total(user, rows):\n    return 0\n", **before})
        self.git("add", "-A")
        self.git("commit", "-qm", "a")
        self.git("checkout", "-q", "-B", "work")
        for path in gone:
            (self.folder / path).unlink()
        self.write(after)
        finished = subprocess.run(
            [sys.executable, "-m", "raccode", "--base", "main", "--no-django", "--only", "DUPLICATE_TEST"], cwd=self.folder,
            capture_output=True, text=True, encoding="utf-8", env=dict(os.environ, PYTHONPATH=SOURCES, PYTHONUTF8="1"))
        self.report = finished.stdout
        self.assertIn("Review checks:", finished.stdout, finished.stderr)
        return [(line.split(":")[0].strip(), line.rpartition("Rule: DUPLICATE_TEST/")[2].strip(". \n"))
                for line in finished.stdout.splitlines() if "[DUPLICATE_TEST]" in line]


class Repeats(Branch):
    def test_the_same_work_written_another_way(self):
        new = IMPORTS + '''
    def test_no_rows(user):
        assert total(user, None) == 0
        assert total(user, []) == 0
'''
        self.assertEqual(self.told({"tests/conftest.py": OLD.partition("    def test_empty")[0], "tests/test_old.py": IMPORTS + "    def test_empty" + OLD.partition("    def test_empty")[2]},
                                   {"tests/test_new.py": new}), [("tests/test_new.py", "test-repeat")])
        self.assertIn("test_no_rows repeats the test test_empty (tests/test_old.py:", self.report)
        self.assertIn("delete test_no_rows", self.report)

    def test_an_excluded_folder_is_not_compared(self):
        files = {".tools/test_old.py": OLD}, {"tests/test_new.py": OLD.replace("test_empty", "test_no_rows")}
        self.assertEqual(self.told(*files), [("tests/test_new.py", "test-repeat")])
        files[0]["raccode.toml"] = "exclude = ['.tools/']\n"
        self.assertEqual(self.told(*files), [])

    def test_what_is_no_repeat(self):
        repeated = OLD.replace("test_empty", "test_no_rows")
        for name, text in (("another value", repeated.replace("== 0", "== 1")), ("one assert less", repeated.replace("assert total(user, None) == 0", "")),
                           ("another fixture of that name", repeated.replace('"ann"', '"bob"')),
                           ("another import of that name", repeated.replace("shop.orders", "shop.bills")),
                           ("other rows", repeated.replace("def test_no", '@pytest.mark.parametrize("day", [1])\n    def test_no'))):
            with self.subTest(name):
                self.assertEqual(self.told({"tests/test_old.py": OLD}, {"tests/test_new.py": text}), [])

    def test_rows_of_one_name_and_tests_of_two_functions(self):
        rows = "\n    import pytest\n" + IMPORTS + "    CASES = [{0}]\n\n\n    @pytest.mark.parametrize('rows', CASES)\n    def test_{1}(rows):\n        assert total(None, rows) == 0\n"
        self.assertEqual(self.told({"tests/test_old.py": rows.format("1", "a")}, {"tests/test_new.py": rows.format("2", "b")}), [])
        self.assertEqual(self.told({"tests/test_old.py": rows.format("1", "a")}, {"tests/test_new.py": rows.format("1", "b")}), [("tests/test_new.py", "test-repeat")])
        both = IMPORTS + "    def test_{0}():\n        assert total(make('x')) == 1\n"
        self.assertEqual(self.told({"tests/test_old.py": both.format("make")}, {"tests/test_new.py": both.format("total")}), [])

    def test_a_hint_of_a_function_inside_is_a_difference(self):
        text = IMPORTS + "    def test_{0}():\n        @total\n        def price(day){1}:\n            return day\n\n        assert price(1) == 1\n"
        self.assertEqual(self.told({"tests/test_old.py": text.format("x", "")}, {"tests/test_new.py": text.format("y", " -> int")}), [])

    def test_a_copied_file_is_one_finding(self):
        many = OLD + "".join("\n\n    def test_{0}(user):\n        assert total(user, {0!r}) == 0\n".format(name) for name in ("one", "two", "six"))
        self.assertEqual(self.told({"tests/test_old.py": many}, {"tests/test_new.py": many}), [("tests/test_new.py", "test-repeat")])
        self.assertIn("4 tests repeat tests of tests/test_old.py", self.report)


class TooMuch(unittest.TestCase):
    def test_what_is_not_read_is_told(self):
        with mock.patch.object(test_copies, "MAXIMUM_TEXT", 30):
            project = test_copies.Project({"a.py": "def test_a(): pass", "b.py": "def test_b(): pass"}.get, lambda path: "")
            self.assertIsNotNone(project.module("a.py"))
            self.assertIsNone(project.module("b.py"))
        self.assertEqual(project.left_out, ["b.py"])


class Helpers(Branch):
    TEST = "\n\n    def test_{0}(user):\n        assert {0}(user).total == {1}\n"

    def test_a_helper_of_another_file(self):
        self.assertEqual(self.told({"tests/test_old.py": IMPORTS + HELPER.format("paid") + self.TEST.format("paid", 1)},
                                   {"tests/test_new.py": IMPORTS + HELPER.format("bought") + self.TEST.format("bought", 2)}),
                         [("tests/test_new.py", "test-helper")])
        self.assertIn("move it to a module of test helpers", self.report)

    def test_helpers_that_are_called_another_way(self):
        """Another default value or another order of parameters: an import instead of the copy would change the tests."""
        old = HELPER.format("paid").replace("(user)", "(user, card=None)")
        for new, differs in ((old, False), (old.replace("card=None", "card=1"), True), (old.replace("(user, card=None)", "(card, user)"), True)):
            with self.subTest(new[:40]):
                self.assertEqual(self.told({"tests/test_old.py": IMPORTS + old.replace("(user, card=None)", "(user, card)") + self.TEST.format("paid", 1) if "(card, user)" in new else IMPORTS + old + self.TEST.format("paid", 1)},
                                           {"tests/test_new.py": IMPORTS + new + self.TEST.format("paid", 2)}), [("tests/test_new.py", "test-helper")])
                self.assertEqual(", the parameters differ" in self.report, differs)

    def test_helpers_of_one_file_are_one_finding(self):
        helpers = HELPER.format("paid") + HELPER.format("refunded").replace("order.pay(", "order.refund(").replace("make(", "total(")
        third = {"tests/test_third.py": IMPORTS + HELPER.format("bought") + self.TEST.format("bought", 3)}
        self.assertEqual(self.told({"tests/test_old.py": IMPORTS + helpers + self.TEST.format("paid", 1), **third}, {"tests/test_new.py": IMPORTS + helpers + self.TEST.format("paid", 2)}),
                         [("tests/test_new.py", "test-helper")])
        self.assertIn("2 test helpers and fixtures are the same code as in tests/test_old.py: paid:6 = paid:", self.report)
        self.assertRegex(self.report, r"= paid:\d+ = bought \(tests/test_third.py:\d+\), refunded:\d+ = refunded:\d+")
        self.assertIn("move them to a module of test helpers", self.report)
        self.assertNotIn("the parameters differ", self.report)

    def test_the_advice_for_several_fixtures(self):
        text = "\n    import pytest\n" + IMPORTS + "".join("    @pytest.fixture\n    def {0}(user):\n        order = make(user, total={1}, days=[1, 2, 3])\n        order.pay(day={1}, by=user.name)\n        order.close(user.name, day=[4, 5])\n        return order\n\n\n".format(
            name, number) for number, name in enumerate(("one", "two"))) + "    def test_all(one, two):\n        assert one != two != {0}\n"
        shared = "import pytest\n" + "".join("\n\n@pytest.fixture\ndef {}(user):\n    return user\n".format(name) for name in ("one", "two"))
        for conftest, advice in ((shared, "Fix: move each body to a function"), ("", "Fix: move them to a conftest.py above both files")):
            with self.subTest(advice):
                self.assertEqual(self.told({"tests/conftest.py": conftest, "tests/test_old.py": text.format(1)}, {"tests/test_new.py": text.format(2)}), [("tests/test_new.py", "test-helper")])
                self.assertIn(advice, self.report)

    def test_a_comment_at_one_helper_is_not_for_the_others(self):
        text = IMPORTS + "".join("    def {0}(user):{2}\n        order = make(user, total={1}, days=[1, 2, 3])\n        order.pay(day={1}, by=user.name)\n        order.close(user.name, day=[4, 5])\n        return order\n\n\n".format(
            name, number, "  # noqa: DUPLICATE_TEST" if number == 1 else "{0}") for number, name in enumerate(("one", "two", "six"), 1)) + "    def test_all():\n        assert one(1) != two(1) != six({1})\n"
        self.assertIn(("tests/test_new.py", "test-helper"), self.told({"tests/test_old.py": text.format("", 1)}, {"tests/test_new.py": text.format("", 2)}))
        self.assertIn("2 test helpers and fixtures are the same code", self.report)
        self.assertIn("allowed by a comment", self.report)

    def test_the_line_of_several_helpers_names_other_parameters(self):
        helpers = HELPER.format("paid").replace("(user)", "(user, card=None)") + HELPER.format("refunded").replace("order.pay(", "order.refund(").replace("make(", "total(")
        self.assertEqual(self.told({"tests/test_old.py": IMPORTS + helpers + self.TEST.format("paid", 1)}, {"tests/test_new.py": IMPORTS + helpers.replace("card=None", "card=1") + self.TEST.format("paid", 2)}),
                         [("tests/test_new.py", "test-helper")])
        self.assertRegex(self.report, r"paid:\d+ = paid:\d+ \(the parameters differ\), refunded:\d+ = refunded:\d+\.")
        self.assertIn("give each the parameters both need", self.report)

    def test_two_fixtures_of_one_file_are_two_objects(self):
        fixture = "\n\n    @pytest.fixture" + HELPER
        text = "\n    import pytest\n" + IMPORTS + "{}" + self.TEST.format("paid", 1)
        self.assertEqual(self.told({"tests/test_old.py": text.format(fixture.format("first"))},
                                   {"tests/test_old.py": text.format(fixture.format("first") + fixture.format("second"))}), [])

    def test_a_short_method_of_two_classes_needs_no_base_class(self):
        for lines, others, told in ((7, 1, []), (8, 1, [("tests/test_new.py", "test-helper")]), (7, 2, [("tests/test_new.py", "test-helper")])):
            with self.subTest(lines=lines, others=others):
                text = IMPORTS + "    class {0}:\n        def pay(self, user):\n" + "".join("            self.rows.append(total(user, {0}))\n".format(number) for number in range(lines)) \
                    + "\n\n    def test_{0}():\n        assert {0}().rows == []\n"
                old = {"tests/test_old{}.py".format(number): text.replace("{0}", "Old{}".format(number)) for number in range(others)}
                self.assertEqual(self.told(old, {"tests/test_new.py": text.replace("{0}", "New")}), told)

    def test_a_short_method_without_self_needs_no_class(self):
        text = IMPORTS + "    class {0}:\n        @staticmethod\n        def pay(user):\n            order = make(user, total=10, days=[1, 2, 3])\n            order.pay(day=3, by=user.name)\n            order.close(user.name, day=[4, 5])\n            return order\n\n\n    def test_{0}():\n        assert {0}().rows == []\n"
        self.assertEqual(self.told({"tests/test_old.py": text.format("Old")}, {"tests/test_new.py": text.format("New")}), [("tests/test_new.py", "test-helper")])

    def test_a_method_that_repeats_a_function_of_the_module(self):
        body = "{0}order = make(user, total=10, days=[1, 2, 3])\n{0}order.pay(day=3, by=user.name)\n{0}order.close(user.name, day=[4, 5])\n{0}order.save(self)\n"
        old = IMPORTS + "    def pay(self, user):\n" + body.format(" " * 8) + "\n\n    def test_old():\n        assert pay(1, 2) == 1\n"
        new = IMPORTS + "    class Shop:\n        def pay(self, user):\n" + body.format(" " * 12) + "\n\n    def test_new():\n        assert Shop().pay(2) == 2\n"
        self.assertEqual(self.told({"tests/test_old.py": old}, {"tests/test_new.py": new}), [("tests/test_new.py", "test-helper")])

    def test_short_methods_that_are_worth_a_base_class(self):
        """Three methods of the same classes or a common ancestor of the project: the class is copied, there is a place for the methods."""
        method = "        def pay{0}(self, user):\n" + "".join("            self.rows{{0}}.append(total(user, {0}))\n".format(number) for number in range(6)) + "\n"
        for base, imported, methods, told in (("TestCase", "from unittest import TestCase", 2, 0), ("TestCase", "from unittest import TestCase", 3, 1), ("unittest.TestCase", "import unittest", 1, 0),
                                              ("APITestCase", "from rest_framework.test import APITestCase", 1, 0), ("BaseTestCase", "from shop.testing import BaseTestCase", 1, 1), ("APITestCase", "from shop.testing import APITestCase", 1, 1)):
            with self.subTest(base=base, methods=methods):
                text = "\n    " + imported + IMPORTS + "    class {{0}}({}):\n".format(base) + "".join(method.format(number) for number in range(methods)) + "        def test_{0}(self):\n            self.assertEqual(self.rows, '{0}')\n"
                self.assertEqual(len(self.told({"tests/test_old.py": text.format("Old")}, {"tests/test_new.py": text.format("New")})), told)

    def test_a_copied_class_of_small_methods_is_told(self):
        """The other methods of the class are too small for a finding of their own, but together it is a copied class."""
        text = IMPORTS + "    class Listener:\n{0}        def __init__(self, signal):\n            self.signal = signal\n            self.sent = []\n            self.name = str(id(self))\n" \
            "            signal.connect(self.receive, weak=False, name=self.name, kinds=[1, 2, 3])\n\n        def receive(self, **fields):\n            self.sent.append(fields)\n\n" \
            "        def close(self):\n            self.signal.{1}(name=self.name)\n\n\n    def test_{2}():\n        assert Listener(total).sent == {2}\n"
        for end, told in (("disconnect", [("tests/test_new.py", "test-helper")]), ("forget", [])):
            with self.subTest(end):
                old, new = text.format("        \"\"\"What a signal sent.\"\"\"\n", "disconnect", 1), text.format("", end, 2)
                self.assertEqual(self.told({"tests/test_old.py": old}, {"tests/test_new.py": new}), told)

    def test_a_fixture_each_file_has_its_own_of(self):
        text = "\n    import pytest\n" + IMPORTS + "    @pytest.fixture\n    def paid(user):\n        order = make(user, total=10, days=[1, 2])\n        order.pay({0})\n" \
            "        order.close(user.name, day=[3, 4, 5, 6, 7])\n        return order\n\n\n    def test_paid(paid):\n        assert paid.total == {0}\n"
        for files, more, is_told in ((19, "", True), (20, "", False), (20, "        order.save()\n", True)):
            with self.subTest(files=files, more=more):   # two of them are the pair itself
                here = text.replace("        return order\n", more + "        return order\n")
                old = {"tests/test_{}.py".format(number): here.format(number) for number in range(files - 1)}
                self.assertEqual(self.told(old, {"tests/test_new.py": here.format(0).replace("paid.total", "paid.number")}), [("tests/test_new.py", "test-helper")] * is_told)

    def test_a_fixture_that_would_hide_one_of_conftest(self):
        """The copy stays a copy, the advice changes: in a shared conftest.py it would replace a foreign fixture, and under a new name other fixtures would not take it."""
        text = "\n    import pytest\n" + IMPORTS + "    @pytest.fixture" + HELPER.strip("\n").join("\n\n") + self.TEST.format("paid", 1)
        shared = "import pytest\n\n\n@pytest.fixture{}\ndef {}(user):\n    return user\n"
        for name, conftest, source, stays in (("above both", "tests/conftest.py", shared.format("", "paid"), True), ("in the root", "conftest.py", shared.format("", "paid"), True),
                                              ("above the old file only", "tests/a/conftest.py", shared.format("", "paid"), True),
                                              ("under a given name", "tests/conftest.py", shared.format("(name='paid')", "make_paid"), True),
                                              ("another name", "tests/conftest.py", shared.format("", "other"), False), ("no fixture", "tests/conftest.py", "def paid(user):\n    return user\n", False)):
            with self.subTest(name):
                self.assertEqual(self.told({conftest: source, "tests/a/test_old.py": text.format("paid")}, {"tests/b/test_new.py": text.format("paid").replace("total == 1", "number == 1")}),
                                 [("tests/b/test_new.py", "test-helper")])
                self.assertEqual("the fixtures stay" in self.report, stays)
                self.assertEqual("move it to a conftest.py above both files" in self.report, not stays)


if __name__ == "__main__":
    unittest.main()
