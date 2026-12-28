"""Unit tests of the limits of work (names/budget.py, logic/api.py, rules/transactions.py): they count steps and text, not seconds, so the report does not
depend on the load of the machine or on which process checked which file."""
import ast
import itertools
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import REPO  # noqa: F401  (puts the package on the path)
from raccode import core
from raccode.flow import api as flow
from raccode.logic import api as logic
from raccode.logic import conditions  # noqa: F401  (registers its rules)
from raccode.model.api import ProjectModel
from raccode.names import reached
from raccode.names.api import NameChecks
from raccode.rules import names, transactions

SHOP = {
    "conf/settings.py": "INSTALLED_APPS = ['shop']\n", "shop/__init__.py": "",
    "shop/models.py": "from django.db import models\n\n\nclass Buyer(models.Model):\n    email = models.CharField(max_length=9)\n\n\nclass Order(models.Model):\n"
                      "    title = models.CharField(max_length=9)\n    buyer = models.ForeignKey(Buyer, on_delete=models.CASCADE)\n",
    "shop/forms.py": "from django import forms\n\nfrom shop.models import Order\n\n\nclass OrderForm(forms.ModelForm):\n    note = forms.CharField()\n\n    class Meta:\n"
                     "        model = Order\n        fields = ['title']\n\n    def clean(self):\n        return self.cleaned_data['note']\n",
}
QUERIES = """from shop.forms import OrderForm
from shop.models import Order


class {name}Form(OrderForm):
    def clean(self):
        return self.cleaned_data["note"]


def {name}(flag):
    rows = Order.objects.filter(buyer__email="a", title__startswith="b")
    if flag:
        rows = rows.exclude(buyer__email="c").order_by("title")
    return rows.filter(buyer__mail="d")
"""
FILES = ["shop/first.py", "shop/second.py", "shop/forms.py"]


def busy_clock():
    """Every look at a clock finds a minute gone."""
    clock = itertools.count(0, 60)
    return mock.patch.multiple("time", process_time=lambda: next(clock), thread_time=lambda: next(clock), monotonic=lambda: next(clock))


class Names(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for path, text in dict(SHOP, **{f"shop/{name}.py": QUERIES.replace("{name}", name) for name in ("first", "second")}).items():
            Path(folder.name, path).parent.mkdir(exist_ok=True)
            Path(folder.name, path).write_text(text, encoding="utf-8")
        self.root = folder.name

    def found(self, files, limit=None):
        """({file: the lines of its hits}, {file: steps}, files with too much work)"""
        checks = NameChecks(ProjectModel(self.root, cache_dir=False))
        if limit is not None:
            checks.budget.limit = limit
        hits, steps = {}, {}
        for file in files:
            hits[file] = [hit.line for hit in checks.find(file)]
            steps[file] = checks.budget.steps
        return hits, steps, checks.not_checked

    def test_a_busy_machine_finds_the_same(self):
        with busy_clock():
            hits, _steps, not_checked = self.found(FILES)
        self.assertEqual({"shop/first.py": [14], "shop/second.py": [14], "shop/forms.py": []}, hits)
        self.assertFalse(not_checked)

    def test_the_steps_of_a_file_do_not_depend_on_the_files_before_it(self):
        together = [self.found(files)[1] for files in itertools.permutations(FILES)]
        alone = {file: self.found([file])[1][file] for file in FILES}
        self.assertGreater(min(alone["shop/first.py"], alone["shop/second.py"]), 10)
        for steps in together:
            self.assertEqual(alone, steps)

    def test_every_file_with_too_much_work_is_named(self):
        _hits, steps, _not_checked = self.found(FILES)
        limit = min(steps.values())
        _hits, _steps, not_checked = self.found(FILES, limit)
        self.assertEqual({file for file in FILES if steps[file] > limit}, not_checked)
        self.assertTrue(not_checked)
        checks, findings = mock.Mock(not_checked=not_checked, find=lambda path: []), core.FindingList()
        checks.budget.limit = 7
        with mock.patch.object(names, "name_checks", return_value=checks), mock.patch.object(names, "project_model"):
            for file in FILES:
                names.check_unknown_names(file, {1}, findings)
        self.assertEqual({(file, "CHECKS_SKIPPED") for file in not_checked}, {(item[1], item[3]) for item in findings.findings})
        self.assertIn("takes more than 7 steps", findings.findings[0][4])


class Reached(unittest.TestCase):
    """The way from the start of the program to a line (names/reached.py) ends at a number of questions, and a circle of calls cuts it short."""
    STEPS = "from app import {after}\n\n\ndef {name}(row):\n    if row:\n        {name}(row[1:])\n    return {after}.{after}(row)\n"
    ENDS = "from app import first\n\n\ndef {name}(row):\n    first.first(row[1:])\n    return row.missing\n"
    LINES = [("app/left.py", 6), ("app/right.py", 6), ("app/third.py", 7)]

    def verdicts(self, root, lines, most):
        ways = reached.Ways(ProjectModel(root, cache_dir=False))
        with mock.patch.object(reached, "MOST_QUESTIONS", most):
            return {line: ways.to(*line).verdict for line in lines}

    def test_a_strict_question_leaves_nothing_behind(self):
        files = {"app/__init__.py": "", "app/kinds.py": "KINDS = []\n", "app/rows.py": "from app.kinds import missing\n\n\nclass Row:\n    pass\n", "run.py": "from app.rows import Row\n\n\nif __name__ == '__main__':\n    print(Row())\n"}
        with tempfile.TemporaryDirectory() as root:
            for path, text in files.items():
                Path(root, path).parent.mkdir(exist_ok=True)
                Path(root, path).write_text(text, encoding="utf-8")
            model = ProjectModel(root, cache_dir=False)
            ways, info = reached.Ways(model), model.class_info(model.lookup("app.rows.Row"))
            self.assertIs(False, ways.is_made(info))   # app/rows.py does not load
            self.assertEqual(reached.REACHED, ways.to("app/rows.py", 1, is_strict=True).verdict)
            self.assertIs(False, ways.is_made(info))

    def test_the_answer_for_a_line_does_not_depend_on_the_lines_before_it(self):
        files = {"app/__init__.py": "", "run.py": "from app import first\n\nfirst.first(input())\n",
                 "app/first.py": self.STEPS.format(name="first", after="second"), "app/second.py": self.STEPS.format(name="second", after="third"),
                 "app/third.py": "from app import left, right\n\n\ndef third(row):\n    left.left(row)\n    right.right(row)\n    return row\n",
                 "app/left.py": self.ENDS.format(name="left"), "app/right.py": self.ENDS.format(name="right")}
        with tempfile.TemporaryDirectory() as root:
            for path, text in files.items():
                Path(root, path).parent.mkdir(exist_ok=True)
                Path(root, path).write_text(text, encoding="utf-8")
            seen = set()
            for most in range(0, 20, 2):
                alone = {line: self.verdicts(root, [line], most)[line] for line in self.LINES}
                seen |= set(alone.values())
                for order in itertools.permutations(self.LINES):
                    with self.subTest(most=most, order=order):
                        self.assertEqual(alone, self.verdicts(root, order, most))
            self.assertLessEqual({reached.REACHED, reached.UNDECIDED}, seen)


class Logic(unittest.TestCase):
    SOURCE = "def first(kind, row):\n    if kind == 'a':\n        return 1\n    if kind == 'a':\n        row.size = 3\n    return row.size\n"

    def told(self, limit=60_000):
        source, skipped = self.SOURCE + "\n\n" + self.SOURCE.replace("first", "second"), {}
        with mock.patch.object(logic, "MAX_FILE_UNITS", limit, create=True):
            found = logic.check_module(flow.Module(ast.parse(source), "app/x.py", source), skipped=skipped)
        return [one.line for one in found], [name for name, _reason in skipped.values()]

    def test_a_busy_machine_finds_the_same(self):
        with busy_clock():
            self.assertEqual(([4, 12], []), self.told())

    def test_functions_are_read_in_order_until_the_steps_are_used_up(self):
        self.assertEqual(([4], ["second"]), self.told(limit=1))


class StaleGuards(unittest.TestCase):
    def told(self, sizes):
        """Codes of the findings for methods called in one file of that size each."""
        findings, sizes = core.FindingList(), dict(sizes)
        caller = ("views.py", 5, "order", 3, "requests.post", 4)
        with mock.patch.dict(transactions.stale_guard_search, {"spent": 0}), mock.patch.object(transactions, "caller_files", lambda name: [name], create=True), \
                mock.patch.object(transactions.os.path, "getsize", sizes.get), \
                mock.patch.object(transactions, "slow_callers", lambda *arguments: [caller]):
            for line, method in enumerate(sizes):
                transactions.report_stale_guard("models.py", "Order", method, (line, "status"), findings)
        return [finding[3] for finding in findings.findings]

    def test_a_busy_machine_finds_the_same(self):
        with busy_clock():
            self.assertEqual(["STALE_SAVE"] * 3, self.told({"pay": 10, "close": 10, "send": 10}))

    def test_text_that_is_too_much_is_left_out_and_told(self):
        most = transactions.STALE_GUARD_TEXT
        self.assertEqual(["STALE_SAVE", "CHECKS_SKIPPED", "STALE_SAVE"], self.told({"pay": most // 2, "save": most, "close": most // 4}))


if __name__ == "__main__":
    unittest.main()
