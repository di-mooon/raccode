"""Unit tests of rules/decided.py, rules/since_change.py, rules/unraised.py and flow/ways.py: what is said about a branch and what is not, and the
comparison of reading a function "in all ways at once" with its real execution."""
import ast as plain_ast
import itertools
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode import core  # noqa: E402
from raccode.flow.possible import ANYTHING, IMPOSSIBLE, NOT_NONE, NOTHING_BUT_NONE, both, constant, either, made_of, number_from  # noqa: E402
from raccode.flow import project as flow_project  # noqa: E402
from raccode.flow.project import Engine  # noqa: E402
from raccode.model.api import ProjectModel  # noqa: E402
from raccode.rules import decided as decided_module  # noqa: E402
from raccode.rules import leftovers, namesake, needless_guard, unused  # noqa: E402
from raccode.rules.already_there import AlreadyThere  # noqa: E402
from raccode.rules.decided import Body, Decided  # noqa: E402

from rc_living_lines import PROGRAMS  # noqa: E402
from test_rc_left_behind import Repository  # noqa: E402

PRICES = '''def show(rows):
    order = rows.first()
    return price(order)


def price(order):
    if order is None:
        return 0
    return len(order)
'''
RATES = '''RATES = {}


def load(code):
    if code not in RATES:
        return None
    return {"code": code}
'''
READS_RATES = '''from app.rates import load


def show(code):
    rate = load(code)
    if rate is None:
        return 0
    return rate["code"]
'''
HANDLED = '''class Twice(Exception):
    pass


def put(rows, row):
    if row in rows:
        raise Twice(row)


def look(row):
    return row


def save(rows, row):
    try:
        look(row)
        put(rows, row)
    except Twice:
        return 409
    return 201
'''


def told(base, branch, changed, notes=None):
    """[(path, line, sub-rule)] of the two codes. changed: {path: its changed lines}."""
    with Repository(base, branch):
        findings = core.FindingList()
        with mock.patch.object(leftovers, "project_model", return_value=ProjectModel(".", cache_dir=False)):
            leftovers.check_leftover_code(changed, "HEAD", findings, notes)
        return sorted((one[1], one[2], one.rule_id.split("/")[1]) for one in findings.findings if one.rule_id.split("/")[-1] in (
            "every-caller-asks-it", "no-caller-takes-it", "caller-decides-it-hint", "callee-never-gives-it", "no-raise-reaches-it")), [one[4] + " " + one[5] for one in findings.findings if one[3].startswith("ALREADY_")]


class CodeAsItIsTest(unittest.TestCase):
    """The base is a tree: the whole project or a folder of it, and nothing in it was changed."""
    PRIVATE = "def show(rows):\n    return _cost([rows])\n\n\ndef _cost(rows):\n    if rows is None:\n        return 0\n    return len(rows)\n\n\nshow(1)\n"
    PUBLIC = "def seen(rows):\n    found = _cut(rows)\n    if found is None:\n        return 0\n    return found\n\n\ndef _cut(rows):\n    return [rows]\n\n\nseen(1)\n"
    ONE_VALUE = "def seen(rows, is_short):\n    if not is_short:\n        return 0\n    return rows\n\n\nseen(1, True)\nseen(2, True)\n"

    KINDS = ("one-value-parameter", "callee-never-gives-it", "no-caller-takes-it")
    FILES = {"a/seen.py": PUBLIC, "b/cost.py": PRIVATE}

    def found(self, paths=(), **limits):
        files, notes, findings = self.FILES, [], core.FindingList()
        with Repository({"other.py": ""}, files), mock.patch.object(leftovers, "project_model", return_value=ProjectModel(".", cache_dir=False)), \
                mock.patch.multiple(leftovers, **{"STEPS_OF_A_PROJECT": 1000, **limits}):
            leftovers.check_leftover_code({path: set(range(1, 20)) for path in files}, core.empty_tree(), findings, notes, paths)
        found = [(one[1], one[2], one.rule_id.split("/")[1]) for one in findings.findings]
        return [one for one in found if one[2] in self.KINDS], notes

    def test_everything_is_followed(self):
        self.assertEqual(([("a/seen.py", 3, "callee-never-gives-it"), ("b/cost.py", 6, "no-caller-takes-it")], []), self.found())

    def test_an_old_parameter_with_one_value_is_an_offer(self):
        with mock.patch.dict(self.FILES, {"a/seen.py": self.ONE_VALUE}):
            self.assertEqual([("b/cost.py", 6, "no-caller-takes-it")], self.found()[0])

    def test_a_default_of_a_setting_is_told_where_a_branch_writes_it(self):
        files = {"manage.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'conf.settings')\n", "conf/settings.py": "SIZE = 20\nINSTALLED_APPS = []\n",
                 "shop/page.py": "from django.conf import settings\n\n\ndef size():\n    return getattr(settings, 'SIZE', 10)\n"}
        with mock.patch.object(self, "FILES", files), mock.patch.object(self, "KINDS", ("default-never-used",)):
            self.assertEqual([], self.found()[0])
        with Repository({"other.py": ""}, files), mock.patch.object(leftovers, "project_model", return_value=ProjectModel(".", cache_dir=False)):
            findings = core.FindingList()
            leftovers.check_leftover_code({"shop/page.py": {5}}, "HEAD", findings)
        self.assertEqual(["ALREADY_CHECKED/default-never-used"], [one.rule_id for one in findings.findings])

    CALL = ("class Call:\n    def __init__(self):\n        self.bot = 1\n        self.name = 'a'\n\n\ndef told(call: Call):\n    bot = getattr(call, 'bot', None)\n"
            "    return bot, getattr(call, 'name', '')\n")

    def defaults(self, files, lines):
        with Repository({"other.py": ""}, files), mock.patch.object(leftovers, "project_model", return_value=ProjectModel(".", cache_dir=False)):
            findings = core.FindingList()
            leftovers.check_leftover_code({"shop/call.py": lines}, "HEAD", findings)
        return findings

    def test_the_defaults_of_one_class_are_one_line(self):
        findings = self.defaults({"shop/call.py": self.CALL}, {8, 9})
        self.assertEqual([8, 9], [one[2] for one in findings.findings])
        needless_guard.join_defaults(findings)
        self.assertEqual([(8, True)], [(one[2], one[4].endswith("always has it (shop/call.py:3). It is the same at shop/call.py:9.")) for one in findings.findings])

    def test_an_object_made_without_its_constructor_in_a_test_needs_the_default(self):
        test = "from shop.call import Call, told\n\n\ndef test_told():\n    assert told(Call.__new__(Call)) == (None, '')\n"
        self.assertEqual([], self.defaults({"shop/call.py": self.CALL, "tests/test_call.py": test}, {8, 9}).findings)
        other = test.replace("Call.__new__(Call)", "Other.__new__(Other)")
        self.assertEqual(2, len(self.defaults({"shop/call.py": self.CALL, "tests/test_call.py": other}, {8, 9}).findings))

    def test_functions_nobody_calls_yet_are_one_line(self):
        findings, text = core.FindingList(), "new {} {} is not used anywhere in the repository (git grep); not proven dead: the project may be installed as a library."
        findings.add(core.CHECK, "b.py", 4, "UNUSED_NEW_CODE", text.format("function", "total"), "check", sub_rule="unused-function-hint")
        unused.join_unused_hints(findings, False, "review --only UNUSED_NEW_CODE")
        self.assertEqual([("new function total is not used yet (git grep); not proven dead: the project may be installed as a library.", "delete it if no later change needs it")],
                         [(one[4], one[5]) for one in findings.findings])
        findings.add(core.CHECK, "b.py", 9, "UNUSED_NEW_CODE", text.format("class", "Price"), "check", sub_rule="unused-class-hint")
        for number in range(11):
            findings.add(core.CHECK, "a.py", 20 - number, "UNUSED_NEW_CODE", text.format("method", "m{}".format(number)), "check", sub_rule="unused-method-hint")
        unused.join_unused_hints(findings, False, "review --only UNUSED_NEW_CODE")
        self.assertEqual([("b.py", 9), ("a.py", 10)], [one[1:3] for one in findings.findings])
        self.assertTrue(findings.findings[1][4].startswith("12 new functions and methods are not used yet (git grep), a caller outside is possible: m10 (a.py:10), m9 (a.py:11), "), findings.findings[1][4])
        self.assertTrue(findings.findings[1][4].endswith("m1 (a.py:19) and 2 more."), findings.findings[1][4])
        self.assertEqual("delete those no later change needs; each with its reason: review --only UNUSED_NEW_CODE", findings.findings[1][5])

    def test_functions_nobody_calls_are_one_line_of_each_top_folder(self):
        findings = core.FindingList()
        for path, line in (("app/a.py", 1), ("app/shop/b.py", 2), ("tools/c.py", 3), ("d.py", 4)):
            findings.add(core.CHECK, path, line, "UNUSED_NEW_CODE", "new method total is not used anywhere in the repository (git grep); not proven dead: why.", "check", sub_rule="unused-method-hint")
        findings.add(core.CHECK, "app/a.py", 9, "UNUSED_NEW_CODE", "new function price is not used anywhere in the repository (git grep); not proven dead: why.", "check", sub_rule="unused-function-hint")
        unused.join_unused_hints(findings, True, "review --all --only UNUSED_NEW_CODE")
        core.tell_of_old_code(findings)
        self.assertEqual([("app/a.py", "3 functions and methods of app/ are not used (git grep), a caller outside is possible: total (app/a.py:1), price (app/a.py:9), total (app/shop/b.py:2)."),
                          ("tools/c.py", "method total is not used (git grep); not proven dead: why."), ("d.py", "method total is not used (git grep); not proven dead: why.")],
                         [(one[1], one[4]) for one in findings.findings])

    CASES = itertools.count()   # the uses of a name are looked up once in a process

    def told_of_places(self, other="RATE = 1\n", prices="def tax(price):\n    return price\n", guide=""):
        """What is said about the place of the name tax that nobody calls: in app/f0.py or in app/prices.py itself."""
        name = "tax{}".format(next(self.CASES))
        with Repository({path.format(name): re.sub(r"\btax\b", name, text) for path, text in (("{}/prices.py", prices), ("{}/f0.py", other), ("{}/plan.md", guide))}, {}):
            told, advice = namesake.told_of_places(name + "/prices.py", 1, name)
        return told.replace(name, "app"), advice

    def test_what_stands_at_the_places_of_a_name_nobody_uses(self):
        for text, told in (
                ("from app.prices import (\n    tax,\n)\n", "app/f0.py:2 only imports it"),
                ("# tax(1)\nfrom app.prices import tax\n__all__ = ['tax']\n", "app/f0.py:2 only imports it"),
                ("# tax(1)\n__all__ = [\n    'tax',\n]\n", "app/f0.py:3 only lists it in __all__"),
                ("ROUTES = [\n    # path('tax/', tax),\n]\n", "only commented-out code names it (app/f0.py:2)"),
                ("STEPS = {\n    # 'tax': tax,\n}\n", "only commented-out code names it (app/f0.py:2)"),
                ("# from app.prices import tax\nRATE = 1\n", "only commented-out code names it (app/f0.py:1)"),
                ("# from app.prices import (\n#     tax\n# )\nRATE = 1\n", "only commented-out code names it (app/f0.py:2)"),
                ("# TODO: bring it back\n# if RATE:\n#     total = prices.tax(1)\nRATE = 1\n", "only commented-out code names it (app/f0.py:3)"),
                ("# @tax\ndef run():\n    return 1\n", "only commented-out code names it (app/f0.py:1)"),
                ("STEPS = {\n    # 'tax': tax\n}\n", "only commented-out code names it (app/f0.py:2)"),
                ("def run():\n    '''tax'''\n", "app/f0.py:2 only speaks of it in a comment or a docstring"),
                ("# Note: tax,\n# added later\nRATE = 1\n", "app/f0.py:1 only speaks of it in a comment or a docstring"),
                ("# with tax:\n#   the total has it\nRATE = 1\n", "app/f0.py:1 only speaks of it in a comment or a docstring"),
                ("# with tax(1) as rate:\nRATE = 1\n", "only commented-out code names it (app/f0.py:1)"),
                ("# tax is slow\n" * 30 + "# total = tax(1)\nRATE = 1\n", "only commented-out code names it (app/f0.py:31)"),
                ("# elif tax(1):\nRATE = 1\n", "only commented-out code names it (app/f0.py:1)"),
                ("# tax() was called here\nRATE = 1\n", "app/f0.py:1 only speaks of it in a comment or a docstring"),
                ("# TODO: tax\nRATE = 1\n", "app/f0.py:1 only speaks of it in a comment or a docstring"),
                ("# tax\nRATE = 1\n", "app/f0.py:1 only speaks of it in a comment or a docstring"),
                ("RATE = 1   # tax(1)\n", "app/f0.py:1 only speaks of it in a comment or a docstring"),
                ("def run():\n    '''\n    # tax(1)\n    '''\n", "app/f0.py:3 only speaks of it in a comment or a docstring")):
            with self.subTest(text):
                self.assertEqual(told, self.told_of_places(text)[0])

    def test_a_guide_beside_the_code_names_it_too(self):
        for text, told in (("RATE = 1\n", "GUIDE:1 only speaks of it"), ("# tax() is for later\nRATE = 1\n", "app/f0.py:1 only speaks of it in a comment or a docstring"), ("from app.prices import tax\n", "app/f0.py:1 only imports it")):
            with self.subTest(text):
                self.assertEqual(told, self.told_of_places(text, guide="The step `tax` is planned.\n")[0].replace("app/plan.md", "GUIDE"))

    def test_the_advice_for_what_was_switched_off_does_not_speak_of_imports(self):
        self.assertEqual("if it was switched off on purpose, keep it with a word on when it comes back, else delete it", self.told_of_places("# tax(1)\nRATE = 1\n")[1])
        self.assertEqual("delete it and its imports, or use it where the task needs it", self.told_of_places("from app.prices import tax\n")[1])

    def test_the_own_body_is_no_place_that_speaks_of_it(self):
        own = "def tax(price):\n    return tax(price - 1)\n\n\nRATE = 1\n# tax() is for later\n"
        self.assertEqual("app/prices.py:6 only speaks of it in a comment or a docstring", self.told_of_places(prices=own)[0])

    def test_what_was_switched_off_together_is_one_line(self):
        def found(*places):
            findings, text = core.FindingList(), "new {} {} is used nowhere, {}."
            for path, line, kind, name, told in places:
                findings.add(core.CHECK, path, line, "UNUSED_NEW_CODE", text.format(kind, name, told), "advice", sub_rule="unused-only-imported")
            return findings
        off = "only commented-out code names it (app/urls.py:{})"
        places = [("app/a.py", 1, "class", "Desk", off.format(7)), ("app/b.py", 2, "function", "tax", off.format(8)), ("app/c.py", 3, "class", "Shop", "app/x.py:1 only imports it"),
                  ("app/d.py", 4, "class", "Till", "app/x.py:2 only imports it"), ("tools/e.py", 5, "function", "run", off.format(9))]
        whole = found(*places)
        namesake.join_switched_off(whole, True, "review --all --only UNUSED_NEW_CODE")
        core.tell_of_old_code(whole)
        self.assertEqual([("app/a.py", "2 functions and classes of app/ are used nowhere, only commented-out code names them: Desk (app/a.py:1, named at app/urls.py:7), tax (app/b.py:2, named at app/urls.py:8)."),
                          ("app/c.py", "class Shop is used nowhere, app/x.py:1 only imports it."), ("app/d.py", "class Till is used nowhere, app/x.py:2 only imports it."),
                          ("tools/e.py", "function run is used nowhere, only commented-out code names it (app/urls.py:9).")], [(one[1], one[4]) for one in whole.findings])
        self.assertEqual("if they were switched off on purpose, keep them with a word on when they come back, else delete them; one by one: review --all --only UNUSED_NEW_CODE", whole.findings[0][5])
        self.assertEqual("advice", whole.findings[-1][5])
        branch = found(*places)
        namesake.join_switched_off(branch, False, "review --only UNUSED_NEW_CODE")
        self.assertEqual(["app/a.py", "app/c.py", "app/d.py"], [one[1] for one in branch.findings])
        self.assertTrue(branch.findings[0][4].startswith("3 new functions and classes are used nowhere, only commented-out code names them: Desk "), branch.findings[0][4])

    def test_the_steps_are_the_same_in_every_run(self):
        """The order of a set of names changes from one process to the next, and the steps decide what is left out."""
        ways = "".join("def way{0}(rows):\n{1}    return rows\n\n\n".format(number, "    rows = sorted(rows)\n" * number * 3) for number in range(1, 9))
        files = {"shop/pay.py": "class NoMoney(Exception):\n    pass\n\n\n" + ways + "def way9(rows):\n    raise NoMoney()\n\n\ndef pay(rows):\n    try:\n        "
                 + "\n        ".join("way{}(rows)".format(number) for number in range(1, 10)) + "\n    except NoMoney:\n        return None\n    return rows\n"}
        script = ("import sys; sys.path[:0] = {!r}\nfrom raccode.rules.unraised import Unraised\nfrom raccode.rules.decided import Decided\n"
                  "from raccode.rules.already_there import AlreadyThere\nfrom raccode.flow.project import Engine\nfrom raccode.model.api import ProjectModel\n"
                  "model = ProjectModel('.', cache_dir=False)\ndecided = Decided(AlreadyThere(model, Engine(model)), 100000)\nUnraised(decided).handlers('shop/pay.py')\nprint(decided.steps_left)\n").format(sys.path)
        with Repository({"other.py": ""}, files):
            left = {subprocess.run([sys.executable, "-c", script], env={**os.environ, "PYTHONHASHSEED": seed}, capture_output=True, text=True, timeout=60).stdout.strip() for seed in "12345"}
        self.assertEqual(1, len(left), left)
        self.assertLess(int(left.pop()), 100000)

    def test_a_folder(self):
        self.assertEqual(([("b/cost.py", 6, "no-caller-takes-it")], []), self.found(("b",)))
        self.assertEqual(([], []), self.found(("c",)))

    def test_the_likely_answer_comes_first_and_the_rest_is_named(self):
        found, notes = self.found(STEPS_OF_A_PROJECT=1)
        self.assertEqual([("b/cost.py", 6, "no-caller-takes-it")], found)
        self.assertEqual(1, len(notes))
        self.assertIn("(ALREADY_CHECKED, ALREADY_HANDLED), too much code for one review: 1 functions: a/seen.py:1 seen(). For one folder: --path FOLDER.", notes[0])

    def test_the_limit_of_the_lines(self):
        self.assertIn("1 functions: b/cost.py:5 _cost()", self.found(LINES_OF_A_PROJECT=1)[1][0])

    def test_the_files_changed_last_are_read_first(self):
        first = {}
        for log in ("a/cost.py\n\nb/cost.py\n", "b/cost.py\n\na/cost.py\n", None):
            with mock.patch.object(self, "FILES", {"a/cost.py": self.PRIVATE, "b/cost.py": self.PRIVATE}), mock.patch.object(
                    leftovers, "run_git", side_effect=lambda arguments, log=log: log if arguments[0] == "log" else core.run_git(arguments)):
                unread = self.found(LINES_OF_A_PROJECT=1)[1][0]
            first[log] = {path for path in ("a/cost.py", "b/cost.py") if path + ":5" not in unread}
        self.assertEqual([{"a/cost.py"}, {"b/cost.py"}, {"a/cost.py"}], list(first.values()))

    def test_the_limit_of_the_tests(self):
        fills = "def test_a():\n    rows = []\n    rows.append(1)\n"
        with mock.patch.dict(self.FILES, {"tests/test_a.py": fills}):
            self.assertEqual([], self.found()[1])
            self.assertIn("1 test files not read", self.found(TESTS_OF_A_PROJECT=1)[1][0])
            self.assertEqual([], self.found((".",), TESTS_OF_A_PROJECT=1)[1])

    def test_the_limit_of_the_callers(self):
        handles = "def _pay(row):\n    try:\n        row.pay()\n    except KeyError:\n        return 0\n\n\ndef run(row):\n    try:\n        return _pay(row)\n    except KeyError:\n        return 0\n"
        with mock.patch.dict(self.FILES, {"c/pay.py": handles}):
            self.assertIn("c/pay.py:1 _pay()", self.found(FILES_OF_A_PROJECT=0)[1][0])
            self.assertEqual([], self.found((".",), FILES_OF_A_PROJECT=0)[1])

    def test_a_folder_has_no_short_limit(self):
        self.assertEqual([], self.found((".",), STEPS_OF_A_PROJECT=1, LINES_OF_A_PROJECT=1)[1])


class LivingLinesTest(unittest.TestCase):
    def test_a_line_that_runs_is_never_called_dead(self):
        for what, program in PROGRAMS.items():
            with self.subTest(what):
                parts = re.split(r"^### (\S+)\n", program, flags=re.MULTILINE)
                files = dict(zip(parts[1::2], parts[2::2])) or {"app/m.py": program}
                self.assertEqual(told({"app/other.py": ""}, files, {path: set(range(1, text.count("\n") + 2)) for path, text in files.items()})[0], [])


class ShortNameTest(unittest.TestCase):
    """A caller that imports the module by its short name, from a folder on sys.path, is a caller too."""
    MODULE = PRICES.replace("rows.first()", "{1: rows}").replace("price", "_price")

    def found(self, script):
        files = {"lib/core/prices.py": self.MODULE, "lib/core/__init__.py": "", "tools/run.py": script}
        return [one[2] for one in told({"other.py": ""}, files, {"lib/core/prices.py": set(range(1, 10))})[0]]

    def test_nobody_else_calls(self):
        self.assertEqual(self.found("print(1)\n"), ["no-caller-takes-it"])

    def test_the_folder_is_known(self):
        script = "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).parents[1] / 'lib/core'))\nfrom prices import _price\n\n\ndef run():\n    return _price({})\n"
        self.assertEqual(self.found(script.format("None")), [])
        self.assertEqual(self.found(script.format("{2: 3}")), ["no-caller-takes-it"])

    def test_the_folder_is_known_only_to_the_running_program(self):
        for line in ("sys.path.insert(0, sys.argv[1])", "sys.path.extend(sorted(sys.argv))", "print(sys.path)"):
            with self.subTest(line):
                self.assertEqual(self.found("import sys\n" + line + "\nfrom prices import _price\n\n\ndef run():\n    return _price({2: 3})\n"), [])
                self.assertEqual(self.found("import sys\n" + line + "\nimport prices as p\n\n\ndef run():\n    return p._price({2: 3})\n"), [])


class MethodOfAFieldTest(unittest.TestCase):
    """total = SerializerMethodField(): the library calls get_total() for every row, whoever else does."""
    MODULE = ("from rest_framework import serializers\n\n\nclass Row(serializers.Serializer):\n    {}\n\n    def get_total(self, order):\n        if order is None:\n"
              "            return 0\n        return len(order)\n\n    def show(self, rows):\n        return self.get_total({{1: rows}})\n")

    def found(self, field):
        return [one[2] for one in told({"other.py": ""}, {"app/rows.py": self.MODULE.format(field)}, {"app/rows.py": set(range(1, 14))})[0]]

    def test_the_library_calls_it(self):
        self.assertEqual(self.found("total = serializers.SerializerMethodField()"), [])

    def test_a_field_of_another_kind(self):
        self.assertEqual(self.found("total = serializers.IntegerField()"), ["caller-decides-it-hint"])


class BranchScopeTest(unittest.TestCase):
    """Only what the branch touches: a changed condition, or an old one that the change has decided."""

    def test_the_caller_asks_now(self):
        new = PRICES.replace("    return price(order)\n", "    if order is None:\n        return 0\n    return price(order)\n")
        found, words = told({"app/prices.py": PRICES}, {"app/prices.py": new}, {"app/prices.py": {3, 4}})
        self.assertEqual(found, [("app/prices.py", 9, "caller-decides-it-hint")])
        self.assertIn("since the change at app/prices.py:3", words[0])
        self.assertIn("Line 10 never runs", words[0])
        self.assertIn("app/prices.py:5", words[0])

    def test_another_change_of_the_caller_says_nothing_about_an_old_condition(self):
        old = PRICES.replace("rows.first()", "{1: rows}")
        self.assertEqual(told({"app/prices.py": old}, {"app/prices.py": old.replace("    return price", "    print(order)\n    return price")}, {"app/prices.py": {3}})[0], [])

    def test_the_last_caller_that_gave_none_is_gone(self):
        kept = PRICES.replace("rows.first()", "{1: rows}")
        other = "from app.prices import price\n\n\ndef first(rows):\n    return price(rows.first())\n"
        base = {"app/prices.py": kept, "app/first.py": other}
        self.assertEqual(told(base, {"app/first.py": other.replace("rows.first()", "{2: rows}")}, {"app/first.py": {5}})[0], [("app/prices.py", 7, "caller-decides-it-hint")])

    def test_the_called_function_raises_now(self):
        base = {"app/rates.py": RATES, "app/views.py": READS_RATES}
        found, words = told(base, {"app/rates.py": RATES.replace("return None", "raise KeyError(code)")}, {"app/rates.py": {6}})
        self.assertEqual(found, [("app/views.py", 6, "callee-never-gives-it")])
        self.assertIn("load() never gives anything else (app/rates.py:4)", words[0])
        self.assertEqual(told(base, {"app/rates.py": RATES.replace('{"code": code}', '{"code": 1}')}, {"app/rates.py": {7}})[0], [])

    def test_the_handler_lost_its_call(self):
        base, new = {"app/put.py": HANDLED}, HANDLED.replace("        put(rows, row)\n", "")
        found, words = told(base, {"app/put.py": new}, {"app/put.py": {16}})
        self.assertEqual(found, [("app/put.py", 17, "no-raise-reaches-it")])
        self.assertIn("only put() (app/put.py:7) raises it", words[0])
        self.assertIn("this answer is lost now", words[0])
        self.assertIn("nobody needs the handler", words[0])
        self.assertNotIn("Fix: delete", words[0])

    def test_a_handler_that_was_idle_before(self):
        idle = HANDLED.replace("        put(rows, row)\n", "")
        self.assertEqual(told({"app/put.py": idle}, {"app/put.py": idle.replace("look(row)\n    ", "look(row + 1)\n    ")}, {"app/put.py": {16}})[0], [])

    def test_what_is_off_is_not_computed(self):
        """With the kinds that need callers and other handlers switched off, neither those nor the version before are read."""
        base = {"app/prices.py": PRICES, "app/put.py": HANDLED}
        branch = {"app/prices.py": PRICES.replace("rows.first()", "{1: rows}"), "app/put.py": HANDLED.replace("look(row)\n    ", "look(row + 1)\n    ")}
        off = {rule_id for rule_id in core.default_off_entries() if rule_id.startswith("ALREADY_")} | {"ALREADY_CHECKED/no-caller-takes-it", "ALREADY_HANDLED/same-handler-outside", "ALREADY_HANDLED/error-never-raised"}
        with mock.patch.object(core, "silent_codes", off), mock.patch.object(Decided, "from_callers") as callers, mock.patch.object(
                leftovers.Handled, "handlers") as handlers, mock.patch("raccode.rules.since_change.model_before") as before:
            self.assertEqual(told(base, branch, {"app/prices.py": {2}, "app/put.py": {15, 16}})[0], [])
        for one in (callers, handlers, before):
            one.assert_not_called()

    def test_an_old_public_function_beside_the_change_is_not_read(self):
        """No kind that is on tells of a public function because of its callers: a changed caller is no reason to look for all the others."""
        base = {"app/price.py": "def price(order, short):\n    if order is None:\n        return 0\n    return order.sum\n",
                "app/bill.py": "from app.price import price\n\n\ndef bill(order):\n    print(order)\n    return price(order, True)\n"}
        branch = {"app/bill.py": base["app/bill.py"].replace("print(order)", "print(order.id)")}
        for name, is_read in (("price", False), ("_price", True)):
            files, new = ({path: text.replace("price(", name + "(").replace("import price", "import " + name) for path, text in one.items()} for one in (base, branch))
            off = {rule_id for rule_id in core.default_off_entries() if rule_id.startswith("ALREADY_")}
            with mock.patch.object(core, "silent_codes", off), mock.patch.object(Decided, "callers", autospec=True, return_value=([], "")) as callers:
                told(files, new, {"app/bill.py": {5}})
            self.assertEqual(is_read, name in {call.args[1].name for call in callers.call_args_list}, name)

    def test_a_spent_budget_is_told(self):
        new = PRICES.replace("rows.first()", "{1: rows}").replace("price", "cost")
        notes = []
        with mock.patch.object(Decided.__init__, "__defaults__", (0,)):
            found, _words = told({"app/other.py": ""}, {"app/prices.py": new}, {"app/prices.py": set(range(1, 12))}, notes)
        self.assertEqual(found, [])
        self.assertEqual(len(notes), 1)
        self.assertIn("not fully examined for lines that never run", notes[0])
        self.assertIn("app/prices.py:6 cost()", notes[0])

    def test_a_version_before_that_was_not_read_decides_nothing(self):
        old = PRICES.replace("rows.first()", "{1: rows}")
        new, notes = old.replace("    return price", "    print(order)\n    return price"), []
        with mock.patch("raccode.rules.since_change.STEPS_FOR_THE_OLD", 0):
            self.assertEqual(told({"app/prices.py": old}, {"app/prices.py": new}, {"app/prices.py": {3}}, notes)[0], [])
        self.assertIn("price()", notes[0])

    def test_a_function_too_large_to_follow_is_told(self):
        new = PRICES.replace("rows.first()", "{1: rows}").replace("price", "cost")
        notes = []
        with mock.patch("raccode.flow.ways.MOST_STEPS", 1):
            found, _words = told({"app/other.py": ""}, {"app/prices.py": new}, {"app/prices.py": set(range(1, 12))}, notes)
        self.assertEqual(found, [])
        self.assertIn("app/prices.py:6 cost()", notes[0])


class SameAsRunningTest(unittest.TestCase):
    """Whatever a condition answers when the function runs, the reading has it among the possible answers."""
    PROGRAMS = (
        "for one in a:\n    if b:\n        break\n    b = one\nelse:\n    if b is None:\n        b = 1\nif b:\n    return 1",
        "found = None\nwhile a:\n    found = a.pop()\n    if found is None:\n        continue\n    if found == 1:\n        break\nif found is None:\n    return 0\nif found == 1:\n    return 1",
        "x = 1\ntry:\n    x = 2\n    x = a[0]\n    x = 3\nexcept (IndexError, TypeError, KeyError):\n    if x == 2:\n        return 5\n    if x == 3:\n        return 4\nfinally:\n    if x == 3:\n        b = 1\nif x == 3:\n    return b",
        "try:\n    x = 0\n    if not a:\n        raise ValueError\n    x = 1\nexcept ValueError:\n    if x:\n        return 1\nelse:\n    if x:\n        x = 2\nif x == 2:\n    return 2",
        "x = a or b\nif x is None:\n    return 1\nif not x:\n    return 2\nif a and not b:\n    return 3\nif a:\n    return 4",
        "x = len(a or [])\nif x > 1:\n    if x >= 2:\n        return 1\n    if x < 2:\n        return 2\nif x == 0:\n    return 3\nif x != 1:\n    return 4",
        "d = {}\nif 1 in d:\n    return 0\nd[1] = b\nif 1 in d:\n    if d[1] is None:\n        return 1\nif d.get(1):\n    return 2\nif not d:\n    return 3",
        "n = 0\nfor one in a or []:\n    n += 1\nif n:\n    return n\nif n > 0:\n    return 1",
        "x = b if a else None\nif x is None and a:\n    return 1\nif x is not None and not a:\n    return 2\ny = not x\nif y:\n    return 3",
        "if (x := b) is None:\n    x = 3\nif x is None:\n    return 0\nif x in (1, 3):\n    if x == 2:\n        return 1\n    if x == 3:\n        return 2",
        "rows = [one for one in a or [] if one]\nif not rows:\n    return 0\nif rows[0]:\n    return 1\nif isinstance(b, int):\n    if isinstance(b, str):\n        return 2",
        "class_ = str(b).strip()\nif class_ == 'None':\n    if b:\n        return 1\nif not class_:\n    return 2\nif class_ in ('1', '2'):\n    if class_ == '3':\n        return 3",
        "x = b\ndef change():\n    nonlocal x\n    x = 1\nif x is None:\n    change()\n    if x is None:\n        return 1\n    if x:\n        return 2",
        "match b:\n    case None:\n        x = 0\n    case 1 | 2:\n        x = 1\n    case _:\n        x = 2\nif x == 0:\n    return 1\nif x:\n    return 2",
    )
    VALUES_A = (None, [], [1], [None, 2], [0, 1, 2], {}, {0: 1})
    VALUES_B = (None, 0, 1, 2, 3, "", "1", True, [])

    def test_every_answer_of_a_run_is_among_the_possible_ones(self):
        for text in self.PROGRAMS:
            if "match " in text and sys.version_info < (3, 10):
                continue
            source = "def run(a, b):\n" + "".join("    " + line + "\n" for line in text.split("\n"))
            with self.subTest(text=text), tempfile.TemporaryDirectory() as folder:
                Path(folder, "run.py").write_text(source, encoding="utf-8")
                model = ProjectModel(folder, files=["run.py"], cache_dir=False)
                decided = Decided(AlreadyThere(model, Engine(model)))
                module = decided.engine.module("run.py")
                decided.allowed = decided_module.FROM_CALLED
                trace = decided.read(Body(module, module.functions[-1] if module.functions[-1].name == "run" else module.functions[0]))
                possible = {(node.lineno, node.col_offset, node.end_col_offset): answers for node, answers in trace.answers.items()}
                for (place, answer) in self.answers_of_a_run(source):
                    self.assertIn(answer, possible[place], (source.split("\n")[place[0] - 1], answer))

    def answers_of_a_run(self, source):
        seen = set()

        def asked(place, value):
            seen.add((place, bool(value)))
            return value

        class Watch(plain_ast.NodeTransformer):
            def visit_If(self, node):
                self.generic_visit(node)
                node.test = self.leaves(node.test)
                return node

            def leaves(self, test):
                if isinstance(test, plain_ast.BoolOp):
                    test.values = [self.leaves(one) for one in test.values]
                    return test
                if isinstance(test, plain_ast.UnaryOp) and isinstance(test.op, plain_ast.Not):
                    test.operand = self.leaves(test.operand)
                    return test
                place = plain_ast.Constant((test.lineno, test.col_offset, test.end_col_offset))
                return plain_ast.Call(plain_ast.Name("asked__", plain_ast.Load()), [place, test], [])
        space = {"asked__": asked}
        exec(compile(plain_ast.fix_missing_locations(Watch().visit(plain_ast.parse(source))), "run.py", "exec"), space)   # the texts of this file
        for a, b in itertools.product(range(len(self.VALUES_A)), range(len(self.VALUES_B))):
            first, second = self.VALUES_A[a], self.VALUES_B[b]
            try:
                space["run"](first.copy() if hasattr(first, "copy") else first, second)
            except (TypeError, AttributeError, IndexError, KeyError):
                pass
        return seen


class PossibleTest(unittest.TestCase):
    def test_what_is_left(self):
        self.assertEqual(either(NOTHING_BUT_NONE, NOT_NONE), ANYTHING)
        self.assertEqual(both(NOTHING_BUT_NONE, NOT_NONE), IMPOSSIBLE)
        self.assertEqual(constant(1, 2).one_of((1,), False), constant(2))
        self.assertEqual(sorted(number_from(0).answers()), [False, True])
        self.assertEqual(number_from(0).between("<", 0, True), IMPOSSIBLE)
        self.assertEqual(made_of("row").answers(), {True})
        self.assertFalse(number_from(0).between(">", 0, True).false)


class OneKindForAnotherTest(unittest.TestCase):
    """A kind that is switched off must not come back under the name of a kind that is on."""
    TEXT = """def show(rows):
    if rows is None:
        return ""
    return _export(rows, True)


def show_all(rows):
    if rows is None:
        return ""
    return _export(rows, True)


def _export(rows, as_text):
    if rows is None:
        return "empty"
    if not as_text:
        return rows
    return str(rows)
"""

    def kinds_told(self, kinds):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "export.py").write_text(self.TEXT, encoding="utf-8")
            model = ProjectModel(folder, files=["export.py"], cache_dir=False)
            return [(one.line, one.kind) for one in Decided(AlreadyThere(model, Engine(model))).checks("export.py", kinds=kinds)]

    def test_what_the_callers_ask_is_not_told_as_one_value(self):
        self.assertEqual([(16, "one-value")], self.kinds_told(("one-value",)))
        self.assertEqual([(14, "asked"), (16, "one-value")], self.kinds_told(("asked", "callers", "one-value")))


class GiantProject(unittest.TestCase):
    """Between functions of a very large project the answers and ways go: they kept the trees of all files. The findings are the same."""

    def found(self, share, kept_text, kept_flows):
        kinds = ("asked", "callers", "callee")
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(decided_module, "KEPT_MODULE_TEXT", kept_text), \
                mock.patch.object(flow_project, "KEPT_MODULE_TEXT", kept_text), mock.patch.object(flow_project, "KEPT_FLOWS", kept_flows):
            files = ["export{}.py".format(number) for number in range(6)]
            for number, path in enumerate(files):
                Path(folder, path).write_text(OneKindForAnotherTest.TEXT.replace("_export", "_export{}".format(number)), encoding="utf-8")
            model = ProjectModel(folder, files=files, cache_dir=False)
            model.project.share = share
            decided = Decided(AlreadyThere(model, Engine(model)))
            waiting = [one for path in files for one in decided.worth_reading(path, kinds)]
            told = [(one.path, one.line, one.kind) for one in decided.in_order_of_worth(waiting, kinds)]
            return told, len(decided._answers), sum(module.count_of_flows for module in decided.engine.modules.values())

    def test_the_same_with_less_in_memory(self):
        told, answers, flows = self.found(1, 3_000_000, 600)
        self.assertEqual(6, len(told))
        less, fewer_answers, fewer_flows = self.found(.25, 100, 0)
        self.assertEqual(told, less)
        self.assertLess(fewer_answers, answers)
        self.assertLessEqual(fewer_flows, flows)

    def test_the_files_of_a_usual_name_are_read_once(self):
        """There is little room for modules: a question about the same name from another function does not read the files again."""
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(flow_project, "KEPT_MODULE_TEXT", 10):
            files = ["box{}.py".format(number) for number in range(5)]
            for path in files:
                Path(folder, path).write_text("class Box:\n    def late(self):\n        return 1\n", encoding="utf-8")
            Path(folder, "job.py").write_text("def run(job):\n    return job.late\n", encoding="utf-8")
            model = ProjectModel(folder, files=[*files, "job.py"], cache_dir=False)
            decided = Decided(AlreadyThere(model, Engine(model)))
            module = decided.engine.module("job.py")
            body = decided_module.Body(module, module.functions[0])
            with mock.patch.object(flow_project, "Module", side_effect=flow_project.Module) as made:
                self.assertEqual([False] * 3, [bool(decided._can_answer_anew(body, {"job.late"})) for _ in range(3)])
            self.assertEqual(len(files), made.call_count)


if __name__ == "__main__":
    unittest.main()
