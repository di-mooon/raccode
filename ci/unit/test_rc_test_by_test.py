"""TEST_PROVES_NOTHING: a test that breaks a finder takes only itself away, whichever finder it is."""
import sys
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest import mock

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode import core  # noqa: E402
from raccode.core import FindingList  # noqa: E402
from raccode.model.api import ProjectModel  # noqa: E402
from raccode.rules import empty_tests, idle_tests, stand_ins  # noqa: E402
from raccode.run import run_isolated  # noqa: E402

HEAD = "import shop\nfrom unittest.mock import Mock\n\n\n"
# the function that looks at one test: (its module, the check, a test it finds)
OF_ONE_TEST = {
    "halves_known": (empty_tests, empty_tests.check_empty_tests, "    a, b = shop.pay()\n    assert a\n    assert a or b\n"),
    "statuses_that_say_nothing": (empty_tests, empty_tests.check_empty_tests, "    answer = shop.pay()\n    assert answer.status_code in (200, 500)\n"),
    "source_looked_through": (empty_tests, empty_tests.check_empty_tests, "    text = open('shop.py').read()\n    assert 'def pay' in text\n"),
    "messages_for_values": (idle_tests, idle_tests.check_idle_tests, "    shop.assertTrue(shop.pay(), 200)\n"),
    "conditions_that_hold": (idle_tests, idle_tests.check_idle_tests, "    assert len(shop.pay()) >= 0\n"),
    "checks_under_one_condition": (idle_tests, idle_tests.check_idle_tests, "    answer = shop.pay()\n    if answer.status_code == 200:\n        assert answer.text == 'paid'\n"),
    "checks_nothing": (idle_tests, idle_tests.check_idle_tests, "    pass\n"),
    "places_in": (stand_ins, stand_ins.check_stand_ins, "    box = Mock(return_value=3)\n    assert box() == 3\n"),
}


def reported(name, lines=range(1, 1000), error=IndexError("no such place"), body=None):
    """The report of a file with three equal tests, the second breaks the function: [(which test, the code)], the findings, the first lines of the tests."""
    module, check, found_body = OF_ONE_TEST[name]
    plain, code = getattr(module, name), HEAD + "\n\n".join("def test_{}():\n{}".format(one, body or found_body) for one in ("first", "second", "third"))
    starts = [number for number, line in enumerate(code.split("\n"), 1) if line.startswith("def ")]

    def broken(model, file_path, test, *more):
        if test.name == "test_second":
            raise error
        return plain(model, file_path, test, *more)

    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "shop.py").write_text("def pay():\n    return []\n", encoding="utf-8")
        Path(folder, "test_shop.py").write_text(code, encoding="utf-8")
        findings, model = FindingList(), ProjectModel(folder, cache_dir=False)
        with mock.patch.object(empty_tests, "project_model", lambda: model), mock.patch.object(stand_ins, "project_model", lambda: model), mock.patch.object(core, "silent_codes", set()), \
                mock.patch.object(module, name, broken), mock.patch.object(traceback, "print_exc") as told:
            run_isolated(check, ("test_shop.py", lines, findings), {})
    if isinstance(error, RecursionError):
        told.assert_not_called()
    return [(sum(start <= finding[2] for start in starts), finding[3].split(" ")[0]) for finding in findings.findings], findings.findings, starts


class TestByTestTest(unittest.TestCase):
    def test_the_other_tests_are_looked_at(self):
        for name in OF_ONE_TEST:
            with self.subTest(name):
                places, findings, starts = reported(name)
                self.assertEqual(places, [(1, "TEST_PROVES_NOTHING"), (3, "TEST_PROVES_NOTHING"), (0, "CHECKS_SKIPPED")])
                self.assertIn("1 of the tests, the first is test_second in line {}: IndexError: no such place".format(starts[1]), findings[-1][4])

    def test_only_a_test_with_a_changed_line_is_missed(self):
        for name, (_module, _check, body) in OF_ONE_TEST.items():
            with self.subTest(name):
                self.assertEqual(reported(name, range(1, 6 + body.count("\n")))[0], [(1, "TEST_PROVES_NOTHING")])

    def test_the_first_one_named_has_a_changed_line(self):
        first = [(mock.Mock(lineno=5, end_lineno=9), IndexError("a")), (mock.Mock(lineno=20, end_lineno=22), IndexError("b"))]
        for one, name in zip(first, ("test_old", "test_new")):
            one[0].name = name
        with self.assertRaisesRegex(empty_tests.TestsNotFollowed, "^1 of the tests, the first is test_new in line 20: IndexError: b$"):
            with mock.patch.object(empty_tests, "project_model"):
                empty_tests.add_places([mock.Mock(side_effect=empty_tests.TestsNotFollowed(first))], "test_shop.py", {21}, None)

    def test_a_mistake_is_named_before_a_deep_expression(self):
        tests = [mock.Mock(lineno=line, end_lineno=line + 2) for line in (5, 20)]
        tests[0].name, tests[1].name = "test_deep", "test_wrong"
        deep, wrong = (tests[0], RecursionError("maximum")), (tests[1], ValueError("b"))
        for finders in ([[deep, wrong]], [[deep], [wrong]], [[wrong], [deep]]):
            with self.subTest(len(finders)), mock.patch.object(empty_tests, "project_model"):
                with self.assertRaisesRegex(empty_tests.TestsNotFollowed, "^2 of the tests, the first is test_wrong in line 20: ValueError: b$") as raised:
                    empty_tests.add_places([mock.Mock(side_effect=empty_tests.TestsNotFollowed(one)) for one in finders], "test_shop.py", range(1, 100), None)
                self.assertIs(raised.exception.__cause__, wrong[1])

    def test_a_mistake_is_not_lost_behind_a_deep_expression(self):
        test = mock.Mock(lineno=5, end_lineno=7)
        test.name = "test_one"
        deep, wrong = RecursionError("maximum"), ValueError("b")
        named = "^1 of the tests, the first is test_one in line 5: ValueError: b$"
        for errors, text in (([empty_tests.TestsNotFollowed([(test, deep)]), empty_tests.TestsNotFollowed([(test, wrong)])], named),
                             ([deep, empty_tests.TestsNotFollowed([(test, wrong)])], named), ([deep, wrong], "^b$"), ([empty_tests.TestsNotFollowed([(test, deep)]), wrong], "^b$")):
            with self.subTest(errors), mock.patch.object(empty_tests, "project_model"), self.assertRaisesRegex(Exception, text):
                empty_tests.add_places([mock.Mock(side_effect=error) for error in errors], "test_shop.py", range(1, 100), None)

    def test_a_deep_expression_is_said_without_a_traceback(self):
        places, findings, _starts = reported("checks_nothing", error=RecursionError("maximum recursion depth exceeded"))
        self.assertEqual(places, [(1, "TEST_PROVES_NOTHING"), (3, "TEST_PROVES_NOTHING"), (0, "CHECKS_SKIPPED")])
        self.assertIn("did not finish on this file: 1 of the tests, the first is test_second in line 9: an expression is nested too deep to walk", findings[-1][4])

    def test_the_next_finder_still_runs(self):
        """Two finders break on the whole file, the third finds its places."""
        with mock.patch.object(idle_tests, "tests_opened", mock.Mock(side_effect=IndexError("no such file"))):
            places, findings, _starts = reported("checks_nothing", body="    pass  # assertTrue(  >= 0\n")
        self.assertEqual(places, [(1, "TEST_PROVES_NOTHING"), (3, "TEST_PROVES_NOTHING"), (0, "CHECKS_SKIPPED")])
        self.assertIn("IndexError: no such file", findings[-1][4])

    def test_missing_memory_is_not_an_error_of_the_test(self):
        for name in OF_ONE_TEST:
            with self.subTest(name), mock.patch("raccode.run.tell_short_memory") as told:
                self.assertNotIn("CHECKS_SKIPPED", [code for _place, code in reported(name, error=MemoryError())[0]])
                told.assert_called_once()


if __name__ == "__main__":
    unittest.main()
