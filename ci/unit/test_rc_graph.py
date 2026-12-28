"""graph/: who calls a definition, what hides the other calls."""
import atexit
import contextlib
import importlib.util
import io
import json
import ntpath
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

from load_modules import load

build = load("src/raccode/graph/build.py")
command = load("src/raccode/graph/__main__.py")
copies = load("src/raccode/graph/copies.py")
engine = load("src/raccode/graph/engine.py")
facts = load("src/raccode/graph/facts.py")
reach = load("src/raccode/graph/reach.py")
store = load("src/raccode/graph/store.py")
update = load("src/raccode/graph/update.py")
wrapping = load("src/raccode/graph/wrapping.py")
HAS_ENGINE = engine.program() is not None
WHY_SKIPPED = "no pyrefly: run with the python of the environment of raccode or set RACCODE_ENGINE"

SHAPES = """\
    import functools


    class Shape:
        sides = 0

        def __init__(self, size):
            self.size = size

        def area(self):
            return 0

        def show(self):
            return self.area()

        @property
        def title(self):
            return "shape"

        @classmethod
        def make(cls, size):
            return cls(size)


    class Square(Shape):
        sides = 4

        def area(self):
            return self.size ** 2

        def show(self):
            return super().show() + 1


    class Circle(Shape):
        def area(self):
            return 3 * self.size


    class Door:
        def area(self):
            return 2


    def twice(function):
        @functools.wraps(function)
        def wrapper(*args):
            return function(*args) + function(*args)
        return wrapper


    @twice
    def double(size):
        return size


    def lonely():
        return 1
    """
USES = """\
    from shapes import Circle, Door, Shape, Square, double, lonely


    def of_square(item: Square):
        return item.area()


    def of_shape(item: Shape):
        return item.area(), item.title


    def of_door():
        return Door().area()


    def of_nobody(item):
        return item.area()


    def by_name(item: Circle, name):
        return getattr(item, "get_" + name)()


    def handed():
        return map(lonely, [1])


    def direct():
        return double(2)
    """


class Project:
    """A small project on the disk: files, an empty git repository, the graph in its .git folder. Other test_rc_graph_*.py need it too."""

    def __init__(self, files):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="graph-project-"))
        subprocess.run(["git", "init", "-q", self.root], check=True, stdin=subprocess.DEVNULL)
        for path, text in files.items():
            self.write(path, text)
        self.state = None

    BUILT = {}

    @classmethod
    def built(cls, files):
        """A project with a ready graph: it is built once, every test gets its own copy of the folder with the times of the files."""
        key = tuple(sorted(files.items()))
        if key not in cls.BUILT:
            first = cls.BUILT[key] = cls(files)
            atexit.register(first.close)
            first.load().graph.connection.close()
            first.state = None
        project = cls.__new__(cls)
        project.root, project.state = os.path.realpath(tempfile.mkdtemp(prefix="graph-project-")), None
        shutil.copytree(cls.BUILT[key].root, project.root, dirs_exist_ok=True)
        project.load()
        return project

    def write(self, path, text):
        full = os.path.join(self.root, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(textwrap.dedent(text))

    def replace(self, path, old, new):
        full = os.path.join(self.root, *path.split("/"))
        with open(full, encoding="utf-8") as handle:
            text = handle.read()
        if text.count(old) != 1:
            raise ValueError("{!r} in {}: {} times".format(old, path, text.count(old)))
        with open(full, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text.replace(old, new))

    def load(self, **options):
        if self.state is not None and self.state.graph is not None:
            self.state.graph.connection.close()
        self.state = update.load(self.root, wait=5, **options)
        return self.state

    def rebuild(self):
        self.state.graph.connection.close()
        self.state = update.rebuild(self.root, wait=5)
        return self.state

    @property
    def graph(self):
        return (self.state or self.load()).graph

    def node(self, text):
        found = self.graph.find(text)
        if len(found) != 1:
            raise ValueError("{}: {}".format(text, found))
        return found[0]

    def ask(self, question, text):
        """(places «path:line» or «path:line?» for possible ones, whether the answer is full)."""
        answer = getattr(self.graph, question)(self.node(text))
        return ["{}:{}{}".format(place.path, place.line, "" if place.state == "certain" else "?") for place in answer.places], answer.complete

    def close(self):
        if self.state is not None and self.state.graph is not None:
            self.state.graph.connection.close()
        shutil.rmtree(self.root, ignore_errors=True)


class Facts(unittest.TestCase):
    """Without the type engine: what one file shows."""

    def test_definitions_with_their_place(self):
        reader = facts.Reader(__import__("ast").parse("class A:\n    x = 1\n    def f(self):\n        self.y = 2\n"))
        self.assertEqual([(row[0], row[2], row[3]) for row in reader.definitions],
                         [("module", "", 1), ("class", "A", 1), ("attribute", "A.x", 2), ("method", "A.f", 3), ("attribute", "A.y", 4)])

    def test_name_made_at_run_time(self):
        reader = facts.Reader(__import__("ast").parse("def f(o, n):\n    return getattr(o, 'get_' + n)\n"))
        self.assertEqual([row[-2:] for row in reader.dynamic], [("get_", "")])


class Windows(unittest.TestCase):
    """The rules of Windows paths, checked here with the ntpath module: this test does not replace a run on Windows."""

    def test_threads_of_the_engine(self):
        """The graph is built beside the work of a person: the engine does not take all processors and does not start several times at once."""
        self.assertLessEqual(engine.THREADS, 4)
        started = []

        class Process:
            def __init__(self, command, **_options):
                started.append(command)

        with mock.patch.object(engine.subprocess, "Popen", Process), mock.patch.object(engine, "program", return_value="pyrefly"):
            folders = [engine.run("/p", ["a.py"], [""], [], None)[1], engine.start_quick("/p", "a.py", [""], [], None)[1]]
        for folder in folders:
            engine.clean(folder)
        for command in started:
            self.assertEqual(command[command.index("--threads") + 1], str(engine.THREADS))
        self.assertEqual(len(started), 2)

    def test_path_of_the_engine(self):
        for path in ("C:\\work\\shop\\app\\a.py", "c:\\Work\\shop\\app\\a.py", "\\\\?\\C:\\work\\shop\\app\\a.py"):
            self.assertEqual(engine.relative_to("C:\\work\\shop", path, ntpath), "app/a.py")
        self.assertIsNone(engine.relative_to("C:\\work\\shop", "C:\\work\\shopping\\a.py", ntpath))

    def test_pattern_of_a_folder_with_brackets(self):
        self.assertEqual(engine.as_pattern("/a/x[1]/b*.py"), "/a/x[[]1[]]/b[*].py")

    def test_report_with_colons_in_the_names(self):
        """NTFS shows «shop.a:7.json» in the listing of a folder as «shop.a»: the report is read by the names of the index, the listing is not needed."""
        folder = tempfile.mkdtemp(prefix="graph-report-")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        root = os.path.join(folder, "project")
        name = "shop.a:7.json"
        index = {"format_version": engine.REPORT_FORMAT, "modules": {"shop.a": {
            "module_id": 7, "module_name": "shop.a", "source_path": {"FileSystem": os.path.join(os.path.realpath(root), "shop", "a.py")}, "info_filename": name}}}
        for path, data in (("pyrefly.pysa.json", index), ("errors.json", {"errors": []}), ("definitions/" + name, {"seen": 1})):
            full = os.path.join(folder, *path.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
        refused = AssertionError("the folder of the report is listed")
        with mock.patch.object(os, "listdir", side_effect=refused), mock.patch.object(os, "scandir", side_effect=refused):
            report = engine.Report(folder, root, {"shop/a.py"})
            self.assertEqual(report.files, {"shop/a.py": [(7, name)]})
            self.assertEqual(engine.read_part(folder, "definitions", report.files["shop/a.py"][0][1]), {"seen": 1})

    def test_folders_of_killed_runs(self):
        """The folder of an interrupted run is deleted after an hour; a fresh one can belong to a neighbour process."""
        with tempfile.TemporaryDirectory() as place, mock.patch.object(tempfile, "tempdir", place):
            for name in (engine.FOLDER_PREFIX + "old", engine.FOLDER_PREFIX + "new", "somebody-else"):
                os.makedirs(os.path.join(place, name, "report"))
            for name in (engine.FOLDER_PREFIX + "old", "somebody-else"):
                os.utime(os.path.join(place, name), (1, 1))
            engine.clean_left_over()
            self.assertEqual(sorted(os.listdir(place)), [engine.FOLDER_PREFIX + "new", "somebody-else"])

    def test_state_of_files_by_folder(self):
        folder = os.path.dirname(os.path.abspath(__file__))
        names = ["test_rc_graph.py", "load_modules.py", "no_such_file.py"]
        self.assertEqual(update.states(folder, names, True), update.states(folder, names, False))

    def test_line_ends_do_not_change_the_text(self):
        project = Project({"a.py": "def f():\n    return g()\n\n\ndef g():\n    return 1\n"})
        self.addCleanup(project.close)
        before = build.read_file(project.root, "a.py")
        with open(os.path.join(project.root, "a.py"), "wb") as handle:
            handle.write(before[3].replace("\n", "\r\n").encode())
        self.assertEqual(build.read_file(project.root, "a.py")[2:], before[2:])


class Wrapping(unittest.TestCase):
    """A decorator calls the function itself or passes it on."""
    CASES = (
        (False, True, "def run(times):\n    def outer(fn):\n        @wraps(fn)\n        def inner(*a):\n            return fn(*a)\n        return inner\n    return outer\n"),
        (False, False, "def log(fn):\n    def inner(*a):\n        print(fn.__name__)\n        return fn(*a)\n    return inner\n"),
        (True, True, "def hook(name):\n    def outer(fn):\n        HOOKS[name].append(fn)\n        return fn\n    return outer\n"),
        (True, True, "def hook(name, fn=None):\n    if fn is None:\n        def outer(fn):\n            hook(name, fn)\n            return fn\n        return outer\n    HOOKS[name] = fn\n"),
        (True, False, "def mark(fn):\n    fn.is_route = True\n    ROUTES[fn.__name__] = fn\n    return fn\n"),
        (True, True, "def other(name):\n    return partial(add, name)\n"),
    )

    def test_decorators(self):
        folder = tempfile.mkdtemp(prefix="graph-wrapping-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "a.py")
        for keeps, called, text in self.CASES:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            self.assertEqual(wrapping.keeps_what_it_gets(path, 1, called), keeps, text)
        self.assertTrue(wrapping.keeps_what_it_gets(path, 99, True))   # an edited file: unknown


class WithoutEngine(unittest.TestCase):
    """Without pyrefly the graph knows names and does not promise a full answer for methods."""

    @classmethod
    def setUpClass(cls):
        cls.project = Project({"shapes.py": SHAPES, "uses.py": USES})
        with mock.patch.dict(os.environ, {engine.ENGINE_VARIABLE: os.path.join(cls.project.root, "no-such-program")}):
            cls.project.load()

    @classmethod
    def tearDownClass(cls):
        cls.project.close()

    def test_says_why(self):
        self.assertIn("pyrefly", self.project.state.problem)

    def test_place_is_only_possible(self):
        places, _complete = self.project.ask("callers", "Square.area")
        self.assertIn("uses.py:5?", places)

    def test_definitions(self):
        self.assertEqual(self.project.node("Square.area").symbol, "shapes.py::Square.area")
        self.assertEqual([node.qual for node in self.project.graph.at("shapes.py", 11)], ["Shape.area"])


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class Callers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project({"shapes.py": SHAPES, "uses.py": USES})
        cls.project.load()

    @classmethod
    def tearDownClass(cls):
        cls.project.close()

    def test_method_of_the_class_itself(self):
        places, _complete = self.project.ask("callers", "Square.area")
        self.assertIn("uses.py:5", places)      # item: Square
        self.assertIn("uses.py:9?", places)     # item: Shape can be a Square
        self.assertIn("shapes.py:14?", places)  # self.area() in Shape.show
        self.assertIn("uses.py:17?", places)    # the type is not known
        self.assertNotIn("uses.py:13", " ".join(places))   # Door().area() is another method with the same name

    def test_class_without_relatives(self):
        self.assertEqual([place for place in self.project.ask("callers", "Door.area")[0] if "?" not in place], ["uses.py:13"])

    def test_super(self):
        self.assertEqual(self.project.ask("callers", "Shape.show"), (["shapes.py:32"], True))

    def test_property_is_read(self):
        self.assertEqual(self.project.ask("callers", "Shape.title")[0], ["uses.py:9"])

    def test_function_given_away_is_not_complete(self):
        places, complete = self.project.ask("callers", "lonely")
        self.assertEqual((places, complete), ([], False))

    def test_name_made_at_run_time_hides(self):
        self.project.write("late.py", "from shapes import Circle\n\n\nclass Late(Circle):\n    def get_x(self):\n        return 1\n")
        try:
            self.project.load()
            self.assertEqual(self.project.ask("callers", "Late.get_x"), ([], False))
        finally:
            os.remove(os.path.join(self.project.root, "late.py"))
            self.project.load()

    def test_decorated_function(self):
        places, _complete = self.project.ask("callers", "double")
        self.assertIn("uses.py:29", places)

    def test_readers_and_writers(self):
        self.assertEqual(self.project.ask("writers", "Shape.size")[0], ["shapes.py:8"])
        self.assertEqual(self.project.ask("readers", "Shape.size")[0], ["shapes.py:29", "shapes.py:37"])

    def test_subclasses(self):
        below, _unknown = self.project.graph.subclasses(self.project.node("Shape"))
        self.assertEqual(sorted(node.qual for node in below), ["Circle", "Square"])

    def test_callees(self):
        found = self.project.graph.callees(self.project.node("Square.show"))
        self.assertIn("Shape.show", [node.qual for _name, _record, targets in found for node, _why in targets])


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class HiddenWays(unittest.TestCase):
    """Ways to call a definition without naming it: the answer "this is all" is wrong for them."""
    FILES = {
        "one.py": "class One:\n    def __init__(self):\n        self.a = 1\n\n    def go(self):\n        return 1\n",
        "two.py": "class Two:\n    def __init__(self):\n        self.b = 1\n\n    def go(self):\n        return 2\n",
        "shop.py": """\
            import os

            if os.environ.get("X"):
                from one import One as Base
            else:
                from two import Two as Base


            class Shop(Base):
                pass


            class Small(Shop):
                pass
            """,
        "use.py": "from shop import Small\n\n\ndef make():\n    return Small().go()\n",
        "hooks.py": """\
            from functools import partial

            HOOKS = {}


            def register(name, kind=None):
                def outer(fn):
                    HOOKS[name] = fn
                    return fn
                return outer


            menu = partial(register, kind="menu")


            def only_staff(view):
                def inner(request):
                    return view(request)
                return inner


            def method_decorator(decorator):
                def outer(method):
                    return method
                return outer
            """,
        "views.py": """\
            import messages
            from hooks import menu, method_decorator, only_staff, register


            @register("urls")
            def urls():
                return []


            @menu("main")
            def main():
                return 1


            @only_staff
            def staff(request):
                return request


            class Panel:
                def __init__(self, size):
                    self.size = size

                def __str__(self):
                    return "panel"

                def clone(self):
                    return self.__class__(self.size)

                def twin(self):
                    return type(self)(self.size)

                @method_decorator(only_staff)
                def show(self, request):
                    return request

                def plain(self):
                    return 1


            class Wide(Panel):
                def __init__(self, size):
                    self.size = size


            class Meta(type):
                def __init__(cls, name, bases, space):
                    cls.known = True


            @register("tab")
            class Tab:
                def __init__(self):
                    self.a = 1


            class Plain:
                def hello(self):
                    return self


            def tell(level):
                return getattr(messages, level)("text")


            def both(mixin):
                return type("Both", (mixin, Panel), {})


            class Extra:
                def plain(self):
                    return super().plain()


            BOTH = both(Extra)
            """,
        "messages.py": "def success(text):\n    return text\n",
        "package/__init__.py": "from package.inner import lone\n",
        "package/inner.py": "def lone():\n    return 1\n",
        "user.py": "from package import lone\n\n\ndef use():\n    return lone()\n",
        "doors.py": "".join("def {}_way():\n    return 1\n\n\n".format(name) for name in ("one", "two", "three", "four")),
        "ways.py": """\
            import importlib
            from dataclasses import dataclass
            from operator import attrgetter
            from typing import NamedTuple

            import doors


            def by_object(module):
                return module.one_way()


            def by_text(name):
                return getattr(doors, "two_way")(), getattr(doors, "three" + name)(), importlib.import_module("doors").four_way()


            def five_way():
                return globals()["five_way"]


            class Proxy:
                def __init__(self, inner):
                    self.inner = inner

                def __getattr__(self, name):
                    return getattr(self.inner, name)


            @dataclass
            class Point:
                px: int


            class Pair(NamedTuple):
                left: int


            class Row:
                aa = 1
                bb = 2


            def fields(row: Row, pair: Pair):
                left, = pair
                return by_object(doors), Point(1), Pair(1), attrgetter("aa", "bb")(row)
            """,
    }

    @classmethod
    def setUpClass(cls):
        cls.project = Project(cls.FILES)
        cls.project.load()

    @classmethod
    def tearDownClass(cls):
        cls.project.close()

    def test_module_as_an_object(self):
        for name in ("one_way", "two_way", "three_way", "four_way", "five_way"):
            self.assertFalse(self.project.ask("callers", name)[1], name)

    def test_import_is_a_use(self):
        self.assertEqual(self.project.ask("uses", "lone"), (["package/__init__.py:1", "user.py:1", "user.py:5"], True))
        self.assertEqual(self.project.ask("callers", "lone"), (["user.py:5"], True))

    def test_fields_by_position(self):
        self.assertFalse(self.project.ask("writers", "Point.px")[1])
        self.assertFalse(self.project.ask("readers", "Pair.left")[1])
        self.assertFalse(self.project.ask("readers", "Row.bb")[1])

    def test_any_attribute_of_any_object(self):
        graph = self.project.load().graph
        answer = graph.callers(graph.find("Plain.hello")[0])
        self.assertEqual([(place.path, place.line) for place in answer.limits], [("ways.py", 26)])

    def test_base_from_both_branches(self):
        for name, places in (("One.go", ["use.py:5?"]), ("Two.go", ["use.py:5?"]), ("Two.__init__", ["use.py:5?"])):
            self.assertEqual(self.project.ask("callers", name)[0], places, name)

    def test_method_named_in_a_list_only(self):
        """list_display = ["total"]: a method whose name is in a text is not "called only from here", even when somebody calls it."""
        project = Project({"m.py": """\
            class Table:
                columns = ["total", "used"]

                def total(self):
                    return 1

                def used(self):
                    return 2

                def lonely(self):
                    return 3


            def go():
                return Table().used()
            """})
        self.addCleanup(project.close)
        project.load()
        self.assertEqual(project.ask("callers", "Table.total"), ([], False))
        self.assertEqual(project.ask("callers", "Table.used"), (["m.py:15"], False))
        self.assertEqual(project.ask("callers", "Table.lonely"), ([], True))

    def test_object_that_hands_on_every_name(self):
        """Proxy(Real()).area(): the class of the object has no such method, but it has __getattr__."""
        project = Project({"m.py": """\
            class Real:
                def area(self):
                    return 1


            class Proxy:
                def __init__(self, inner):
                    self.inner = inner

                def __getattr__(self, name):
                    return getattr(self.inner, name)


            class Plain:
                pass


            def go():
                return Proxy(Real()).area()


            def wrong():
                return Plain().area()
            """})
        self.addCleanup(project.close)
        project.load()
        self.assertEqual(project.ask("callers", "Real.area")[0], ["m.py:19?"])

    def test_one_type_of_several(self):
        """The engine infers a type from the first value: the answer must name the place for objects of other classes too."""
        project = Project({"m.py": """\
            from typing import Protocol


            class Idle:
                def step(self):
                    return 1


            class Running:
                def step(self):
                    return 2


            class Machine:
                def __init__(self):
                    self.state = Idle()

                def start(self):
                    self.state = Running()

                def tick(self):
                    return self.state.step()


            class Door:
                def area(self):
                    return 1


            class Window:
                def area(self):
                    return 2


            class Base:
                helper = Door

                def go(self):
                    return self.helper().area()


            class Sub(Base):
                helper = Window


            class HasColor(Protocol):
                def color(self) -> int: ...


            class Wall:
                def color(self) -> int:
                    return 3


            def paint(thing: HasColor):
                return thing.color()


            def total():
                items = []
                items.append(Door())
                items.append(Window())
                return paint(Wall()), [item.area() for item in items]


            class Late:
                def __init__(self):
                    self.door = None

                def set(self):
                    self.door = Wall()

                def ask(self):
                    return self.door.color()
            """})
        try:
            project.load()
            with open(os.path.join(project.root, "m.py"), encoding="utf-8") as handle:
                lines = handle.read().split("\n")
            found = {name: [lines[int(place.rstrip("?").partition(":")[2]) - 1].strip() + place[-1:].strip("0123456789")
                            for place in project.ask("callers", name)[0]] for name in ("Running.step", "Window.area", "Wall.color")}
            self.assertEqual(found, {"Running.step": ["return self.state.step()?"],
                                     "Window.area": ["return self.helper().area()?", "return paint(Wall()), [item.area() for item in items]?"],
                                     "Wall.color": ["return thing.color()?", "return self.door.color()?"]})
        finally:
            project.close()

    def test_not_all_callers_are_known(self):
        for name in ("urls", "main", "Panel.show", "Panel.__str__", "Meta.__init__", "Tab.__init__", "success", "Panel.plain"):
            self.assertFalse(self.project.ask("callers", name)[1], name)

    def test_all_callers_are_known(self):
        for name in ("staff", "tell", "Plain.hello"):
            self.assertTrue(self.project.ask("callers", name)[1], name)

    def test_object_of_its_own_class(self):
        self.assertEqual(self.project.ask("callers", "Wide.__init__")[0], ["views.py:28?", "views.py:31?"])


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class Command(unittest.TestCase):
    def setUp(self):
        self.project = Project({"shapes.py": SHAPES, "uses.py": USES})
        self.addCleanup(self.project.close)

    def ask(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = command.main([*arguments, "--root", self.project.root])
        return code, output.getvalue()

    def test_text(self):
        code, text = self.ask("callers", "Shape.show")
        self.assertEqual(code, 0)
        self.assertIn("shapes.py:32 in Square.show", text)
        self.assertIn("no other place seen", text)

    def test_odd_arguments(self):
        """The sign ², a byte outside UTF-8 and a word instead of a number get an answer, not a Python error."""
        for arguments in (["find", "shapes.py:\u00b2"], ["find", "\udcff"], ["callers", "Shape.show", "--limit", "many"]):
            self.assertIn(self.ask(*arguments)[0], (0, 1, 2), arguments)

    def test_long_chain_of_additions(self):
        """A sum of 1500 terms is not "a file with an error"."""
        self.project.write("long.py", "from shapes import lonely\n\n\ndef total():\n    return " + " + ".join(["lonely()"] * 1500) + "\n")
        self.assertIsNone(self.project.load().problem)
        self.assertEqual(len(self.project.ask("callers", "lonely")[0]), 1500)

    def test_several_definitions_are_listed(self):
        _code, text = self.ask("callers", "area")
        self.assertIn("4 definitions fit", text)

    def test_no_engine(self):
        """One line with the whole install command, an answer with «possible» and an exit code of its own, not a Python error."""
        with mock.patch.object(engine, "program", return_value=None), mock.patch.dict(os.environ):
            os.environ.pop(engine.ENGINE_VARIABLE, None)
            code, text = self.ask("callers", "Square.area")
        self.assertEqual((code, text.count("pyrefly")), (command.NO_ENGINE, 1))
        self.assertRegex(text.split("\n")[0], r'pyrefly is not installed: (\S+ -m pip install --upgrade|uv tool install --force --python \S+|uv pip install --python \S+ --upgrade) "/[^"]+"$')
        self.assertIn("uses.py:5 in of_square (possible: ", text)

    def test_the_installer_of_this_environment(self):
        """An environment of uv has no pip: a command with pip would only fail."""
        python = sys.executable.replace(os.sep, "/")
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(engine.sys, "prefix", folder), mock.patch.object(engine, "package_source", return_value="raccode"):
            self.assertEqual(engine.install_command(), "{} -m pip install --upgrade raccode".format(python) if importlib.util.find_spec("pip")
                             else "uv pip install --python {} --upgrade raccode".format(python))
            with mock.patch.object(engine.importlib.util, "find_spec", return_value=None):
                self.assertEqual(engine.install_command(), "uv pip install --python {} --upgrade raccode".format(python))
            with open(os.path.join(folder, "uv-receipt.toml"), "w", encoding="utf-8"):
                self.assertEqual(engine.install_command(), "uv tool install --reinstall raccode")

    def test_the_python_of_the_project(self):
        """Not that of this package, which lies in site-packages too, and none that is too old for the stubs."""
        own = "/tool/lib/python3.14/site-packages/raccode/stubs"
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(engine, "own_stubs", return_value=[own]):
            windows = os.path.join(folder, "Lib", "site-packages")
            for packages, version in (([own, "/p/.venv/lib/python3.12/site-packages"], "3.12"), ([own, "/p/.venv/lib/python3.8/site-packages"], "3.11"),
                                      ([own], None), ([own, windows], None)):
                self.assertEqual(engine.python_version(packages), version, packages)
            for line, version in (("version = 3.13.1", "3.13"), ("version_info = 3.10.4.final.0", "3.11"), ("home = C:\\Python", None)):
                with open(os.path.join(folder, "pyvenv.cfg"), "w", encoding="utf-8") as handle:
                    handle.write(line + "\n")
                self.assertEqual(engine.python_version([own, windows]), version, line)

    def test_engine_named_wrongly(self):
        with mock.patch.dict(os.environ, {engine.ENGINE_VARIABLE: os.path.join(self.project.root, "nothing")}):
            code, text = self.ask("callers", "Shape.show")
        self.assertEqual(code, command.NO_ENGINE)
        self.assertIn(engine.ENGINE_VARIABLE, text)

    def test_code_of_the_project_before_the_tests(self):
        """Places in tests are a number for a file, each on its line only with --tests; a definition from the tests is shown in full."""
        self.project.write("tests/test_shapes.py", "from shapes import Square\n\n\ndef helper():\n    return Square(1).area()\n\n\n"
                                                   "def test_one():\n    assert Square(2).area() == 4 and helper()\n")
        _code, text = self.ask("callers", "Square.area")
        self.assertNotIn("tests/test_shapes.py:", text)
        self.assertIn("in tests 2 places (--tests lists them): tests/test_shapes.py 2", text)
        text = self.ask("callers", "Square.area", "--tests")[1]
        self.assertIn("tests/test_shapes.py:5", text)
        self.assertLess(text.index("uses.py:"), text.index("tests/test_shapes.py:"))
        self.assertIn("tests/test_shapes.py:9", self.ask("callers", "helper")[1])

    def test_tests_nearest_first(self):
        """A direct test comes before a test through a function; more than a third of the tests of the project: a phrase instead of a list."""
        self.project.write("work.py", "def core():\n    return 1\n\n\ndef through():\n    return core()\n")
        body = "from work import core, through\n\n\ndef test_a_far():\n    through()\n\n\ndef test_b_near():\n    core()\n"
        self.project.write("tests/test_work.py", body)
        self.project.write("tests/test_other.py", "\n\n".join("def test_{}():\n    pass\n".format(number) for number in range(60)))
        code, text = self.ask("tests", "core")
        self.assertEqual(code, 0)
        self.assertIn("reach it by certain calls, 2 tests, the nearest first:\n  tests/test_work.py: test_b_near\n  tests/test_work.py (through 1 more): test_a_far\n", text)
        self.project.write("tests/test_zz.py", "from work import core\n\n\ndef test_z():\n    core()\n")
        self.project.write("tests/test_work.py", body + "\n\ndef test_c_near():\n    core()\n")
        graph = self.project.load().graph
        found = reach.Reach(graph).ranked_tests(graph.find("work.py::core")[0])[0]
        self.assertEqual([test.name for test, _state, _steps in found], ["test_b_near", "test_z", "test_c_near", "test_a_far"])   # one from every file
        self.project.write("tests/test_many.py", "from work import core\n\n\n" + "\n\n".join("def test_m{}():\n    core()\n".format(number) for number in range(50)))
        text = self.ask("tests", "core")[1]
        self.assertIn("54 of 114 tests of the project may run it: too many to choose from", text)
        self.assertLessEqual(text.count("\n"), 40)

    def test_unknown_name(self):
        self.assertEqual(self.ask("callers", "nothing_like_this")[0], 1)


if __name__ == "__main__":
    unittest.main()
