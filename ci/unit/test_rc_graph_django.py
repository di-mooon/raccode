"""graph/links.py, graph/templates.py, graph/reach.py: routes, fields in queries, templates, signals, tasks, the tests of a definition.

Small stubs in a separate folder of packages stand in for Django: the engine needs types, not code."""
import ast
import os
import shutil
import tempfile
import textwrap
import unittest
from unittest import mock

from load_modules import load
from test_rc_graph import HAS_ENGINE, WHY_SKIPPED, Project, engine

facts = load("src/raccode/graph/facts.py")
reach = load("src/raccode/graph/reach.py")
templates = load("src/raccode/graph/templates.py")

STUBS = {
    "django/__init__.pyi": "",
    "django/db/__init__.pyi": "",
    "django/db/models/__init__.pyi": """\
        from typing import Any, ClassVar, Generic, Self, TypeVar, overload
        T = TypeVar("T", bound="Model")
        class QuerySet(Generic[T]):
            def filter(self, *args: Any, **kwargs: Any) -> QuerySet[T]: ...
            def get(self, *args: Any, **kwargs: Any) -> T: ...
            def order_by(self, *names: str) -> QuerySet[T]: ...
            def update(self, **kwargs: Any) -> int: ...
        class Manager(Generic[T]):
            def filter(self, *args: Any, **kwargs: Any) -> QuerySet[T]: ...
            def create(self, **kwargs: Any) -> T: ...
            @classmethod
            def from_queryset(cls, queryset_class: Any) -> type[Any]: ...
        class Model:
            objects: ClassVar[Manager[Self]]
            def __init__(self, **kwargs: Any) -> None: ...
            def save(self) -> None: ...
        class CharField:
            def __init__(self, **kwargs: Any) -> None: ...
            def __get__(self, instance: Any, owner: Any) -> str: ...
            def __set__(self, instance: Any, value: str) -> None: ...
        class ForeignKey(Generic[T]):
            def __init__(self, to: type[T] | str, **kwargs: Any) -> None: ...
            def __get__(self, instance: Any, owner: Any) -> T: ...
        class Q:
            def __init__(self, *args: Any, **kwargs: Any) -> None: ...
        class F:
            def __init__(self, name: str) -> None: ...
        CASCADE: Any
        """,
    "django/db/models/signals.pyi": """\
        from typing import Any
        class ModelSignal:
            def connect(self, receiver: Any, sender: Any = ...) -> None: ...
        post_save: ModelSignal
        """,
    "django/dispatch.pyi": "from typing import Any, Callable\ndef receiver(signal: Any, **kwargs: Any) -> Callable[[Any], Any]: ...\n",
    "django/http.pyi": "class HttpRequest: ...\nclass HttpResponse:\n    def __init__(self, text: str = ...) -> None: ...\n",
    "django/shortcuts.pyi": "from typing import Any\nfrom django.http import HttpResponse\ndef render(request: Any, name: str, context: Any = ...) -> HttpResponse: ...\n",
    "django/urls.pyi": "from typing import Any\ndef path(route: str, view: Any, name: str = ...) -> Any: ...\ndef include(to: Any) -> Any: ...\ndef reverse(name: str) -> str: ...\n",
    "django/template.pyi": "from typing import Any\nclass Library:\n    def simple_tag(self, function: Any) -> Any: ...\n",
    "django/test/__init__.pyi": "from django.test.client import Client\nclass TestCase:\n    client: Client\n    def setUp(self) -> None: ...\n",
    "django/test/client.pyi": "from typing import Any\nclass Client:\n    def get(self, path: str) -> Any: ...\n",
}
STUBS["django/conf/__init__.pyi"] = "from typing import Any\nclass LazySettings:\n    def __getattr__(self, name: str) -> Any: ...\nsettings: LazySettings\n"
FILES = {
    "config/__init__.py": "",
    "config/settings.py": 'INSTALLED_APPS = ["shop"]\nMIDDLEWARE = ["shop.middleware.Stamp"]\nPAGE_SIZE = 20\nFEATURE_ONE = True\n',
    "shop/paging.py": """\
        from django.conf import settings


        def size():
            return settings.PAGE_SIZE + getattr(settings, "PAGE_SIZE", 1)


        def feature(name):
            return getattr(settings, "FEATURE_" + name)
        """,
    "config/urls.py": """\
        from django.urls import include, path

        urlpatterns = [
            path("shop/", include("shop.urls")),
        ]
        """,
    "shop/__init__.py": "",
    "shop/middleware.py": "class Stamp:\n    def __call__(self, request):\n        return self.stamp(request)\n\n    def stamp(self, request):\n        return request\n",
    "shop/models.py": """\
        from django.db import models


        class Customer(models.Model):
            name = models.CharField(max_length=10)


        class Order(models.Model):
            customer = models.ForeignKey(Customer, related_name="orders", on_delete=models.CASCADE)
            state = models.CharField(max_length=10)

            def total(self):
                return 1

            def save(self):
                super().save()
        """,
    "shop/signals.py": """\
        from django.db.models.signals import post_save
        from django.dispatch import receiver

        from shop.models import Order


        @receiver(post_save, sender=Order)
        def order_saved(sender, instance, **kwargs):
            log(instance)


        def log(instance):
            print(instance)
        """,
    "shop/urls.py": """\
        from django.urls import path

        from shop import views

        order_urls = [
            path("<int:number>/", views.order, name="shop-order"),
        ]
        urlpatterns = [
            path("orders/", views.orders, name="shop-orders"),
            path("order/", views.include_orders(order_urls)),
            path("plain/<int:number>/", views.order, name="shop-order"),
        ]
        """,
    "shop/views.py": """\
        from django.shortcuts import render

        from shop.models import Customer, Order


        def orders(request):
            found = Order.objects.filter(customer__name="x").order_by("-state")
            return render(request, "shop/orders.html", {"orders": found})


        def order(request, number):
            return render(request, "shop/order.html", {"order": pick(number)})


        def pick(number):
            return Order.objects.filter(state="new").get(id=number)


        def include_orders(urls):
            return urls


        def nobody(customer: Customer):
            return customer.orders
        """,
    "shop/parcels.py": """\
        from django.db import models
        from django.db.models import F, Q


        class ParcelQuerySet(models.QuerySet["Parcel"]):
            def heavy(self):
                return self.filter(weight__gt=10)


        ParcelManager = models.Manager.from_queryset(ParcelQuerySet)


        class Parcel(models.Model):
            weight = models.CharField(max_length=10)
            label = models.CharField(max_length=10)
            shelf = models.CharField(max_length=10)
            place = models.CharField(max_length=10)
            unused = models.CharField(max_length=10)

            objects = ParcelManager()

            class Meta:
                ordering = ["-shelf"]


        LABELLED = Q(label="x") | Q(label__startswith="y")


        def by_place(found):
            return found.filter(weight=F("place"))


        def heavy():
            return Parcel.objects.heavy()


        def positional():
            return Parcel(1, "2", "3")


        class Box(models.Model):
            side = models.CharField(max_length=10)


        def spread(data):
            return Box(**data)
        """,
    "shop/templatetags/__init__.py": "",
    "shop/templatetags/money.py": """\
        from django.template import Library

        register = Library()


        @register.simple_tag
        def money(value):
            return value
        """,
    "shop/templates/shop/orders.html": "{% extends 'shop/base.html' %}\n{% load money %}\n{% for order in orders %}\n  {% money order.total %}\n{% endfor %}\n",
    "shop/templates/shop/order.html": "<a href=\"{% url 'shop-orders' %}\">{{ order.state|upper }}</a>\n",
    "shop/templates/shop/base.html": "<html></html>\n",
    "shop/tests/__init__.py": "",
    "shop/tests/test_orders.py": """\
        from django.test import TestCase
        from django.urls import reverse

        from shop.models import Customer, Order


        class ListTestCase(TestCase):
            def setUp(self):
                self.url = reverse("shop-orders")

            def test_list(self):
                self.client.get(self.url)


        class OrderTestCase(TestCase):
            def test_order(self):
                self.client.get(f"/shop/plain/{1}/")

            def test_nothing(self):
                self.assertTrue(True)

            def test_save(self):
                Order(customer=Customer()).save()
        """,
}


class Template(unittest.TestCase):
    def read(self, text):
        reader = templates.TemplateReader("shop/templates/shop/a.html", text)
        return [(name, line, column, note) for name, _kind, line, column, *_rest, note in reader.places]

    def test_name(self):
        self.assertEqual(templates.template_name("shop/templates/shop/a.html"), "shop/a.html")
        self.assertTrue(templates.is_template("shop/templates/a.txt"))
        self.assertFalse(templates.is_template("shop/static/a.html"))

    def test_places(self):
        self.assertEqual(self.read("{{ order.total }}\n{% money order.a|cut:'x' %}"),
                         [("total", 1, 9, None), ("money", 2, 3, "tag"), ("cut", 2, 17, "tag"), ("a", 2, 15, None)])

    def test_texts(self):
        self.assertEqual([place[0] for place in self.read("{% include 'b.html' %}{% url 'shop:list' x %}{# {{ a.b }} #}")], ["b.html", "list"])


class Address(unittest.TestCase):
    def leads(self, route, asked, deeper=False):
        return reach.leads_to(reach.segments_of(route), asked, deeper)

    def test_parameters(self):
        self.assertTrue(self.leads("shop/<int:number>/", "/shop/{}/"))
        self.assertTrue(self.leads("^shop/(?P<n>[0-9]+)/$", "/shop/12/"))
        self.assertFalse(self.leads("shop/<int:number>/", "/shop/1/lines/"))
        self.assertTrue(self.leads("files/<path:name>", "/files/a/b/c"))

    def test_part_made_at_run_time(self):
        self.assertTrue(self.leads("api/v2/orders/", "/api/v{}/orders/"))
        self.assertFalse(self.leads("api/v2/orders/", "/api/v{}/checks/"))

    def test_beginning_made_at_run_time(self):
        self.assertTrue(self.leads("shop/<int:number>/lines/", "{}/lines/"))
        self.assertTrue(self.leads("shop/<int:number>/lines/<int:line>/", "{}/lines/{}/"))
        self.assertFalse(self.leads("shop/<int:number>/lines/", "{}/checks/"))
        self.assertFalse(self.leads("shop/<int:number>/", "{}/{}/"))
        self.assertTrue(self.leads("api/orders", "{}/orders/{}/", True))
        reader = facts.Reader(ast.parse('a.get("{}/lines/".format(b)); a.get(f"{b}/lines/{c}/"); a.get(b + "lines/"); a.get("/shop/{number}/"); x = "{}/"'))
        self.assertEqual([row[0] for row in reader.addresses], ["{}/lines/", "{}/lines/{}/", "{}/lines/", "/shop/{}/"])

    def test_router(self):
        self.assertTrue(self.leads("orders", "/orders/{}/lines/", True))


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class Django(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packages = tempfile.mkdtemp(prefix="graph-packages-")
        for path, text in STUBS.items():
            full = os.path.join(cls.packages, *path.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as handle:
                handle.write(textwrap.dedent(text))
        cls.project = Project(FILES)
        with mock.patch.dict(os.environ, {engine.PACKAGES_VARIABLE: cls.packages}):
            cls.project.load()

    @classmethod
    def tearDownClass(cls):
        cls.project.close()
        shutil.rmtree(cls.packages, ignore_errors=True)

    def named_tests(self, name):
        found, hidden = reach.Reach(self.project.graph).tests(self.project.node(name))
        return [node.name for node, _state in found], sorted(hidden)

    def test_route(self):
        self.assertIn("shop/urls.py:9", self.project.ask("callers", "views.orders")[0])
        node = self.project.node("shop.views.order")
        self.assertIn(("shop/plain/<int:number>/", "shop-order"), [route[:2] for route in self.project.graph.routes(node)])

    def test_field_in_a_query(self):
        readers = self.project.ask("readers", "Customer.name")[0]
        self.assertEqual(readers, ["shop/views.py:7"])
        self.assertIn("shop/views.py:7", self.project.ask("readers", "Order.state")[0])    # order_by("-state")
        self.assertIn("shop/views.py:16", self.project.ask("readers", "Order.state")[0])   # filter(state=...)
        self.assertIn("shop/templates/shop/order.html:1?", self.project.ask("uses", "Order.state")[0])

    def test_field_named_without_its_model(self):
        """Q names a field by a key: a place in the answer; F and ordering name it by a text: a place in the reasons, and the answer is not full."""
        lines = textwrap.dedent(FILES["shop/parcels.py"]).split("\n")
        for field, text, by_text in (("label", 'LABELLED = Q(label="x") | Q(label__startswith="y")', False),
                                     ("weight", "return self.filter(weight__gt=10)", False),
                                     ("place", 'return found.filter(weight=F("place"))', True), ("shelf", 'ordering = ["-shelf"]', True)):
            answer = self.project.graph.readers(self.project.node("Parcel." + field))
            places = [place for _why, found in answer.hidden for place in found] if by_text else answer.places
            with self.subTest(field):
                self.assertIn(text, {lines[place.line - 1].strip() for place in places if place.path == "shop/parcels.py"})
                self.assertEqual(answer.complete, not by_text)

    def test_field_given_by_position(self):
        """Parcel(1, "2", "3"): the call does not say which field gets a value. A call without values by position hides nothing."""
        self.assertFalse(self.project.ask("writers", "Parcel.weight")[1])
        self.assertTrue(self.project.ask("writers", "Customer.name")[1])

    def test_field_given_by_two_stars(self):
        answer = self.project.graph.writers(self.project.node("Box.side"))
        self.assertEqual([(why, [place.path for place in found]) for why, found in answer.hidden],
                         [("fields given by ** without their names", ["shop/parcels.py"])])

    def test_method_of_a_queryset_behind_from_queryset(self):
        places, complete = self.project.ask("callers", "ParcelQuerySet.heavy")
        self.assertEqual(places, ["shop/parcels.py:34?"], complete)

    def test_setting(self):
        self.assertEqual(self.project.ask("readers", "PAGE_SIZE"), (["shop/paging.py:5", "shop/paging.py:5"], True))   # a text names the second place
        self.assertFalse(self.project.ask("readers", "FEATURE_ONE")[1])

    def test_other_side_of_a_relation(self):
        self.assertIn("shop/views.py:24", self.project.ask("uses", "Order.customer")[0])

    def test_template(self):
        self.assertEqual(self.project.ask("callers", "templatetags.money.money")[0], ["shop/templates/shop/orders.html:4"])
        self.assertEqual(self.project.ask("callers", "Order.total")[0], ["shop/templates/shop/orders.html:4?"])
        node = self.project.graph.find("shop/templates/shop/base.html::")[0]
        self.assertEqual([place.path for place in self.project.graph.callers(node).places], ["shop/templates/shop/orders.html"])

    def test_signal(self):
        self.assertIn("shop/signals.py:7", self.project.ask("callers", "order_saved")[0])

    def test_tests_of_a_view(self):
        self.assertEqual(self.named_tests("views.orders")[0], ["test_list"])
        self.assertEqual(self.named_tests("views.pick")[0], ["test_order"])

    def test_tests_of_a_tag_and_of_the_middleware(self):
        self.assertEqual(self.named_tests("templatetags.money.money")[0], ["test_list"])
        self.assertEqual(self.named_tests("Stamp.stamp")[0], ["test_list", "test_order"])

    def test_tests_of_a_receiver(self):
        self.assertIn("test_save", self.named_tests("signals.log")[0])
        self.assertNotIn("test_nothing", self.named_tests("signals.log")[0])

    def test_path(self):
        steps = reach.Reach(self.project.graph).path(self.project.node("ListTestCase.test_list"), self.project.node("views.orders"))
        self.assertEqual([node.name for node, _why in steps], ["test_list", "url", "orders"])
        self.assertIsNone(reach.Reach(self.project.graph).path(self.project.node("OrderTestCase.test_nothing"), self.project.node("views.orders")))


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class StubsOfThePackage(unittest.TestCase):
    """A project without an environment, as in a CI job: the types come from the folder stubs/ of this package and from nowhere else."""

    FILES = {
        "shop/models.py": """\
            from django.db import models


            class Order(models.Model):
                price = models.IntegerField()

                def total(self):
                    return self.price


            class Basket(models.Model):
                def total(self):
                    return 0
            """,
        "shop/views.py": """\
            from asgiref.sync import async_to_sync, sync_to_async
            from celery import shared_task
            from rest_framework.generics import get_object_or_404

            from shop.models import Basket, Order


            @sync_to_async
            def load(number):
                return Order.objects.get(pk=number)


            async def page(number):
                order = await load(number)
                return order.total()


            async def rows():
                for order in await sync_to_async(list)(Order.objects.all()):
                    order.total()
                return Basket.objects.create()


            def outside():
                return async_to_sync(rows)().total()


            def shown(number):
                return get_object_or_404(Order, pk=number).total()


            @shared_task
            def late():
                return Order.objects.get()


            def now():
                return late().total()
            """}

    def test_a_project_without_an_environment(self):
        nowhere = {name: "" for name in ("VIRTUAL_ENV", "CONDA_PREFIX", "RACCODE_PYTHON", engine.PACKAGES_VARIABLE)}
        project = Project(self.FILES)
        self.addCleanup(project.close)
        with mock.patch.dict(os.environ, nowhere):
            project.load()
            order, basket = project.ask("callers", "Order.total")[0], project.ask("callers", "Basket.total")[0]
        self.assertEqual(order, ["shop/views.py:15", "shop/views.py:20", "shop/views.py:29", "shop/views.py:38"])
        self.assertEqual(basket, ["shop/views.py:25"])

    def test_a_project_with_an_older_python(self):
        """The stubs are written for Python 3.11 and newer: with the version of this project nothing was known of a queryset."""
        rows = """\
            from shop.models import Order


            def cheapest():
                return Order.objects.filter(price__gt=1).order_by("price").first().total()
            """
        project = Project({"shop/models.py": self.FILES["shop/models.py"], "shop/rows.py": rows, ".venv/pyvenv.cfg": "version = 3.9.2\n",
                           ".venv/lib/python3.9/site-packages/other/__init__.py": ""})
        self.addCleanup(project.close)
        with mock.patch.dict(os.environ, dict.fromkeys(("VIRTUAL_ENV", "CONDA_PREFIX", "RACCODE_PYTHON", engine.PACKAGES_VARIABLE), "")):
            project.load()
            self.assertEqual(project.ask("callers", "Order.total")[0], ["shop/rows.py:5"])


if __name__ == "__main__":
    unittest.main()
