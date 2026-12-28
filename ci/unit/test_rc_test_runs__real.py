"""`raccode tests` on small projects: pytest, unittest, Django with sqlite. Every test really starts pytest."""
import unittest
from unittest import mock

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, PRICE, PYTHON, ROWS_ON, TESTS, found, project, require_pytest, run_tests_command

from raccode.test_runs import project as checked

setUpModule = require_pytest


class PytestProjectTest(unittest.TestCase):
    def test_the_four_answers(self):
        with project(BASE, {"shop/price.py": PRICE, "tests/test_price.py": TESTS}) as folder:
            before = {path: path.stat().st_mtime_ns for path in folder.rglob("*") if ".git" not in path.parts}
            code, answer = run_tests_command()
            self.assertEqual({path: path.stat().st_mtime_ns for path in folder.rglob("*") if ".git" not in path.parts}, before)
        self.assertEqual((code, [gap["what"].partition("discount() ")[2] for gap in answer["not_measured"]]), (0, ["`percent > 50` is turned into `percent >= 50`"]))
        self.assertEqual([line for _file, line, _message in found(answer, "CHANGE_NOT_RUN")], [7, 17])
        caught = [message for _file, _line, message in found(answer, "CHANGE_NOT_CAUGHT")]
        self.assertTrue(any(message.startswith("label()") for message in caught))
        self.assertTrue(any("`amount > 100`" in message for message in caught))
        self.assertFalse(any(message.startswith("total()") for message in caught))
        self.assertEqual(found(answer, "SAME_PATH_ROWS"), [])

    def test_rows_of_one_case(self):
        files = {**BASE, "shop/price.py": PRICE, "tests/test_price.py": TESTS}
        with project({**files, **ROWS_ON}, {}):
            code, answer = run_tests_command("tests/test_price.py::test_rows")
        rows = found(answer, "SAME_PATH_ROWS")
        self.assertEqual((code, len(rows)), (0, 1))
        self.assertIn("[300-270], [500-450] run", rows[0][2])
        with project(files, {}):
            code, answer = run_tests_command("tests/test_price.py::test_rows")
        self.assertEqual((code, answer["measured"]), (4, False))
        self.assertIn("SAME_PATH_ROWS is off by default", answer["not_measured"][0]["why"])

    def test_a_comment_allows_the_place(self):
        code_text = PRICE.replace("def label(amount):", "def label(amount):  # noqa: RVC162 a text for people")
        with project(BASE, {"shop/price.py": code_text, "tests/test_price.py": TESTS}):
            _code, answer = run_tests_command()
        self.assertFalse(any(message.startswith("label()") for _file, _line, message in found(answer, "CHANGE_NOT_CAUGHT")))
        self.assertGreaterEqual(answer["allowed"], 1)

    def test_only_files_that_pytest_would_take(self):
        helper = "def test_of(value):\n    return value\n"
        for ini, taken in (("", ["tests/test_price.py"]), ("[pytest]\npython_files = check_*.py\n    test_*.py\n", ["tests/check_a.py", "tests/test_price.py"])):
            with self.subTest(ini), project({**BASE, "tests/helpers.py": helper, "tests/check_a.py": helper, "pytest.ini": ini}, {}):
                with mock.patch.object(checked, "project_python", lambda: PYTHON):
                    self.assertEqual(checked.Project().test_files, taken)

    def test_the_names_pytest_takes_may_have_a_folder(self):
        for mask, taken in (("tests/test_*.py", ["back/tests/test_price.py"]), ("unit/test_*.py", [])):
            files = {"back/pytest.ini": "[pytest]\npython_files = {}\n".format(mask), "back/tests/test_price.py": "def test_of():\n    pass\n"}
            with self.subTest(mask), project(files, {}), mock.patch.object(checked, "project_python", lambda: PYTHON):
                self.assertEqual(checked.Project().test_files, taken)

    def test_tests_excluded_from_the_checks_still_run(self):
        settings = {"raccode.toml": 'exclude = ["tests/"]\n'}
        with project({**BASE, **settings}, {"shop/price.py": PRICE, "tests/test_price.py": TESTS}):
            code, answer = run_tests_command()
        self.assertEqual((code, answer["measured"]), (0, True))
        self.assertEqual([line for _file, line, _message in found(answer, "CHANGE_NOT_RUN")], [7, 17])

    def test_no_test_file_says_why(self):
        code, test = {"shop/__init__.py": "", "shop/price.py": "def total(items):\n    return sum(items)\n"}, "def test_of():\n    pass\n"
        ini = "[pytest]\npython_files = check_*.py\n"
        for name, files, words in (
            ("usual names", {"tests/price_tests.py": test}, "pytest without python_files in its settings takes only files named test*.py, *_test.py: tests/price_tests.py"),
            ("names of the project", {"tests/test_price.py": test, "pytest.ini": ini}, "python_files in pytest.ini takes only files named check_*.py: tests/test_price.py"),
            ("ignored", {"tests/test_price.py": test, ".gitignore": "tests/\n"}, "git ignores them (.gitignore): tests/test_price.py"),
            ("a build folder", {"env/tests/test_price.py": test}, "not looked at, a dependency or build folder (env/): env/tests/test_price.py"),
            ("helpers only", {"tests/helpers.py": "ROWS = 3\n"}, "no test in them (def test..., class ...Test): tests/helpers.py"),
            ("nothing", {}, "git lists no file here that looks like one"),
        ):
            with self.subTest(name), project({**code, **files}, {"shop/price.py": PRICE}):
                exit_code, answer = run_tests_command()
                self.assertEqual((exit_code, answer["measured"]), (4, False))
                self.assertEqual(answer["not_measured"][0]["why"], "no Python test file that pytest could run was found. " + words)

    def test_a_failing_test_is_no_judge(self):
        tests = TESTS + "\n\ndef test_broken():\n    assert label(5) == 'no'\n"
        with project(BASE, {"shop/price.py": PRICE, "tests/test_price.py": tests}):
            code, answer = run_tests_command()
        self.assertEqual((code, answer["failing_tests"]), (0, ["tests/test_price.py::test_broken"]))
        self.assertFalse(any(message.startswith("label()") for _file, _line, message in found(answer, "CHANGE_NOT_CAUGHT")))
        self.assertTrue(any("label()" in gap["what"] for gap in answer["not_measured"]))

    def test_a_fault_that_never_ends_is_caught(self):
        code_text = "def steps(count):\n    done = 0\n    while done < count:\n        done = done + 1\n    return done\n"
        with project(BASE, {"shop/steps.py": code_text, "tests/test_steps.py": "from shop.steps import steps\n\n\ndef test_steps():\n    assert steps(3) == 3\n"}):
            code, answer = run_tests_command()
        self.assertEqual((code, answer["findings"], answer["not_measured"]), (0, [], []))

    def test_the_time_limit_says_what_is_missing(self):
        tests = "import time\nimport pytest\nfrom shop.price import label\n\n\n@pytest.mark.parametrize('n', range(40))\ndef test_slow(n):\n    time.sleep(1)\n    assert label(n)\n"
        with project(BASE, {"shop/price.py": PRICE, "tests/test_slow.py": tests}):
            code, answer = run_tests_command(REVIEW_TESTS_TIME_LIMIT=20)
        self.assertEqual(code, 0)
        self.assertIn("time limit of 20 s", " ".join(answer["attention"]))
        self.assertTrue(answer["not_measured"])
        self.assertEqual(found(answer, "CHANGE_NOT_RUN"), [])

    def test_the_internet_is_closed(self):
        tests = "import socket\n\n\ndef test_call():\n    try:\n        socket.create_connection(('example.com', 80), timeout=3)\n    except ConnectionRefusedError:\n        return\n    assert False\n"
        with project(BASE, {"shop/price.py": PRICE, "tests/test_net.py": tests}):
            code, answer = run_tests_command()
        self.assertEqual((code, answer["failing_tests"]), (0, []))
        self.assertIn("example.com", " ".join(answer["notes"]))


if __name__ == "__main__":
    unittest.main()
