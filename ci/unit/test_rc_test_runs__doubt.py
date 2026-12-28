"""`raccode tests`: what the report must not claim: a test was silent or checks another case."""
import unittest

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, ROWS_ON, found, project, require_pytest, run_tests_command

setUpModule = require_pytest


class SilentTestsTest(unittest.TestCase):
    """The test said nothing: "no test runs it" cannot be claimed about its function."""

    def test_skipped_and_other_process(self):
        code_text = "def one(x):\n    return x + 1\n\n\ndef two(x):\n    return x + 2\n"
        tests = ("import subprocess\nimport sys\nimport pytest\nfrom shop import work\n\n\n@pytest.mark.skip\ndef test_one():\n    assert work.one(1) == 2\n\n\n"
                 "def test_two():\n    assert subprocess.check_output([sys.executable, '-c', 'from shop import work; print(work.two(1))'])\n")
        with project(BASE, {"shop/work.py": code_text, "shop/other.py": "def three(x):\n    return x + 3\n", "tests/test_work.py": tests}):
            _code, answer = run_tests_command()
        self.assertEqual([message.split(".")[0] for _file, _line, message in found(answer, "CHANGE_NOT_RUN")], ["no test runs three()"])

    def test_one_missing_test_is_one_finding(self):
        code_text = "def read(user, row):\n    if not row or not user.may_read:\n        return None\n    return row.text\n"
        tests = ("import types\nfrom shop.read import read\n\n\ndef test_read():\n    assert read(types.SimpleNamespace(may_read=True), types.SimpleNamespace(text='a')) == 'a'\n")
        with project(BASE, {"shop/read.py": code_text, "tests/test_read.py": tests}):
            _code, answer = run_tests_command()
        self.assertEqual([(finding["code"], finding["line"]) for finding in answer["findings"]], [("CHANGE_NOT_RUN", 3)])
        self.assertIn("no test runs the lines under this condition: ask again when one does", [gap["why"] for gap in answer["not_measured"]])

    def test_a_limit_above_another_condition_is_told(self):
        code_text = ("def grade(p, vip):\n    if p >= 40:\n        if vip:\n            return 1\n        return 2\n    elif p >= 20:\n        return 3\n    else:\n        return 4\n")
        tests = "from shop.grade import grade\n\n\ndef test_grade():\n    assert grade(50, False) == 2\n    assert grade(30, False) == 3\n"
        with project(BASE, {"shop/grade.py": code_text, "tests/test_grade.py": tests}):
            _code, answer = run_tests_command()
        self.assertEqual([line for _file, line, _message in found(answer, "CHANGE_NOT_CAUGHT")], [2])
        self.assertTrue(any("p >= 20" in gap["what"] for gap in answer["not_measured"]))

    def test_all_skipped_is_not_measured(self):
        with project({}, {"a.py": "def f():\n    return 1\n", "tests/test_a.py": "import pytest\n\n\n@pytest.mark.skip\ndef test_a():\n    pass\n"}):
            code, answer = run_tests_command()
        self.assertEqual((code, answer["measured"]), (4, False))


class AnotherCaseTest(unittest.TestCase):
    """One path through the code, but different cases: such rows are not called the same."""

    def test_word_of_a_table_and_a_limit(self):
        code_text = ("LIMIT = 100\nRIGHTS = {'admin': 5, 'guest': 1}\nCOLORS = {'gold': 100, 'silver': 90}\n\n\ndef score(role, bonus):\n    rate = RIGHTS[role] * 10\n    return rate + bonus\n\n\n"
                     "def color(name, more):\n    rate = COLORS[name] * 2\n    return rate - more\n\n\ndef in_range(value):\n    return 2 <= value <= 100\n\n\ndef cap(amount):\n    return min(amount, LIMIT)\n")
        more = ("import pytest\nfrom shop.rights import cap, color, in_range\n\n\n@pytest.mark.parametrize('name, wanted', [('gold', 193), ('silver', 173)])\ndef test_color(name, wanted):\n"
                "    assert color(name, 7) == wanted\n\n\n@pytest.mark.parametrize('value', [50, 100])\ndef test_in_range(value):\n    assert in_range(value)\n\n\n"
                "@pytest.mark.parametrize('amount, wanted', [(50, 50), (500, 100)])\ndef test_cap(amount, wanted):\n    assert cap(amount) == wanted\n")
        with project({**BASE, **ROWS_ON}, {"shop/rights.py": code_text, "tests/test_more.py": more}):
            code, answer = run_tests_command()
        self.assertEqual((code, found(answer, "SAME_PATH_ROWS")), (0, []))


if __name__ == "__main__":
    unittest.main()
