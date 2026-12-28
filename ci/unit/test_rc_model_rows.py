"""Unit tests of model/rows.py: at most how many items an expression gives."""
import ast
import tempfile
import unittest
from pathlib import Path

from load_modules import load

rc_model = load("src/raccode/model/api.py")
rows = load("src/raccode/model/rows.py")


def project(case, files):
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    for name, text in files.items():
        path = Path(folder.name, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return rc_model.ProjectModel(folder.name, cache_dir=False)


MODELS = '''from django.db import models


class Kind(models.TextChoices):
    A = "a", "A"
    B = "b", "B"
    C = "c", "C"


class Tag(models.Model):
    name = models.CharField(max_length=5, unique=True)
    code = models.CharField(max_length=5, unique=True, null=True)


class Order(models.Model):
    number = models.IntegerField()
    year = models.IntegerField()
    tags = models.ManyToManyField(Tag)

    class Meta:
        unique_together = [("number", "year")]


class Line(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    position = models.IntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["order"], name="one", condition=models.Q(position=1)),
                       models.UniqueConstraint(fields=["order", "position"], name="two")]
'''
SETTINGS = "INSTALLED_APPS = ['shop']\nMIDDLEWARE = []\nLIMIT = 7\nHOSTS = ['a', 'b']\n"


class Bounds(unittest.TestCase):
    def test_bounds(self):
        cases = (
            ("Order.objects.all()", None), ("Order.objects.all()[:10]", (10, "slice")), ("Order.objects.order_by('pk')[5:8]", (3, "slice")),
            ("Order.objects.all()[:settings.LIMIT]", (7, "slice")), ("Order.objects.all()[:count]", (None, "slice")), ("Order.objects.all()[5:]", None),
            ("Order.objects.filter(pk=count.pk)", (1, "unique")), ("Order.objects.filter(number=1, year=2)", (1, "unique")),
            ("Order.objects.filter(number=1)", None), ("Order.objects.filter(pk__in=[1, 2, 3])", (3, "keys")),
            ("Order.objects.filter(pk=1, tags__name='a')", None),   # a join over many rows may repeat the order
            ("Order.objects.exclude(pk=1)", None), ("Order.objects.filter(pk__gt=1)", None), ("Order.objects.none()", (0, "literal")),
            ("Tag.objects.filter(name=count)", (1, "unique")), ("Tag.objects.filter(code=count)", None), ("Tag.objects.filter(code='x')", (1, "unique")),
            ("Line.objects.filter(order=order)", (None, "parent")), ("order.lines.all()", (None, "parent")), ("order.lines.all()[:2]", (2, "slice")),
            ("order.lines.filter(position=1)", (None, "parent")), ("Kind.values", (3, "choices")), ("Kind", (3, "choices")), ("settings.HOSTS", (2, "setting")),
            ("range(4)", (4, "range")), ("range(1, 10, 3)", (3, "range")), ("range(count)", None), ("[1, 2]", (2, "literal")), ("[1, *count]", None),
            ("enumerate(sorted([1, 2]))", (2, "literal")), ("zip(count, 'ab', [1])", (1, "literal")), ("{'a': 1, 'b': 2}.items()", (2, "literal")),
            ("fixed", (2, "literal")), ("grown", None), ("top()", (3, "slice")), ("NAMES", (2, "literal")), ("ADDED", None),
            ("Paginator(count, 25).page(1)", (25, "page")), ("[x for x in Kind.values if x]", (3, "choices")), ("count", None))
        code = ("from django.conf import settings\nfrom django.core.paginator import Paginator\nfrom .models import Kind, Line, Order, Tag\nNAMES = ['a', 'b']\nADDED = []\n"
                "ADDED.append(1)\n\n\ndef top():\n    return Order.objects.all()[:3]\n\n\ndef f(count, order: Order):\n    fixed = (1, 2)\n    grown = []\n"
                "    for x in count:\n        grown.append(x)\n" + "".join("    for probe in {}:\n        pass\n".format(source) for source, _expected in cases))
        model = project(self, {"conf/__init__.py": "", "conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": MODELS, "shop/a.py": code})
        probes = [node.iter for node in ast.walk(model.tree("shop/a.py")) if isinstance(node, ast.For) and getattr(node.target, "id", None) == "probe"]
        self.assertEqual(len(probes), len(cases))
        for node, (source, expected) in zip(probes, cases):
            with self.subTest(source):
                found = rows.row_bound(model, node, "shop/a.py")
                self.assertEqual(found and (found.limit, found.kind), expected)

    def test_no_bound_when_more_rows_are_possible(self):
        head = ("from django.conf import settings\nfrom django.core.paginator import Paginator\nfrom django.db.models import Count, F, Q\nfrom .models import Line, Order, Tag\n"
                "ROWS = [1]\nPAIR = (1, 2)\nNOTHING = None\n\n\nclass Shop:\n    items = []\n    pair = (1, 2)\n\n\ndef load():\n    global ROWS\n    ROWS = list(Order.objects.all())\n\n\n"
                "def fill(out):\n    out.append(1)\n\n\ndef steps():\n    yield 1\n    return []\n\n\ndef add(shop: Shop):\n    shop.items.append(1)\n\n\n"
                "def f(big, limit=None, shop: Shop = None):\n    {}\n    for probe in {}:\n        pass\n")
        one = "Order.objects.filter(pk=1)"
        cases = (   # a join gives the row once for each line of it
            ("pass", one + ".annotate(p=F('lines__position'))", None), ("pass", one + ".values(p=F('lines__position'))", None),
            ("pass", one + ".order_by(F('lines__position').desc())", None), ("pass", one + ".annotate(n=Count('lines'))", 1),
            ("pass", one + ".order_by('-lines')", None), ("pass", one + ".filter(Q(lines__position=1))", None), ("pass", one + ".filter(Q(year=1))", 1),
            ("pass", "Line.objects.filter(pk=1).order_by('order__year')", 1), ("pass", "Line.objects.filter(pk=1).order_by('order__lines')", None),
            ("pass", "Line.objects.filter(pk=1, order__tags=1)", None), ("pass", "Tag.objects.filter(pk=1, order__year=1)", None),
            ("rows = Order.objects.filter(lines__position=1)", "rows.filter(pk=1)", None), ("rows = Order.objects.filter(year=1)", "rows.filter(pk=1)", 1),
            ("pass", "big.filter(pk=1)", None), ("name = F('year')", "Order.objects.filter(pk=name)", None),
            # a container that something else may fill
            ("rows = []; fill(rows)", "rows", None), ("rows = []; other = rows", "rows", None), ("rows = []; add = rows.append", "rows", None),
            ("rows = [1]; print(len(rows))", "rows", 1), ("rows = [1]; rows[0] = 2", "rows", None), ("rows = [1]; print(rows[0] in rows)", "rows", 1),
            ("pass", "ROWS", None), ("pass", "PAIR", 2), ("pass", "shop.items", None), ("pass", "shop.pair", 2), ("pass", "steps()", None),
            ("pass", "Order.objects.all()[:None]", None), ("pass", "Order.objects.all()[:NOTHING]", None), ("pass", "Order.objects.all()[:limit]", None),
            ("limit = limit or 5", "Order.objects.all()[:limit]", "slice"), ("pages = Paginator(big, 5); pages.per_page = 50", "pages.page(1)", None))
        for before, source, expected in cases:
            with self.subTest(before + "; " + source):
                model = project(self, {"conf/__init__.py": "", "conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": MODELS,
                                       "shop/a.py": head.format(before, source)})
                node = next(node.iter for node in ast.walk(model.tree("shop/a.py")) if isinstance(node, ast.For) and getattr(node.target, "id", None) == "probe")
                found = rows.row_bound(model, node, "shop/a.py")
                self.assertEqual(found and (found.limit if found.limit is not None else found.kind), expected)

    def bound(self, code, files=None, settings=SETTINGS):
        """Bound of the first loop of shop/a.py whose variable is called probe."""
        whole = {"conf/__init__.py": "", "conf/settings.py": settings, "shop/__init__.py": "", "shop/models.py": MODELS, "shop/a.py": code, **(files or {})}
        model = project(self, whole)
        node = next(node.iter for node in ast.walk(model.tree("shop/a.py")) if isinstance(node, ast.For) and getattr(node.target, "id", None) == "probe")
        found = rows.row_bound(model, node, "shop/a.py")
        return found and (found.limit if found.limit is not None else found.kind)

    def test_value_that_names_another_column(self):
        head = "from django.db.models import F, Func, Sum, Window\nfrom .models import Line, Order, Tag\nPLACE = F('lines__position')\n\n\ndef place():\n    return F('lines__position')\n\n\ndef f(x):\n"
        for source, expected in (("Tag.objects.filter(name=F('code') + 'x')", None), ("Tag.objects.filter(name__in=[F('name')])", None), ("Tag.objects.filter(name__in=['a', x])", 2),
                                 ("Order.objects.filter(pk=1).annotate(p=PLACE)", None), ("Order.objects.filter(pk=1).annotate(p=place())", None), ("Order.objects.filter(pk=1).annotate(p=x)", None),
                                 ("Order.objects.filter(pk=1).annotate(p=Window(Sum('lines__position')))", None), ("Order.objects.filter(pk=1).annotate(p=Func(F('year'), function='unnest'))", None)):
            with self.subTest(source):
                self.assertEqual(self.bound(head + "    for probe in {}:\n        pass\n".format(source)), expected)

    def test_ordering_and_managers_of_the_project(self):
        models = MODELS + ("\n\nclass Sorted(models.Model):\n    kind = models.ForeignKey('Kindly', on_delete=models.CASCADE)\n\n    class Meta:\n        ordering = {}\n\n\n"
                           "class Kindly(models.Model):\n    class Meta:\n        ordering = ['sorted__pk']\n\n\nclass Wide(models.Manager):\n    def filter(self, *a, **k):\n"
                           "        return super().get_queryset()\n\n\nclass Doc(models.Model):\n    objects = Wide()\n")
        code = "from .models import Doc, Sorted\nfor probe in {}:\n    pass\n"
        for ordering, source, expected in (("['pk']", "Sorted.objects.filter(pk=1)", 1), ("['kind__sorted']", "Sorted.objects.filter(pk=1)", None),
                                           ("['kind']", "Sorted.objects.filter(pk=1)", None), ("['pk']", "Sorted.objects.filter(pk=1).order_by('kind')", None), ("['pk']", "Doc.objects.filter(pk=1)", None)):
            with self.subTest((ordering, source)):
                self.assertEqual(self.bound(code.format(source), {"shop/models.py": models.format(ordering)}), expected)

    def test_attribute_that_an_object_may_replace(self):
        for code in ("from dataclasses import dataclass\n@dataclass\nclass A:\n    items: tuple = ()\n", "from typing import NamedTuple\nclass A(NamedTuple):\n    items: tuple = ()\n",
                     "class A:\n    items = ()\n    def __init__(self, **kw):\n        self.__dict__.update(kw)\n", "class A:\n    items = ()\n    def set(self, k, v):\n        setattr(self, k, v)\n",
                     "class Other:\n    items = list(range(1000))\nclass A:\n    items = ()\nclass B(Other, A):\n    pass\n", "class Base:\n    def fill(self, x):\n        self.items = x\nclass A(Base):\n    items = ()\n",
                     "from django.views import View\nclass A(View):\n    items = ()\nurl = A.as_view(items=[1, 2])\n"):
            with self.subTest(code):
                self.assertIsNone(self.bound(code + "def f(a: A):\n    for probe in a.items:\n        pass\n"))
        self.assertEqual(self.bound("class A:\n    items = (1, 2)\ndef f(a: A):\n    for probe in a.items:\n        pass\n"), 2)

    def test_method_of_the_project_may_fill_a_list(self):
        loader = "class Loader:\n    def execute(self, out):\n        out.append(1)\n\n\ndef f(x):\n    rows = []\n    {}\n    for probe in rows:\n        pass\n"
        self.assertIsNone(self.bound(loader.format("Loader().execute(rows)")))
        self.assertIsNone(self.bound(loader.format("x.execute(rows)")))
        self.assertIsNone(self.bound("def f(big):\n    rows = [1]\n    def g():\n        nonlocal rows\n        rows = big\n    g()\n    for probe in rows:\n        pass\n"))

    def test_list_that_somebody_else_holds(self):
        loop = "    for probe in bad:\n        pass\n"
        for code in ("def f(rows):\n    good = bad = []\n    good.extend(rows)\n" + loop, "def f(rows):\n    good = bad = {}\n    good.update(rows)\n" + loop,
                     "def f(rows):\n    bad = []\n    yield bad\n" + loop, "def f(rows):\n    bad = []\n    def get():\n        return bad\n    fill(get)\n" + loop,
                     "def f(rows):\n    good, bad = [], []\n    for item in (good, bad):\n        item.extend(rows)\n" + loop, "def f(rows):\n    bad = []\n    [item.extend(rows) for item in [bad]]\n" + loop,
                     "good = bad = []\ngood.append(1)\nfor probe in bad:\n    pass\n", "good = bad = []\n\n\ndef f():\n" + loop,
                     "class A:\n    good = bad = []\n\n    def f(self):\n        for probe in self.bad:\n            pass\n"):
            with self.subTest(code):
                self.assertIsNone(self.bound(code))
        self.assertEqual(self.bound("def f():\n    bad = [1, 2]\n" + loop + "    return bad\n"), 2)

    def test_settings_of_another_file(self):
        code = "from django.conf import settings\nfrom . import limits\nfor probe in {}:\n    pass\n"
        self.assertIsNone(self.bound(code.format("settings.HOSTS"), {"conf/production.py": "from .settings import *\nHOSTS = list(range(100))\n"}))
        self.assertIsNone(self.bound(code.format("settings.HOSTS"), settings=SETTINGS + "try:\n    from .local_settings import *\nexcept ImportError:\n    pass\n"))
        self.assertEqual(self.bound(code.format("range(9)[:settings.TOP]"), settings=SETTINGS.replace("LIMIT = 7", "TOP = None")), 9)
        limits = {"shop/limits.py": "TOP = 5\n"}
        self.assertEqual(self.bound(code.format("rows[:limits.TOP]"), limits), 5)
        self.assertEqual(self.bound(code.format("rows[:limits.TOP]"), {**limits, "shop/apps.py": "from . import limits\nlimits.TOP = 5000\n"}), "slice")

    def test_members_and_steps(self):
        head = "import enum\nfrom django.db import models\n"
        for code, source, expected in (("class K(models.TextChoices):\n    A, B = ('a', 'A'), ('b', 'B')\n", "K.choices", None), ("class K(enum.Enum):\n    A = 1\n    _B = 2\n", "K", 2),
                                       ("class K(models.TextChoices):\n    A = 'a'\n    @classmethod\n    def choices(cls):\n        return load()\n", "K.choices", None),
                                       ("", "rows[10:0:-1]", None), ("", "rows[:2:-1]", None), ("", "rows[0:10:2]", 5), ("size = 5\n", "rows[:size or None]", None)):
            with self.subTest((code, source)):
                self.assertEqual(self.bound(head + code + "for probe in {}:\n    pass\n".format(source)), expected)

    def test_sqlalchemy(self):
        code = ("from sqlalchemy import select\nfrom sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column\n\n\nclass Base(DeclarativeBase):\n    pass\n\n\n"
                "class Order(Base):\n    __tablename__ = 'o'\n    id: Mapped[int] = mapped_column(primary_key=True)\n\n\nasync def f(db: Session, n: int, find):\n"
                "    query = select(Order).where(Order.id > 1)\n    if n:\n        query = query.where(Order.id < 9)\n    query = query.limit(7)\n")
        cases = (("db.execute(select(Order).limit(10)).scalars().all()", 10), ("db.scalars(query).all()", 7), ("(await db.scalars(query)).all()", 7),
                 ("db.query(Order).limit(5).all()", 5), ("db.scalars(select(Order).limit(None)).all()", None), ("db.scalars(select(Order).limit(n)).all()", "slice"),
                 ("db.scalars(select(Order)).all()", None), ("db.scalars(select(Order).limit(5).union_all(select(Order))).all()", None), ("find.limit(3)", None))
        model = project(self, {"a.py": code + "".join("    for probe in {}:\n        pass\n".format(source) for source, _expected in cases)})
        probes = [node.iter for node in ast.walk(model.tree("a.py")) if isinstance(node, ast.For)]
        for node, (source, expected) in zip(probes, cases):
            with self.subTest(source):
                found = rows.row_bound(model, node, "a.py")
                self.assertEqual(found and (found.limit if found.limit is not None else found.kind), expected)

    def test_views_without_pages(self):
        head = ("from rest_framework import generics, mixins, viewsets\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\nfrom .models import Order\n\n\ndef mark(method):\n    return everything\n\n\n"
                "class V({}):\n    queryset = Order.objects.all()\n    {}\n")
        settings = SETTINGS + "REST_FRAMEWORK = {'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination', 'PAGE_SIZE': 30}\n"
        for base, body, expected in (("generics.ListAPIView", "pass", 30), ("viewsets.ModelViewSet", "pass", 30), ("APIView", "pass", None), ("viewsets.ViewSet", "pass", None),
                                     ("generics.ListAPIView", "def paginate_queryset(self, queryset):\n        return None", None),
                                     ("generics.ListAPIView", "@property\n    def pagination_class(self):\n        return None", None),
                                     ("generics.ListAPIView", "@property\n    def paginator(self):\n        return None", None),
                                     ("generics.ListAPIView", "def initial(self, request):\n        self._paginator = None", None)):
            with self.subTest((base, body)):
                model = project(self, {"conf/__init__.py": "", "conf/settings.py": settings, "shop/__init__.py": "", "shop/models.py": MODELS, "shop/views.py": head.format(base, body)})
                self.assertEqual(rows._page_size(model, model.class_info("shop.views.V")), expected)

    def test_page_of_a_rest_view(self):
        page = "from rest_framework.pagination import PageNumberPagination\n\n\nclass Small(PageNumberPagination):\n    page_size = 20\n    {}\n"
        view = ("from rest_framework import generics\nfrom .pages import Small\nfrom .models import Order\n\n\nclass V(generics.ListAPIView):\n"
                "    queryset = Order.objects.all()\n{}\n    def get(self, request):\n        probe(self.paginate_queryset(self.get_queryset()))\n")
        for option, own, expected in (("", "    pagination_class = Small\n", 20), ("page_size_query_param = 'n'", "    pagination_class = Small\n", None),
                                      ("page_size_query_param = 'n'; max_page_size = 90", "    pagination_class = Small\n", 90), ("", "", None),
                                      ("page_size_query_param = 'n'; max_page_size = 9", "    pagination_class = Small\n", 20),
                                      ("", "    pagination_class = Small\n    paginator = None\n", None),
                                      ("", "    pagination_class = Small\n    bigger = 500\n", 500)):
            with self.subTest(option + own):
                model = project(self, {"conf/__init__.py": "", "conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": MODELS,
                                       "shop/pages.py": page.format(option), "shop/views.py": view.format(own), "shop/more.py": (
                                           "from .pages import Small\nfrom .views import V\n\n\nclass Big(Small):\n    page_size = 500\n\n\nclass Child(V):\n"
                                           "    pagination_class = Big\n") if "bigger" in own else ""})
                node = next(node for node in ast.walk(model.tree("shop/views.py")) if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "probe")
                found = rows.row_bound(model, node.args[0], "shop/views.py")
                self.assertEqual(found and found.limit, expected)


if __name__ == "__main__":
    unittest.main()
