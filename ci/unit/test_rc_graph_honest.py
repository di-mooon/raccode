"""The graph does not say "no other places" when the code has a sign that the name can be taken another way, nor "these are all tests" when a test came through setUp."""
import os
import unittest

from test_rc_graph import HAS_ENGINE, WHY_SKIPPED, Project, update

from raccode.graph.reach import Reach

LIBRARY = {
    "shop/__init__.py": "",
    "shop/base.py": """\
        class Grand:
            def close(self):
                return 0

        class Base(Grand):
            def close(self):
                return super().close()

        class Child(Base):
            def close(self):
                return super(Base, self).close()
        """,
    "shop/report.py": """\
        class Report:
            total = 0

            def __init__(self, total):
                self.sum = total

        def make():
            return Report(total=5)
        """,
    "shop/kinds.py": """\
        import enum
        from dataclasses import dataclass
        from typing import TypedDict

        class Status(enum.Enum):
            NEW = "new"

        class Card(TypedDict):
            title: str

        @dataclass
        class Point:
            x: int
            y: int = 0

        def of(point: Point):
            match point:
                case Point(x=0):
                    return Status["NEW"]
            return Status.NEW
        """,
    "shop/handlers.py": """\
        def handle_paid():
            return 1

        def handle_sent():
            return 2

        def lonely():
            return 3

        def go():
            return handle_paid(), handle_sent(), lonely()
        """,
    "shop/run.py": """\
        from importlib import import_module

        def by_kind(path, kind):
            return getattr(import_module(path), "handle_" + kind)()

        def by_name(path):
            return getattr(import_module(path), "handle_paid")()
        """,
    "shop/choice.py": """\
        try:
            from shop.fast import calc
        except ImportError:
            from shop.slow import calculate as calc

        def go():
            return calc(1)
        """,
    "shop/fast.py": "def calc(value):\n    return value\n",
    "shop/slow.py": "def calculate(value):\n    return value\n",
    "shop/typed.py": "def typed(value):\n    return value\n",
    "shop/typed.pyi": "def typed(value: int) -> int: ...\n",
    "shop/broken.py": "from shop.handlers import handle_sent\n\ndef oops(:\n    handle_sent()\n",
    "shop/table.py": """\
        REGISTRY = {}

        class Table:
            columns = ["total"]

            def total(self):
                return 1

            def used(self):
                return self.total()

            def __secret(self):
                return 1

        def outside(table: Table):
            return table.used(), table._Table__secret()

        def kept(function):
            def inner():
                return function()
            REGISTRY[function.__name__] = inner
            return inner

        @kept
        def decorated():
            return 1

        def go():
            return decorated()
        """}


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class NotComplete(unittest.TestCase):
    """A wrong "no other places" leads to the deletion of live code: every such sign makes the answer not full and is named as a reason."""

    def setUp(self):
        self.project = Project.built(LIBRARY)
        self.addCleanup(self.project.close)

    def reasons(self, question, name):
        answer = getattr(self.project.graph, question)(self.project.node(name))
        self.assertFalse(answer.complete, name)
        return " | ".join([reason for reason, _places in answer.hidden] + [place.reason for place in answer.limits])

    def test_name_in_a_text_with_other_callers(self):
        self.assertIn("a text with its name", self.reasons("callers", "Table.total"))

    def test_name_taken_from_an_unknown_module(self):
        self.reasons("callers", "handle_sent")
        self.assertIn("shop/run.py:7?", self.project.ask("callers", "handle_paid")[0] + ["{}:{}?".format(place.path, place.line) for _why, places in
                                                                                        self.project.graph.callers(self.project.node("handle_paid")).hidden for place in places])
        self.assertTrue(self.project.ask("callers", "lonely")[1])

    def test_one_of_two_imports(self):
        for name in ("shop/fast.py::calc", "shop/slow.py::calculate"):
            self.assertIn("shop/choice.py:7", " ".join(self.project.ask("callers", name)[0]), name)

    def test_member_of_an_enum_and_key_of_a_dictionary(self):
        self.assertIn("in brackets", self.reasons("readers", "Status.NEW"))
        self.assertIn("in brackets", self.reasons("readers", "Card.title"))

    def test_field_of_a_dataclass(self):
        self.assertIn("as a whole", self.reasons("readers", "Point.y"))
        self.assertIn("shop/kinds.py:18", " ".join(self.project.ask("readers", "Point.x")[0]) + str(
            [(place.path + ":" + str(place.line)) for _why, places in self.project.graph.readers(self.project.node("Point.x")).hidden for place in places]))

    def test_file_with_a_syntax_error(self):
        self.assertIn("names it: shop/broken.py", self.reasons("callers", "handle_sent"))

    def test_stub_file_beside_the_module(self):
        self.assertIn("stub file", self.reasons("callers", "shop/typed.py::typed"))

    def test_mangled_name(self):
        self.assertIn("mangled", self.reasons("callers", "Table.__secret"))

    def test_decorator_that_keeps_its_wrapper(self):
        self.reasons("callers", "kept.inner")

    def test_super_of_another_class(self):
        self.assertIn("shop/base.py:11?", self.project.ask("callers", "Grand.close")[0])

    def test_parameter_is_not_a_field(self):
        self.assertEqual(self.project.ask("writers", "Report.total")[0], [])


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class AllTests(unittest.TestCase):
    """The question "which tests run this"."""

    def test_result_kept_in_an_attribute(self):
        project = Project({"a.py": """\
            def make():
                return 1

            def rate():
                return 2

            def once():
                return 3

            class Order:
                def __init__(self):
                    self.rate = rate()
            """, "test_a.py": """\
            import unittest
            import a

            class First(unittest.TestCase):
                def setUp(self):
                    self.made = a.make()

                def test_one(self):
                    assert 1

            def setup_module():
                a.once()

            def test_two():
                assert a.Order()
            """})
        self.addCleanup(project.close)
        project.load()
        reach = Reach(project.graph)
        found = {name: sorted(test.qual for test, _state in reach.tests(project.node(name))[0]) for name in ("a.py::make", "a.py::rate", "a.py::once")}
        self.assertEqual(found, {"a.py::make": ["First.test_one"], "a.py::rate": ["test_two"], "a.py::once": ["First.test_one", "test_two"]})


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class MeaningOfUntouchedFiles(unittest.TestCase):
    """An edit of one file changes the meaning of a call in another one, though that one has no record with its name."""

    FILES = {
        "app/__init__.py": "from .fast import make\n",
        "app/fast.py": "class Quick:\n    def save(self):\n        return 1\n\ndef make():\n    return Quick()\n",
        "app/slow.py": "class Slow:\n    def save(self):\n        return 2\n\ndef make():\n    return Slow()\n",
        "every/__init__.py": "from app.fast import *\n",
        "store.py": """\
            from typing import Generic, TypeVar
            from kinds import Line, Order

            T = TypeVar("T")

            class Repo(Generic[T]):
                def get(self) -> T:
                    raise NotImplementedError

            class Mine(Repo[Order]):
                pass
            """,
        "kinds.py": "class Order:\n    def pay(self):\n        return 1\n\nclass Line:\n    def pay(self):\n        return 2\n",
        "wrap.py": """\
            from typing import Callable
            from kinds import Line, Order

            def gives(function) -> Callable[[], Order]:
                return function

            def other(function) -> Callable[[], Line]:
                return function

            @gives
            def one():
                return 1
            """,
        "use.py": """\
            import app
            import every
            from store import Mine
            from wrap import one

            def go():
                app.make().save()

            def star():
                every.make().save()

            def typed():
                Mine().get().pay()

            def decorated():
                one().pay()
            """}

    def setUp(self):
        self.project = Project.built(self.FILES)
        self.addCleanup(self.project.close)

    def check(self, path, old, new, names):
        """After the edit: the answers of a new graph, and the edit did change something."""
        before = [self.project.ask("callers", name) for name in names]
        self.project.replace(path, old, new)
        self.assertTrue(self.project.load().fresh)
        edited = [self.project.ask("callers", name) for name in names]
        self.project.rebuild()
        self.assertEqual(edited, [self.project.ask("callers", name) for name in names])
        self.assertNotEqual(before, edited)

    def test_name_given_on_from_another_module(self):
        self.check("app/__init__.py", ".fast", ".slow", ["Quick.save", "Slow.save"])

    def test_star(self):
        self.check("every/__init__.py", "app.fast", "app.slow", ["Quick.save", "Slow.save"])

    def test_type_argument_of_a_base(self):
        self.check("store.py", "Repo[Order]", "Repo[Line]", ["Order.pay", "Line.pay"])

    def test_another_decorator(self):
        self.check("wrap.py", "@gives", "@other", ["Order.pay", "Line.pay"])

    def test_result_of_a_decorator(self):
        self.check("wrap.py", "gives(function) -> Callable[[], Order]", "gives(function) -> Callable[[], Line]", ["Order.pay", "Line.pay"])

    def test_quick_reading_after_another_base(self):
        project = Project({"base.py": "class One:\n    def save(self):\n        return 1\n\nclass Two:\n    def save(self):\n        return 2\n",
                           "a.py": "from base import One, Two\n\nclass Item(One):\n    def save(self):\n        return super().save()\n"})
        self.addCleanup(project.close)
        project.load()
        self.assertEqual(project.ask("callers", "One.save")[0], ["a.py:5"])
        project.replace("a.py", "class Item(One)", "class Item(Two)")
        project.load(quick=True)
        self.assertNotIn("a.py:5", project.ask("callers", "One.save")[0])
        self.assertTrue(project.load().fresh)
        self.assertEqual((project.ask("callers", "One.save")[0], project.ask("callers", "Two.save")[0]), ([], ["a.py:5"]))

    def test_quick_reading_does_not_promise_for_the_importers(self):
        self.project.replace("app/fast.py", "return Quick()", "return 1")
        self.project.load(quick=True)
        self.assertIn("use.py:7?", self.project.ask("callers", "Quick.save")[0])
        self.assertFalse(self.project.ask("callers", "Quick.save")[1])


class Unreadable(unittest.TestCase):
    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0, "only an ordinary Unix user can check the access rights of a file")
    def test_no_access(self):
        """A file that cannot be opened can call anything: no answer is full."""
        project = Project({"a.py": "def make():\n    return 1\n\ndef go():\n    return make()\n", "b.py": "x = 1\n"})
        self.addCleanup(project.close)
        os.chmod(os.path.join(project.root, "b.py"), 0)
        project.load()
        self.assertFalse(project.ask("callers", "make")[1])
        self.assertIn("b.py", update.load(project.root).problem)
