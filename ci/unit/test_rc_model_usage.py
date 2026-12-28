"""Unit tests of model/usage.py (uses of a serializer, possible imports) and model/reach.py (who runs a function)."""
import gc
import tempfile
import unittest
import weakref
from pathlib import Path

from load_modules import load

rc_model = load("src/raccode/model/api.py")
imports = load("src/raccode/model/imports.py")
usage = load("src/raccode/model/usage.py")
loading = load("src/raccode/model/loading.py")
reach = load("src/raccode/model/reach.py")


def project(case, files):
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    for name, text in files.items():
        path = Path(folder.name, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return rc_model.ProjectModel(folder.name, cache_dir=False)


BASE = {
    "conf/__init__.py": "", "conf/settings.py": "INSTALLED_APPS = ['shop']\nMIDDLEWARE = []\n", "shop/__init__.py": "",
    "shop/models.py": '''import uuid
from django.db import models
from django.utils import timezone


class Tag(models.Model):
    name = models.CharField(max_length=5)


class Order(models.Model):
    title = models.CharField(max_length=5)
    note = models.CharField(max_length=5)
    state = models.CharField(max_length=5, default="new")
    key = models.UUIDField(default=uuid.uuid4)
    price = models.IntegerField()
    link = models.CharField(max_length=50)
    seen = models.DateTimeField(null=True)
    copy = models.CharField(max_length=5)
    never = models.CharField(max_length=5)
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name="orders")

    def look(self):
        self.seen = timezone.now()
''',
    "shop/serializers.py": '''from rest_framework import serializers
from .models import Order, Tag


class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["name"]


class OrderSerializer(serializers.ModelSerializer):
    tag = TagSerializer(read_only=True)

    class Meta:
        model = Order
        fields = ["title", "tag", "price"]
        read_only_fields = ["price"]


class BriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ["id"]
''',
    "shop/views.py": '''import requests
from rest_framework import viewsets
from rest_framework.decorators import api_view
from .models import Order
from .serializers import BriefSerializer, OrderSerializer


class OrderViewSet(viewsets.ModelViewSet):
    queryset = Order.objects.select_related("tag")
    serializer_class = OrderSerializer

    def get_serializer_class(self):
        if self.action == "list":
            return BriefSerializer
        return super().get_serializer_class()


@api_view(["POST"])
def change(request, pk):
    order = Order.objects.get(pk=pk)
    order.note = clean(request.data["note"])
    order.link = requests.get("https://example.org").json()["link"]
    order.copy = order.title
    order.state = "seen"
    order.save()
    return OrderSerializer(order)


def clean(text):
    return text.strip()


def report():
    return OrderSerializer(Order.objects.all(), many=True).data
''',
    "shop/admin.py": "from django.contrib import admin\nfrom .models import Order\n\n\n@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n"
                     "    fields = ['price', 'title']\n    readonly_fields = ['title']\n",
}


class Serializers(unittest.TestCase):
    def uses(self, name, **files):
        found = usage.serializer_uses(project(self, {**BASE, **files}), "shop.serializers." + name)
        return sorted((use.how, str(use.many), use.action or "", None if use.loading is None else use.loading.loads("tag")) for use in found.uses), found.complete

    def test_uses(self):
        calls = [("call", "False", "", False), ("call", "True", "", False)]
        views = [("view", "False", action, True) for action in ("create", "partial_update", "retrieve", "update")]
        self.assertEqual(self.uses("OrderSerializer"), (calls + views, True))
        self.assertEqual(self.uses("BriefSerializer"), ([("view", "True", "list", True)], True))
        self.assertEqual(self.uses("TagSerializer"), ([("nested", "False", "", None)], True))

    def test_place_that_cannot_be_followed(self):
        head = "from .serializers import TagSerializer\n"
        for code in ("ALL = {'tag': TagSerializer}\n", "class Service:\n    serializer_class = TagSerializer\n", "show(rows, serializer_class=TagSerializer)\n",
                     "TagSerializer.many_init(rows)\n", "register_schema(TagSerializer)\n", "isinstance(build(TagSerializer), dict)\n"):
            with self.subTest(code):
                self.assertFalse(self.uses("TagSerializer", **{"shop/registry.py": head + code})[1])
        self.assertFalse(self.uses("TagSerializer", **{"conf/settings.py": BASE["conf/settings.py"] + "USED = 'shop.serializers.TagSerializer'\n"})[1])
        self.assertFalse(self.uses("TagSerializer", **{"shop/registry.py": "from . import serializers\nfound = getattr(serializers, name)\n"})[1])
        for code in ("module = importlib.import_module('shop.serializers')\nmodule.TagSerializer(rows)\n", "def f(rows, api):\n    return api.TagSerializer(rows)\n"):
            self.assertFalse(self.uses("TagSerializer", **{"shop/registry.py": "import importlib\n" + code})[1])
        plain = "from drf_spectacular.utils import extend_schema\n" + head + "\n\n@extend_schema(responses={200: TagSerializer(many=True)})\ndef a(x):\n    return isinstance(x, TagSerializer)\n"
        self.assertEqual(self.uses("TagSerializer", **{"shop/registry.py": plain}), ([("nested", "False", "", None)], True))

    def test_many(self):
        head = "from rest_framework import serializers\nfrom .serializers import TagSerializer\n"
        for code, how in (("rows = TagSerializer(rows, **options)\n", ("call", "None")), ("class A(serializers.Serializer):\n    tags = serializers.ListField(child=TagSerializer())\n", ("nested", "True")),
                          ("rows = serializers.ListSerializer(child=TagSerializer())\n", ("call", "True"))):
            with self.subTest(code):
                self.assertIn(how, [use[:2] for use in self.uses("TagSerializer", **{"shop/more.py": head + code})[0]])

    def test_actions_of_the_project(self):
        view = ("from rest_framework import viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.response import Response\nfrom .models import Order, Tag\n"
                "from .serializers import OrderSerializer, TagSerializer\n\n\nclass V(viewsets.ReadOnlyModelViewSet):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n\n"
                "    @action(detail=False{})\n    def tags(self, request):\n        return Response(self.get_serializer(Tag.objects.all(), many=True).data)\n{}")
        chosen = "\n    def get_serializer_class(self):\n        if self.action == 'tags':\n            return TagSerializer\n        return super().get_serializer_class()\n"
        for code in (view.format(", serializer_class=TagSerializer", ""), view.format("", chosen)):
            with self.subTest(code[-60:]):
                self.assertIn(("call", "True", "tags", False), self.uses("TagSerializer", **{"shop/views.py": code})[0])
                self.assertNotIn("tags", [use[2] for use in self.uses("OrderSerializer", **{"shop/views.py": code})[0]])

    def test_answers_that_hold_for_some_requests_only(self):
        head = ("from rest_framework import generics, viewsets\nfrom rest_framework.response import Response\nfrom .models import Order\nfrom .serializers import BriefSerializer, TagSerializer\n\n\n"
                "class V({}):\n    queryset = Order.objects.all()\n    serializer_class = TagSerializer\n\n    def {}\n")
        chosen = "get_serializer_class(self):\n        if self.{}:\n            return TagSerializer\n        return BriefSerializer"
        for base, method, expected in (
                ("viewsets.ReadOnlyModelViewSet", chosen.format("detail"), {("view", "None", "retrieve")}),
                ("viewsets.ReadOnlyModelViewSet", chosen.format("request.user.is_staff"), {("view", "None", "list"), ("view", "None", "retrieve")}),
                ("generics.ListAPIView", "list(self, request):\n        return Response(self.get_serializer(self.get_queryset().first()).data)", {("view", "None", ""), ("call", "False", "list")}),
                ("generics.ListAPIView", "get(self, request):\n        return Response([])", {("view", "None", "")}),
                ("generics.ListAPIView", "other(self):\n        pass", {("view", "True", "")})):
            with self.subTest(method):
                found, _complete = self.uses("TagSerializer", **{"shop/views.py": head.format(base, method)})
                self.assertEqual({use[:3] for use in found if use[0] != "nested"}, expected)

    def test_serializer_that_goes_on_under_another_name(self):
        head = ("from rest_framework import generics\nfrom rest_framework.response import Response\nfrom .models import Order\nfrom .serializers import TagSerializer\n\n\n"
                "class V(generics.GenericAPIView):\n    queryset = Order.objects.all()\n    serializer_class = TagSerializer\n\n    def get(self, request):\n        {}\n")
        for code, complete in (("make = self.get_serializer_class(); return Response(make(self.get_queryset(), many=True).data)", False), ("return Response(render(self))", False),
                               ("make = self.get_serializer; return Response(make([], many=True).data)", False), ("return Response([part.data for part in map(self.get_serializer, [])])", False),
                               ("return Response((lambda: self.get_serializer([], many=True).data)())", True)):
            with self.subTest(code):
                self.assertEqual(self.uses("TagSerializer", **{"shop/views.py": head.format(code)})[1], complete)
        again = BASE["shop/serializers.py"].replace("class OrderSerializer", "class LongTagSerializer(TagSerializer):\n    {}\n\n\nclass OrderSerializer")
        copy = "def copy(self, rows):\n        return type(self)(rows, many=True).data"
        self.assertFalse(self.uses("TagSerializer", **{"shop/serializers.py": again.format(copy)})[1])
        found, complete = self.uses("TagSerializer", **{"shop/serializers.py": again.format("pass"), "shop/more.py": "from .serializers import LongTagSerializer\nLongTagSerializer(rows, many=1)\n"})
        self.assertIn(("call", "True", ""), [use[:3] for use in found])   # a class below it
        self.assertTrue(complete)

    def test_code_outside_the_view_takes_its_serializer(self):
        view = ("from rest_framework import generics\nfrom .models import Tag\nfrom .serializers import TagSerializer\n\n\nclass V(generics.RetrieveAPIView):\n    queryset = Tag.objects.all()\n"
                "    serializer_class = TagSerializer\n")
        head, own = "from .views import V\n\n\n", ("view", "False", "")
        for code, more, complete in (("def f(view):\n    return view.serializer_class.Meta.model\n", [], True), ("def f(view):\n    return view.get_serializer().fields\n", [], True),
                                     ("def f(rows):\n    return V.serializer_class(rows, many=True).data\n", [("call", "True", "")], True),
                                     ("def f(rows, request):\n    v = V(request=request)\n    return v.get_serializer(rows, many=True).data\n", [("call", "True", "")], True),
                                     ("def f(view, rows):\n    kind = view.get_serializer_class()\n    if kind is None:\n        return\n    return kind(rows, many=True)\n", [("call", "True", "")], True),
                                     ("def g(view):\n    return view.serializer_class\n\n\ndef f(view, rows):\n    return g(view)(rows, many=True)\n", [("call", "True", "")], True),
                                     ("def g(kind, rows):\n    return kind(rows, many=True)\n\n\ndef f(view, rows):\n    return g(view.serializer_class, rows)\n", [("call", "True", "")], True),
                                     ("def g(kind):\n    return kind.Meta\n\n\ndef f(view):\n    return g(view.serializer_class)\n", [], True),
                                     ("def f(view):\n    return export(view.serializer_class)\n", [], False), ("def f(view):\n    return {'by': view.get_serializer}\n", [], False),
                                     ("class A:\n    def f(self, view):\n        self.kind = view.serializer_class\n", [], False),
                                     ("def f(view, rows):\n    return getattr(view, 'serializer_class')(rows, many=True)\n", [("call", "True", "")], True),
                                     ("def f(view):\n    return getattr(view.serializer_class, 'Meta', None)\n", [], True),
                                     ("def f(view, rows):\n    return getattr(view.serializer_class, 'many_init')(rows, many=True)\n", [], False),
                                     ("from operator import attrgetter\n\n\ndef f(view):\n    return attrgetter('serializer_class')(view)\n", [], False),
                                     ("def g(view):\n    return view.serializer_class\n\n\nh = g\n", [], False),
                                     ("KIND = None\n\n\ndef g(view):\n    global KIND\n    KIND = view.serializer_class\n", [], False),
                                     ("def f(view, rows):\n    s = view.get_serializer()\n    return s.__class__(rows, many=True).data\n", [], False),
                                     ("def f(view, rows):\n    return type(view.get_serializer())(rows, many=True).data\n", [], False)):
            with self.subTest(code):
                found, whole = self.uses("TagSerializer", **{"shop/views.py": view, "shop/more.py": head + code})
                self.assertEqual((sorted(use[:3] for use in found if use[0] != "nested"), whole), (sorted([*more, own]), complete))

    def test_answers_keep_no_tree(self):
        model = project(self, BASE)
        for name in list(model.django.serializers):
            usage.serializer_uses(model, name)
        for view in model.django.views.values():
            loading.view_loading(model, view, "list")
        trees = [weakref.ref(model.tree(file)) for file in model.files] + [weakref.ref(info.node) for info in model.classes]
        gc.disable()
        self.addCleanup(gc.enable)
        for file in model.files:
            model.forget(file)
        self.assertEqual({tree() for tree in trees}, {None})

    def test_class_found_in_another_way(self):
        head = "from rest_framework import serializers\nfrom .serializers import TagSerializer\n"
        for code in ("def f():\n    return serializers.ModelSerializer.__subclasses__()\n", "def f(kind):\n    return kind.__subclasses__()\n\n\nf(serializers.ModelSerializer)\n", "def f(kind):\n    return kind.__subclasses__()\n\n\nROOTS = [serializers.Serializer]\n", "def f():\n    return TagSerializer.__module__\n"):
            with self.subTest(code):
                self.assertFalse(self.uses("TagSerializer", **{"shop/more.py": head + code})[1])
        for code in ("def f(found: TagSerializer, rows):\n    kind = type(found)\n    return kind(rows, many=True)\n", "def f(found: TagSerializer, rows):\n    kind = found.__class__\n    return kind(rows, many=True)\n"):
            with self.subTest(code):
                self.assertFalse(self.uses("TagSerializer", **{"shop/more.py": head + code})[1])
        for more in ("\n\ndef f(name, rows):\n    return globals()[name + 'Serializer'](rows, many=True)\n", "\n\nclass Kept(serializers.ModelSerializer):\n    def __init_subclass__(cls, **more):\n        KINDS.append(cls)\n"
                     "\n\nclass TreeSerializer(Kept):\n    pass\n"):
            with self.subTest(more):
                code = "from rest_framework import serializers\n\nKINDS = []\n\n\nclass OwnSerializer(serializers.ModelSerializer):\n    pass\n" + more
                self.assertFalse(usage.serializer_uses(project(self, {**BASE, "shop/more.py": code}), "shop.more." + ("TreeSerializer" if "Tree" in more else "OwnSerializer")).complete)
        marked = "from rest_framework import serializers\nfrom .models import Tag\nfrom .registry import register\n\n\n@register\nclass OwnSerializer(serializers.ModelSerializer):\n    pass\n"
        self.assertFalse(usage.serializer_uses(project(self, {**BASE, "shop/more.py": marked, "shop/registry.py": "def register(cls):\n    return cls\n"}), "shop.more.OwnSerializer").complete)
        self.assertTrue(self.uses("TagSerializer", **{"shop/more.py": head + "def f(kind):\n    return kind.__subclasses__()\n"})[1])   # nobody gives it a serializer
        self.assertTrue(self.uses("TagSerializer", **{"shop/more.py": head + "class Other:\n    pass\n\n\ndef f():\n    return Other.__subclasses__()\n"})[1])
        top = "serializers.ModelSerializer"
        walk = "class Other:\n    pass\n\n\ndef walk(base):\n    for item in base.__subclasses__():\n        yield from walk(item)\n\n\nlist(walk(Other))\n"
        for code, complete in (("", True), ("list(walk({0}))\n", False), ("list(walk(base={0}))\n", False), ("list(walk({0} if walk else Other))\n", False), ("def roots():\n    yield {0}\n", False),
                               ("def every(base={0}):\n    return list(walk(base))\n", False), ("every = lambda base={0}: list(walk(base))\n", False), ("list(walk(None or {0}))\n", False),
                               ("TOP = {{'a': {0}}}\n", False), ("import operator\noperator.methodcaller('walk', {0})(walk)\n", False), ("list(walk('rest_framework.serializers.ModelSerializer'))\n", False),
                               ("def f(rows: list[{0}] | None) -> {0}:\n    kept: {0} = rows[0]\n    return kept\n\n\nprint(isinstance(walk, {0}), {0}.Meta)\n", True)):   # the class goes nowhere
            with self.subTest(code):
                self.assertEqual(self.uses("TagSerializer", **{"shop/more.py": head + walk + code.format(top)})[1], complete)
        for code in ("type.__subclasses__({0})\n", "class Tools:\n    @staticmethod\n    def walk(cls):\n        return cls.__subclasses__()\n\n\nTools.walk({0})\n", "def f(*, kind={0}):\n    return kind.__subclasses__()\n"):
            with self.subTest(code):
                self.assertFalse(self.uses("TagSerializer", **{"shop/more.py": head + code.format(top)})[1])
        for code in ("serializers.ListSerializer(rows, child=type(serializer)())", "type(serializer)(many=True).to_representation(rows)", "type(serializer)(many=True)", "type(serializer)(many=True, **more)"):
            with self.subTest(code):
                self.assertFalse(self.uses("TagSerializer", **{"shop/more.py": "def f(serializer, rows, more):\n    return " + code + "\n"})[1])
        head = "from importlib import import_module\nfrom django.utils.module_loading import import_string\n\nAPP = 'shop'\n\n\ndef f(app, name, rows):\n"
        for code, complete in (("    return import_string(f'{app}.serializers.{name}Serializer')\n", False), ("    path = '%s.serializers.%sSerializer' % (app, name)\n    return import_string(path)\n", False),
                               ("    return import_string('{}.{}Serializer'.format('shop.serializers', name))\n", False), ("    return import_string('.'.join([APP, 'serializers', name]))\n", False),
                               ("    return getattr(import_module(app + '.serializers'), name)\n", False), ("    return import_string(f'shop.api.{name}')\n", False),   # api.py takes it over
                               ("    import_module(app + '.serializers')\n", True), ("    return import_string(f'{app}.serializers.{name}Form')\n", True),
                               ("    return import_string(f'{app}.tables.{name}Serializer')\n", True), ("    return import_string(f'{app}.{name}')\n", True)):   # the texts of the project are asked
            with self.subTest(code):
                self.assertEqual(self.uses("TagSerializer", **{"shop/more.py": head + code, "shop/api.py": "from shop.serializers import TagSerializer\n"})[1], complete)
        field = ("from rest_framework import serializers\nfrom .models import Tag\n\n\nclass Again(serializers.Serializer):\n    def to_representation(self, value):\n"
                 "        return {}(value.children.all(), many=True).data\n\n\nclass TreeSerializer(serializers.ModelSerializer):\n    children = Again()\n")
        for made, complete in (("self.parent.parent.__class__", False), ("Other", True)):
            with self.subTest(made):
                self.assertEqual(usage.serializer_uses(project(self, {**BASE, "shop/tree.py": field.format(made)}), "shop.tree.TreeSerializer").complete, complete)

    def test_actions_no_request_gets_to(self):
        view = ("from rest_framework import viewsets\nfrom .models import Tag\nfrom .serializers import TagSerializer\n\n\nclass V(viewsets.ModelViewSet):\n    queryset = Tag.objects.all()\n"
                "    serializer_class = TagSerializer\n{}")
        head = "from django.urls import include, path\nfrom rest_framework.routers import DefaultRouter\nfrom .views import V\nrouter = DefaultRouter()\n"
        every = ["create", "list", "partial_update", "retrieve", "update"]
        for more, urls, expected in (("    http_method_names = ['get', 'head']\n", "", ["list", "retrieve"]), ("", "urlpatterns = [path('a', V.as_view({'get': 'list'}))]\n", ["list"]),
                                     ("", "router.register('a', V)\nurlpatterns = [path('a', V.as_view({'get': 'list'})), path('', include(router.urls))]\n", every),
                                     ("", "urlpatterns = [path('a', V.as_view(ACTIONS))]\n", every), ("", "", every)):
            with self.subTest(more + urls):
                found, complete = self.uses("TagSerializer", **{"shop/views.py": view.format(more), "shop/urls.py": head + urls})
                self.assertEqual((sorted(use[2] for use in found if use[0] == "view"), complete), (every if expected is every else expected, True))

    def test_rows_that_the_serializer_changes(self):
        for code in ("    class Meta:\n        model = Tag\n        fields = ['name']\n        list_serializer_class = Rows\n",
                     "    @classmethod\n    def many_init(cls, *args, **kwargs):\n        return Rows(*args, **kwargs)\n"):
            with self.subTest(code):
                more = "from rest_framework import serializers\nfrom .models import Tag\n\n\nclass RowSerializer(serializers.ModelSerializer):\n" + code + "\n\ndef a():\n    RowSerializer(Tag.objects.all(), many=True)\n"
                found = usage.serializer_uses(project(self, {**BASE, "shop/more.py": more}), "shop.more.RowSerializer")
                self.assertEqual([(use.many, use.loading) for use in found.uses if use.how == "call"], [(True, None)])

    def test_not_a_serializer(self):
        self.assertIsNone(usage.serializer_uses(project(self, BASE), "shop.models.Order"))


class Reached(unittest.TestCase):
    def test_contexts(self):
        model = project(self, {**BASE, "shop/more.py": "def used():\n    inner()\n\n\ndef inner():\n    pass\n\n\ndef alone():\n    pass\n",
                               "shop/api.py": "from rest_framework.decorators import api_view\nfrom .more import used\n\n\n@api_view()\ndef a(request):\n    used()\n",
                               "shop/management/commands/run.py": "from shop.more import used\n\n\ndef handle():\n    used()\n"})
        for name, expected in (("inner", {"request", "command"}), ("alone", {"unknown"})):
            function = model.function_info("shop.more." + name)
            self.assertEqual(reach.contexts(model, function, function.file), expected)

    def test_ways_that_are_no_calls(self):
        command = "from django.core.management.base import BaseCommand\nfrom shop.more import put\n\n\nclass Command(BaseCommand):\n    def handle(self, *a, **k):\n        put()\n"
        more = "def put():\n    pass\n\n\n"
        for code, expected in (("", {"command"}), ("Thread(target=put).start()\n", {"command", "unknown"}), ("ALL = {'put': put}\n", {"command", "unknown"}),
                               ("from django.core.management import call_command\nfrom celery import shared_task\n@shared_task\ndef t():\n    call_command('run')\n", {"command", "task"}),
                               ("from django.core.management import call_command\ndef t(request):\n    call_command(name)\n", {"command", "unknown"})):
            with self.subTest(code):
                model = project(self, {**BASE, "shop/more.py": more + code, "shop/management/commands/run.py": command})
                function = model.function_info("shop.more.put")
                self.assertEqual(reach.contexts(model, function, function.file), expected)
        open_action = ("from rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom .models import Order\n\n\nclass V(viewsets.ModelViewSet):\n"
                       "    permission_classes = [permissions.IsAdminUser]\n    queryset = Order.objects.all()\n\n    @action(detail=False{})\n    def a(self, request):\n        pass\n")
        for given, expected in (("", {"admin"}), (", permission_classes=[permissions.AllowAny]", {"request"})):
            model = project(self, {**BASE, "shop/views.py": open_action.format(given)})
            function = model.class_info("shop.views.V").methods["a"]
            self.assertEqual(reach.contexts(model, function, function.file), expected)


class Imports(unittest.TestCase):
    FILES = {"app/__init__.py": "", "app/a.py": "import os\n", "app/b.py": "from app import c\n", "app/c.py": "from .a import x\n",
             "app/late.py": "def f():\n    from app import a\n", "app/typed.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app.a import x\n",
             "app/user.py": "import app.a\nimport app.b\n", "tests/test_a.py": "import app.a\n"}

    def check(self, source, target, **more):
        found = imports.import_possible(project(self, {**self.FILES, **more}), source, target)
        return found.possible, found.reason, found.path

    def test_cycles(self):
        self.assertEqual(self.check("app/a.py", "app/b.py"), (None, "cycle", ["app/b.py", "app/c.py", "app/a.py"]))   # it works when c is loaded first
        self.assertEqual(self.check("app/b.py", "app/a.py"), (True, None, []))
        self.assertEqual(self.check("app/a.py", "app/late.py"), (True, None, []))
        self.assertEqual(self.check("app/a.py", "app/typed.py"), (True, None, []))
        self.assertEqual(self.check("app/a.py", "app/a.py"), (False, "itself", ["app/a.py"]))
        self.assertEqual(self.check("app/a.py", "tests/test_a.py"), (False, "test", []))
        self.assertEqual(self.check("app/a.py", "app/none.py"), (None, "unknown", []))

    def test_imports_that_fail_in_another_way(self):
        self.assertEqual(self.check("p/a.py", "p/s/c.py", **{"p/__init__.py": "", "p/a.py": "", "p/s/__init__.py": "from p.a import x\n", "p/s/c.py": ""}),
                         (None, "cycle", ["p/s/__init__.py", "p/a.py"]))   # it works when p.s is loaded first
        self.assertEqual(self.check("a1.py", "b1.py", **{"a1.py": "", "b1.py": "import a1\n"})[:2], (None, "cycle"))
        self.assertEqual(self.check("a1.py", "b1.py", **{"a1.py": "x = 1\n", "b1.py": "class B:\n    from a1 import x\n"})[:2], (False, "cycle"))
        self.assertEqual(self.check("a1.py", "b1.py", **{"a1.py": "", "b1.py": "from importlib import import_module\nimport_module('a1')\n"})[:2], (None, "unknown"))
        self.assertEqual(self.check("a1.py", "b1.py", **{"a1.py": "", "b1.py": "if __name__ == '__main__':\n    from a1 import x\n"})[:2], (True, None))
        self.assertEqual(self.check("a1.py", "b1.py", **{"a1.py": "", "b1.py": "def (:\n"})[:2], (None, "unknown"))
        for source in ("shop/apps.py", "conf/settings.py", "shop/__init__.py"):
            self.assertEqual(self.check(source, "shop/views.py", **{**BASE, "shop/apps.py": ""})[:2], (False, "registry"))
        self.assertEqual(self.check("shop/admin.py", "shop/migrations/0001_initial.py", **{**BASE, "shop/migrations/0001_initial.py": ""})[:2], (False, "name"))

    def test_circle_that_fails_whichever_file_is_first(self):
        files = {"a1.py": "import os\n\nx = 1\n", "b1.py": "from c1 import z\n\ny = 1\n", "c1.py": "from a1 import x\n\nz = 1\n"}
        self.assertEqual(self.check("a1.py", "b1.py", **files), (False, "cycle", ["b1.py", "c1.py", "a1.py"]))
        self.assertEqual(self.check("a1.py", "b1.py", **{**files, "c1.py": "z = 1\nfrom a1 import x\n"})[:2], (None, "cycle"))   # z is there when b1 asks
        self.assertEqual(self.check("a1.py", "b1.py", **{**files, "b1.py": "y = 1\nfrom c1 import z\n"})[:2], (None, "cycle"))   # y may be what a1 wants
        self.assertEqual(self.check("a1.py", "b1.py", **{**files, "b1.py": "import c1\n\ny = 1\n"})[:2], (None, "cycle"))

    def test_name_of_a_package_that_is_still_loading(self):
        files = {"p/__init__.py": "from .first import one\nfrom .orders import make\nfrom .later import two\n", "p/first.py": "one = 1\n", "p/orders.py": "make = 1\n", "p/later.py": "two = 1\n"}
        for name, possible in (("make", False), ("two", False), ("one", None), ("later", None)):
            with self.subTest(name):
                self.assertEqual(self.check("p/orders.py", "q1.py", **{**files, "q1.py": f"from p import {name}\n"})[0], possible)
        self.assertEqual(self.check("p/orders.py", "q1.py", **{**files, "q1.py": "def f():\n    from p import make\n"})[0], True)

    def test_name_that_may_be_there_already(self):
        circle = {"a1.py": "import os\n\nx = 1\n", "b1.py": "from c1 import z\n\ny = 1\n", "c1.py": "from a1 import x\n\nz = 1\n", "d1.py": "z = 1\n"}
        for changed in ({"c1.py": "from d1 import *\nfrom a1 import x\n\nz = 1\n"}, {"c1.py": "def __getattr__(name):\n    return 1\n\n\nfrom a1 import x\n\nz = 1\n"},
                        {"b1.py": "from d1 import *\nfrom c1 import z\n\ny = 1\n"}):
            with self.subTest(changed):
                self.assertEqual(self.check("a1.py", "b1.py", **{**circle, **changed})[:2], (None, "cycle"))
        package = {"p/__init__.py": "from .orders import make\n", "p/orders.py": "make = 1\n", "q1.py": "from p import make\n"}
        self.assertEqual(self.check("p/orders.py", "q1.py", **package)[:2], (False, "cycle"))
        self.assertEqual(self.check("p/orders.py", "q1.py", **{**package, "q1.py": "z = 1\nfrom p import make\n"})[:2], (None, "cycle"))
        self.assertEqual(self.check("p/orders.py", "q1.py", **{**package, "p/__init__.py": "from .first import *\nfrom .orders import make\n", "p/first.py": "make = 1\n"})[:2], (None, "cycle"))
        self.assertEqual(self.check("a1.py", "p/async.py", **{**circle, "p/__init__.py": "", "p/async.py": ""})[:2], (False, "name"))
        self.assertEqual(self.check("my-site/shop/views.py", "my-site/helpers.py", **{"my-site/shop/__init__.py": "", "my-site/shop/views.py": "", "my-site/helpers.py": ""})[:2], (None, "name"))
        for above in ("import io\nwith io.StringIO() as z:\n    pass\n", "print(z := 1)\n", "globals()['z'] = 1\n", "def fill():\n    global z\n    z = 1\n\n\nfill()\n"):
            with self.subTest(above):
                self.assertEqual(self.check("a1.py", "b1.py", **{**circle, "c1.py": above + "from a1 import x\n\nz = 1\n"})[:2], (None, "cycle"))
        guarded = "try:\n    from .models import Order\nexcept Exception:\n    Order = None\n"
        self.assertEqual(self.check("shop/apps.py", "shop/late.py", **{**BASE, "shop/apps.py": "", "shop/late.py": guarded})[:2], (None, "registry"))

    def test_import_that_does_not_take_a_missing_name(self):
        for code in ("from a1 import *\n", "try:\n    from a1 import x\nexcept ImportError:\n    x = None\n", "import sys\nif sys.version_info < (3, 0):\n    from a1 import x\n"):
            self.assertEqual(self.check("a1.py", "b1.py", **{"a1.py": "", "b1.py": code})[:2], (None, "cycle"))
        self.assertEqual(self.check("a1.py", "b1.py", **{"a1.py": "", "b1.py": "if False:\n    from a1 import x\n"})[:2], (True, None))
        package = {"p/__init__.py": "from .a import x\n", "p/a.py": "x = 1\n", "p/other.py": "", "q1.py": "from p import other\n"}
        self.assertEqual(self.check("p/a.py", "p/__init__.py", **package)[:2], (None, "cycle"))   # the package is there already, not all of its names
        self.assertEqual(self.check("p/a.py", "q1.py", **package)[:2], (None, "cycle"))   # q1 first: it loads p, and that loads p.a in its middle

    def test_target_that_does_not_load_itself(self):
        for code in ("from app.gone import y\n", "from .gone import y\n", "from .a import nothere\n", "raise RuntimeError('not here')\n", "import sys\nsys.exit(1)\n", "from .t2 import q\nz = 1\n"):
            with self.subTest(code):
                self.assertEqual(self.check("app/late.py", "app/t.py", **{"app/t.py": code, "app/t2.py": "from .t import z\nq = 1\n"})[:2], (None, "unknown"))

    def test_circle_that_always_starts_at_the_package(self):
        inside = {"p/__init__.py": "x = 1\nfrom .a import y\n", "p/a.py": "from p import x\ny = 1\n"}
        self.assertEqual(self.check("app/late.py", "p/a.py", **inside)[:2], (True, None))
        side = {"p/__init__.py": "from .a import y\n", "p/a.py": "y = 1\nfrom .b import x\n", "p/b.py": "from .a import y\nx = 1\n"}
        self.assertEqual(self.check("app/late.py", "p/b.py", **side)[:2], (True, None))
        self.assertEqual(self.check("app/late.py", "p/b.py", **{**side, "p/__init__.py": ""})[:2], (None, "unknown"))
        across = {"p1.py": "x = 1\nfrom q1 import y\n", "q1.py": "from p1 import x\ny = 1\n"}   # it works only when p1 is first
        self.assertEqual(self.check("app/late.py", "q1.py", **across)[:2], (None, "unknown"))

    def test_before_the_models_are_ready(self):
        early = {**BASE, "conf/__init__.py": "from .worker import app\n", "conf/worker.py": "app = 1\n", "shop/apps.py": "from .checks import a\n", "shop/checks.py": "a = 1\n",
                 "shop/users.py": "from django.contrib.auth.models import User\n", "shop/flags.py": "from django.conf import settings\nA = settings.DEBUG\n", "shop/plain.py": "import os\n",
                 "shop/late.py": "from django.apps import apps\nOrder = apps.get_model('shop', 'Order')\n", "shop/words.py": "from django.utils.translation import gettext as _\nNAME = _('a')\n",
                 "shop/lazy.py": "from django.utils.translation import gettext_lazy as _\nNAME = _('a')\n",
                 "shop/asks.py": "from django.contrib.auth import get_user_model\nUser = get_user_model()\n", "extra/__init__.py": "", "extra/models.py": BASE["shop/models.py"],
                 "conf/wsgi.py": "from django.core.wsgi import get_wsgi_application\napplication = get_wsgi_application()\n"}
        for source, target, expected in (
                ("conf/worker.py", "shop/models.py", False), ("shop/checks.py", "shop/models.py", False), ("shop/apps.py", "shop/users.py", False), ("conf/settings.py", "shop/flags.py", None),
                ("conf/settings.py", "shop/plain.py", True), ("shop/apps.py", "shop/late.py", None), ("shop/apps.py", "shop/words.py", None), ("shop/apps.py", "shop/lazy.py", True), ("conf/wsgi.py", "shop/models.py", None), ("shop/models.py", "shop/asks.py", None), ("shop/views.py", "shop/asks.py", True),
                ("shop/admin.py", "extra/models.py", None)):
            with self.subTest(source + " " + target):
                self.assertEqual(self.check(source, target, **early)[0], expected)

    def test_packages(self):
        project_file = '[project]\nname = "{}"\ndependencies = [{}]\n'
        more = {"one/pyproject.toml": project_file.format("one-lib", ""), "one/one/__init__.py": "", "one/one/a.py": "x = 1\n", "one/one/b.py": "from one.a import x\n",
                "two/pyproject.toml": project_file.format("two", '"one_lib>=1"'), "two/two/__init__.py": "", "two/two/a.py": "from two import a\nimport one.a\n"}
        self.assertEqual(self.check("one/one/a.py", "two/two/a.py", **more), (False, "package", ["two"]))
        self.assertEqual(self.check("two/two/a.py", "one/one/b.py", **more), (True, None, []))
        self.assertEqual(self.check("one/one/a.py", "two/two/a.py", **{**more, "one/one/c.py": "import two.a\n"})[:2], (None, "package"))   # it is done already
        self.assertEqual(self.check("one/one/a.py", "two/two/c.py", **{**more, "two/two/c.py": "", "one/requirements.txt": "-e ../two\n"}), (True, None, []))
        self.assertEqual(self.check("one/one/a.py", "two/two/c.py", **{**more, "two/two/c.py": "", "one/requirements/base.txt": "-e ../../two\n"}), (True, None, []))


if __name__ == "__main__":
    unittest.main()
