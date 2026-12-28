"""Unit tests of the type engine of the project model: model/types.py, model/members.py, model/calls.py, model/scopes.py.

Each case is a small module; its last line «probe(<expression>)» is asked for its type. «?» stands for «not known»."""
import ast
import tempfile
import unittest
from pathlib import Path

from load_modules import load

rc_model = load("src/raccode/model/api.py")

CLASSES = '''
import contextlib, copy, datetime, enum, re, subprocess
from dataclasses import dataclass
from typing import Optional, Union, TypedDict, Self

class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"

class Node:
    kind = None
    label: str | None = None
    def __init__(self, parent: Optional["Node"] = None):
        self.parent = parent
        self.size = 0
        self.items = []
        self.name = "x"
        self.unknown = compute()
        self.late = None
    def me(self):
        return self
    @classmethod
    def make(cls):
        return cls()
    def half(self):
        if self.size:
            return "big"
    @property
    def title(self):
        return self.name.upper()
    async def load(self) -> "Node":
        return self
    def mixed(self):
        return 1 if self.size else "x"
    def stub(self):
        raise NotImplementedError

class Leaf(Node):
    def half(self):
        return "leaf"

@dataclass
class Point:
    x: int
    tag: Optional[str] = None

class Row(TypedDict):
    a: int

@contextlib.contextmanager
def opened():
    yield Point(1)

def compute(): return anything()
def numbers() -> list[int]: ...
def pair(): return Node(), 5
def many():
    yield Leaf()
'''


class Types(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def check(self, code, expected):
        Path(self.folder.name, "m.py").write_text(CLASSES + code + "\n", encoding="utf-8")
        model = rc_model.ProjectModel(self.folder.name, cache_dir=False)
        self.assertIsNotNone(model.tree("m.py"), code)
        probe = [node for node in ast.walk(model.tree("m.py"))
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "probe"][-1]
        found = model.type_of(probe.args[0], "m.py")
        self.assertEqual(str(found).replace("builtins.", "") if found is not None else "?", expected, code)

    def test_literals_and_operators(self):
        for code, expected in (
                ("probe(1)", "int"), ("probe(f'{x}')", "str"), ("probe([1, 2])", "list[int]"), ("probe([1, 'a'])", "list[?]"),
                ("probe({'a': 1})", "dict[str, int]"), ("probe(1 / 2)", "float"), ("probe('%s' % x)", "str"), ("probe(1 + 2.0)", "float"),
                ("probe(x == 1)", "?"), ("probe(1 == 2)", "bool"), ("probe(x in y)", "bool"), ("probe(not x)", "bool"),
                ("probe(datetime.datetime.now() - datetime.timedelta(days=1))", "datetime.datetime"),
                ("probe([n.name for n in [Node()]])", "list[str]"), ("probe(1 if x else None)", "int | None"),
                ("probe(1 if x else 'a')", "?")):
            with self.subTest(code):
                self.check(code, expected)

    def test_library_results(self):
        for code, expected in (
                ("probe(re.match('a', x))", "re.Match[str] | None"), ("probe({'a': 1}.get('b'))", "int | None"),
                ("probe({'a': 1}.get('b', 2))", "int"), ("probe(subprocess.run(['x']))", "subprocess.CompletedProcess"),
                ("probe(open('x'))", "io.TextIOWrapper"), ("probe(open('x', 'rb'))", "io.BufferedReader"), ("probe(open('x', mode))", "?"),
                ("probe(' a '.strip().split(','))", "list[str]"), ("probe(getattr(x, 'y'))", "?"),
                ("probe(sorted({'a': 1}))", "list[str]"), ("probe(copy.copy(Node()))", "m.Node"),
                ("probe(max([1, 2], default=None))", "int | None"), ("import json\nprobe(json.loads('1'))", "?")):
            with self.subTest(code):
                self.check(code, expected)

    def test_objects_of_the_project(self):
        for code, expected in (
                ("probe(Node().size)", "int"), ("probe(Node().parent)", "m.Node | None"), ("probe(Node().unknown)", "?"),
                ("probe(Node().late)", "?"), ("probe(Node().kind)", "?"), ("probe(Node().label)", "str | None"), ("probe(Node().title)", "str"),
                ("probe(Leaf().me())", "m.Leaf"), ("probe(Leaf.make())", "m.Leaf"), ("probe(Node().half())", "str | None"),
                ("probe(Leaf().half())", "str"), ("probe(Node().mixed())", "?"), ("probe(Node().stub())", "?"),
                ("probe(Point(1).x)", "int"), ("probe(Point(1).tag)", "str | None"), ("probe(Color.RED)", "m.Color"),
                ("probe(Color.RED.value)", "str"), ("probe(pair()[1])", "int"), ("probe(Node().load())", "coroutine collections.abc.Coroutine[m.Node]"),
                ("async def f():\n    probe(await Node().load())", "m.Node"), ("probe(numbers())", "list[int]"), ("probe(missing())", "?")):
            with self.subTest(code):
                self.check(code, expected)

    def test_annotations(self):
        for code, expected in (
                ("def f(a: int):\n    probe(a)", "int"), ("def f(a: Union[int, str]):\n    probe(a)", "?"), ("def f(a):\n    probe(a)", "?"),
                ("def f(a: 'Node | None'):\n    probe(a)", "m.Node | None"), ("def f(a: int = None):\n    probe(a)", "int | None"),
                ("def f(*a: int, **b: str):\n    probe((a, b))", "tuple[tuple[int, Ellipsis], dict[str, str]]"),
                ("def f(a: dict[str, list[Node]]):\n    probe(a['x'][0])", "m.Node"), ("def f(a: type[Node]):\n    probe(a())", "m.Node"),
                ("Names = dict[str, int]\ndef f(a: Names):\n    probe(a)", "dict[str, int]")):
            with self.subTest(code):
                self.check(code, expected)

    def test_which_binding_reaches(self):
        for code, expected in (
                ("def f():\n    a = 1\n    a = 'x'\n    probe(a)", "str"), ("def f(c):\n    a = 1\n    if c:\n        a = 'x'\n    probe(a)", "?"),
                ("def f(c):\n    a = None\n    if c:\n        a = 1\n    probe(a)", "int | None"),
                ("def f(c):\n    if c:\n        a = 1\n    else:\n        a = 2\n    probe(a)", "int"),
                ("def f(c):\n    if c:\n        a = 'x'\n        return a\n    a = 2\n    probe(a)", "int"),
                ("def f():\n    try:\n        a = 1\n    except ValueError:\n        a = None\n    probe(a)", "int | None"),
                ("def f():\n    try:\n        a = 1\n    except ValueError:\n        return\n    probe(a)", "int"),
                ("def f(xs: list[Node]):\n    for a in xs:\n        probe(a)", "m.Node"),
                ("def f():\n    for i, a in enumerate([Node()]):\n        probe((i, a))", "tuple[int, m.Node]"),
                ("def f():\n    with opened() as a:\n        probe(a)", "m.Point"), ("def f():\n    a, b = pair()\n    probe(b)", "int"),
                ("def f(node: Node):\n    while node:\n        node = node.parent\n    probe(node)", "m.Node | None"),
                ("def f():\n    try:\n        pass\n    except (ValueError, KeyError) as e:\n        probe(e)", "?"),
                ("def f():\n    try:\n        pass\n    except ValueError as e:\n        probe(e)", "ValueError"),
                ("def f():\n    a = 1\n    def g():\n        nonlocal a\n        a = 'x'\n    probe(a)", "?"),
                ("def f():\n    a = 1\n    a += 1.5\n    probe(a)", "float"), ("def f():\n    for leaf in many():\n        probe(leaf)", "m.Leaf"),
                ("def f():\n    if (a := re.match('a', 'b')):\n        probe(a)", "re.Match[str]"),
                ("def f():\n    a = []\n    a.append(1)\n    a.append('x')\n    probe(a)", "list[?]"),
                ("a = 1\ndef g():\n    global a\n    a = 'x'\nprobe(a)", "?")):
            with self.subTest(code):
                self.check(code, expected)

    def test_none_is_ruled_out(self):
        head = "def f(a: Optional[Node]):\n"
        for body, expected in (
                ("    if a is None:\n        return\n    probe(a)", "m.Node"), ("    if not a:\n        raise ValueError\n    probe(a)", "m.Node"),
                ("    if a:\n        probe(a)", "m.Node"), ("    if a is None:\n        probe(a)", "m.Node | None"),
                ("    if a is None:\n        a = Node()\n    probe(a)", "m.Node"), ("    assert a\n    probe(a)", "m.Node"),
                ("    return a and probe(a)", "m.Node"), ("    if a.parent is None:\n        return\n    probe(a.parent)", "m.Node"),
                ("    if a.parent is None:\n        return\n    a = Node()\n    probe(a.parent)", "m.Node | None"),
                ("    if a is None:\n        log()\n    probe(a)", "m.Node | None"), ("    probe(a or Node())", "m.Node")):
            with self.subTest(body):
                self.check(head + body, expected)

    def test_factories_give_their_model(self):
        self.check("import factory\nclass NodeFactory(factory.Factory):\n    class Meta:\n        model = Node\nprobe(NodeFactory())", "m.Node")
        self.check("import factory\nclass NodeFactory(factory.Factory):\n    class Meta:\n        model = Node\n"
                   "probe(NodeFactory.create_batch(3))", "list[m.Node]")

    def test_unknown_decorator_hides_the_result(self):
        self.check("from lib import deco\n@deco\ndef g() -> int:\n    return 1\nprobe(g())", "?")
        self.check("import functools\ndef deco(f):\n    @functools.wraps(f)\n    def inner(*a):\n        return f(*a)\n    return inner\n"
                   "@deco\ndef g() -> int:\n    return 1\nprobe(g())", "int")


if __name__ == "__main__":
    unittest.main()
