"""Unit tests of framework_calls.py: which functions and names a library calls or reads by itself. One form for every way it can go wrong."""
import os
import tempfile
import unittest
from pathlib import Path

from load_modules import load

PACKAGE = "src/raccode/"
rc_model = load(PACKAGE + "model/api.py")
framework_calls = load(PACKAGE + "model/framework_calls.py")
SETTINGS = {"conf/__init__.py": "", "conf/settings.py": "INSTALLED_APPS = ['shop']\nAUTH_USER_MODEL = 'auth.User'\n", "shop/__init__.py": ""}
MODELS = '''from django.db import models


class Order(models.Model):
    title = models.TextField()
    state = models.CharField(max_length=9, choices=[("a", "A")])

    def get_absolute_url(self): return "/"
    def get_state_display(self): return "x"
    def get_colour_display(self): return "x"
    def is_late(self): return True
    def is_paid(self): return True
    def natural_key(self): return (self.title,)
'''


class FrameworkCalls(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def answers(self, files):
        """{Class.method or function: verdict} of all functions of the files of the test."""
        for name, text in {**SETTINGS, **files}.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text, encoding="utf-8")
        self.model = rc_model.ProjectModel(str(self.root))
        found = {}
        for info in self.model.classes:
            found.update({"{}.{}".format(info.qualname, name): framework_calls.call_answer(method).verdict for name, method in info.own_methods.items()})
        for file in self.model.files:
            for node in self.model.tree(file).body:
                if type(node).__name__ in ("FunctionDef", "AsyncFunctionDef"):
                    found[node.name] = framework_calls.call_answer(self.model.function_at(node, file)).verdict
        return found

    def check(self, files, called=(), nobody=(), undecided=()):
        found = self.answers(files)
        for verdict, names in (("called", called), ("nobody", nobody), ("undecided", undecided)):
            for name in names.split() if names else ():
                with self.subTest(name=name):
                    self.assertEqual(found.get(name), verdict)

    def test_model(self):
        self.check({"shop/models.py": MODELS}, "Order.get_absolute_url Order.get_state_display Order.natural_key",
                   "Order.is_late Order.is_paid Order.get_colour_display")

    def test_serializer_fields(self):
        self.check({"shop/models.py": MODELS, "shop/serializers.py": '''from typing import ClassVar
from rest_framework import serializers
from shop.models import Order


class OrderSerializer(serializers.ModelSerializer[Order]):
    total = serializers.SerializerMethodField()
    other = serializers.SerializerMethodField(method_name="count_other")
    place = serializers.CharField()
    note = serializers.CharField(read_only=True)
    kept = serializers.CharField()

    class Meta:
        model = Order
        fields: ClassVar[list[str]] = ["title", "state", "total", "other", "place", "note", "kept", "is_late"]
        read_only_fields = ["state", "kept"]

    def get_total(self, order): return 1
    def get_other(self, order): return 1
    def count_other(self, order): return 1
    def get_place(self, order): return 1
    def get_missing(self, order): return 1
    def validate_title(self, value): return value
    def validate_place(self, value): return value
    def validate_note(self, value): return value
    def validate_state(self, value): return value
    def validate_kept(self, value): return value
    def validate_missing(self, value): return value
    def to_representation(self, order): return {}
    def tell(self): return 1
    @staticmethod
    def helper(): return 1
    @property
    def table_width(self): return 1
'''}, "OrderSerializer.get_total OrderSerializer.count_other OrderSerializer.validate_title OrderSerializer.validate_place OrderSerializer.validate_kept "
           "OrderSerializer.to_representation Order.is_late",
                   "OrderSerializer.get_other OrderSerializer.get_place OrderSerializer.get_missing OrderSerializer.validate_note OrderSerializer.validate_state "
                   "OrderSerializer.validate_missing OrderSerializer.tell OrderSerializer.helper OrderSerializer.table_width Order.is_paid")

    def test_property_a_serializer_shows(self):
        self.check({"shop/models.py": MODELS, "shop/basket.py": '''class Basket:
    @property
    def weight(self): return 1
    @property
    def is_paid(self): return 1
    def scale(self, factor): return 1
''', "shop/serializers.py": '''from rest_framework import serializers
from shop.models import Order


class PaidSerializer(serializers.ModelSerializer):
    is_paid = serializers.BooleanField(read_only=True)
    is_late = serializers.BooleanField(write_only=True)

    class Meta:
        model = Order
        exclude = ["title"]


class BasketSerializer(serializers.Serializer):
    weight = serializers.IntegerField()
    scale = serializers.IntegerField()


class ShortSerializer(PaidSerializer):
    colour = serializers.SerializerMethodField()

    class Meta(PaidSerializer.Meta):
        exclude = None
        fields = ["is_paid"]

    def get_colour(self, order): return 1
'''}, "Order.is_paid", "Order.is_late Basket.is_paid Basket.scale ShortSerializer.get_colour", "Basket.weight")

    def test_fields_of_a_model_of_the_library(self):
        self.check({"shop/models.py": '''from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    role = models.CharField(max_length=20)
''', "shop/serializers.py": '''from django import forms
from rest_framework import serializers
from shop.models import User


class ListedSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["email", "role", "username", "first_name", "colour"]
        read_only_fields = ["username"]
        extra_kwargs = {"email": {"required": True}, "first_name": {"read_only": True}}

    def validate_email(self, value): return 1
    def validate_role(self, value): return 1
    def validate_username(self, value): return 1
    def validate_first_name(self, value): return 1
    def validate_last_name(self, value): return 1


class EverySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        exclude = ["last_name"]

    def validate_email(self, value): return 1
    def validate_last_name(self, value): return 1


class UserForm(forms.ModelForm):
    class Meta:
        model = User
        fields = "__all__"

    def clean_email(self): return 1
    def clean_colour(self): return 1
'''}, "ListedSerializer.validate_email ListedSerializer.validate_role EverySerializer.validate_email UserForm.clean_email",
                   "ListedSerializer.validate_username ListedSerializer.validate_first_name ListedSerializer.validate_last_name "
                   "EverySerializer.validate_last_name UserForm.clean_colour")

    def test_names_django_reads_on_other_objects(self):
        self.check({"conf/settings.py": '''INSTALLED_APPS = ["shop"]
AUTH_USER_MODEL = "shop.Member"
''', "shop/models.py": '''from django.db import models


class Member(models.Model):
    @property
    def is_staff(self): return True


class Order(models.Model):
    def cancel(self): return 1
    def is_staff(self): return 1
'''}, "", "Order.cancel Order.is_staff", "Member.is_staff")

    def test_mixin_and_fields_at_run_time(self):
        self.check({"shop/serializers.py": '''from rest_framework import serializers


class TotalMixin:
    def get_total(self, order): return 1
    def get_rest(self, order): return 1


class LonelyMixin:
    def get_total(self, order): return 1


class One(TotalMixin, serializers.Serializer):
    total = serializers.SerializerMethodField()


class Late(serializers.Serializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in kwargs["names"]:
            self.fields[name] = serializers.SerializerMethodField()

    def get_total(self, order): return 1
    def validate_total(self, value): return value
'''}, "TotalMixin.get_total", "TotalMixin.get_rest", "LonelyMixin.get_total Late.get_total Late.validate_total")

    def test_forms_and_storage(self):
        self.check({"shop/models.py": MODELS, "shop/forms.py": '''from django import forms
from django.core.files.storage import Storage
from shop.models import Order


class OrderForm(forms.ModelForm):
    code = forms.CharField()

    class Meta:
        model = Order
        fields = ["title"]

    def clean_code(self): return 1
    def clean_title(self): return 1
    def clean_state(self): return 1
    def clean(self): return {}


class OwnStorage(Storage):
    def get_accessed_time(self, name): return 1
    def purge(self): return 1
'''}, "OrderForm.clean_code OrderForm.clean_title OrderForm.clean OwnStorage.get_accessed_time", "OrderForm.clean_state OwnStorage.purge")

    def test_admin(self):
        self.check({"shop/models.py": MODELS, "shop/admin.py": '''from django.contrib import admin
from shop.models import Order


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["title", "colour", "is_late"]
    actions = ["close"]

    def colour(self, order): return 1
    @admin.display(description="x")
    def unlisted(self, order): return 1
    @admin.action(permissions=["close"])
    def close(self, request, orders): return 1
    def has_close_permission(self, request): return True
    def has_open_permission(self, request): return True
    def has_view_permission(self, request, order=None): return True
'''}, "OrderAdmin.colour OrderAdmin.close OrderAdmin.has_close_permission OrderAdmin.has_view_permission Order.is_late",
                   "OrderAdmin.unlisted OrderAdmin.has_open_permission Order.is_paid")

    def test_views(self):
        self.check({"shop/views.py": '''from rest_framework import viewsets
from rest_framework.decorators import action, api_view
from django.views import View


class OrderView(viewsets.ViewSet):
    def list(self, request): return 1
    def history(self, request): return 1
    def forgotten(self, request): return 1
    @action(detail=True)
    def pay(self, request, pk): return 1


class Page(View):
    def get(self, request): return 1
    def grab(self, request): return 1


@api_view(["GET"])
def show(request): return 1
''', "shop/urls.py": '''from django.urls import path
from shop.views import OrderView
urlpatterns = [path("a/", OrderView.as_view({"get": "history"}))]
'''}, "OrderView.list OrderView.history OrderView.pay Page.get", "OrderView.forgotten Page.grab show")

    def test_other_library_is_not_the_one_with_a_similar_name(self):
        self.check({"shop/tokens.py": '''from rest_framework_strange.serializers import TokenSerializer
import functools
from strange import Base, strange


class Token(TokenSerializer):
    def validate_code(self, value): return 1


class Other(Base):
    def run(self): return 1


@strange
class Taken:
    def run(self): return 1


@functools.total_ordering
class Own:
    def get_total(self): return 1
    def clean_title(self): return 1
'''}, "", "Own.get_total Own.clean_title", "Token.validate_code Other.run Taken.run")

    def test_decorators(self):
        self.check({"shop/wraps.py": '''import functools
from django import template
from django.db.models.signals import post_save
from django.db import transaction
from django.dispatch import receiver
from strange import entry

register = template.Library()
KEPT = {}


def timed(function):
    @functools.wraps(function)
    def inner(*args):
        return function(*args)
    return inner


def noted(function):
    KEPT[function.__name__] = function
    return function


def noted_and_wrapped(name):
    def outer(function):
        KEPT[name] = function
        def inner(*args):
            return function(*args)
        return inner
    return outer


def either(function=None, *, limit=1):
    def outer(function):
        @functools.wraps(function)
        def inner(*args):
            return function(*args)
        return inner
    if function is not None:
        return outer(function)
    return outer


def guarded(function):
    @functools.wraps(function)
    def outer(*args):
        def later(): return function(*args)
        return KEPT.get("run", run_now)(later)
    return outer


def run_now(function): return function()


def strict(function):
    return either(limit=2)(function)


def listed(name):
    def outer(function):
        KEPT.setdefault(name, []).append(function)
        return function
    return outer


def listed_too(function):
    def add(one):
        KEPT.update(it=one)
        return one
    return add(function)


def handed(function):
    entry(function)
    return either(function)


@timed
def one(): return 1
@either
def one_a(): return 1
@either(limit=3)
def one_b(): return 1
@guarded
def one_e(): return 1
@strict
def one_c(): return 1
@handed
def one_d(): return 1
@listed("eight")
def eight(): return 1
@listed_too
def nine(): return 1
@noted
def two(): return 1
@noted_and_wrapped("three")
def three(): return 1
@register.filter
def four(value): return 1
@receiver(post_save)
def five(sender, **kwargs): return 1
@transaction.atomic
def six(): return 1
@entry
def seven(): return 1
'''}, "four five", "one one_a one_b one_c one_e run_now six", "two three seven one_d eight nine")

    def test_paths_in_texts(self):
        self.check({"conf/settings.py": '''INSTALLED_APPS = ["shop"]
REST_FRAMEWORK = {"EXCEPTION_HANDLER": "shop.errors.handle_error"}
MIDDLEWARE = ["shop.errors.Guard", "shop.Kept", "strange.Loose"]
''', "shop/__init__.py": "from .errors import Kept", "shop/tests/test_errors.py": '''from unittest import mock


@mock.patch("shop.errors.patched")
def test_one(patched):
    with mock.patch("shop.errors.Loose"): pass
''', "shop/errors.py": '''from django.http import HttpResponse


def handle_error(error, context): return 1
def handle_other(error, context): return 1
def patched(): return 1


class Guard:
    def process_view(self, request): return 1
    def note(self, request): return 1


class Loose:
    def process_view(self, request): return 1


class Kept:
    def process_request(self, request): return 1
'''}, "handle_error Guard.process_view Kept.process_request test_one", "handle_other patched Loose.process_view", "Guard.note")

    def test_standard_library(self):
        self.check({"shop/tools.py": '''import ast
import json
import threading
from functools import singledispatch
from html.parser import HTMLParser


class Names(ast.NodeVisitor):
    def visit_Name(self, node): return 1
    def names(self): return 1


class Encoder(json.JSONEncoder):
    def default(self, value): return 1


class Worker(threading.Thread):
    def run(self): return 1
    def halt(self): return 1


class Links(HTMLParser):
    def handle_starttag(self, tag, attrs): return 1


@singledispatch
def size(value): return 1
@size.register
def size_of_text(value: str): return 1
'''}, "Names.visit_Name Encoder.default Worker.run Links.handle_starttag size_of_text", "Names.names Worker.halt")

    def test_tests(self):
        self.check({"shop/tests_api.py": '''from django.test import TestCase, override_settings


class Shared:
    def test_open(self): return 1


class Orders(Shared, TestCase):
    def setUp(self): return 1
    def test_list(self): return 1
    @override_settings(DEBUG=True)
    def test_debug(self): return 1
    def make_order(self): return 1
'''}, "Shared.test_open Orders.setUp Orders.test_list Orders.test_debug", "Orders.make_order")

    def test_attributes_and_options(self):
        self.answers({"shop/models.py": MODELS, "shop/views.py": '''from rest_framework import viewsets


class OrderView(viewsets.ModelViewSet):
    pagination_class = None
    page_colour = 1
''', "shop/forms.py": '''from django import forms
from rest_framework import serializers


class OrderForm(forms.ModelForm):
    class Meta:
        fields = []


class OrderSerializer(serializers.ModelSerializer):
    class Meta:
        fields = []
'''})
        view, order = self.model.class_info("shop.views.OrderView"), self.model.class_info("shop.models.Order")
        self.assertEqual([framework_calls.read_answer(view, name).verdict for name in ("pagination_class", "page_colour")], ["called", "nobody"])
        self.assertEqual(framework_calls.read_answer(order, "title").verdict, "called")
        for name, known in (("shop.forms.OrderForm.Meta", "exclude"), ("shop.forms.OrderSerializer.Meta", "read_only_fields")):
            meta = self.model.class_info(name)
            self.assertEqual([framework_calls.read_answer(meta, option).verdict for option in (known, "colour_of_fields")], ["called", "nobody"])

    def test_attributes_a_class_collects(self):
        self.answers({"shop/kinds.py": '''import enum
from typing import ClassVar
from configurations import Configuration
from django.db import models
from ninja import Schema
from pydantic import BaseModel


class State(models.TextChoices):
    OPEN = "open"


class Colour(enum.Enum):
    RED = 1


class Asked(BaseModel):
    title: str
    limit: ClassVar[int] = 3
    width = 5


class Shown(Schema):
    title: str = ""

    @staticmethod
    def resolve_title(order): return 1
    @staticmethod
    def resolve_weight(order): return 1


class Common(Configuration):
    DEBUG = True
    colour = 1
'''})
        answers = {(info.qualname, name): framework_calls.read_answer(info, name).verdict for info in self.model.classes for name in info.own_attributes}
        self.assertEqual({key for key, verdict in answers.items() if verdict == "called"},
                         {("State", "OPEN"), ("Colour", "RED"), ("Asked", "title"), ("Shown", "title"), ("Common", "DEBUG")})
        self.assertEqual({key for key, verdict in answers.items() if verdict == "nobody"}, {("Asked", "limit"), ("Asked", "width")})
        shown = self.model.class_info("shop.kinds.Shown").own_methods
        self.assertEqual([framework_calls.call_answer(shown[name]).verdict for name in ("resolve_title", "resolve_weight")], ["called", "nobody"])

    def test_other_library_asks(self):
        self.answers({"shop/views.py": '''from allauth.socialaccount.providers.oauth2.views import OAuth2Adapter
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import generics
from rest_framework_gis.serializers import GeoFeatureModelSerializer
from solo.models import SingletonModel


class OrderView(generics.ListAPIView):
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["title"]
    colour = 1


class Place(GeoFeatureModelSerializer):
    class Meta:
        geo_field = "place"


class Settings(SingletonModel):
    singleton_kept = 1


class Adapter(OAuth2Adapter):
    authorize_url = "https://example.org/"
    colour = 1
'''})
        answers = {(info.qualname, name): framework_calls.read_answer(info, name).verdict for info in self.model.classes for name in info.own_attributes}
        self.assertEqual(answers, {("OrderView", "filter_backends"): "called", ("OrderView", "filterset_fields"): "undecided", ("OrderView", "colour"): "nobody",
                                   ("Place.Meta", "geo_field"): "undecided", ("Settings", "singleton_kept"): "undecided",
                                   ("Adapter", "authorize_url"): "undecided", ("Adapter", "colour"): "nobody"})

    def test_methods_asked_of_any_object(self):
        self.check({"shop/fields.py": """class Translated:
    def contribute_to_class(self, cls, name): return 1
    def contribute(self): return 1
""", "shop/models.py": MODELS}, "Translated.contribute_to_class", "Translated.contribute")

    def test_field_of_a_model_outside_the_project(self):
        self.check({"shop/models.py": MODELS, "shop/serializers.py": """from django.contrib.auth.models import User
from rest_framework import serializers
from shop.models import Order


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["email"]

    def validate_email(self, value): return value


class OrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ["nobody"]

    def validate_nobody(self, value): return value
"""}, "UserSerializer.validate_email", undecided="OrderSerializer.validate_nobody")

    def test_celery(self):
        self.check({"conf/settings.py": """INSTALLED_APPS = ["shop"]
CELERY_BEAT_SCHEDULE = {"night": {"task": "shop.tasks.clean", "schedule": 60}, "named": {"task": "shop-send", "schedule": 60}}
CELERY_TASK_ROUTES = {"shop.tasks.routed": {"queue": "slow"}}
""", "conf/celery.py": """from celery import Celery, Task
from celery.signals import worker_ready

app = Celery("conf")


class Told(Task):
    def on_failure(self, *args): return 1
    def on_other(self, *args): return 1


@app.on_after_configure.connect
def set_up(sender, **kwargs): return 1
@worker_ready.connect
def started(sender, **kwargs): return 1
@app.task(bind=True)
def debug_task(self): return 1
""", "shop/tasks.py": """from celery import shared_task


@shared_task
def clean(): return 1
@shared_task(name="shop-send")
def send(): return 1
@shared_task
def routed(): return 1
@shared_task
def waiting(): return 1
"""}, "clean send set_up started Told.on_failure", "debug_task routed waiting Told.on_other")

    def test_celery_with_a_schedule_in_the_database(self):
        self.check({"conf/settings.py": "INSTALLED_APPS = ['shop', 'django_celery_beat']\n",
                    "conf/celery.py": "ROUTES = {'shop.tasks.clean': {'queue': 'slow'}}\n",
                    "shop/tasks.py": "from celery import shared_task\n\n\n@shared_task\ndef clean(): return 1\n"}, undecided="clean")

    def test_channels(self):
        self.check({"shop/consumers.py": """from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer


class Chat(AsyncWebsocketConsumer):
    async def connect(self): return 1
    async def chat_message(self, event): return 1
    async def chat_left(self, event): return 1
    @database_sync_to_async
    def load(self): return 1
""", "shop/views.py": """def tell(layer):
    layer.group_send("a", {"type": "chat.message", "text": "x"})
"""}, "Chat.connect Chat.chat_message", "Chat.chat_left Chat.load tell")

    def test_filter_and_export(self):
        self.check({"shop/models.py": MODELS, "shop/filters.py": """import django_filters
from import_export import resources
from shop.models import Order


class OrderFilter(django_filters.FilterSet):
    late = django_filters.BooleanFilter(method="filter_late")

    class Meta:
        model = Order
        fields = ["title"]

    def filter_late(self, orders, name, value): return orders
    def filter_title(self, orders, name, value): return orders
    @property
    def qs(self): return 1


class OrderResource(resources.ModelResource):
    class Meta:
        model = Order
        fields = ("title",)

    def dehydrate_title(self, order): return 1
    def dehydrate_colour(self, order): return 1
    def before_import_row(self, row, **kwargs): return 1
"""}, "OrderFilter.filter_late OrderFilter.qs OrderResource.dehydrate_title OrderResource.before_import_row", "OrderFilter.filter_title OrderResource.dehydrate_colour")

    def test_pydantic_fastapi_sqlalchemy(self):
        self.check({"shop/api.py": """from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, field_validator, computed_field
from sqlalchemy import event
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import DeclarativeBase, validates
from starlette.middleware.base import BaseHTTPMiddleware

app = FastAPI()
router = APIRouter()


class Row(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def check_name(cls, value): return value
    @computed_field
    @property
    def long(self) -> str: return "x"
    def model_post_init(self, context): return 1
    def shorten(self): return 1


class Base(DeclarativeBase):
    pass


class User(Base):
    @validates("name")
    def check_user(self, key, value): return value
    @hybrid_property
    def full(self): return 1


class Timing(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next): return 1
    def note(self): return 1


@app.get("/")
def index(): return 1
@router.post("/")
async def add(): return 1
@app.on_event("startup")
def start(): return 1
def unasked(): return 1
@event.listens_for(User, "before_insert")
def fill(mapper, connection, target): return 1
"""}, "Row.check_name Row.long Row.model_post_init User.check_user Timing.dispatch index add start fill", "Row.shorten User.full Timing.note unasked")

    def test_flask_and_commands(self):
        self.check({"pyproject.toml": "[project.scripts]\nshop = \"shop.cli:main\"\n", "shop/cli.py": """import click
from flask import Blueprint, Flask

app = Flask(__name__)
area = Blueprint("area", __name__)


@click.group()
def main(): return 1
@click.command()
def lonely(): return 1
@main.command()
def inside(): return 1
@app.cli.command("fill")
def fill(): return 1
@area.route("/")
def page(): return 1
@app.errorhandler(404)
def lost(error): return 1
"""}, "main inside fill page lost", "lonely")

    def test_pytest(self):
        self.check({"tests/conftest.py": """import pytest


@pytest.fixture
def asked(): return 1
@pytest.fixture
def unasked(): return 1
@pytest.fixture(autouse=True)
def always(): return 1
@pytest.fixture(name="short")
def long_name(): return 1
@pytest.fixture
def by_text(): return 1
@pytest.fixture(scope="session")
def celery_config(): return {}
def pytest_configure(config): return 1
def helper(): return 1
""", "tests/test_shop.py": """import pytest


def test_one(asked, short): return 1


@pytest.mark.usefixtures("by_text")
class TestShop:
    def setup_method(self): return 1
    def test_two(self): return 1
    def make(self): return 1
"""}, "asked always long_name by_text celery_config pytest_configure test_one TestShop.setup_method TestShop.test_two", "unasked helper TestShop.make")

    def test_table_is_there_and_small(self):
        self.assertLess(os.path.getsize(framework_calls.DATA), 1_200_000)
        self.assertTrue(framework_calls.library_line("django.db.models.Model")[0])
        self.assertEqual(framework_calls.library_line("strange.Base"), ((), False))

    def test_table_leads_to_its_own_classes(self):
        every = {framework_calls.library_named(*section) for section in framework_calls.sections().values()}
        classes = {full for library in every for full in library.lines_of}
        for library in every:
            missing = set(library.second.values()) | {owner for owner, _shape, _condition in library.built}
            self.assertEqual(missing - classes, set(), library.name)
            self.assertLessEqual({condition for _owner, _shape, condition in library.built}, set(framework_calls.BUILT_CONDITIONS))


if __name__ == "__main__":
    unittest.main()
