"""Unit tests of model/loading.py: which relations the rows of a view have loaded already."""
import ast
import tempfile
import unittest
from pathlib import Path

from load_modules import load

rc_model = load("src/raccode/model/api.py")
loading = load("src/raccode/model/loading.py")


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


VIEWS = '''from django.db.models import Prefetch
from rest_framework import viewsets
from .models import Line, Order, Tag


class Base(viewsets.ModelViewSet):
    loads = []

    def get_queryset(self):
        return super().get_queryset().prefetch_related(*self.loads)


class Attribute(Base):
    queryset = Order.objects.all()
    loads = ["tags", "lines__order"]


class Plain(viewsets.ModelViewSet):
    queryset = Order.objects.prefetch_related(Prefetch("lines", queryset=Line.objects.select_related("order")))


class ByAction(viewsets.ModelViewSet):
    queryset = Order.objects.all()

    def get_queryset(self):
        rows = super().get_queryset()
        if self.action == "list":
            rows = rows.prefetch_related("tags")
        return rows


class Mixin:
    def get_queryset(self):
        return with_tags(super().get_queryset())


def with_tags(rows):
    return rows.prefetch_related("tags")


class Mixed(Mixin, viewsets.ModelViewSet):
    queryset = Order.objects.all()


class Computed(Base):
    queryset = Order.objects.all()

    @property
    def loads(self):
        return find()
'''


class Views(unittest.TestCase):
    def test_rows_of_a_view(self):
        model = project(self, {"conf/__init__.py": "", "conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": MODELS, "shop/views.py": VIEWS})
        for name, action, always, sometimes, complete in (
                ("Attribute", None, {"tags", "lines", "lines__order"}, set(), True), ("Plain", None, {"lines", "lines__order"}, set(), True),
                ("ByAction", None, set(), {"tags"}, True), ("ByAction", "list", {"tags"}, set(), True), ("ByAction", "retrieve", set(), set(), True),
                ("Mixed", None, {"tags"}, set(), True), ("Computed", None, set(), set(), False)):
            with self.subTest(name + str(action)):
                found = loading.view_loading(model, model.django.view("shop.views." + name), action)
                self.assertEqual((set(found.always), set(found.sometimes - found.always), found.complete), (always, sometimes, complete))

    def test_what_a_view_adds_to_its_rows(self):
        view = "class V(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n"
        joined = "        return {}.prefetch_related('tags')\n"
        for before, own, expected in (
                ("", "", False), ("class Eager(filters.BaseFilterBackend):\n    def filter_queryset(self, request, rows, view):\n" + joined.format("rows"), "    filter_backends = [Eager]\n", None),
                ("", "    def filter_queryset(self, rows):\n" + joined.format("super().filter_queryset(rows)"), None),
                ("", "    def filter_queryset(self, rows):\n        return super().filter_queryset(rows).filter(pk=1)\n", False),
                ("def eager(cls):\n    cls.queryset = cls.queryset.prefetch_related('tags')\n    return cls\n@eager\n", "", None),
                ("def eager(f):\n    def inner(self):\n        return f(self).prefetch_related('tags')\n    return inner\n",
                 "    @eager\n    def get_queryset(self):\n        return super().get_queryset()\n", None),
                ("class Mix:\n    more = []\n    def __init__(self, **k):\n        self.more.append('tags')\n    def get_queryset(self):\n"
                 "        return super().get_queryset().prefetch_related(*self.more)\n", "MIX", None)):
            with self.subTest(before + own):
                text = view.replace("(viewsets", "(Mix, viewsets") if own == "MIX" else view + own
                model = project(self, {"conf/__init__.py": "", "conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": MODELS,
                                       "shop/views.py": "from rest_framework import filters, viewsets\nfrom .models import Order\n" + before + text})
                self.assertIs(loading.view_loading(model, model.django.view("shop.views.V")).loads("tags"), expected)

    def test_steps_after_the_queryset(self):
        view = "from rest_framework import filters, pagination, viewsets\nfrom .models import Order\nfrom .deep import eager\n\n\n{}\nclass V(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n{}"
        deep = "def eager(rows):\n    return rows.prefetch_related('tags')\n"
        backend = "class Eager(filters.BaseFilterBackend):\n    def filter_queryset(self, request, queryset, view):\n        return eager(queryset)\n\n\n"
        quiet = "class Quiet(filters.BaseFilterBackend):\n    def filter_queryset(self, request, queryset, view):\n        return queryset.filter(year=1)\n\n\n"
        pages = "class Pages(pagination.PageNumberPagination):\n    def paginate_queryset(self, queryset, request, view=None):\n        return super().paginate_queryset(eager(queryset), request, view)\n\n\n"
        default = "REST_FRAMEWORK = {'DEFAULT_FILTER_BACKENDS': ['shop.views.Eager']}\n"
        for before, own, more, settings, loaded in (
                ("", "", "", "", False), (quiet, "    filter_backends = [Quiet, filters.SearchFilter]\n", "", "", False), (backend, "    filter_backends = [Eager]\n", "", "", None),
                (backend + "ALL = [Eager]\n", "    filter_backends = ALL\n", "", "", None), (pages, "    pagination_class = Pages\n", "", "", None), (backend, "", "", default, None),
                ("", "    def filter_queryset(self, queryset):\n        return eager(super().filter_queryset(queryset))\n", "", "", None),
                ("", "", "V.queryset = Order.objects.prefetch_related('tags')\n", "", None), ("", "", "setattr(V, 'queryset', rows)\n", "", None), ("", "", "V.get_queryset = eager\n", "", None),
                ("", "", "found = V.as_view({'get': 'list'}, **OPTIONS)\n", "", None)):
            with self.subTest(before + own + more + settings):
                model = project(self, {"conf/__init__.py": "", "conf/settings.py": SETTINGS + settings, "shop/__init__.py": "", "shop/models.py": MODELS, "shop/deep.py": deep,
                                       "shop/views.py": view.format(before, own) + more})
                self.assertEqual(loading.view_loading(model, model.django.view("shop.views.V"), "list").loads("tags"), loaded)

    def test_method_of_an_action(self):
        view = ("from rest_framework import viewsets\nfrom .models import Order\n\n\nclass V(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n\n    def get_queryset(self):\n"
                "        if self.request.method == 'GET':\n            return super().get_queryset()\n        return super().get_queryset().prefetch_related('tags')\n")
        for route, loaded in (("", False), ("V.as_view({'get': 'list'})\n", False), ("V.as_view({'post': 'list'})\n", None)):
            with self.subTest(route):
                model = project(self, {"conf/__init__.py": "", "conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": MODELS, "shop/views.py": view + route})
                self.assertEqual(loading.view_loading(model, model.django.view("shop.views.V"), "list").loads("tags"), loaded)


SHOP = """from django.db import models


class City(models.Model):
    pass


class Customer(models.Model):
    city = models.ForeignKey(City, on_delete=models.CASCADE)


class Product(models.Model):
    pass


class Order(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")


class Line(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
"""
IMPORTS = ("from django.db.models import Prefetch, prefetch_related_objects\nfrom django.shortcuts import get_object_or_404\nfrom django.views.generic import DetailView\n"
           "from .models import Customer, Line, Order\n\n\n")
INNER = "    for order in {}:\n        for line in order.lines.all():\n            line.product\n"
ONE = "    order = {}\n    for line in order.lines.all():\n        line.product\n"
NESTED = {   # code, what the model says about line.product
    "a path": ("def f():\n" + INNER.format("Order.objects.prefetch_related('lines__product')"), True),
    "only the lines": ("def f():\n" + INNER.format("Order.objects.prefetch_related('lines')"), False),
    "a queryset of its own": ("def f():\n" + INNER.format("Order.objects.prefetch_related(Prefetch('lines', queryset=Line.objects.select_related('product')))"), True),
    "a queryset nobody can read": ("def f(rows):\n" + INNER.format("Order.objects.prefetch_related(Prefetch('lines', queryset=rows))"), None),
    "one order": ("def f():\n" + ONE.format("Order.objects.prefetch_related('lines__product').get(pk=1)"), True),
    "one order or 404": ("def f():\n" + ONE.format("get_object_or_404(Order.objects.prefetch_related('lines__product'), pk=1)"), True),
    "one order, nothing loaded": ("def f():\n" + ONE.format("Order.objects.get(pk=1)"), False),
    "object of the view": ("class V(DetailView):\n    queryset = Order.objects.prefetch_related('lines__product')\n\n    def lines(self):\n"
                           "        for line in self.object.lines.all():\n            line.product\n", True),
    "three levels": ("def f():\n    for customer in Customer.objects.prefetch_related('orders__lines__product'):\n        for order in customer.orders.all():\n"
                     "            for line in order.lines.all():\n                line.product\n", True),
    "loaded later": ("def f():\n    orders = list(Order.objects.all())\n    prefetch_related_objects(orders, 'lines__product')\n" + INNER.format("orders"), None),
    "a new query of the lines": ("def f():\n    for order in Order.objects.prefetch_related('lines__product'):\n        for line in order.lines.filter(pk=1):\n            line.product\n", None),
    "an order somebody hands over": ("def f(order: Order):\n    for line in order.lines.all():\n        line.product\n", False),
    "the caller may have loaded them": ("def f(order: Order):\n    for line in order.lines.all():\n        line.product\n\n\nPATHS = ['lines__product']\n", None),
    "a caller with a queryset": ("def f(order: Order):\n    for line in order.lines.all():\n        line.product\n\n\ndef g():\n"
                                 "    f(Order.objects.prefetch_related(Prefetch('lines', queryset=Line.objects.select_related('product'))).get(pk=1))\n", None),
    "a path made of parts": ("def f(order: Order):\n    for line in order.lines.all():\n        line.product\n\n\ndef g(*names):\n"
                             "    return Order.objects.prefetch_related(*['lines__' + name for name in names])\n", None),
    "put into the cache": ("def f():\n    lines = list(Line.objects.all())\n    for line in lines:\n        line._state.fields_cache['product'] = None\n"
                           "    for line in lines:\n        line.product\n", None),
    "read before": ("def f():\n    for line in sorted(Line.objects.all(), key=lambda line: line.product.pk):\n        line.product\n", None),
    "numbered": ("def f():\n    for number, line in enumerate(Line.objects.select_related('product')):\n        line.product\n", True),
    "a list made of the rows": ("def f():\n    lines = [line for line in Line.objects.all() if line.pk]\n    for line in lines:\n        line.product\n", False),
}


class NestedTest(unittest.TestCase):
    def reads(self, code, name):
        model = project(self, {"conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": SHOP, "shop/views.py": IMPORTS + code})
        reads = [node for node in ast.walk(model.tree("shop/views.py")) if isinstance(node, ast.Attribute) and node.attr == name and isinstance(node.ctx, ast.Load)]
        return [loading.loading(model, node.value, "shop/views.py").loads(name) for node in reads]

    def test_relations_behind_the_relation(self):
        for name, (code, expected) in NESTED.items():
            with self.subTest(name):
                self.assertEqual(self.reads(code, "product")[-1:], [expected])

    def test_cache_filled_under_a_computed_name(self):
        """Some code puts related objects into rows it holds: the answer is open, and says that this is the only reason."""
        code = IMPORTS + "def f(name, value, rows):\n    rows[0]._state.fields_cache.setdefault(name, value)\n\n\ndef g(more):\n    probe(Line.objects.select_related('product'))\n    probe(more)\n"
        model = project(self, {"conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": SHOP, "shop/views.py": code})
        calls = [node for node in ast.walk(model.tree("shop/views.py")) if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "probe"]
        found = [loading.loading(model, call.args[0], "shop/views.py") for call in calls]
        self.assertEqual([(item.loads("product"), item.loads("order"), item.complete, item.by_hand) for item in found], [(True, None, False, True), (None, None, False, False)])

    def test_back_relation_stays_when_joins_are_taken_away(self):
        code = "def f(customer: Customer):\n    for order in customer.orders.select_related('lines').select_related(None):\n        order.customer\n"
        self.assertEqual(self.reads(code, "customer"), [True])


if __name__ == "__main__":
    unittest.main()
