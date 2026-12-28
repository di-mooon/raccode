"""Unit tests of the Django facts of the project model: model/django.py (models) and model/drf.py (serializers, views, urls)."""
import ast
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import load

rc_model = load("src/raccode/model/api.py")

FILES = {
    "manage.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'conf.settings')\n",
    "conf/__init__.py": "",
    "conf/settings.py": "INSTALLED_APPS = ['shop']\nAUTH_USER_MODEL = 'shop.Person'\nROOT_URLCONF = 'conf.urls'\nREST_FRAMEWORK = {\n"
                        "    'DEFAULT_PERMISSION_CLASSES': ['shop.permissions.IsStaff'],\n}\n",
    "conf/urls.py": "from django.urls import include, path\nurlpatterns = [path('api/', include('shop.urls'))]\n",
    "conf/celery.py": "from celery import Celery\napp = Celery('conf')\n",
    "shop/__init__.py": "",
    "shop/permissions.py": "from rest_framework.permissions import BasePermission\n\n\nclass IsStaff(BasePermission):\n    pass\n\n\n"
                           "class IsOwner(BasePermission):\n    pass\n",
    "shop/fields.py": "from django.db import models\n\n\nclass HeaderField(models.TextField):\n    def from_db_value(self, value, *args):\n"
                      "        return value.split(',')\n\n\nclass MoneyField(models.DecimalField):\n"
                      "    def __init__(self, *args, **kwargs):\n        kwargs.setdefault('max_digits', 12)\n        kwargs['null'] = True\n"
                      "        super().__init__(*args, **kwargs)\n",
    "shop/models.py": '''from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from .fields import HeaderField, MoneyField


class Person(AbstractUser):
    nick = models.CharField(max_length=20, unique=True)


class Stamped(models.Model):
    created = models.DateTimeField(auto_now_add=True)
    author = models.ForeignKey("Person", null=True, on_delete=models.SET_NULL, related_name="%(class)s_set")

    class Meta:
        abstract = True
        ordering = ["created"]


class OrderQuerySet(models.QuerySet):
    def open(self):
        return self.filter(closed=False)


class Tag(models.Model):
    name = models.SlugField()


class Order(Stamped):
    class State(models.TextChoices):
        NEW = "new", "New"

    number = models.CharField(max_length=30)
    state = models.CharField(max_length=10, choices=State.choices, default=State.NEW)
    closed = models.BooleanField(default=False)
    total = MoneyField(decimal_places=2)
    headers = HeaderField(blank=True)
    parent = models.ForeignKey("self", null=True, on_delete=models.CASCADE)
    tags = models.ManyToManyField(Tag, related_name="orders")
    objects = OrderQuerySet.as_manager()

    class Meta(Stamped.Meta):
        unique_together = [("number", "author")]
        constraints = [models.UniqueConstraint(fields=["number", "state"], name="a"),
                       models.UniqueConstraint(fields=["parent"], condition=Q(closed=False), name="b")]
        indexes = [models.Index(fields=["created"])]

    @property
    def title(self):
        return self.number.upper()


class Line(models.Model):
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="lines")
    amount = models.PositiveIntegerField()


class Invoice(models.Model):
    order = models.OneToOneField("shop.Order", models.CASCADE)


class OpenOrder(Order):
    class Meta:
        proxy = True
''',
    "shop/serializers.py": '''from rest_framework import serializers
from .models import Line, Order

BASE = ("id", "number")


class LineSerializer(serializers.ModelSerializer):
    class Meta:
        model = Line
        fields = "__all__"


class OrderSerializer(serializers.ModelSerializer):
    lines = LineSerializer(many=True, read_only=True)
    secret = serializers.CharField(write_only=True)

    class Meta:
        model = Order
        fields = BASE + ("lines", "secret", "title", "state")
        read_only_fields = ["state"]


class PlainSerializer(serializers.Serializer):
    name = serializers.CharField()


class ComputedSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = make()
''',
    "shop/views.py": '''from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import DetailView
from rest_framework import viewsets, generics
from rest_framework.decorators import api_view, permission_classes, action
from rest_framework.permissions import AllowAny, IsAuthenticated
from .models import Order
from .permissions import IsOwner, IsStaff
from .serializers import OrderSerializer


class OrderViewSet(viewsets.ModelViewSet):
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated & IsOwner | IsStaff]

    @action(detail=True)
    def close(self, request, pk=None):
        return probe(self.get_object())


class DefaultView(generics.ListAPIView):
    queryset = Order.objects.open()


class ChildView(OrderViewSet):
    def get_permissions(self):
        return []


class OrderPage(LoginRequiredMixin, DetailView):
    model = Order

    def title(self):
        return probe(self.object).number


@api_view(["POST"])
@permission_classes([AllowAny])
def hook(request):
    pass


def plain(request):
    pass
''',
    "shop/urls.py": '''from django.contrib.auth.decorators import login_required
from django.urls import include, path, re_path
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register("orders", views.OrderViewSet)
urlpatterns = [path("v1/", include(router.urls)), path("page/<int:pk>/", login_required(views.OrderPage.as_view()), name="page"),
               re_path(r"^plain/$", views.plain)]
''',
    "shop/signals.py": '''from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from .models import Order


@receiver(post_save, sender=Order)
def saved(sender, instance, **kwargs):
    pass


def gone(sender, **kwargs):
    pass


pre_delete.connect(gone, sender=Order)
''',
    "shop/admin.py": "from django.contrib import admin\nfrom .models import Line, Order\n\n\n@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n"
                     "    pass\n\n\nadmin.site.register(Line)\n",
    "shop/tasks.py": "from celery import shared_task\nfrom conf.celery import app\n\n\n@shared_task(name='x', max_retries=3)\ndef one():\n    pass\n\n\n"
                     "@app.task\ndef two():\n    pass\n",
}

ROWS = [
    ("Order.objects.open().filter(closed=True).first()", "shop.models.Order | None"),
    ("Order.objects.get(pk=1).author", "shop.models.Person | None"), ("Order.objects.get(pk=1).number", "builtins.str"),
    ("Order.objects.get(pk=1).lines.all()[0].amount", "builtins.int"), ("Order.objects.get(pk=1).headers", "None"),   # from_db_value()
    ("Order.objects.get(pk=1).title", "builtins.str"), ("Order.objects.count()", "builtins.int"),
    ("Order.objects.get(pk=1).author_id", "builtins.int | None"),
    ("Order.objects.values('number')", "queryset shop.models.OrderQuerySet[shop.models.Order, builtins.dict[builtins.str, ?]]"),
    ("Order.objects.get(pk=1).get_state_display()", "builtins.str"),
    ("Order.DoesNotExist", "class django.core.exceptions.ObjectDoesNotExist"),
    ("[o.lines for o in Order.objects.all()][0]", "manager django.db.models.Manager[shop.models.Line]"),
    ("Order.objects.get(pk=1).invoice.order", "shop.models.Order"), ("Order.objects.filter(pk=1).unknown_method()", "None")]
FILES["shop/probes.py"] = "from .models import Order\n\n\ndef probes():\n" + "".join("    probe({})\n".format(text) for text, _expected in ROWS)


class DjangoCase(unittest.TestCase):
    files = FILES

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        for name, text in cls.files.items():
            path = Path(folder.name, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        cls.model = rc_model.ProjectModel(folder.name, cache_dir=False)
        cls.django = cls.model.django

    def types_at(self, file):
        """{text of X: its type} of every probe(X) in a file."""
        return {ast.unparse(node.args[0]): str(self.model.type_of(node.args[0], file)) for node in ast.walk(self.model.tree(file))
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "probe"}


class Models(DjangoCase):
    def test_fields(self):
        order = self.django.model("shop.models.Order")
        self.assertEqual(list(order.fields)[:3], ["id", "created", "author"])
        self.assertEqual({name: field.type for name, field in order.own_fields.items()},
                         {"number": "CharField", "state": "CharField", "closed": "BooleanField", "total": "DecimalField", "headers": "TextField",
                          "parent": "ForeignKey", "tags": "ManyToManyField"})
        self.assertEqual((order.fields["number"].max_length, order.fields["number"].null, order.fields["state"].has_default), (30, False, True))
        self.assertTrue(order.fields["created"].auto)
        self.assertTrue(self.django.model("shop.models.Person").fields["nick"].unique)

    def test_class_of_a_field_sets_its_options(self):
        self.assertTrue(self.django.model("shop.models.Order").fields["total"].null)

    def test_relations_are_read_once(self):
        """A rule asks for the relations of a model at every node of the code: the second answer reads nothing; an answer given while the reverse relations are collected is not kept."""
        django = rc_model.ProjectModel(self.model.root, cache_dir=False).django   # nobody has asked this one yet
        order, seen, add = django.model("shop.models.Order"), [], django._add_reverse
        with mock.patch.object(django, "_add_reverse", lambda *given: (seen.append(len(order.relations)), add(*given))):
            relations = order.relations
        self.assertLess(seen[0], len(relations))
        with mock.patch.object(django, "relation_of", wraps=django.relation_of) as relation_of:
            self.assertIs(relations, order.relations)
            self.assertEqual(0, relation_of.call_count)

    def test_relations(self):
        order = self.django.model("shop.models.Order")
        shown = {name: (item.kind, item.target.rpartition(".")[2], item.many) for name, item in order.relations.items()}
        self.assertEqual(shown, {"author": ("fk", "Person", False), "parent": ("fk", "Order", False), "tags": ("m2m", "Tag", True),
                                 "order_set": ("reverse_fk", "Order", True), "lines": ("reverse_fk", "Line", True),
                                 "invoice": ("reverse_o2o", "Invoice", False)})
        self.assertEqual((order.relations["author"].on_delete, order.relations["lines"].on_delete), ("SET_NULL", "PROTECT"))
        self.assertIn("order_set", self.django.model("shop.models.Person").relations)   # %(class)s of an abstract model

    def test_meta(self):
        order = self.django.model("shop.models.Order")
        self.assertEqual(order.unique_together, [("number", "author")])
        self.assertIn(("number", "state"), [tuple(item) for item in order.unique_sets])
        self.assertNotIn(("parent",), [tuple(item) for item in order.unique_sets])   # only with a condition
        self.assertEqual((len(order.constraints), order.abstract), (2, False))
        self.assertTrue(self.django.model("shop.models.Stamped").abstract)
        self.assertTrue(self.django.model("shop.models.OpenOrder").proxy)
        self.assertEqual(self.django.user_model, "shop.models.Person")

    def test_unique_rules_written_in_other_ways(self):
        """A constant, a sum, a rule of the parent, column names, a migration: the same fact in names of fields."""
        head = "from django.db import models\nfrom django.db.models import F\nfrom .rules import RULES, one_of\n\n\nclass Base(models.Model):\n    name = models.TextField()\n" \
               "    owner = models.ForeignKey('shop.Person', on_delete=models.CASCADE)\n\n    class Meta:\n        abstract = True\n        constraints = RULES\n\n\n"
        rules = "from django.db import models\n\nNAMES = ['owner_id', 'name']\nRULES = [models.UniqueConstraint(fields=NAMES, name='a')]\n\n\ndef one_of(*names):\n" \
                "    return models.UniqueConstraint(fields=names, name='b')\n"
        both = ("owner", "name")
        for name, meta, sets, unread in (
                ("inherited", "", [both], False), ("sum", "constraints = Base.Meta.constraints + [models.UniqueConstraint(F('name'), name='c')]", [both, ("name",)], False),
                ("star", "constraints = [*Base.Meta.constraints]", [both], False), ("own Meta", "ordering = ['name']", [], False), ("function", "constraints = [one_of('name')]", [], True),
                ("flat", "unique_together = 'name', 'owner'", [("name", "owner")], False), ("condition", "constraints = [models.UniqueConstraint(fields=['name'], condition=models.Q(name='x'), name='d')]", [], False)):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                code = head + "class Label(Base):\n" + ("    class Meta:\n        " + meta + "\n" if meta else "    pass\n")
                for path, text in {**FILES, "shop/labels.py": code, "shop/rules.py": rules}.items():
                    Path(folder, path).parent.mkdir(parents=True, exist_ok=True)
                    Path(folder, path).write_text(text, encoding="utf-8")
                label = rc_model.ProjectModel(folder, cache_dir=False).django.model("shop.labels.Label")
                self.assertEqual(([item for item in label.unique_sets if item != ("id",)], label.has_unread_rules), (sets, unread))
                self.assertEqual([label.field_called(text) for text in ("owner", "owner_id", "owner__id", "owner__pk", "owner__exact", "pk", "owner__name", "name_id")],
                                 ["owner"] * 5 + ["id", "owner__name", "name_id"])

    def test_lookup_path(self):
        found = self.django.path(self.django.model("shop.models.Line"), "order__author__nick")
        self.assertEqual([item.name for item in found], ["order", "author", "nick"])
        self.assertIsNone(self.django.path(self.django.model("shop.models.Line"), "order__missing"))

    def test_types_of_rows(self):
        self.assertEqual(self.types_at("shop/probes.py"), dict(ROWS))

    def test_types_inside_views(self):
        self.assertEqual(self.types_at("shop/views.py"), {"self.get_object()": "shop.models.Order", "self.object": "shop.models.Order"})


class Rest(DjangoCase):
    def test_two_programs_with_modules_of_the_same_name(self):
        with tempfile.TemporaryDirectory() as folder:
            for program, field in (("api", "number"), ("old", "title")):
                for path, text in (("manage.py", ""), ("shop/__init__.py", ""), ("shop/models.py", "from django.db import models\n\n\nclass Order(models.Model):\n    {} = models.CharField()\n".format(field)),
                                   ("shop/serializers.py", "from rest_framework import serializers\nfrom .models import Order\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n"
                                                           "    class Meta:\n        model = Order\n        fields = ['{}']\n".format(field))):
                    place = Path(folder, program, path)
                    place.parent.mkdir(parents=True, exist_ok=True)
                    place.write_text(text, encoding="utf-8")
            model = rc_model.ProjectModel(folder, cache_dir=False)
            for program, field in (("api", "number"), ("old", "title")):
                found = model.django.serializer(model.class_by_name(program + "/shop/serializers.py", "OrderSerializer"))
                self.assertEqual([field], list(found.fields))

    def test_serializer_fields(self):
        order = self.django.serializer("shop.serializers.OrderSerializer")
        self.assertEqual((order.model, list(order.fields)), ("shop.models.Order", ["id", "number", "lines", "secret", "title", "state"]))
        self.assertEqual((order.read_only, order.write_only), ({"id", "lines", "title", "state"}, {"secret"}))
        line = self.django.serializer("shop.serializers.LineSerializer")
        self.assertTrue(line.all_fields)
        self.assertEqual(list(line.fields), ["id", "order", "amount"])
        self.assertEqual(list(self.django.serializer("shop.serializers.PlainSerializer").fields), ["name"])
        self.assertIsNone(self.django.serializer("shop.serializers.ComputedSerializer").fields)

    def test_names_that_are_no_field_of_the_project(self):
        """A field of a class of a library is written like any other, a property is only shown, a name nobody has is not known."""
        with tempfile.TemporaryDirectory() as folder:
            for name, text in {"shop/models.py": '''from django.contrib.auth.models import AbstractUser
from django.db import models
from model_utils.models import TimeStampedModel, StatusModel
from marks.models import Marks


class User(AbstractUser):
    shop = models.ForeignKey("Shop", models.CASCADE)
    kind = models.CharField(max_length=9)
    tags = Marks()
    short = property(lambda self: self.kind)

    def __init__(self, *args):
        self.seen = 1

    @property
    def last_name(self): return self.kind


class Shop(TimeStampedModel, StatusModel):
    def total(self): return 1


class Market(Shop):
    pass
''', "shop/serializers.py": '''from rest_framework import serializers
from .models import Market, Shop, User


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "pk", "kind", "email", "is_staff", "password", "groups", "last_name", "short", "tags", "seen", "nobody", "shop_id", "get_kind_display", "get_full_name"]
        extra_kwargs = {"is_staff": {"read_only": True}}


class ShopSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shop
        fields = ["created", "status", "total"]


class MarketSerializer(serializers.ModelSerializer):
    class Meta:
        model = Market
        fields = ["url", "shop_ptr_id"]
'''}.items():
                path = Path(folder, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            django = rc_model.ProjectModel(folder, cache_dir=False).django
            answers = {name: field.read_only for item in ("User", "Shop", "Market") for name, field in django.serializer("shop.serializers.{}Serializer".format(item)).fields.items()}
        only_shown = dict.fromkeys(["id", "pk", "is_staff", "last_name", "short", "shop_id", "get_kind_display", "get_full_name", "created", "total", "url", "shop_ptr_id"], True)
        self.assertEqual(answers, {**only_shown, **dict.fromkeys(["kind", "email", "password", "groups", "status"], False), "tags": None, "seen": None, "nobody": None})

    def test_options_given_to_the_fields(self):
        head = "from rest_framework import serializers\nfrom .models import Order\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Order\n        fields = ['id', 'number', 'state']\n        "
        for code, expected in (("extra_kwargs = {'number': {'read_only': True}}", {"id", "number"}), ("extra_kwargs = {'number': {'read_only': flag()}}", {"id"}), ("extra_kwargs = make()", {"id"}),
                               ("extra_kwargs = {'number': {'write_only': True}, 'id': {'read_only': False}}", set())):
            with self.subTest(code):
                with tempfile.TemporaryDirectory() as folder:
                    for name, text in {**FILES, "shop/serializers.py": head + code + "\n"}.items():
                        path = Path(folder, name)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(text, encoding="utf-8")
                    found = rc_model.ProjectModel(folder, cache_dir=False).django.serializer("shop.serializers.OrderSerializer")
                self.assertEqual(found.read_only, expected)
                self.assertEqual(found.fields["number"].read_only, True if "number" in expected else False if "write_only" in code else None)
                self.assertEqual(found.write_only, {"number"} if "write_only" in code else set())

    def test_permissions(self):
        own = self.django.view("shop.views.OrderViewSet")
        self.assertEqual((own.kind, own.model, own.serializer, own.permissions_source),
                         ("viewset", "shop.models.Order", "shop.serializers.OrderSerializer", "own"))
        self.assertEqual(own.permissions, ("rest_framework.permissions.IsAuthenticated | shop.permissions.IsOwner | shop.permissions.IsStaff",))
        self.assertIn("close", own.actions)
        default = self.django.view("shop.views.DefaultView")
        self.assertEqual((default.permissions, default.permissions_source), (("shop.permissions.IsStaff",), "default"))
        computed = self.django.view("shop.views.ChildView")
        self.assertEqual((computed.permissions, computed.permissions_source), (None, "method"))
        hook = self.django.view("shop.views.hook")
        self.assertEqual((hook.kind, hook.methods, hook.permissions), ("function", ["post"], ("rest_framework.permissions.AllowAny",)))
        self.assertEqual(self.django.view("shop.views.OrderPage").guards, ["LoginRequiredMixin"])

    def test_urls(self):
        found = {url.view: (url.full_route, url.guards) for url in self.django.urls}
        self.assertEqual(found, {"shop.views.OrderViewSet": ("api/v1/orders", []), "shop.views.plain": ("api/plain/$", []),
                                 "shop.views.OrderPage": ("api/page/<int:pk>/", ["django.contrib.auth.decorators.login_required"])})
        self.assertEqual(self.django.view("shop.views.plain").kind, "django_function")

    def test_signals_admin_tasks(self):
        self.assertEqual([(item.function.name, item.signal.rpartition(".")[2], item.sender) for item in self.django.signals],
                         [("saved", "post_save", "shop.models.Order"), ("gone", "pre_delete", "shop.models.Order")])
        self.assertEqual([(item.cls and item.cls.short_name, item.model) for item in self.django.admin],
                         [("OrderAdmin", "shop.models.Order"), (None, "shop.models.Line")])
        self.assertEqual([(item.function.name, item.kind, item.name, sorted(item.options)) for item in self.django.tasks],
                         [("one", "celery", "x", ["max_retries", "name"]), ("two", "celery", None, [])])

    def test_urls_under_a_condition(self):
        head = "from django.conf import settings\nfrom django.urls import path\nfrom shop.views import plain\n\nurlpatterns = [path('first/', plain)]\n"
        for name, code, routes in (
                ("if", "if settings.DEBUG:\n    urlpatterns += [path('a/', plain)]\n", ["a/"]),
                ("else", "if settings.DEBUG:\n    pass\nelse:\n    urlpatterns += [path('a/', plain)]\n", ["a/"]),
                ("elif", "if settings.DEBUG:\n    pass\nelif settings.TEST:\n    urlpatterns.append(path('a/', plain))\nelse:\n    urlpatterns.insert(0, path('b/', plain))\n", ["a/", "b/"]),
                ("try", "try:\n    import more\n    urlpatterns += [path('a/', plain)]\nexcept ImportError:\n    urlpatterns += [path('b/', plain)]\nelse:\n    urlpatterns += [path('c/', plain)]\n"
                        "finally:\n    urlpatterns += [path('d/', plain)]\n", ["a/", "b/", "c/", "d/"]),
                ("nested", "if settings.DEBUG:\n    try:\n        import more\n    except ImportError:\n        if settings.TEST:\n            urlpatterns += [path('a/', plain)]\n", ["a/"]),
                ("with, for, match", "with settings.LOCK:\n    urlpatterns += [path('a/', plain)]\nfor _ in range(1):\n    urlpatterns += [path('b/', plain)]\n"
                                     "match settings.KIND:\n    case 1:\n        urlpatterns += [path('c/', plain)]\n", ["a/", "b/", "c/"]),
                ("in a function", "def more():\n    urlpatterns = [path('a/', plain)]\n    return urlpatterns\n", [])):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                for path, text in {**FILES, "conf/urls.py": head + code}.items():
                    Path(folder, path).parent.mkdir(parents=True, exist_ok=True)
                    Path(folder, path).write_text(text, encoding="utf-8")
                urls = rc_model.ProjectModel(folder, cache_dir=False).django.urls
                self.assertEqual(sorted(url.full_route for url in urls if url.file == "conf/urls.py"), routes + ["first/"])


if __name__ == "__main__":
    unittest.main()
