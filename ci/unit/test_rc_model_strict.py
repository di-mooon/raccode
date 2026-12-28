"""The project model (model/*.py) answers None when the code does not prove the answer: one small case per way to be wrong."""
import ast
import tempfile
import unittest
from pathlib import Path

from load_modules import load

rc_model = load("src/raccode/model/api.py")


def project(case, files):
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    for name, text in files.items():
        path = Path(folder.name, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return rc_model.ProjectModel(folder.name, cache_dir=False)


HEAD = "import enum\nfrom contextlib import suppress\nfrom typing import Optional\n\n"
NODE = "class Node:\n    def __init__(self, parent: Optional['Node']):\n        self.parent = parent\n\n"
TYPES = {   # code whose last call probe(x) is asked for: text of the type, None: not known
    "a value of an earlier round": (NODE + "def f(x: Optional[Node]):\n    if x is None:\n        return\n    while True:\n        probe(x)\n        x = x.parent\n",
                                    "a.Node | None"),
    "an attribute set later in the loop": (NODE + "def f(n: Node, xs):\n    if n.parent is not None:\n        for x in xs:\n            probe(n.parent)\n"
                                           "            n.parent = None\n", "a.Node | None"),
    "an error ended by with": ("def f(d):\n    x = None\n    with suppress(KeyError):\n        x = int(d['k'])\n    probe(x)\n", "builtins.int | None"),
    "an error ended by a manager of the project": (
        "class quiet:\n    def __enter__(self):\n        pass\n    def __exit__(self, *a):\n        return True\n\n"
        "def f(d):\n    x = None\n    with quiet():\n        x = int(d['k'])\n    probe(x)\n", "builtins.int | None"),
    "a wrapper that may return nothing": ("def deco(f):\n    def wrapper(*a):\n        if a:\n            return f(*a)\n    return wrapper\n\n"
                                          "@deco\ndef one() -> int:\n    return 1\n\nprobe(one())\n", None),
    "a wrapper that gives the result on": ("def deco(f):\n    def wrapper(*a):\n        return f(*a)\n    return wrapper\n\n"
                                           "@deco\ndef one() -> int:\n    return 1\n\nprobe(one())\n", "builtins.int"),
    "an async wrapper of a plain function": ("def deco(f):\n    async def wrapper(*a):\n        return await f(*a)\n    return wrapper\n\n"
                                             "@deco\ndef one() -> int:\n    return 1\n\nprobe(one())\n", None),
    "isinstance with None": ("def f(x: Optional[int]):\n    if isinstance(x, (int, type(None))):\n        probe(x)\n", "builtins.int | None"),
    "a counter that becomes a float": ("class A:\n    def __init__(self):\n        self.n = 0\n    def add(self):\n        self.n += 1.5\n\nprobe(A().n)\n", None),
    "a counter": ("class A:\n    def __init__(self):\n        self.n = 0\n    def add(self):\n        self.n += 1\n\nprobe(A().n)\n", "builtins.int"),
    "an attribute set from outside": ("class A:\n    n = 0\n\ndef reset(a: A):\n    a.n = None\n\nprobe(A().n)\n", "builtins.int | None"),
    "a class that answers any name": ("class A:\n    v = 'a'\n    def __getattribute__(self, name):\n        return 5\n\nprobe(A().v)\n", None),
    "a value made in __new__": ("class A(enum.Enum):\n    X = (1, 'x')\n    def __new__(cls, code, text):\n        made = object.__new__(cls)\n"
                                "        made._value_ = code\n        return made\n\nprobe(A.X.value)\n", None),
    "auto() of the project": ("class A(enum.Enum):\n    @staticmethod\n    def _generate_next_value_(name, start, count, last) -> str:\n        return name\n"
                              "    X = enum.auto()\n\nprobe(A.X.value)\n", "builtins.str"),
    "a value property of an enum": ("class A(enum.Enum):\n    X = 'x'\n    @property\n    def value(self) -> int:\n        return 5\n\nprobe(A.X.value)\n", "builtins.int"),
    "a class made by a call": ("Color = enum.Enum('Color', 'RED BLUE')\nprobe(Color)\n", None),
    "two functions of one name": ("import sys\nif sys.platform == 'x':\n    def f() -> int:\n        return 1\nelse:\n    def f() -> str:\n        return ''\n\nprobe(f())\n",
                                  None),
    "super() with another class in between": (
        "class Root:\n    def f(self):\n        return 1\nclass A(Root):\n    def g(self):\n        probe(super().f())\nclass B(Root):\n    def f(self):\n"
        "        return ''\nclass C(A, B):\n    pass\n", None),
    "a computed base comes first": ("def make():\n    return object\nclass Root:\n    x = 1\nclass A(make(), Root):\n    pass\n\nprobe(A().x)\n", None),
    "a name added to many times": ("def f(xs):\n    out = []\n" + "    for x in xs:\n        out += [x]\n" * 40 + "    probe(out)\n", "builtins.list[?]"),
    "one step after x += 1.5": ("def f():\n    x = 1\n    x += 1.5\n    probe(x)\n", "builtins.float"),
}


class Types(unittest.TestCase):
    def test_answers(self):
        for name, (code, expected) in TYPES.items():
            with self.subTest(name):
                model = project(self, {"a.py": HEAD + code})
                calls = [node for node in ast.walk(model.tree("a.py")) if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "probe"]
                found = model.type_of(calls[0].args[0], "a.py")
                self.assertEqual(str(found) if found is not None else None, expected)

    def test_names_that_need_each_other(self):
        """Many bindings in a loop that depend on each other: an answer in a moment, not all orders of them."""
        body = "".join("        a{0} = step(a{1})\n        a{1} = step(a{0})\n".format(index, (index + 1) % 12) for index in range(12))
        code = "def step(x):\n    return x\n\ndef f(xs):\n    " + " = ".join("a%d" % index for index in range(12)) + " = 1\n    for x in xs:\n" + body
        model = project(self, {"a.py": code + "    print(a3)\n"})
        for node in ast.walk(model.tree("a.py")):
            if isinstance(node, ast.Name):
                model.type_of(node, "a.py")
        self.assertLess(model.types._work, 10000)


SETTINGS = "INSTALLED_APPS = ['shop']\nROOT_URLCONF = 'conf.urls'\n"
REST = "from rest_framework.permissions import AllowAny, IsAdminUser\nfrom rest_framework.views import APIView\n\n"


class Permissions(unittest.TestCase):
    def view(self, code, settings=SETTINGS, **more):
        files = {"conf/__init__.py": "", "conf/settings.py": settings, "shop/__init__.py": "", "shop/views.py": REST + code}
        files = {name: text for name, text in files.items() if text is not None}
        model = project(self, {**files, **more})
        view = model.django.view("shop.views.V")
        return [name.rsplit(".", 1)[1] for name in view.permissions] if view.permissions is not None else None, view.permissions_source

    def test_class_body(self):
        for code, expected in (
                ("class V(APIView):\n    permission_classes = [AllowAny]\n    permission_classes = [IsAdminUser]\n", (["IsAdminUser"], "own")),
                ("class V(APIView):\n    if AllowAny:\n        permission_classes = [AllowAny]\n    else:\n        permission_classes = [IsAdminUser]\n", (None, "own")),
                ("class V(APIView):\n    permission_classes = [AllowAny]\n    permission_classes += [IsAdminUser]\n", (None, "own")),
                ("class V(APIView):\n    @property\n    def permission_classes(self):\n        return [IsAdminUser]\n", (None, "method")),
                ("class B(APIView):\n    def get_permissions(self):\n        return [IsAdminUser()]\n\nclass V(B):\n    permission_classes = [AllowAny]\n", (None, "method")),
                ("ALL = [AllowAny]\nALL.append(IsAdminUser)\n\nclass V(APIView):\n    permission_classes = ALL\n", (None, "own"))):
            with self.subTest(code):
                self.assertEqual(self.view(code), expected)

    def test_default_needs_the_settings(self):
        code, listed = "class V(APIView):\n    pass\n", "'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAdminUser']"
        self.assertEqual(self.view(code), (["AllowAny"], "default"))
        self.assertEqual(self.view(code, None), (None, None))
        self.assertEqual(self.view(code, SETTINGS + "REST_FRAMEWORK = {" + listed + "}\n"), (["IsAdminUser"], "default"))
        self.assertEqual(self.view(code, **{"conf/parts/rest.py": "REST_FRAMEWORK = {" + listed + "}\n"}), (["IsAdminUser"], "default"))
        for change in ("REST_FRAMEWORK.update({" + listed + "})\n", "REST_FRAMEWORK['DEFAULT_PERMISSION_CLASSES'] = []\n"):
            self.assertEqual(self.view(code, SETTINGS + "REST_FRAMEWORK = {}\n" + change), (None, None))
        self.assertEqual(self.view(code, SETTINGS + "REST_FRAMEWORK = {}\nREST_FRAMEWORK['PAGE_SIZE'] = 5\n"), (["AllowAny"], "default"))


class Models(unittest.TestCase):
    HEAD = "from django.conf import settings\nfrom django.db import models\n\n"

    def test_user_model_of_a_library(self):
        code = self.HEAD + "class Note(models.Model):\n    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n"
        model = project(self, {"app/__init__.py": "", "app/models.py": code})
        self.assertIsNone(model.django.user_model)
        self.assertIsNone(model.django.model("app.models.Note").relations["user"].target)

    def test_inherited_relation_is_of_the_app_of_the_child(self):
        category = "class Category(models.Model):\n    pass\n\n"
        model = project(self, {
            "common/__init__.py": "", "shop/__init__.py": "",
            "common/models.py": self.HEAD + category + "class Described(models.Model):\n    category = models.ForeignKey('Category', on_delete=models.CASCADE)\n"
                                                       "    class Meta:\n        abstract = True\n",
            "shop/models.py": self.HEAD + "from common.models import Described\n\n" + category + "class Item(Described):\n    pass\n"})
        self.assertEqual(model.django.model("shop.models.Item").relations["category"].target, "shop.models.Category")
        self.assertIsNone(model.django.model("common.models.Described").relations["category"].target)

    def test_default_related_name(self):
        model = project(self, {"app/__init__.py": "", "app/models.py": self.HEAD + (
            "class Person(models.Model):\n    pass\n\nclass Line(models.Model):\n    person = models.ForeignKey(Person, on_delete=models.CASCADE)\n"
            "    class Meta:\n        default_related_name = 'bought'\n")})
        django = model.django
        self.assertIsNotNone(django.path("app.models.Person", "bought"))
        self.assertIsNone(django.path("app.models.Person", "line"))

    def test_field_in_branches_and_unknown_manager(self):
        model = project(self, {"app/__init__.py": "", "app/models.py": self.HEAD + (
            "class A(models.Model):\n    if settings.X:\n        a = models.CharField(max_length=5, null=True)\n    else:\n"
            "        a = models.CharField(max_length=9, null=True)\n    b = models.CharField(max_length=5)\n    b = models.IntegerField()\n"
            "    objects = make_manager()\n")})
        info = model.django.model("app.models.A")
        self.assertEqual((info.fields["a"].null, info.fields["a"].max_length, info.fields["b"].type), (True, None, "IntegerField"))
        self.assertEqual((info.managers, info.default_manager), ({}, None))


class Calls(unittest.TestCase):
    def test_constructor_and_renamed_function(self):
        model = project(self, {"p/__init__.py": "", "p/a.py": "class A:\n    def __init__(self):\n        pass\n\nclass B(A):\n    def __init__(self):\n"
                                                              "        super().__init__()\n\ndef helper():\n    pass\n\nA()\n",
                               "p/b.py": "from .a import helper as h\nh()\n"})
        made = model.class_info("p.a.A").own_methods["__init__"]
        self.assertEqual([site.line for site in model.callers(made)], [7, 12])
        self.assertEqual([site.line for site in model.possible_callers(made)], [7, 12])
        self.assertEqual([(site.file, site.line) for site in model.callers(model.function_info("p.a.helper"))], [("p/b.py", 2)])

    def test_routes_with_computed_dependencies(self):
        model = project(self, {"main.py": (
            "from fastapi import APIRouter, Depends, FastAPI\ndef auth(): pass\nCOMMON = [Depends(auth)]\napp = FastAPI()\n"
            "one = APIRouter(dependencies=[*COMMON])\ntwo = APIRouter(dependencies=load())\n"
            "@one.get('/a')\ndef a(): pass\n@two.get('/b')\ndef b(): pass\n@app.get('/c')\ndef c(): pass\n"
            "app.include_router(one)\napp.include_router(two)\n")})
        found = {route.function.name: (route.router_dependencies, route.dependencies_known) for route in model.web.routes}
        self.assertEqual(found, {"a": (["main.auth"], True), "b": ([], False), "c": ([], True)})

    def test_path_with_keywords_only(self):
        model = project(self, {"conf/__init__.py": "", "conf/urls.py": (
            "from django.urls import include, path\nfrom . import views\nurlpatterns = [path(route='a/', view=views.a, name='a'),\n"
            "    path(PREFIX, include([path('b/', views.a)]))]\n"), "conf/views.py": "def a(request):\n    pass\n"})
        self.assertEqual([url.route for url in model.django.urls], ["a/", None])

    def test_routes_added_later(self):
        model = project(self, {"conf/__init__.py": "", "conf/settings.py": "ROOT_URLCONF = 'conf.urls'\n", "conf/views.py": "def a(request):\n    pass\n",
                               "conf/more.py": "from django.urls import path\nfrom . import views\nurlpatterns = [path('m/', views.a)]\n",
                               "conf/urls.py": (
            "from django.urls import include, path\nfrom . import views\nurlpatterns = [path('a/', views.a), path('x/', include('conf.more'))]\n"
            "urlpatterns += [path('b/', views.a)]\nurlpatterns = [path('auth/', include(urlpatterns))]\nurlpatterns.append(path('c/', views.a))\n"
            "loop = [path('l/', include(loop))]\nurlpatterns += loop\n")})
        self.assertEqual([url.full_route for url in model.django.urls], ["auth/x/m/", "auth/a/", "auth/b/", "c/"])
        model = project(self, {"conf/__init__.py": "", "conf/views.py": "def a(request):\n    pass\n", "conf/urls.py": (
            "from django.urls import path\nfrom . import views\nurlpatterns = [path('a/', views.a)]\nurlpatterns = arrange(urlpatterns, 'v1/')\n")})
        self.assertEqual([(url.view, url.route) for url in model.django.urls], [("conf.views.a", None)])

    def test_attribute_set_by_a_with_statement(self):
        model = project(self, {"a.py": "class A:\n    def __init__(self):\n        with open('x') as self.file:\n            pass\n\ndef f(a: A):\n    with open('y') as a.file:\n        pass\n"
                                       "    a.left, a.right = 1, 2\n    for a.item in [1]:\n        pass\n"})
        self.assertEqual(model.class_info("a.A").own_attributes["file"].line, 3)
        for name, lines in (("file", [3, 7]), ("left", [9]), ("right", [9]), ("item", [10])):
            self.assertEqual(sorted(statement.lineno for _receiver, _value, statement, _file in model.stores_of(name)), lines, name)

    def test_answer_does_not_depend_on_the_questions_before(self):
        steps = "".join("    a{0} = sorted(list(a{1}) + list(a{1}))\n".format(number, number - 1) for number in range(1, 40))
        files = {"a.py": "def f():\n    a0 = [1]\n" + steps + "    return a39\n"}
        cold, warm = project(self, files), project(self, files)
        for statement in warm.tree("a.py").body[0].body[:-1]:
            warm.type_of(statement.value, "a.py")
        found = [str(model.type_of(model.tree("a.py").body[0].body[-1].value, "a.py")) for model in (cold, warm)]
        self.assertEqual(found, ["builtins.list[builtins.int]"] * 2)

    def test_type_statement_and_folder_named_like_a_library(self):
        files = {"b.py": "from alembic import env, op\nfrom a import Row, Same\n\n\ndef f(row: Row, same: Same):\n    probe(row, same.v, op, env)\n", "alembic/env.py": "x = 1\n",
                 "a.py": "class Node:\n    v: int\n\n\ntype Row = dict[str, int]\ntype Same = Node\n" if hasattr(ast, "TypeAlias") else "class Node:\n    v: int\n\n\nRow = dict[str, int]\nSame = Node\n"}
        model = project(self, files)
        call = next(node for node in ast.walk(model.tree("b.py")) if isinstance(node, ast.Call))
        self.assertEqual([str(model.type_of(node, "b.py")) for node in call.args[:2]], ["builtins.dict[builtins.str, builtins.int]", "builtins.int"])
        self.assertEqual([model.resolve(node, "b.py").external for node in call.args[2:]], ["alembic", None])   # env.py is in the folder, op is not

    def test_value_made_from_itself_in_a_loop(self):
        """The answer is the same whichever part is asked for first."""
        code = ("class Group:\n    pass\n\n\nclass Node:\n    up: 'Node'\n    parent: Group\n\n\ndef f(row: Node, other: Node, n):\n"
                "    while n:\n        row = row.up\n    while n:\n        other = other.parent\n    return row, other\n")
        for backwards in (False, True):
            model = project(self, {"a.py": code})
            nodes = [node for node in ast.walk(model.tree("a.py").body[-1]) if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load)]
            found = {ast.unparse(node): model.type_of(node, "a.py") for node in (reversed(nodes) if backwards else nodes) if node.lineno > 10}
            self.assertEqual({name: str(found[name]) for name in ("row", "row.up", "other", "other.parent")},
                             {"row": "a.Node", "row.up": "a.Node", "other": "None", "other.parent": "None"})

    def test_long_chain_and_circle_of_parts(self):
        names = "".join("    a{} = sorted(list(a{}) + list(a{}))\n".format(index, index - 1, index - 1) for index in range(1, 300))
        circle = "".join("    def m{0}(self):\n        self.v{0} = self.m{1}() + self.m{2}()\n        return self.v{1} or self.v{2}\n".format(index, (index + 1) % 60, (index + 7) % 60)
                         for index in range(60))
        model = project(self, {"a.py": "class A:\n" + circle + "\n\ndef f(a: A):\n    a0 = [1]\n" + names + "    probe(a299, a.v5, a.m3())\n"})
        call = model.tree("a.py").body[-1].body[-1].value
        self.assertEqual([str(model.type_of(node, "a.py")) for node in call.args], ["builtins.list[builtins.int]", "None", "None"])


if __name__ == "__main__":
    unittest.main()
