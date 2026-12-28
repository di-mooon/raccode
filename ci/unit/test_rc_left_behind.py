"""Unit tests of rules/left_behind.py, rules/handled.py and rules/never_read.py: small repositories, a base and a branch."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode.flow import project as flow_project  # noqa: E402
from raccode.flow.project import Engine  # noqa: E402
from raccode.model.api import ProjectModel  # noqa: E402
from raccode.rules.already_there import AlreadyThere  # noqa: E402
from raccode.rules.handled import Handled  # noqa: E402
from raccode.rules.left_behind import Version, changed_spans, closed_branches, left_behind  # noqa: E402
from raccode import core  # noqa: E402
from raccode.rules import left_behind as searches  # noqa: E402
from raccode.rules import leftovers  # noqa: E402
from raccode.rules.leftovers import belongs_to_another  # noqa: E402
from raccode.rules.leftovers import found_by, is_class_apart  # noqa: E402
from raccode.rules.never_read import filled_never_read  # noqa: E402
from raccode.rules.unneeded import arguments_given, calls_of, lost_arguments, lost_of, touched  # noqa: E402
from raccode.syntax import ast  # noqa: E402

DECORATORS = '''import functools

from django.http import JsonResponse


class PaymentError(Exception):
    pass


def staff_only(view):
    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            return JsonResponse({}, status=403)
        return view(request, *args, **kwargs)
    return wrapper


def handle_errors(view):
    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except PaymentError as error:
            return JsonResponse({"error": str(error)}, status=400)
    return wrapper
'''
SERVICES = '''from shop.decorators import PaymentError


def old_total(order):
    return sum(line.price for line in order.lines.all())


def total(order):
    return order.total


def charge(order, amount):
    if amount <= 0:
        raise PaymentError("amount")
    order.charge(amount)
'''
BASE_VIEW = '''from django.http import JsonResponse

from shop.decorators import handle_errors, staff_only
from shop.models import Order
from shop.services import charge, old_total


@staff_only
@handle_errors
def pay(request, pk):
    order = Order.objects.get(pk=pk)
    charge(order, old_total(order))
    return JsonResponse({"ok": True})
'''
BRANCH_VIEW = '''from django.http import JsonResponse

from shop.decorators import PaymentError, handle_errors, staff_only
from shop.models import Order
from shop.services import charge, total


@staff_only
@handle_errors
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    order = Order.objects.get(pk=pk)
    legacy_mode = False
    amount = total(order)
    if legacy_mode:
        amount = order.old_amount
    try:
        charge(order, amount)
    except PaymentError as error:
        return JsonResponse({"error": str(error)}, status=400)
    return JsonResponse({"ok": True})
'''
MODELS = "from django.db import models\n\n\nclass Order(models.Model):\n    total = models.IntegerField()\n"
BASE = {"manage.py": "import django\n", "shop/__init__.py": "", "shop/decorators.py": DECORATORS, "shop/services.py": SERVICES, "shop/models.py": MODELS,
        "shop/views.py": BASE_VIEW}


class Repository:
    """base committed, branch on disk; the current folder is the repository while the block runs."""

    def __init__(self, base, branch):
        self.versions = (base, dict(base, **branch))

    def __enter__(self):
        self.before, self.folder = os.getcwd(), tempfile.TemporaryDirectory()
        os.chdir(self.folder.name)
        self.git("init", "-q")
        for number, files in enumerate(self.versions):
            for name, text in files.items():
                if text is None:
                    Path(name).unlink(missing_ok=True)
                    continue
                Path(name).parent.mkdir(parents=True, exist_ok=True)
                Path(name).write_text(text, encoding="utf-8")
            if not number:
                self.git("add", "-A")
                self.git("commit", "-q", "-m", "base")
        return self

    def __exit__(self, *_):
        os.chdir(self.before)
        self.folder.cleanup()

    @staticmethod
    def git(*arguments):
        environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *arguments], check=True, capture_output=True, env=environment)


def lost(base, branch, with_model=False):
    with Repository(base, branch):
        model = ProjectModel(".", cache_dir=False) if with_model else None
        head = Version(is_another=lambda *place: belongs_to_another(model, *place)) if with_model else Version()
        found = left_behind(Version("HEAD"), head)
        return {(one.sub_rule, one.definition.name) for one in found} | {(each.kind, each.name) for one in found for each, _others in one.along}


class ToyRepositoryTest(unittest.TestCase):
    """Four defects of one change: the repeated check, the repeated handler, the closed branch, the function without its last call."""

    def test_four_defects(self):
        with Repository(BASE, {"shop/views.py": BRANCH_VIEW}):
            model = ProjectModel(".", cache_dir=False)
            engine = Engine(model)
            known = AlreadyThere(model, engine)
            again = known.checks("shop/views.py")
            self.assertEqual([(one.line, one.proof, one.facts[0].source, one.facts[0].line) for one in again], [(11, "full", "@staff_only", 13)])
            handlers = Handled(known).handlers("shop/views.py")
            self.assertEqual([(one.line, one.kind, one.by, one.proof) for one in handlers], [(20, "repeated", "@handle_errors", "full")])
            self.assertEqual([(one.line, one.name, one.answer) for one in closed_branches(engine.module("shop/views.py"))], [(16, "legacy_mode", False)])
            self.assertEqual([(one.sub_rule, one.definition.name, one.used_at) for one in left_behind(Version("HEAD"), Version())],
                             [("function", "old_total", ("shop/views.py", 12))])


class OneSwitchInManyFunctionsTest(unittest.TestCase):
    """The same name with the same value in the conditions of many functions is told once, with all its lines."""
    PART = "def step{}(rows):\n    {}\n    rows.sort()\n    if {}:\n        print(rows)\n    return rows\n\n\n"

    def told(self, *parts, taken_off=()):
        text = "".join(self.PART.format(number, given, asked) for number, (given, asked) in enumerate(parts))
        with Repository({"other.py": ""}, {"shop/steps.py": text}):
            engine, findings = Engine(ProjectModel(".", cache_dir=False)), core.FindingList()
            leftovers.report_closed(closed_branches(engine.module("shop/steps.py")), (), findings)
            findings.findings = [one for one in findings.findings if one[2] not in taken_off]
            leftovers.join_switches(findings)
            return [(one[2], one[4]) for one in findings.findings]

    def lines(self, *parts, **more):
        return [line for line, _text in self.told(*parts, **more)]

    def test_three_places_are_one_line_with_the_list(self):
        found = self.told(*[("verbose = True", "verbose")] * 3)
        self.assertEqual([line for line, _text in found], [4])
        self.assertIn("in 3 places of this file (lines 4, 12, 20)", found[0][1])

    def test_two_places_are_two_lines(self):
        self.assertEqual(self.lines(*[("verbose = True", "verbose")] * 2), [4, 12])

    def test_another_value_or_question_is_another_switch(self):
        self.assertEqual(self.lines(*[("verbose = True", "verbose")] * 3, ("verbose = False", "verbose"), ("verbose = True", "not verbose")), [4, 28, 36])

    def test_a_place_that_is_taken_off_takes_no_other_with_it(self):
        found = self.told(*[("verbose = True", "verbose")] * 4, taken_off=(4,))
        self.assertEqual([line for line, _text in found], [12])
        self.assertIn("(lines 12, 20, 28)", found[0][1])

    def test_a_comparison_and_a_number_stay_lines_of_their_own(self):
        self.assertEqual(self.lines(*[("size = 10", "size == 3")] * 3), [4, 12, 20])
        self.assertEqual(self.lines(*[("count = 1", "not count")] * 3), [4, 12, 20])


class ToldTogetherTest(unittest.TestCase):
    """What only lost code uses goes to the finding of that code."""
    TEXT = "RATE = 3\n\n\ndef helper():\n    return RATE\n\n\ndef first():\n    return helper()\n\n\ndef second():\n    return helper() + 1\n"

    def test_two_lost_ones_with_one_helper(self):
        with Repository({"app/a.py": self.TEXT, "app/b.py": "from app import a\n\nprint(a.first(), a.second())\n"}, {"app/b.py": "print(1)\n"}):
            found = [(one.definition.name, [(each.name, others) for each, others in one.along]) for one in left_behind(Version("HEAD"), Version())]
        self.assertEqual(found, [("first", [("RATE", ["second"]), ("helper", ["second"])]), ("second", [])])

    def test_a_method_whose_function_builds_its_class(self):
        text = "class Keeper:\n    def reload(self):\n        return maker()\n\n\ndef maker():\n    return Keeper()\n\n\ndef other():\n    return 1\n"
        with Repository({"app/a.py": text, "app/b.py": "from app import a\n\n\ndef run(keeper):\n    return keeper.reload(), a.other()\n\n\nrun(1)\n"},
                        {"app/b.py": "def run(keeper):\n    return keeper\n\n\nrun(1)\n"}):
            found = [(one.definition.name, [each.name for each, _others in one.along]) for one in left_behind(Version("HEAD"), Version())]
        self.assertEqual(found, [("Keeper", ["maker"]), ("other", [])])

    def test_self_of_another_class_in_a_file_with_a_new_name(self):
        low = "class Low:\n    def total(self):\n        return 1\n\n\nprint(Low())\n"
        high = "class High:\n    def total(self):\n        return 2\n\n    def shown(self):\n        return self.total()\n\n\nprint(High().shown())\n" + "".join(
            "\n\ndef part_{0}():\n    return {0}\n".format(number) for number in range(12))
        with Repository({"app/low.py": low, "app/u.py": high}, {"app/low.py": low + "\n", "app/u.py": None, "app/v.py": high.replace("return self.total()", "return 3")}) as here:
            here.git("add", "-A")
            model = ProjectModel(".", cache_dir=False)
            head = Version(is_another_class=lambda *place: is_class_apart(model, *place))
            self.assertEqual([one.definition.owner.name for one in left_behind(Version("HEAD"), head) if one.definition.name == "total"], ["High"])


class LeftBehindTest(unittest.TestCase):
    def test_kinds(self):
        base = {"app/a.py": "LIMIT = 3\n\n\nclass Box:\n    def full(self):\n        return LIMIT\n\n    def empty(self):\n        return 0\n\n\nclass Old:\n    pass\n",
                "app/b.py": "from app.a import Box, Old\n\n\ndef run():\n    Old()\n    return Box().full() + Box().empty()\n"}
        self.assertEqual(lost(base, {"app/b.py": "from app.a import Box\n\n\ndef run():\n    return Box().empty()\n"}),
                         {("method", "full"), ("class", "Old"), ("constant", "LIMIT")})

    def test_what_keeps_a_name_alive(self):
        base = {"app/a.py": "def one():\n    return 1\n\n\ndef two():\n    return 2\n\n\ndef three():\n    return 3\n\n\ndef four():\n    return 4\n",
                "app/b.py": "from app import a\n\n\ndef run():\n    return a.one() + a.two() + a.three() + a.four()\n",
                "app/c.py": "TASKS = ['app.a.one']\n", "app/page.html": "{% two %}\n", "app/d.py": "__all__ = ['x']\n"}
        branch = {"app/b.py": "def run():\n    return 0\n", "app/d.py": "from app.a import three\n\n__all__ = ['three']\n"}
        self.assertEqual(lost(base, branch), {("function", "four")})

    def test_a_method_and_a_function_of_one_name(self):
        base = {"app/a.py": "class Box:\n    def full(self):\n        return 1\n\n    def run(self):\n        return self.full()\n\n\nBOX = Box().run()\n",
                "app/b.py": "import app.a\n\nprint(app.a.BOX)\n"}
        branch = {"app/names.py": "def full():\n    return 1\n",
                  "app/a.py": "from app.names import full\n\n\nclass Box:\n    def full(self):\n        return full()\n\n    def run(self):\n        return full()\n\n\nBOX = Box().run()\n"}
        self.assertEqual(lost(base, branch), {("method", "full")})

    def test_the_class_of_the_receiver(self):
        base = {"app/a.py": "class Client:\n    def send(self, one):\n        return one\n\n\nclass Service:\n    def __init__(self):\n        self.client = Client()\n\n"
                            "    def send(self, one):\n        return self.client.send(one)\n\n    def told(self, one):\n        return self.client.send(one), 1\n",
                "app/b.py": "from app.a import Service\n\nprint(Service().send(1))\n"}
        branch = {"app/b.py": "from app.a import Service\n\nprint(Service().told(1))\n"}
        self.assertEqual(lost(base, branch), set())
        self.assertEqual(lost(base, branch, with_model=True), {("method", "send")})
        with_child = dict(base, **{"app/c.py": "from app.a import Service\n\n\nclass Child(Service):\n    pass\n\n\nprint(Child().send(3))\n"})
        self.assertEqual(lost(with_child, branch, with_model=True), set())
        unknown = dict(base, **{"app/c.py": "def run(one):\n    return one.send(3)\n"})
        self.assertEqual(lost(unknown, branch, with_model=True), set())

    def test_a_value_kept_on_the_object(self):
        base = {"app/a.py": "class Box:\n    def __init__(self, errors, size):\n        self.errors = errors\n        self.size = size\n\n"
                            "    def run(self, call):\n        try:\n            return call(self.size)\n        except self.errors.Api:\n            return 0\n",
                "app/b.py": "from app.a import Box\n\nprint(Box(1, 2).run(print))\n"}
        branch = {"app/a.py": base["app/a.py"].replace("        try:\n            return call(self.size)\n        except self.errors.Api:\n            return 0\n",
                                                       "        return call(self.size)\n")}
        self.assertEqual(lost(base, branch), {("instance", "errors")})
        read_by_name = {"app/b.py": "from app.a import Box\n\nprint(Box(1, 2).run(print), 'errors')\n"}
        self.assertEqual(lost(base, dict(branch, **read_by_name)), set())
        with_a_base = {path: text.replace("class Box:", "class Box(Library):") for path, text in base.items()}
        self.assertEqual(lost(with_a_base, {"app/a.py": branch["app/a.py"].replace("class Box:", "class Box(Library):")}), set())

    def test_a_column_of_a_table_is_read_with_the_whole_table(self):
        text = ("from sqlalchemy.orm import mapped_column\n\nfrom app.db import Base\n\n\nclass Token(Base):\n    {}\n    used_at = mapped_column()\n\n\n"
                "def ask(token):\n    return token.used_at\n")
        use = {"app/b.py": "from app.a import ask\n\nprint(ask(1))\n"}
        for mark, expected in (('__tablename__ = "tokens"', set()), ("title = 1", {("attribute", "used_at")})):
            before = text.format(mark)
            self.assertEqual(lost({"app/a.py": before, "app/db.py": "class Base:\n    pass\n", **use}, {"app/a.py": before.replace("token.used_at", "token")}), expected)

    def test_settings_and_upgrade_notes(self):
        base = {"app/settings.py": "PAGE_SIZE = 3\n", "app/a.py": "def one():\n    return 1\n", "docs/upgrade/5.2.rst": "call one() with a site\n",
                "app/b.py": "from app import settings\nfrom app.a import one\n\nprint(one(), settings.PAGE_SIZE)\n"}
        self.assertEqual(lost(base, {"app/b.py": "print(0)\n"}), {("function", "one")})

    def test_only_tests_use_it(self):
        base = {"app/a.py": "def one():\n    return 1\n", "app/b.py": "from app.a import one\n\n\ndef run():\n    return one()\n",
                "tests/test_a.py": "from app.a import one\n\n\ndef test_one():\n    assert one() == 1\n"}
        self.assertEqual(lost(base, {"app/b.py": "def run():\n    return 0\n"}), {("tests-only", "one")})

    def test_what_a_tested_leftover_uses_is_used_by_the_tests_too(self):
        base = {"app/a.py": "def part():\n    return 1\n\n\ndef one():\n    return part()\n", "app/b.py": "from app.a import one, part\n\n\ndef run():\n    return one() + part()\n",
                "tests/test_a.py": "from app.a import one\n\n\ndef test_one():\n    assert one() == 1\n"}
        self.assertEqual(lost(base, {"app/b.py": "def run():\n    return 0\n"}), {("tests-only", "one"), ("tests-only", "part")})
        self.assertEqual(lost(dict(base, **{"tests/test_a.py": "x = 1\n"}), {"app/b.py": "def run():\n    return 0\n"}), {("function", "one"), ("function", "part")})

    def test_a_stub_declares_it(self):
        base = {"app/a.py": "class Data:\n    def insert(self):\n        return 1\n", "app/b.py": "from app.a import Data\n\n\ndef run():\n    return Data().insert()\n"}
        branch = {"app/b.py": "from app.a import Data\n\n\ndef run():\n    return Data()\n"}
        self.assertEqual(lost(base, branch), {("method", "insert")})
        self.assertEqual(lost(dict(base, **{"app/sync.pyi": "class Data:\n    def insert(self) -> int: ...\n"}), branch), set())

    def test_it_had_no_use_before_or_was_renamed(self):
        base = {"app/a.py": "def one():\n    return 1\n\n\ndef unused():\n    return 1\n", "app/b.py": "from app.a import one\n\n\ndef run():\n    return one()\n"}
        self.assertEqual(lost(base, {"app/b.py": "def run():\n    return 0  # one\n", "app/a.py": "def unused():\n    return 1\n"}), set())


class LostUseTest(unittest.TestCase):
    """The use must have gone with this branch, and it must have been of this definition."""
    BOTH = {"shop/a.py": "class Api:\n    def find(self):\n        return 1\n\n\nclass Remote:\n    def find(self):\n        return 2\n\n    def told(self):\n        return self.find()\n",
            "shop/b.py": "def run(api, remote):\n    print(remote.told())\n    return api.find()\n"}

    def names(self, before, after):
        with Repository(before, after):
            return [(one.definition.owner.name if one.definition.owner is not None else "", one.definition.name) for one in left_behind(Version("HEAD"), Version())]

    def test_two_classes_with_the_name(self):
        self.assertEqual(self.names(self.BOTH, {"shop/b.py": "def run(api, remote):\n    print(remote.told())\n    return 1\n"}), [])
        self.assertEqual(self.names(self.BOTH, {"shop/a.py": self.BOTH["shop/a.py"].replace("self.find()", "3")}), [])      # api.find() may still be it
        one = {**self.BOTH, "shop/b.py": self.BOTH["shop/b.py"].replace("api.find()", "Api().find()").replace("def run", "from shop.a import Api\n\n\ndef run")}
        self.assertEqual(self.names(one, {"shop/b.py": "def run(api, remote):\n    print(remote.told())\n    return 1\n", "shop/a.py": one["shop/a.py"].replace("self.find()", "3")}),
                         [("", "Api"), ("Remote", "find")])

    def test_a_library_offers_its_public_names(self):
        before = {"shop/a.py": "def told(row):\n    return row\n\n\ndef _told(row):\n    return row\n\n\ndef run(row):\n    return told(row), _told(row)\n"}
        after = {"shop/a.py": before["shop/a.py"].replace("return told(row), _told(row)", "return row")}
        self.assertEqual(self.names(before, after), [("", "told"), ("", "_told")])
        self.assertEqual(self.names({**before, "setup.py": "from setuptools import setup\n\nsetup(name='shop')\n"}, after), [("", "_told")])

    def test_two_modules_with_the_name(self):
        before = {"shop/a.py": "def told(row):\n    return row\n", "shop/c.py": "def told(row):\n    return [row]\n", "shop/b.py": "from shop.a import told\n\n\ndef run(row):\n    return told(row)\n\n\nprint(run(1))\n"}
        with Repository(before, {"shop/b.py": "def run(row):\n    return row\n\n\nprint(run(1))\n"}):
            self.assertEqual([one.definition.path for one in left_behind(Version("HEAD"), Version())], ["shop/a.py"])


class TooDeepTest(unittest.TestCase):
    def test_one_file_does_not_take_the_others_with_it(self):
        def check(path, lines):
            if path == "shop/deep.py":
                raise RecursionError
            return [path, lines]
        self.assertEqual([found_by(check, path, {1}) for path in ("shop/deep.py", "shop/a.py")], [[], ["shop/a.py", {1}]])


class DocumentedTest(unittest.TestCase):
    def test_the_documentation_names_it(self):
        for text, expected in (("Call `load` first.", {"load"}), ("Then keep_all runs.", {"keep_all"}), ("We load the rows.", set())):
            with self.subTest(text), Repository({"README.md": text + "\n", "shop/a.py": "def load():\n    return 1\n"}, {}):
                known = AlreadyThere(ProjectModel(".", cache_dir=False), None)
                self.assertEqual({name for name in ("load", "keep_all") if known.is_documented(name)}, expected)


class HandledTest(unittest.TestCase):
    def handlers(self, view):
        with Repository(BASE, {"shop/views.py": view}):
            model = ProjectModel(".", cache_dir=False)
            return [(one.line, one.kind, one.proof) for one in Handled(AlreadyThere(model, Engine(model))).handlers("shop/views.py")]

    def test_the_handler_does_more_or_something_else(self):
        self.assertEqual(self.handlers(BRANCH_VIEW.replace("status=400", "status=409")), [])
        self.assertEqual(self.handlers(BRANCH_VIEW.replace("    except PaymentError as error:\n", "    except PaymentError as error:\n        order.fail()\n")), [])

    def test_a_broader_handler_stands_below(self):
        self.assertEqual(self.handlers(BRANCH_VIEW)[0][1:], ("repeated", "full"))
        body = BRANCH_VIEW[BRANCH_VIEW.index("    except PaymentError as error:\n"):].split("\n")
        end = next(number for number, line in enumerate(body) if number and not line.startswith("        "))
        shield = "\n".join(body[:end] + ["    except Exception:", "        return None"] + body[end:])
        self.assertEqual(self.handlers(BRANCH_VIEW[:BRANCH_VIEW.index("    except PaymentError as error:\n")] + shield), [])

    def test_first_cannot_miss_a_row(self):
        view = BASE_VIEW + '''

def last(request):
    try:
        order = Order.objects.filter(total=1).first()
    except Order.DoesNotExist:
        order = None
    try:
        other = Order.objects.get(total=1)
    except Order.DoesNotExist:
        other = None
    return order, other
'''
        self.assertEqual([one[1:] for one in self.handlers(view)], [("never", "full")])


class RestFrameworkTest(unittest.TestCase):
    VIEW = """from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order


class Orders(APIView):
    def get(self, request, pk):
        try:
            order = get_object_or_404(Order, pk=pk)
        except Http404:
            return Response({"detail": "Not found."}, status=404)
        return Response({"total": order.total})

    def post(self, request):
        serializer = self.make(request)
        try:
            serializer.is_valid(raise_exception=True)
        except exceptions.ValidationError as error:
            return Response(error.detail, status=status.HTTP_400_BAD_REQUEST)
        return Response({})

    def make(self, request):
        try:
            return request.make()
        except exceptions.ValidationError as error:
            return Response(error.detail, status=400)
"""

    def handlers(self, view, settings=""):
        with Repository(BASE, {"shop/views.py": view, "shop/settings.py": "INSTALLED_APPS = []\nROOT_URLCONF = 'shop.urls'\nMIDDLEWARE = []\n" + settings}):
            model = ProjectModel(".", cache_dir=False)
            return [(one.function.name, one.proof) for one in Handled(AlreadyThere(model, Engine(model))).handlers("shop/views.py")]

    def test_the_answer_of_the_framework(self):
        self.assertEqual(self.handlers(self.VIEW), [("get", "near"), ("post", "full")])

    def test_another_answer(self):
        self.assertEqual(self.handlers(self.VIEW.replace("error.detail", "{'errors': error.detail}").replace("Not found.", "No order")), [])
        self.assertEqual(self.handlers(self.VIEW, "REST_FRAMEWORK = {'EXCEPTION_HANDLER': 'shop.errors.told'}\n"), [])
        self.assertEqual(self.handlers(self.VIEW, "DATABASES = {'default': {'ATOMIC_REQUESTS': True}}\n"), [])


class NeverReadTest(unittest.TestCase):
    def names(self, body):
        return {one.name for one in filled_never_read(ast.parse("def run(rows):\n" + "".join("    " + line + "\n" for line in body.split("\n"))))}

    def test_filled_and_counted(self):
        self.assertEqual(self.names("calls = []\ncount = 0\nby = {}\nfor row in rows:\n    calls.append(row)\n    count += 1\n    by[row] = 1"), {"calls", "count", "by"})

    def test_the_line_does_more(self):
        text = "def show(rows, save):\n    done = []\n    for row in rows:\n        done.append(save(row))\n"
        self.assertEqual([one.works for one in filled_never_read(ast.parse(text))], [True])
        self.assertEqual([one.works for one in filled_never_read(ast.parse(text.replace("save(row)", "str(row)")))], [False])

    def test_read_somewhere(self):
        self.assertEqual(self.names("calls = []\ncalls.append(1)\nreturn calls"), set())
        self.assertEqual(self.names("calls = []\nrun(callback=calls.append)"), set())
        self.assertEqual(self.names("calls = []\ncalls.append(1)\nlast = calls.pop()"), set())
        self.assertEqual(self.names("calls = shared()\ncalls.append(1)"), set())
        self.assertEqual(self.names("calls = []\ncalls.append(1)\nreturn locals()"), set())

    def test_only_functions_with_a_changed_line(self):
        tree = ast.parse("".join("def {}():\n    calls = []\n    calls.append(1)\n".format(name) for name in ("one", "two")))
        self.assertEqual([one.function.name for one in filled_never_read(tree, {4})], ["two"])
        self.assertEqual(filled_never_read(tree, {7}), [])


class SilentPartsTest(unittest.TestCase):
    """A search whose sub-rules are all off does not run; switched on, it finds the same as before."""
    VIEW = BRANCH_VIEW.replace("    try:\n", "    if amount:\n        if amount:\n            order.save()\n    try:\n")
    SEARCHES = ("report_left_behind", "report_only_for_tests", "report_handlers", "report_closed", "report_layers")

    def told(self, silent):
        """({(line, code)} of the findings, names of the searches that ran)"""
        with Repository(BASE, {"shop/views.py": self.VIEW}), mock.patch.object(core, "silent_codes", set(silent)):
            findings, ran = core.FindingList(), []
            model = ProjectModel(".", cache_dir=False)
            spies = [mock.patch.object(leftovers, name, side_effect=lambda *given, own=getattr(leftovers, name), name=name: (ran.append(name), own(*given)))
                     for name in self.SEARCHES]
            with mock.patch.object(leftovers, "project_model", return_value=model):
                for spy in spies:
                    spy.start()
                try:
                    leftovers.check_leftover_code({"shop/views.py": set(range(1, 40))}, "HEAD", findings)
                finally:
                    for spy in spies:
                        spy.stop()
            return {(finding[2], finding[3]) for finding in findings.findings}, set(ran)

    def test_off_and_on(self):
        everything, ran = self.told(())
        self.assertEqual(ran, set(self.SEARCHES))
        self.assertLessEqual({"ALREADY_CHECKED", "ALREADY_HANDLED", "LEFT_BEHIND"}, {code for _, code in everything})
        off = {rule for rules in leftovers.PARTS_OF_LEFTOVERS.values() for rule in rules} | {"UNUSED_NEW_CODE/new-only-in-tests", "WRAPPER_FUNCTION/one-known-caller", "WRAPPER_FUNCTION/second-name"}
        left, ran = self.told(off)
        self.assertEqual(ran, set())
        inner = self.VIEW[:self.VIEW.index("        if amount:")].count("\n") + 1
        self.assertEqual(left, {(inner, "ALREADY_CHECKED")})      # the function itself decides it; the decorator's answer is off
        self.assertLessEqual(left, everything)

    def test_one_sub_rule_brings_its_search_back(self):
        off = {rule for rules in leftovers.PARTS_OF_LEFTOVERS.values() for rule in rules}
        found, _ = self.told(off - {"ALREADY_CHECKED/decided-before-the-function"})
        self.assertIn((self.VIEW[:self.VIEW.index("    if not request")].count("\n") + 1, "ALREADY_CHECKED"), found)


class KeptModulesTest(unittest.TestCase):
    """The engine keeps the files asked for last; the file a rule goes through stays, and a file made again gives the same nodes."""
    FILES = {"app/{}.py".format(name): "def {}():\n    return 1\n".format(name) for name in "abcd"}

    def test_the_oldest_goes_the_one_at_work_stays(self):
        with Repository(self.FILES, {}):
            engine = Engine(ProjectModel(".", cache_dir=False))
            size = len(self.FILES["app/a.py"])
            with mock.patch.object(flow_project, "KEPT_MODULE_TEXT", 2 * size):
                engine.relax("app/a.py")
                first = [engine.module("app/{}.py".format(name)) for name in "abcd"]
                self.assertEqual(list(engine.modules), ["app/a.py", "app/d.py"])
                self.assertIs(engine.module("app/a.py"), first[0])
                again = engine.module("app/b.py")
                self.assertIsNot(again, first[1])
                self.assertIs(again.functions[0], first[1].functions[0])       # the tree is the same one
                self.assertEqual(engine._text, 2 * size)

    def test_the_flows_of_the_last_file_go(self):
        with Repository(self.FILES, {}):
            engine = Engine(ProjectModel(".", cache_dir=False))
            engine.relax("app/a.py")
            module = engine.module("app/a.py")
            flow = module.flow(module.functions[0])
            engine.relax("app/a.py")
            self.assertIs(module.flow(module.functions[0]), flow)
            engine.relax("app/b.py")
            self.assertIsNot(module.flow(module.functions[0]), flow)

    def test_a_file_the_model_read_again(self):
        with Repository(self.FILES, {}):
            model = ProjectModel(".", cache_dir=False)
            engine = Engine(model)
            old = engine.module("app/b.py")
            model.forget("app/b.py")
            self.assertIs(engine.module("app/b.py"), old)           # nobody has read it again
            model.tree("app/b.py")
            self.assertIs(engine.module("app/b.py").tree, model.tree("app/b.py"))


class OnlyRemovedLinesTest(unittest.TestCase):
    """The branch only takes lines away: no file has a new line, and the parameter of the removed call stays behind."""
    ROWS = "def rows(limit, with_hidden=False):\n    if with_hidden:\n        return limit * 2\n    return limit\n"
    FEED = "from app.rows import rows\n\n\ndef feed():\n    return rows(20)\n"
    FULL = "\n\ndef full_feed():\n    return rows(500, with_hidden=True)\n"

    @staticmethod
    def found(base, branch):
        with Repository(base, branch):
            findings = core.FindingList()
            with mock.patch.object(leftovers, "project_model", return_value=ProjectModel(".", cache_dir=False)):
                leftovers.check_leftover_code({}, "HEAD", findings)
            return [(one[1], one[2], one[3]) for one in findings.findings if one[3] == "OPTION_NEVER_PASSED"]

    def test_the_parameter_nobody_passes_any_more(self):
        base = {"app/__init__.py": "", "app/rows.py": self.ROWS, "app/feed.py": self.FEED + self.FULL, "app/other.py": "from app.feed import feed\n\nprint(feed())\n"}
        self.assertEqual(self.found(base, {"app/feed.py": self.FEED}), [("app/rows.py", 1, "OPTION_NEVER_PASSED")])
        self.assertEqual(self.found(base, {"app/other.py": None}), [])
        self.assertEqual(self.found(dict(base, **{"app/more.py": self.FEED + self.FULL}), {"app/feed.py": self.FEED}), [])

    def test_a_branch_without_python_builds_nothing(self):
        with mock.patch.object(leftovers, "Engine", side_effect=AssertionError("not needed")):
            self.assertEqual(self.found({"app/rows.py": self.ROWS, "notes.txt": "one\ntwo\n"}, {"notes.txt": "one\n"}), [])


class ChangedPlacesTest(unittest.TestCase):
    BEFORE = "send(1, limit=2)\nkept(1, a=2)\nlong(\n    1,\n    b=2,\n    c=3,\n)\nlast(z=1)\n"
    AFTER = "send(1)\nkept(1, a=2)\nlong(\n    1,\n    c=3,\n)\nnew(q=1)\nlast(z=1)\n"

    def test_spans_of_both_versions(self):
        with Repository({"a.py": self.BEFORE, "gone.py": "-- 1\nx = 1\n", "q.sql": "-- a/no.py\n"}, {"a.py": self.AFTER, "gone.py": None, "q.sql": "", "new.py": "x = 1\n"}):
            files, before, after = changed_spans(Version("HEAD"))
        self.assertEqual(files, {"a.py": "a.py", "gone.py": "gone.py", "q.sql": "q.sql", "new.py": None})
        self.assertEqual(before["a.py"], [(1, 1), (5, 5), (8, 7)])
        self.assertEqual(after["a.py"], [(1, 1), (5, 4), (7, 7)])
        self.assertIn("new.py", after)

    def test_the_changed_calls_tell_the_same_as_all_calls(self):
        with Repository({"a.py": self.BEFORE}, {"a.py": self.AFTER}):
            _, before, after = changed_spans(Version("HEAD"))
        old, new = ast.parse(self.BEFORE), ast.parse(self.AFTER)
        given = [arguments_given([touched(calls_of(tree), spans["a.py"])]) for tree, spans in ((old, before), (new, after))]
        self.assertEqual(lost_of(*given), lost_arguments([old], [new]))
        self.assertEqual(lost_of(*given), {("send", "limit"), ("long", "b")})
        self.assertNotIn(("kept", "a"), given[0])



class NamesInOneSearch(unittest.TestCase):
    """Many names in one pattern of git grep: PCRE refuses a long one, the extended syntax takes gigabytes for it."""

    NAMES = ["name_{:05d}_{}".format(number * 7919 % 100003, "xyz"[number % 3] * 6) for number in range(4000)]

    def searched(self, letters=core.LETTERS_PER_SEARCH, **limits):
        """(places, [(syntax, exit code, names asked)])."""
        runs, run = [], searches.run_process

        def spy(command, *others, **named):
            result = run(command, *others, **named)
            if "-e" in command and "-o" in command:
                runs.append((command[command.index("-e") - 1], result[0]))
            return result
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["git", "init", "-q", folder], check=True)
            Path(folder, "names.py").write_text("\n".join(self.NAMES[::40]) + "\n", encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=folder, check=True)
            before = os.getcwd()
            os.chdir(folder)
            try:
                with mock.patch.object(searches, "run_process", spy), mock.patch.object(core, "LETTERS_PER_SEARCH", letters), mock.patch.multiple(searches, **limits):
                    places = searches.Version().places(self.NAMES)
            finally:
                os.chdir(before)
        return {name: dict(files) for name, files in places.items()}, runs

    def expected(self):
        return {name: {"names.py": [line]} for line, name in enumerate(self.NAMES[::40], 1)}

    def test_refused_pattern_is_split(self):
        if not searches.reads_perl_patterns():
            self.skipTest("git without PCRE")
        places, runs = self.searched(letters=10 ** 9, NAMES_PER_SEARCH=10 ** 6)
        self.assertEqual(places, self.expected())
        self.assertEqual({syntax for syntax, _code in runs}, {"-P"})
        self.assertIn(128, {code for _syntax, code in runs})        # the whole list was refused, its parts were not

    def test_extended_syntax_gets_few_names(self):
        asked, one_of = [], searches.one_of
        places, runs = self.searched(reads_perl_patterns=lambda: False, one_of=lambda names: asked.append(len(names)) or one_of(names))
        self.assertEqual(places, self.expected())
        self.assertEqual({syntax for syntax, _code in runs}, {"-E"})
        self.assertLessEqual(max(asked), searches.NAMES_PER_SLOW_SEARCH)

    def test_letters_are_limited_too(self):
        batches = core.batches_of(["n" * 5000, "m" * 5000, "k" * 5000, "a" * 20000, "b"], 600)
        self.assertEqual([len(batch) for batch in batches], [2, 1, 1, 1])

    def test_files_with_one_of_many_names(self):
        patterns, run = [], core.grep_python_files

        def spy(pattern, *options):
            patterns.append(pattern.count("|") + 1)
            return run(pattern, *options)
        with Repository({"b.py": self.NAMES[7] + "()\n", "a.py": self.NAMES[3990] + "()\n", "c.py": self.NAMES[8] + "\n"}, {}), mock.patch.object(core, "grep_python_files", spy):
            self.assertEqual(core.python_files_with(self.NAMES, r"\b({})\("), ["a.py", "b.py"])
            self.assertEqual(core.python_files_with([], r"\b({})\("), [])
        self.assertLessEqual(max(patterns), core.NAMES_IN_ONE_PATTERN)


if __name__ == "__main__":
    unittest.main()
