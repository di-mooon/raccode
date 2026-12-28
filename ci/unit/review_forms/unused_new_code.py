"""Forms of UNUSED_NEW_CODE sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged). Form(rule_id, "axis: variant", FLAGGED or NOT_FLAGGED, code of the new file, its path, existing): existing =
((path, text), ...) committed at the base; a text "SYMLINK <target>" makes the file a symlink."""
from collections import namedtuple

from rc_shop import SERVICES, VIEWS, branch

REFUND = SERVICES + "\n\ndef refund(order):\n    return order\n"
REFUND_TEST = "from shop.services import refund\n\n\ndef test_refund():\n    assert refund(1) == 1\n"

Form = namedtuple("Form", "rule_id axis_variant expected code path existing base", defaults=("app/sources.py", (), None))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

# a program that starts a server, and a module of it that imports app/prices.py
SERVICE_ALONE = (("app/asgi.py", "from app import main\n\napplication = main.start\n"), ("app/main.py", "def start():\n    return 1\n"))   # it imports no module of prices
SERVICE = (("app/asgi.py", "from app import main\n\napplication = main.start\n"),
           ("app/main.py", "from app import prices\n\n\ndef start():\n    return prices.price_text(1)\n"))
PRICE_TEXT = "\n\ndef price_text(price):\n    return str(price)\n"
DEAD_FUNCTION = "def price_with_tax(price):  # <-\n    return round(price * 1.21, 2)\n" + PRICE_TEXT
QUIET_FUNCTION = DEAD_FUNCTION.replace("  # <-", "")
INTAKE_USED = (("app/asgi.py", "from app import main\n\napplication = main.run\n"),
               ("app/main.py", "from app.intake import Intake\n\n\ndef run():\n    Intake().start()\n"),
               ("app/rates.py", "RATE = 2\n"))
INTAKE = """from app import rates


class Intake:
    def start(self):
        self.waiting = {"rate": rates.RATE}

    def process_start(self, request):  # <-
        self.waiting[request.url] = request
"""
WAREHOUSE = """from app import rates


class Warehouse{}:
    def __init__(self):
        self.places = rates.RATE

    @property
    def is_full(self):  # <-
        return self.places == 0

    @staticmethod
    def place_label(number):  # <-
        return str(number)

    @classmethod
    def from_text(cls, text):  # <-
        return cls(int(text))

    def get_free_places(self):  # <-
        return self.places - 1

    def on_arrival(self):  # <-
        self.places -= 1

    def fill(self):
        self.places = 0
"""
ON_ARRIVAL = """from app import rates


class Warehouse:
    places = rates.RATE

    def on_arrival(self):
        self.places -= 1

    def fill(self):
        self.places = 0
"""
ORDER_TABLE = """from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Order(db.Model):{}
    id = db.Column(db.Integer, primary_key=True)

    @staticmethod
    def find_order(order_id):{}
        return {}
"""
ORDER_TABLE_USED = (("app/main.py", "from app.tables import Order\n\nORDER = Order(id=1)\n"),)
WAREHOUSE_USED = (("app/asgi.py", "from app import main\n\napplication = main.run\n"),
                  ("app/main.py", "from app.warehouse import Warehouse\n\nHOUSE = Warehouse()\n\n\ndef run():\n    HOUSE.fill()\n"), ("app/rates.py", "RATE = 2\n"))
ORDERS = (("manage.py", "import sys\n"), ("shop/__init__.py", ""),
          ("shop/models.py", "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.CharField(max_length=9)\n    phone_number = models.CharField(max_length=9)\n"),
          ("shop/api.py", "from rest_framework import generics\n\nfrom shop.serializers import OrderSerializer\n\n\nclass OrderView(generics.ListCreateAPIView):\n    serializer_class = OrderSerializer\n"))
SERIALIZER = """from rest_framework import serializers

from shop.models import Order


class OrderSerializer(serializers.ModelSerializer):
{}
    class Meta:
        model = Order
        fields = ["title", "phone_number"{}]

    def {}(self, value):{}
        return value
"""
ORDER_FORM = """from django import forms

from shop.models import Order


class OrderForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = ["title", "phone_number"]

    def {}(self):{}
        return self.cleaned_data["title"]
"""
FORM_IN_USE = (*ORDERS[:3], ("shop/views.py", "from shop.forms import OrderForm\n\n\ndef order(request):\n    return OrderForm(request.POST).is_valid()\n"))
BOOKING = """from django.db import models


class Booking(models.Model):
    seats = models.IntegerField()

    def is_open(self):
        return self.seats > 0

    def seats_with_reserve(self):  # <-
        return self.seats + 2
"""
BOOKING_USED = (("app/asgi.py", "from app import main\n\napplication = main.run\n"),
                ("app/main.py", "from app.models import Booking\n\n\ndef run():\n    print(Booking().is_open())\n"))
OWN_FILES = (("LICENSE", "MIT License\n\nCopyright (c) 2026 Corner Shop\n"),
             *(("app/part_{}.py".format(number), "RATE = {}\n".format(number)) for number in range(6)))
OPEN_TABLE = "\n\nclass OpenTable:\n    def show(self, name):\n        return getattr(self, {})\n\n\nTABLE = OpenTable().show(\"show\")\n"
TABLE_IN_USE = """
class PriceTable:
    def rows(self, name):
        return [getattr(self, {})]

    def sorted_prices(self):  # <-
        return sorted(rates.load())


def price_text(price):
    return str(PriceTable().rows("title"))
"""
LEVELS = (("app/board.py", "class Level:\n    walls = ''\n\n    def draw(self):\n        return self.walls\n"),)
NUMBERED = """from app.board import Level


class Step1({}):
    walls = "##.##"

    def draw(self):
        return self.walls * 1


class Step2({}):
    walls = "#...#"

    def draw(self):
        return self.walls * 2


class Step3({}):
    walls = "....."

    def draw(self):
        return self.walls * 3
"""
SENDERS = """import requests


class Sender:
    def send(self, text):
        raise ValueError(text)


class ConsoleSender(Sender):
    def send(self, text):
        print(text)


class ChatSender(Sender):  # <-
    def send(self, text):
        requests.post("https://chat.example/send", data={"text": text}, timeout=5)
""" + PRICE_TEXT
DAILY_JOBS = "import {0}\n\n\nclass Orders({0}.Task):\n    day = 1\n\n\nclass Rates({0}.Task):\n    day = 2\n\n\nclass Report({0}.Task):{1}\n    day = 3\n\n    def run(self):\n        with open(\"report.txt\", \"w\") as file:\n            file.write(str(self.day))\n" + PRICE_TEXT
PLAIN_TABLE = "class PriceTable:\n    def rows(self):\n        return [1]\n" + PRICE_TEXT
HEIR_OF_TABLE = "from app.base import Table\n\n\n" + PLAIN_TABLE.replace("PriceTable:", "PriceTable(Table):")
BASE_TABLE = ("app/base.py", "class Table:\n    title = \"\"\n\n    def show(self):\n        return self.title\n\n\nclass Chart:\n    title = \"\"\n")
LOADER = ("core/loading.py", """import importlib
from pathlib import Path


def declared(module, base):
    return [item for item in vars(module).values() if isinstance(item, type) and issubclass(item, base)]


def classes_in(folder, base):
    found = []
    for path in Path(folder).glob("*.py"):
        found.extend(declared(importlib.import_module(f"{folder}.{path.stem}"), base))
    return found
""")
FINDER = ("app/finder.py", """import importlib


def find(module_name, class_name):
    return getattr(importlib.import_module(module_name), class_name)
""")
SUBMODULE = (".gitmodules", '[submodule "lib/engine"]\n\tpath = lib/engine\n\turl = https://example.com/engine.git\n')

PLUGIN_MANAGER = '''import importlib
import os


class PluginManager:
    def names(self, folder):
        return [entry[:-3] for entry in os.listdir(folder) if entry.endswith(".py")]

    def load_module(self, folder, module_name):
        return importlib.import_module(f"app.plugins.{folder}.{module_name}")

    def load_class(self, folder, module_name):
        module = self.load_module(folder, module_name)
        if module:
            return getattr(module, module_name)
'''
FOUND_BY_NAME = '''from importlib import import_module

APPS = ("orders", "clients")


def discover(kind):
    return [import_module(f"app.{name}.{kind}") for name in APPS]
'''


ROOMS_API = """export const roomsApi = {
  list() {
    return fetch('/rooms');
  },
  closeAll(ids) {  // <-
    return fetch('/rooms/close', { method: 'POST', body: ids });
  },
};
"""
ROOMS_CLIENT = """export class RoomsClient {
  list() {
    return fetch('/rooms');
  }

  async closeAll(ids) {  // <-
    return fetch('/rooms/close', { method: 'POST', body: ids });
  }
}
"""
LISTS_ROOMS = 'import { roomsApi } from "./rooms";\n\nroomsApi.list().then(console.log);\n'
MAKES_A_CLIENT = 'import { RoomsClient } from "./rooms";\n\nnew RoomsClient().list().then(console.log);\n'

FORMS = [
    Form("UNUSED_NEW_CODE/unused-function", "naming: a function of an imported module of a service", FLAGGED, DEAD_FUNCTION,
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "strings: a sentence of the guide names it", FLAGGED, DEAD_FUNCTION, path="app/prices.py",
         existing=(*SERVICE, ("docs/prices.md", "# Prices\n\nThe function `price_with_tax()` adds the tax.\n"))),
    Form("UNUSED_NEW_CODE/unused-function", "strings: the plan holds the code itself", FLAGGED, DEAD_FUNCTION, path="app/prices.py",
         existing=(*SERVICE, ("docs/plans/prices.md", "# Plan\n\n```python\ndef price_with_tax(price):\n    return price\n```\n\n```python\nfrom app.prices import price_with_tax\n```\n"))),
    Form("UNUSED_NEW_CODE/unused-function", "strings: the guide shows how to import and call it", NOT_FLAGGED, QUIET_FUNCTION, path="app/prices.py",
         existing=(*SERVICE, ("docs/prices.md", "# Prices\n\n```python\nfrom app.prices import price_with_tax\n\nprice_with_tax(10)\n```\n"))),
    Form("UNUSED_NEW_CODE/unused-function", "strings: the guide tells the reader to use it", NOT_FLAGGED, QUIET_FUNCTION, path="app/prices.py",
         existing=(*SERVICE, ("docs/prices.md", "# Prices\n\n- Use `price_with_tax(price)` for prices of a bill.\n"))),
    Form("UNUSED_NEW_CODE/unused-function", "strings: a prompt tells a model to call it", NOT_FLAGGED, QUIET_FUNCTION, path="app/prices.py",
         existing=(*SERVICE, ("app/prompts/prices.md", "Call price_with_tax for each price.\n"))),
    Form("UNUSED_NEW_CODE/unused-class", "naming: a class of an imported module of a service", FLAGGED, """class PriceTable:  # <-
    def rows(self):
        return [1]
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method", "naming: a method of a used class of a service", FLAGGED, """from app import rates


class PriceTable:
    def rows(self):
        return [1]

    def sorted_rows(self):  # <-
        return sorted(self.rows()[1:])


def price_text(price):
    return str(PriceTable().rows())
""", path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-class", "binding: a loader gets the base from the function that calls it", NOT_FLAGGED, HEIR_OF_TABLE, path="app/prices.py",
         existing=(*SERVICE, BASE_TABLE, LOADER, ("app/registry.py", """from core import loading
from app.base import Table


def tables():
    return loading.classes_in("app", Table)
"""))),
    Form("UNUSED_NEW_CODE/unused-class", "strings: the name of the class is typed on the command line of the library", NOT_FLAGGED, DAILY_JOBS.format("luigi", ""),
         path="app/prices.py", existing=(SERVICE[0], ("app/main.py", "from app.prices import Orders, Rates, price_text\n\n\ndef start():\n    return [Orders(), Rates(), price_text(1)]\n"))),
    Form("UNUSED_NEW_CODE/unused-class", "receiver: a library whose classes the project makes itself", FLAGGED, DAILY_JOBS.format("jobkit", "  # <-"),
         path="app/prices.py", existing=(SERVICE[0], ("app/main.py", "from app.prices import Orders, Rates, price_text\n\n\ndef start():\n    return [Orders(), Rates(), price_text(1)]\n"))),
    Form("UNUSED_NEW_CODE/unused-class", "arguments: the base is given by its name", NOT_FLAGGED, HEIR_OF_TABLE, path="app/prices.py",
         existing=(*SERVICE, BASE_TABLE, LOADER, ("app/registry.py", """from app.base import Table
from core.loading import classes_in


def tables():
    return classes_in(folder="app", base=Table)
"""))),
    Form("UNUSED_NEW_CODE/unused-class", "binding: the loader is asked for another base", FLAGGED, HEIR_OF_TABLE.replace("(Table):", "(Table):  # <-"), path="app/prices.py",
         existing=(*SERVICE, BASE_TABLE, LOADER, ("app/registry.py", """from core import loading
from app.base import Chart


def charts():
    return loading.classes_in("app", Chart)
"""))),
    Form("UNUSED_NEW_CODE/unused-class", "strings: a function of the project looks up a name built at run time", NOT_FLAGGED, PLAIN_TABLE, path="app/prices.py",
         existing=(*SERVICE, FINDER, ("app/reports.py", """from app.finder import find


def table_of(kind):
    class_name = f"{kind.title()}Table"
    return find("app.prices", class_name)
"""))),
    Form("UNUSED_NEW_CODE/unused-class", "strings: a name built at run time, taken from the names of a module", NOT_FLAGGED, PLAIN_TABLE, path="app/prices.py",
         existing=(*SERVICE, ("app/reports.py", """from app import prices


def table_of(kind):
    return prices.__dict__[kind.title() + "Table"]
"""))),
    Form("UNUSED_NEW_CODE/unused-class", "strings: a text built for a function that looks nothing up", FLAGGED, PLAIN_TABLE.replace("PriceTable:", "PriceTable:  # <-"),
         path="app/prices.py", existing=(*SERVICE, ("app/reports.py", """def title(text):
    return text.strip()


def title_of(kind):
    return title(f"{kind.title()}Table")
"""))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a submodule on the import path is not here", FLAGGED, PLAIN_TABLE.replace("PriceTable:", "PriceTable:  # <-"),
         path="app/prices.py", existing=(*SERVICE, SUBMODULE, ("app/run.py", """import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parents[1] / "lib" / "engine" / "src"))
"""))),
    Form("UNUSED_NEW_CODE/unused-class", "binding: a submodule nothing imports is not here", FLAGGED, PLAIN_TABLE.replace("PriceTable:", "PriceTable:  # <-"),
         path="app/prices.py", existing=(*SERVICE, SUBMODULE)),
    Form("UNUSED_NEW_CODE/unused-function", "strings: a C source of the project calls it by its name", NOT_FLAGGED, QUIET_FUNCTION, path="app/prices.py",
         existing=(*SERVICE, ("native/prices.c", 'PyObject *price(PyObject *module) {\n    return PyObject_CallMethod(module, "price_with_tax", "i", 1);\n}\n'))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "naming: a benchmark asv collects by the start of its name", NOT_FLAGGED, DEAD_FUNCTION.replace("price_with_tax", "time_price_with_tax"),
         path="benchmarks/bench_prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-class-hint", "naming: a list of values nobody reads", NOT_FLAGGED, """class PriceColor(Enum):
    RED = "red"
    BLUE = "blue"
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "strings: a class of the module takes its own methods by an open name", FLAGGED, DEAD_FUNCTION + OPEN_TABLE.replace("{}", "name"),
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method", "strings: its class takes an attribute by a written name", FLAGGED, "from app import rates\n\n" + TABLE_IN_USE.replace(
        "{}", '"title"'), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method", "strings: its class takes its methods by an open name", NOT_FLAGGED, "from app import rates\n\n" + TABLE_IN_USE.replace(
        "{}", "name"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "naming: a private function of a package others install", FLAGGED, DEAD_FUNCTION.replace("price_with_tax", "_price_with_tax"),
         path="shop/prices.py", existing=(("pyproject.toml", '[build-system]\nrequires = ["hatchling"]\n'), ("shop/__init__.py", "from shop.prices import price_text\n"))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "naming: a public function of a package others install", FLAGGED, DEAD_FUNCTION,
         path="shop/prices.py", existing=(("pyproject.toml", '[build-system]\nrequires = ["hatchling"]\n'), ("shop/__init__.py", "from shop.prices import price_text\n"))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a setting names another heir of the base by its path", FLAGGED, SENDERS, path="app/prices.py",
         existing=(*SERVICE, ("app/settings.py", 'import os\n\nSENDER = os.environ.get("SENDER", "app.prices.ConsoleSender")\n'))),
    Form("UNUSED_NEW_CODE/unused-class", "strings: only a test names another heir of the base by its path", FLAGGED, SENDERS, path="app/prices.py",
         existing=(*SERVICE, ("app/tests/test_send.py", 'def test_send(settings):\n    settings.SENDER = "app.prices.ConsoleSender"\n'))),
    Form("UNUSED_NEW_CODE/unused-function", "receiver: the library of a Python installed into the repository", NOT_FLAGGED, QUIET_FUNCTION,
         path="image/lib64/python3.12/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: the documentation of an installed package lists the module", NOT_FLAGGED, QUIET_FUNCTION, path="app/prices.py",
         existing=(*SERVICE, ("pyproject.toml", '[project]\nname = "shop_prices"\n'), ("README.md", "Run `pip install shop-prices`.\n"),
                   ("docs/api.rst", "Prices\n======\n\n.. automodule:: app.prices\n   :members:\n"))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "strings: a page of mkdocstrings shows the class of an installed package", NOT_FLAGGED, INTAKE.replace("  # <-", ""), path="app/intake.py",
         existing=(*INTAKE_USED[1:], ("pyproject.toml", '[project]\nname = "shop_prices"\n'), ("README.md", "Run `pip install shop-prices`.\n"), ("docs/intake.md", "# Intake\n\n::: app.intake\n"))),
    Form("UNUSED_NEW_CODE/unused-function", "comments: kept for later use", NOT_FLAGGED, QUIET_FUNCTION.replace(
        "(price):\n    return round", "(price):\n    \"\"\"The price a buyer sees (kept for potential future use).\"\"\"\n    return round"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "comments: another function is kept for later use", FLAGGED, DEAD_FUNCTION.replace(
        "def price_text(price):\n", "def price_text(price):\n    \"\"\"Kept for future use.\"\"\"\n"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a hidden folder of old code nothing imports", NOT_FLAGGED, QUIET_FUNCTION, path=".deprecated/app/prices.py", existing=SERVICE_ALONE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a copy of a file from before a change, nothing imports it", NOT_FLAGGED, QUIET_FUNCTION, path="app/prices_bak.py", existing=SERVICE_ALONE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a module that makes backups", FLAGGED, DEAD_FUNCTION, path="app/price_backup.py", existing=SERVICE_ALONE),
    Form("UNUSED_NEW_CODE/unused-function", "strings: the documentation of a program nobody installs lists the module", FLAGGED, DEAD_FUNCTION, path="app/prices.py",
         existing=(*SERVICE, ("pyproject.toml", '[project]\nname = "shop_prices"\n'), ("docs/api.rst", ".. automodule:: app.prices\n   :members:\n"))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "comments: the module names another holder", FLAGGED, "# Copyright (c) Meadow Labs, Inc. and its affiliates.\n" + DEAD_FUNCTION,
         path="app/prices.py", existing=(*SERVICE, *OWN_FILES)),
    Form("UNUSED_NEW_CODE/unused-function", "comments: the module names the holder of the project", FLAGGED, "# Copyright (c) 2026 Corner Shop\n" + DEAD_FUNCTION,
         path="app/prices.py", existing=(*SERVICE, *OWN_FILES)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a folder of exercises", NOT_FLAGGED, QUIET_FUNCTION, path="app/exercise_02/prices.py",
         existing=(SERVICE[0], ("app/main.py", SERVICE[1][1].replace("from app import", "from app.exercise_02 import")))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a private function of a folder of old code nothing imports", NOT_FLAGGED,
         QUIET_FUNCTION.replace("price_with_tax", "_price_with_tax"), path="app/legacy/prices.py", existing=SERVICE_ALONE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a folder docs that the program imports", FLAGGED, DEAD_FUNCTION, path="app/docs/prices.py",
         existing=(SERVICE[0], ("app/main.py", SERVICE[1][1].replace("from app import", "from app.docs import")))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: columns of a page, not of the database", FLAGGED, """import django_tables2 as tables


class PriceRows:  # <-
    total = tables.Column()
""" + PRICE_TEXT, path="app/tools/prices.py", existing=(SERVICE[0], ("app/main.py", SERVICE[1][1].replace("from app import", "from app.tools import")))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "arguments: a class with lists of other classes is no list of values", FLAGGED, """from app.base import IsOwner, PriceBase, PriceText


class PriceView(PriceBase):  # <-
    text_class = PriceText
    permission_classes = [IsOwner]
""" + PRICE_TEXT, path="app/tools/prices.py", existing=(SERVICE[0], ("app/main.py", SERVICE[1][1].replace("from app import", "from app.tools import")),
         ("app/base.py", "class PriceBase:\n    def show(self):\n        return self\n\n\nclass IsOwner:\n    title = 'owner'\n\n    def ask(self):\n        return self.title\n\n\nclass PriceText:\n    def show(self):\n        return 1\n"))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a folder of tools of the project", FLAGGED, DEAD_FUNCTION, path="app/tools/prices.py",
         existing=(SERVICE[0], ("app/main.py", SERVICE[1][1].replace("from app import", "from app.tools import")))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "naming: a hook gunicorn calls in its settings file", NOT_FLAGGED, "workers = 2\n\n\ndef post_fork(server, worker):\n    server.log.info(worker.pid)\n",
         path="gunicorn.conf.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a public function of a module nobody imports", FLAGGED, DEAD_FUNCTION, path="app/prices.py", existing=SERVICE_ALONE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a private function of a module nobody imports", FLAGGED, DEAD_FUNCTION.replace("price_with_tax", "_price_with_tax"),
         path="app/prices.py", existing=SERVICE_ALONE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "comments: a TODO stands in it", FLAGGED, "def price_with_tax(price):  # <-\n    # TODO: other countries\n    return round(price * 1.21, 2)\n" + PRICE_TEXT,
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a table of SQLAlchemy", NOT_FLAGGED, """from sqlalchemy import Column, Integer

from app.base import Base


class PriceLog(Base):
    __tablename__ = "price_logs"
    id = Column(Integer, primary_key=True)
""" + PRICE_TEXT, path="app/prices.py", existing=(*SERVICE, ("app/base.py", "from sqlalchemy.orm import declarative_base\n\nBase = declarative_base()\n"))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "naming: constants with the list of them", NOT_FLAGGED,
         "class PriceKind:\n    NET = 'net'\n    GROSS = 'gross'\n    CHOICES = [(NET, 'Net'), (GROSS, 'Gross')]\n" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "comments: a function for testing", FLAGGED, DEAD_FUNCTION.replace(
        "  # <-\n", "  # <-\n    \"\"\"The price a buyer sees (for testing).\"\"\"\n"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "comments: a tool for debugging", FLAGGED, DEAD_FUNCTION.replace(
        "  # <-\n", "  # <-\n    \"\"\"Debugging utility: the price a buyer sees.\"\"\"\n"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "naming: a function for tests", FLAGGED, DEAD_FUNCTION.replace("price_with_tax", "_reset_for_tests"),
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "comments: the module is a contract for plugins", FLAGGED,
         '"""Prices: the public contract for plugin authors."""\n' + DEAD_FUNCTION, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a folder of old code the program imports", FLAGGED, DEAD_FUNCTION, path="app/legacy/prices.py",
         existing=(SERVICE[0], ("app/main.py", SERVICE[1][1].replace("from app import", "from app.legacy import")))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "naming: the other half of a function in use", FLAGGED,
         "def remove_price(price):  # <-\n    return round(price * 1.21, 2)\n\n\ndef add_price(price):\n    return str(price)\n",
         path="app/prices.py", existing=(SERVICE[0], ("app/main.py", SERVICE[1][1].replace("price_text", "add_price")))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: it stands beside the description of the package it was unpacked from", FLAGGED, DEAD_FUNCTION,
         path="app/prices.py", existing=SERVICE + (("app-2.1.0.dist-info/METADATA", "Name: app\n"),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "comments: the copyright of somebody the project does not name", FLAGGED,
         "__copyright__ = '2008, Jane Miller'\n\n\n" + DEAD_FUNCTION, path="app/prices.py", existing=SERVICE + (("LICENSE", "Copyright 2024 Robert Smith\n"),)),
    Form("UNUSED_NEW_CODE/unused-function", "comments: the copyright of the project itself", FLAGGED,
         "__copyright__ = '2008, Jane Miller'\n\n\n" + DEAD_FUNCTION, path="app/prices.py", existing=SERVICE + (("LICENSE", "Copyright 2008 Jane Miller\n"),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "comments: the module is a library of such parts", FLAGGED,
         '"""A library of price functions.\n\nEach takes a price."""\n' + DEAD_FUNCTION, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "comments: kept for old callers, in Chinese", FLAGGED, DEAD_FUNCTION.replace(
        "  # <-\n", "  # <-\n    \"\"\"保留空实现以免旧调用报错。\"\"\"\n"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method-hint", "wrapping: a second name of another method, by keywords", FLAGGED, """from app import rates


class PriceTable:
    def rows(self, day):
        return [day]

    def sorted_rows(self, day):  # <-
        return self.rows(day=day)


def price_text(price):
    return str(PriceTable().rows(1))
""", path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a published package that starts a server too exports the class", FLAGGED, """from app import rates


class PriceTable:
    def rows(self):
        return [1]

    def sorted_rows(self):  # <-
        return sorted(self.rows()[1:])


def price_text(price):
    return str(PriceTable().rows())
""",
         path="app/prices.py", existing=SERVICE + (("app/__init__.py", "from app.prices import PriceTable\n"), ("pyproject.toml", "[project]\nname = 'app'\nclassifiers = ['Topic :: Office']\n"), ("Dockerfile", "FROM python\n"))),
    Form("UNUSED_NEW_CODE/unused-method", "receiver: a published package that starts a server and exports nothing", FLAGGED, """from app import rates


class PriceTable:
    def rows(self):
        return [1]

    def sorted_rows(self):  # <-
        return sorted(self.rows()[1:])


def price_text(price):
    return str(PriceTable().rows())
""",
         path="app/prices.py", existing=SERVICE + (("pyproject.toml", "[project]\nname = 'app'\nclassifiers = ['Topic :: Office']\n"), ("Dockerfile", "FROM python\n"))),
    Form("UNUSED_NEW_CODE/unused-function", "comments: the module speaks of a collection of things, not of code", FLAGGED,
         '"""Nightly collection of unpaid invoices."""\n' + DEAD_FUNCTION, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "comments: a copyright and no licence that names somebody else", FLAGGED,
         "__copyright__ = 'Jane Miller. All Rights Reserved.'\n\n\n" + DEAD_FUNCTION, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "comments: compatible with an outside interface, in Chinese", FLAGGED, DEAD_FUNCTION.replace(
        "  # <-\n", "  # <-\n    \"\"\"兼容 OpenAI 接口的价格。\"\"\"\n"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "comments: a licence as it is copied, without a holder", FLAGGED,
         "__copyright__ = '2008, Jane Miller'\n\n\n" + DEAD_FUNCTION, path="app/prices.py", existing=SERVICE + (("LICENSE", "Copyright [yyyy] [name of copyright owner]\n"),)),
    Form("UNUSED_NEW_CODE/unused-function", "comments: it works on something legacy", FLAGGED, DEAD_FUNCTION.replace(
        "  # <-\n", "  # <-\n    \"\"\"Replace the legacy price formula by the new one.\"\"\"\n"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "comments: tests of a patient", FLAGGED, DEAD_FUNCTION.replace(
        "  # <-\n", "  # <-\n    \"\"\"The gap between tests of a patient.\"\"\"\n"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "comments: a level of the log", FLAGGED, DEAD_FUNCTION.replace(
        "  # <-\n", "  # <-\n    \"\"\"Log the price at debug level.\"\"\"\n"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "comments: the public API of others", FLAGGED, DEAD_FUNCTION.replace(
        "  # <-\n", "  # <-\n    \"\"\"Ask the public API of the bank for the price.\"\"\"\n"), path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "naming: a word of a pair without its half", FLAGGED, DEAD_FUNCTION.replace("price_with_tax", "remove_price"),
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method", "naming: a method of a mixin", NOT_FLAGGED, """from app import rates


class PriceMixin:
    def rows(self):
        return [1]

    def sorted_rows(self):
        return sorted(self.rows()[1:])


def price_text(price):
    return str(PriceMixin().rows())
""", path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method", "binding: a module that imports nothing of the project", NOT_FLAGGED, """class PriceTable:
    def rows(self):
        return [1]

    def sorted_rows(self):
        return sorted(self.rows()[1:])


def price_text(price):
    return str(PriceTable().rows())
""", path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method", "receiver: an object of the class goes to a library", NOT_FLAGGED, """from tables import Settings

from app import rates


class PriceTable:
    def rows(self):
        return [1]

    def sorted_rows(self):
        return sorted(self.rows()[1:])


def price_text(price):
    return Settings(source=PriceTable())
""", path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method", "receiver: an object of the class goes to a function of the project", FLAGGED, """from app import rates


def shown(table):
    return str(table.rows())


class PriceTable:
    def rows(self):
        return [1]

    def sorted_rows(self):  # <-
        return sorted(self.rows()[1:])


def price_text(price):
    return shown(PriceTable())
""", path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "strings: named in the example of its own docstring", FLAGGED, """def price_with_tax(price):  # <-
    '''price_with_tax(100) gives 121.'''
    return round(price * 1.21, 2)
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-class", "receiver: named in its own super call", FLAGGED, """class PriceTable:  # <-
    def __init__(self):
        super(PriceTable, self).__init__()
        self.rows = [1]
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "binding: no file starts a service", NOT_FLAGGED, QUIET_FUNCTION,
         path="app/prices.py", existing=SERVICE[1:]),
    Form("UNUSED_NEW_CODE/unused-function", "binding: only a test project beside a package with classifiers", NOT_FLAGGED, QUIET_FUNCTION,
         path="app/prices.py", existing=SERVICE[1:] + (("settings.py", "DEBUG = True\n"), ("setup.py", "setup(classifiers=['Framework :: Django'])\n"))),
    Form("UNUSED_NEW_CODE/unused-function", "receiver: no module imports its module", NOT_FLAGGED, QUIET_FUNCTION,
         path="app/hooks/entry.py", existing=SERVICE + (("app/prices.py", PRICE_TEXT.lstrip()),)),
    Form("UNUSED_NEW_CODE/unused-function", "strings: the module says it is generated", NOT_FLAGGED, "# Generated by the compiler, do not edit\n" + QUIET_FUNCTION,
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "strings: the module takes names at run time", NOT_FLAGGED, QUIET_FUNCTION + "\n\nNAMES = list(globals())\n",
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "receiver: a manifest of a host program beside the module", NOT_FLAGGED, QUIET_FUNCTION,
         path="app/prices.py", existing=SERVICE + (("app/manifest.json", "{}\n"),)),
    Form("UNUSED_NEW_CODE/unused-function", "naming: one of a set nobody uses", NOT_FLAGGED, """def random_ipv4():
    return "10.0.0.1"[1:]


def random_ipv6():
    return "::1"[1:]
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-class", "naming: an empty member of a family of errors", NOT_FLAGGED, """class PriceError(Exception):
    pass
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-class", "receiver: a table of the database", NOT_FLAGGED, """class Price(Base):
    __tablename__ = "price"

    def total(self):
        return self.net * 2
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-class", "naming: a list of values", NOT_FLAGGED, """class PriceColor(Enum):
    RED = "red"
    BLUE = "blue"
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-class", "arguments: constants the base of a library reads", FLAGGED, """from rest_framework.pagination import PageNumberPagination


class PricePages(PageNumberPagination):  # <-
    page_size = 20
    page_size_query_param = "size"
    max_page_size = 100
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-class", "receiver: a list of values that extends another one", NOT_FLAGGED, """from app.base import BaseColor


class PriceColor(BaseColor):
    RED = "red"
    ALL = (RED, "blue")
""" + PRICE_TEXT, path="app/prices.py", existing=(*SERVICE, ("app/base.py", "class BaseColor:\n    WHITE = 'white'\n    NONE = None\n"))),
    Form("UNUSED_NEW_CODE/unused-method", "wrapping: it extends a method of a parent nobody sees", NOT_FLAGGED, """from app import rates


class PriceTable:
    def rows(self):
        return [1]

    def sorted_rows(self):
        return super().sorted_rows()[1:]


def price_text(price):
    return str(PriceTable().rows())
""", path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "naming: a setting that is a function", NOT_FLAGGED, QUIET_FUNCTION.replace("price_with_tax", "PRICE_WITH_TAX"),
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "strings: a TODO stands in it", NOT_FLAGGED, QUIET_FUNCTION.replace("    return round", "    # TODO: the reduced rate\n    return round"),
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "strings: another module builds a name of its shape", NOT_FLAGGED, QUIET_FUNCTION, path="app/prices.py",
         existing=SERVICE + (("app/menu.py", "from app import prices\n\n\ndef run(kind):\n    return getattr(prices, f\"price_with_{kind}\")(1)\n"),)),
    Form("UNUSED_NEW_CODE/unused-class", "strings: another module builds the path of its module", NOT_FLAGGED, """class Tempban:
    def run(self):
        return [1]
""" + PRICE_TEXT, path="app/options/tempban.py",
         existing=SERVICE + (("app/menu.py", "from app.options import tempban\nfrom app.utils import str_to_class\n\n\ndef run(kind):\n    return str_to_class(f\"app.options.{kind}.{kind.title()}\")\n"),)),
    Form("UNUSED_NEW_CODE/unused-class", "receiver: an abstract base others implement", NOT_FLAGGED, """from abc import ABC, abstractmethod


class PriceSource(ABC):
    @abstractmethod
    def rows(self):
        raise NotImplementedError
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-method", "receiver: a method of a table in a models.py that imports nothing of the project", FLAGGED, BOOKING, path="app/models.py", existing=BOOKING_USED),
    Form("UNUSED_NEW_CODE/unused-method", "receiver: the same method of a plain class in a module that imports nothing of the project", NOT_FLAGGED,
         BOOKING.replace("(models.Model)", "").replace("models.IntegerField()", "0").replace("from django.db import models\n\n\n", "").replace("  # <-", ""), path="app/models.py", existing=BOOKING_USED),
    Form("UNUSED_NEW_CODE/unused-hook", "naming: validate_ of no field of the serializer", FLAGGED, SERIALIZER.format("", "", "validate_phone", "  # <-"), path="shop/serializers.py", existing=ORDERS),
    Form("UNUSED_NEW_CODE/unused-hook", "naming: validate_ of a field of the serializer", NOT_FLAGGED, SERIALIZER.format("", "", "validate_phone_number", ""), path="shop/serializers.py", existing=ORDERS),
    Form("UNUSED_NEW_CODE/unused-hook", "naming: validate_ of a read-only field", FLAGGED,
         SERIALIZER.format("    seats = serializers.IntegerField(read_only=True)\n", ', "seats"', "validate_seats", "  # <-"), path="shop/serializers.py", existing=ORDERS),
    Form("UNUSED_NEW_CODE/unused-hook", "binding: an heir of the serializer has the field", NOT_FLAGGED, SERIALIZER.format("", "", "validate_phone", ""), path="shop/serializers.py",
         existing=(*ORDERS, ("shop/more.py", "from rest_framework import serializers\n\nfrom shop.serializers import OrderSerializer\n\n\nclass PhoneSerializer(OrderSerializer):\n    phone = serializers.CharField()\n"
                                             "\n    class Meta(OrderSerializer.Meta):\n        fields = [\"phone\"]\n"))),
    Form("UNUSED_NEW_CODE/unused-hook", "naming: get_ without a SerializerMethodField", FLAGGED,
         SERIALIZER.format("    owner = serializers.CharField(source=\"title\")\n", ', "owner"', "get_owner", "  # <-"), path="shop/serializers.py", existing=ORDERS),
    Form("UNUSED_NEW_CODE/unused-hook", "naming: get_ of a SerializerMethodField", NOT_FLAGGED,
         SERIALIZER.format("    owner = serializers.SerializerMethodField()\n", ', "owner"', "get_owner", ""), path="shop/serializers.py", existing=ORDERS),
    Form("UNUSED_NEW_CODE/unused-hook", "naming: get_ a SerializerMethodField names by method_name", NOT_FLAGGED,
         SERIALIZER.format("    owner = serializers.SerializerMethodField(method_name=\"get_first\")\n", ', "owner"', "get_first", ""), path="shop/serializers.py", existing=ORDERS),
    Form("UNUSED_NEW_CODE/unused-hook", "naming: clean_ of no field of the form", FLAGGED, ORDER_FORM.format("clean_phone", "  # <-"), path="shop/forms.py", existing=FORM_IN_USE),
    Form("UNUSED_NEW_CODE/unused-hook", "naming: clean_ of a field of the form", NOT_FLAGGED, ORDER_FORM.format("clean_title", ""), path="shop/forms.py", existing=FORM_IN_USE),
    Form("UNUSED_NEW_CODE/unused-hook", "receiver: a get_ of a model nobody reads, beside one Django makes for a field with choices", FLAGGED, """from django.db import models


class Ticket(models.Model):
    status = models.CharField(max_length=9, choices=[("a", "A")])

    def get_status_display(self):
        return self.status.upper()

    def get_absolute_url(self):
        return "/ticket/"

    def get_price_with_tax(self):  # <-
        return len(self.status) * 2
""", path="shop/tickets.py", existing=(*ORDERS[:3], ("shop/views.py", "from shop.tickets import Ticket\n\n\ndef order(request):\n    return Ticket.objects.all()\n"))),
    Form("UNUSED_NEW_CODE/unused-hook", "receiver: the same serializer in a package others install", NOT_FLAGGED, SERIALIZER.format("", "", "validate_phone", ""), path="shop/serializers.py", existing=ORDERS[1:]),
    Form("UNUSED_NEW_CODE/unused-member", "wrapping: a static method, a class method and a property nothing reads", FLAGGED, WAREHOUSE.format(""), path="app/warehouse.py", existing=WAREHOUSE_USED),
    Form("UNUSED_NEW_CODE/unused-member", "receiver: the same class has a base of a library", NOT_FLAGGED, "import cmd\n" + WAREHOUSE.format("(cmd.Cmd)").replace("  # <-", ""), path="app/warehouse.py", existing=WAREHOUSE_USED),
    Form("UNUSED_NEW_CODE/unused-member", "receiver: a child of the class has a base of a library nobody read", NOT_FLAGGED, WAREHOUSE.format("").replace("  # <-", ""), path="app/warehouse.py",
         existing=(*WAREHOUSE_USED, ("app/shell.py", "from shelltools import Console\n\nfrom app.warehouse import Warehouse\n\n\nclass Shell(Warehouse, Console):\n    prompt = \"> \"\n"))),
    Form("UNUSED_NEW_CODE/unused-member", "strings: a template reads the property, a line the method", NOT_FLAGGED, WAREHOUSE.format("").replace("  # <-", ""), path="app/warehouse.py",
         existing=(*WAREHOUSE_USED, ("app/page.html", "{{ house.is_full }} {{ house.on_arrival }}\n"), ("app/jobs.py", "from app.main import HOUSE\n\nHOUSE.from_text(HOUSE.place_label(1), HOUSE.get_free_places)\n"))),
    Form("UNUSED_NEW_CODE/unused-member", "strings: the class takes a member by a computed name", NOT_FLAGGED,
         WAREHOUSE.format("").replace("  # <-", "") + "\n    def ask(self, name):\n        return getattr(self, name)\n", path="app/warehouse.py", existing=WAREHOUSE_USED),
    Form("UNUSED_NEW_CODE/unused-member", "strings: another module builds a name of the shape on_x", NOT_FLAGGED, ON_ARRIVAL, path="app/warehouse.py",
         existing=(*WAREHOUSE_USED, ("app/events.py", "from app.main import HOUSE\n\n\ndef tell(kind):\n    name = \"on_%s\" % kind\n    return getattr(HOUSE, name)()\n"))),
    Form("UNUSED_NEW_CODE/unused-member-hint", "receiver: a static method of a table of SQLAlchemy, no server in the project", FLAGGED, ORDER_TABLE.format("", "  # <-", "Order.query.get(order_id)"),
         path="app/tables.py", existing=ORDER_TABLE_USED),
    Form("UNUSED_NEW_CODE/unused-member-hint", "strings: a word beside the def says for whom it is kept", NOT_FLAGGED, ORDER_TABLE.format("", "  # kept for backward compatibility", "Order.query.get(order_id)"),
         path="app/tables.py", existing=ORDER_TABLE_USED),
    Form("UNUSED_NEW_CODE/unused-member-hint", "strings: the class says what is still to do", NOT_FLAGGED, ORDER_TABLE.format("\n    \"\"\"One order. TODO: find_order() in the shop.\"\"\"", "", "Order.query.get(order_id)"),
         path="app/tables.py", existing=ORDER_TABLE_USED),
    Form("UNUSED_NEW_CODE/unused-member-hint", "iteration: the method is not written yet", NOT_FLAGGED, ORDER_TABLE.format("", "", "").replace("        return \n", "        raise NotImplementedError(\"second phase\")\n"),
         path="app/tables.py", existing=ORDER_TABLE_USED),
    Form("UNUSED_NEW_CODE/unused-member-hint", "receiver: old code in an archive", NOT_FLAGGED, ORDER_TABLE.format("", "", "Order.query.get(order_id)"),
         path="app/archived/tables.py", existing=(("app/main.py", "from app.archived.tables import Order\n\nORDER = Order(id=1)\n"),)),
    Form("UNUSED_NEW_CODE/unused-member", "receiver: nobody uses the class either, that is said once", NOT_FLAGGED, WAREHOUSE.format("").replace("  # <-", ""), path="app/warehouse.py",
         existing=(("app/main.py", "from app import warehouse\n\nPLACES = warehouse.__doc__\n"),)),
    Form("UNUSED_NEW_CODE/unused-member-hint", "receiver: a property of a class that waits for others as a mixin", NOT_FLAGGED, """class PriceMixin:
    price = 2

    @property
    def price_text(self):
        return str(self.price)
""", path="app/mixins.py", existing=(("app/main.py", "from app import mixins\n\nPRICE = mixins.PriceMixin.price\n"),)),
    Form("UNUSED_NEW_CODE/unused-function", "binding: the server is another package of the repository", NOT_FLAGGED, QUIET_FUNCTION,
         path="kit/kit/prices.py", existing=SERVICE + (("kit/setup.py", "setup(name='kit')\n"), ("kit/kit/shell.py", "from kit import prices\n"))),
    Form("UNUSED_NEW_CODE/unused-function", "binding: an installed package whose server is a demo beside it", NOT_FLAGGED, QUIET_FUNCTION,
         path="kit/prices.py", existing=(("setup.py", "setup(name='kit')\n"), ("kit/shell.py", "from kit import prices\n"),
                                         ("testapp/wsgi.py", "application = None\n"))),
    Form("UNUSED_NEW_CODE/unused-method", "receiver: the whole class is unused", NOT_FLAGGED, """class PriceTable:
    def sorted_rows(self):
        return sorted([2, 1])
""" + PRICE_TEXT, path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-task", "binding: a task decorator imported under another name", FLAGGED, """from celery import shared_task as background


@background
def cleanup_exports():  # <-
    return 0
""", path="app/tasks.py"),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a base of the project imported under another name", FLAGGED, """from app.base import Machinery as BaseMachinery


class Avd(BaseMachinery):
    def check_emulator(self):  # <-
        return "ok"
""", path="app/avd.py", existing=(("app/base.py", "class Machinery:\n    pass\n"),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "naming: a private function nothing calls", FLAGGED, '''def _is_ipv4_metadata_url(url):  # <-
    return url.startswith("http://169.254.")
'''),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: looked up with getattr and an f-string prefix", NOT_FLAGGED, '''class Analyzer:
    def dispatch(self, command):
        return getattr(self, f"_handle_{command.lower()}")()

    def _handle_file_move(self):
        return "moved"
'''),
    Form("UNUSED_NEW_CODE/unused-function-hint", "arguments: looked up with getattr and a % prefix", NOT_FLAGGED, '''class Droidmon:
    def run(self, api):
        return getattr(self, "_handle_%s_%s" % tuple(api.split(".")))()

    def _handle_android_os(self):
        return "os"
'''),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: picked by an anchored name pattern of a module scan", NOT_FLAGGED, '''async def m002_add_fields_to_apipayments(db):
    await db.execute("ALTER TABLE apipayments ADD COLUMN memo TEXT")
''', path="app/migrations.py", existing=(("app/helpers.py", '''import re


async def run_migration(db, migrations_module):
    matcher = re.compile(r"^m(\\d\\d\\d)_")
    for key, migrate in list(migrations_module.__dict__.items()):
        if matcher.match(key):
            await migrate(db)
'''),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: an anchored pattern in a file that scans no module", FLAGGED, '''async def m002_add_fields_to_apipayments(db):  # <-
    await db.execute("ALTER TABLE apipayments ADD COLUMN memo TEXT")
''', path="app/migrations.py", existing=(("app/helpers.py", '''import re


def is_version(key):
    return re.compile(r"^m(\\d\\d\\d)_").match(key)
'''),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "wrapping: a debugging helper (# pragma: no cover)", NOT_FLAGGED, '''def rect_print(name, rect):  # pragma: no cover
    # For debugging
    print("%s: %d" % (name, rect.height))
'''),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: the same file through a symlink", NOT_FLAGGED, "SYMLINK ../plugins/modules/kube.py\n",
         path="library/kube.py", existing=(("plugins/modules/kube.py", '''def _execute_nofail(cmd):
    return cmd


def main():
    return _execute_nofail("ls")
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a drf-spectacular authentication scheme", NOT_FLAGGED, '''from drf_spectacular.authentication import SessionScheme


class SessionAuthenticationScheme(SessionScheme):
    target_class = "app.auth.SessionAuthentication"
''', path="app/schema.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a drf-spectacular extension through a base of the module", NOT_FLAGGED, '''from drf_spectacular.extensions import OpenApiSerializerExtension


class _StorageSerializerExtension(OpenApiSerializerExtension):
    def map_serializer(self, auto_schema, direction):
        return {}


class StorageReadSerializerExtension(_StorageSerializerExtension):
    target_class = "app.serializers.StorageRead"
''', path="app/schema.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: the AppConfig subclass of apps.py", NOT_FLAGGED, '''from modelsearch.apps import ModelSearchAppConfig


class SearchAppConfig(ModelSearchAppConfig):
    name = "app.search"
    default = True
''', path="app/apps.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: an AppConfig-named base outside apps.py, the library may ask for its heirs", NOT_FLAGGED, '''from modelsearch.apps import ModelSearchAppConfig


class SearchAppConfig(ModelSearchAppConfig):
    name = "app.search"
''', path="app/search_config.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: one heir of a library base the project names nowhere", NOT_FLAGGED, '''from homeassistant import config_entries


class ChargerFlow(config_entries.ConfigFlow, domain="charger"):
    VERSION = 1
''', path="app/config_flow.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a library base above a base of the project", NOT_FLAGGED, '''from app.spiders.base import StoreSpider


class BakerySpider(StoreSpider):
    name = "bakery"
''', path="app/spiders/bakery.py", existing=(("app/spiders/base.py", '''from scrapy import Spider


class StoreSpider(Spider):
    country = "de"
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "naming: numbered heirs of one base, the program lists the module", NOT_FLAGGED, NUMBERED.replace("{}", "Level"),
         path="app/levels.py", existing=LEVELS),
    Form("UNUSED_NEW_CODE/unused-class-hint", "naming: two numbered heirs are no family", FLAGGED, NUMBERED.replace("{}", "Level").partition("class Step3")[0].replace(
        "Step1(Level):", "Step1(Level):  # <-").replace("Step2(Level):", "Step2(Level):  # <-"), path="app/levels.py", existing=LEVELS),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: the project names the other heirs of the library base itself", FLAGGED, '''from click import Option


class HiddenOption(Option):  # <-
    hidden = True
''', path="app/options.py", existing=(("app/cli.py", '''from click import Option, option


class SecretOption(Option):
    secret = True


class SharedOption(Option):
    shared = True


token = option("--token", cls=SecretOption)
team = option("--team", cls=SharedOption)
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a serializer nobody names is not loaded by its base", FLAGGED, '''from rest_framework import serializers


class InviteSerializer(serializers.Serializer):  # <-
    email = serializers.EmailField()
''', path="app/serializers.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "wrapping: a base with a class decorator that is not known", NOT_FLAGGED, '''from app.exports.base import Export


class CsvExport(Export):
    suffix = ".csv"
''', path="app/exports/csv_export.py", existing=(("app/exports/base.py", '''from app.registry import collects_heirs


@collects_heirs
class Export:
    suffix = ""
'''), ("app/registry.py", '''def collects_heirs(cls):
    return cls
'''))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "wrapping: a dataclass above it registers nobody", FLAGGED, '''from app.shapes import Shape


class Circle(Shape):  # <-
    radius = 1
''', path="app/circle.py", existing=(("app/shapes.py", '''from dataclasses import dataclass


@dataclass
class Shape:
    name: str
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "receiver: a loader takes every class of the modules it names", NOT_FLAGGED, '''class ReplicaLag:
    key_name = "lag"
''', path="app/metrics/mysql_lag.py", existing=(("app/metrics/__init__.py", '''import inspect

from app.metrics import mysql_lag


def known_metrics(module=mysql_lag):
    return [member for _, member in inspect.getmembers(module, inspect.isclass) if hasattr(member, "key_name")]
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "naming: a case unittest finds outside a test folder", NOT_FLAGGED, '''import unittest


class WarningsRegression(unittest.TestCase):
    def test_numbers(self):
        self.assertTrue(True)
''', path="scripts/warnings_regression.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a plugin class the package __init__ collects", NOT_FLAGGED, '''from app.base import Machinery


class Avd(Machinery):
    def start(self):
        return "started"
''', path="app/machinery/avd.py", existing=(("app/base.py", "class Machinery:\n    pass\n"),
                                            ("app/machinery/__init__.py", '''from app.base import Machinery
from app.loader import enumerate_plugins

plugins = enumerate_plugins(__file__, "app.machinery", globals(), Machinery)
'''), ("app/loader.py", "def enumerate_plugins(path, prefix, namespace, base):\n    return base.__subclasses__()\n"))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "binding: a method of a plugin class the package __init__ collects", FLAGGED, '''from app.base import Machinery


class Avd(Machinery):
    def start(self):
        return self.check_adb()

    def check_emulator(self):  # <-
        return "ok"

    def check_adb(self):
        return "adb"
''', path="app/machinery/avd.py", existing=(("app/base.py", "class Machinery:\n    pass\n"),
                                            ("app/machinery/__init__.py", '''from app.base import Machinery
from app.loader import enumerate_plugins

plugins = enumerate_plugins(__file__, "app.machinery", globals(), Machinery)
'''), ("app/loader.py", "def enumerate_plugins(path, prefix, namespace, base):\n    return base.__subclasses__()\n"))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a class name built with a fixed suffix for getattr", NOT_FLAGGED, '''class KeycloakSSO:
    provider = "keycloak"
''', path="app/sso/keycloak.py", existing=(("app/auth.py", '''import importlib


def find_provider(provider):
    module = importlib.import_module(f"app.sso.{provider}")
    return getattr(module, f"{provider.title()}SSO")
'''),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: a module loaded by a built path, its names are written", FLAGGED, '''def codes_of(severity):  # <-
    return [severity]
''', path="app/orders/audit.py", existing=(("app/apps.py", FOUND_BY_NAME), ("app/main.py", "from app.apps import discover\n\nROUTERS = [module.router for module in discover(\"views\")]\n"))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: a module loaded by a built path, every name of it is taken elsewhere", NOT_FLAGGED, '''def codes_of(severity):
    return [severity]
''', path="app/orders/audit.py", existing=(("app/apps.py", FOUND_BY_NAME), ("app/main.py", "from app.apps import discover\n\nCHECKS = [getattr(module, name) for module in discover(\"audit\") for name in dir(module)]\n"))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a folder of plugins, the class is called as its file", NOT_FLAGGED, '''class FilehostCz:
    pattern = "filehost"
''', path="app/plugins/downloaders/FilehostCz.py", existing=(("app/manager.py", PLUGIN_MANAGER),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: another class in the file of a plugin", FLAGGED, '''class RetryBudget:  # <-
    limit = 3
''', path="app/plugins/downloaders/FilehostCz.py", existing=(("app/manager.py", PLUGIN_MANAGER),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a loader that is given the name of the class", FLAGGED, '''class FilehostCz:  # <-
    pattern = "filehost"
''', path="app/plugins/downloaders/FilehostCz.py", existing=(FINDER,)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a loader that reads the module and the class from one entry", FLAGGED, '''class FilehostCz:  # <-
    pattern = "filehost"
''', path="app/plugins/downloaders/FilehostCz.py", existing=(("app/manager.py", 'import importlib\n\n\ndef load(entry):\n    module = importlib.import_module(f"app.plugins.{entry[0]}")\n    return getattr(module, entry[1])\n'),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a loader that reads the module and the class from one message", FLAGGED, '''class FilehostCz:  # <-
    pattern = "filehost"
''', path="app/plugins/downloaders/FilehostCz.py", existing=(("app/manager.py", 'import importlib\n\n\ndef load(payload):\n    module = importlib.import_module(payload["module"])\n    return getattr(module, payload["function"])\n'),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a loader that reads the module and the class from one object", FLAGGED, '''class FilehostCz:  # <-
    pattern = "filehost"
''', path="app/plugins/downloaders/FilehostCz.py", existing=(("app/manager.py", 'import importlib\n\n\ndef load(job):\n    module = importlib.import_module(job.module)\n    return getattr(module, job.handler)\n'),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a loader that reads the module and the class from one path", FLAGGED, '''class FilehostCz:  # <-
    pattern = "filehost"
''', path="app/plugins/downloaders/FilehostCz.py", existing=(("app/manager.py", 'import importlib\n\n\ndef load(path):\n    module = importlib.import_module(path.rsplit(".", 1)[0])\n    return getattr(module, path.rsplit(".", 1)[1])\n'),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a plugin named by the last part of its path", NOT_FLAGGED, '''class FilehostCz:
    pattern = "filehost"
''', path="app/plugins/downloaders/FilehostCz.py", existing=(("app/manager.py", 'import importlib\n\n\ndef load(path):\n    return getattr(importlib.import_module(path), path.split(".")[-1])\n'),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a view named by a dotted text with %s", NOT_FLAGGED, '''class LabelListView:
    title = "Labels"
''', path="app/labels/views.py", existing=(("app/labels/urls.py", '''from app.urls import edit_and_list_urls

URLS = edit_and_list_urls("^labels", view_template="app.labels.views.Label%sView")
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a serializer named by a dotted f-string with several holes", NOT_FLAGGED, '''class NestedExportSerializer:
    fields = ("id", "name")
''', path="app/extras/nested_serializers.py", existing=(("app/api.py", '''from django.utils.module_loading import import_string


def serializer_for(model, prefix=""):
    return import_string(f"{model._meta.app_label}.api.serializers.{prefix}{model.__name__}Serializer")
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: the dotted text builds other names", FLAGGED, '''class LabelExporter:  # <-
    title = "Labels"
''', path="app/labels/export.py", existing=(("app/labels/urls.py", '''from app.urls import edit_and_list_urls

URLS = edit_and_list_urls("^labels", view_template="app.labels.views.Label%sView")
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a text with a hole that is no path of the project", FLAGGED, '''class QuotaError(Exception):  # <-
    pass
''', path="app/errors.py", existing=(("app/report.py", '''def error_key(kind):
    return f"{kind}.{kind}Error"
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a plugin in a module imported by a built path", NOT_FLAGGED, '''from app.providers.base import BaseProvider


class ZendeskProvider(BaseProvider):
    label = "Zendesk"
''', path="app/providers/zendesk_provider/zendesk_provider.py", existing=(
        ("app/providers/base.py", "class BaseProvider:\n    pass\n"),
        ("app/providers/factory.py", '''import importlib


def provider_module(kind):
    return importlib.import_module(f"app.providers.{kind}_provider.{kind}_provider")
'''))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a class without a base in a module imported by a built path", FLAGGED, '''class RetryBudget:  # <-
    limit = 3
''', path="app/providers/zendesk_provider/zendesk_provider.py", existing=(("app/providers/factory.py", '''import importlib


def provider_module(kind):
    return importlib.import_module(f"app.providers.{kind}_provider.{kind}_provider")
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a built path in a file that imports nothing by a text", FLAGGED, '''from app.providers.base import BaseProvider


class ZendeskProvider(BaseProvider):  # <-
    label = "Zendesk"
''', path="app/providers/zendesk_provider/zendesk_provider.py", existing=(
        ("app/providers/base.py", "class BaseProvider:\n    pass\n"),
        ("app/providers/report.py", '''def metric_name(kind):
    return f"app.providers.{kind}_provider.{kind}_provider"
'''))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a rule class ansible-lint loads from its rules folder", NOT_FLAGGED, '''from ansiblelint.rules import AnsibleLintRule


class ContainerBecomeRule(AnsibleLintRule):
    id = "container-become"
''', path=".ansible-lint-rules/container_become.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: an exception of a library copied into vendor/", NOT_FLAGGED, '''class PointOutsideBounds(Exception):
    pass
''', path="app/vendor/rio_tiler/errors.py", existing=(("app/vendor/rio_tiler/__init__.py", "VERSION = 2\n"),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: an app about vendors", FLAGGED, '''class ContractExpired(Exception):  # <-
    pass
''', path="app/vendor/contracts/errors.py", existing=(("app/vendor/models.py", "class Vendor:\n    pass\n"),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "strings: an order_<column> hook of a table class", NOT_FLAGGED, '''from django_tables2 import Column

from app.tables import DashboardTable


class UserTable(DashboardTable):
    num_orders = Column(accessor="record__num_orders")

    def order_num_orders(self, queryset, is_descending):
        return queryset, True
''', path="app/users/tables.py", existing=(("app/tables.py", "class DashboardTable:\n    pass\n"),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "strings: an order_ method without that column", FLAGGED, '''from app.tables import DashboardTable


class UserTable(DashboardTable):
    def order_num_orders(self, queryset, is_descending):  # <-
        return queryset, True
''', path="app/users/tables.py", existing=(("app/tables.py", "class DashboardTable:\n    pass\n"),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "naming: a module copied from another project", NOT_FLAGGED, '''"""
From Pydantic V1: https://github.com/pydantic/pydantic/blob/main/pydantic/datetime_parse.py
"""


def parse_date(value):
    return value
''', path="app/schema/datetime_parse.py"),
    Form("UNUSED_NEW_CODE/unused-function-hint", "naming: a module whose import line has a link", FLAGGED, '''from datetime import date  # https://docs.python.org/3/library/datetime.html


def parse_date(value):  # <-
    return date.fromisoformat(value)
''', path="app/schema/dates.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "naming: a model of the demo project of a library", NOT_FLAGGED, '''class ExtendedUserModel:
    twitter_username = "demo"
''', path="sandbox/apps/user/models.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "naming: an exception nothing raises", FLAGGED, '''class ShareLockError(Exception):  # <-
    msg_fmt = "lock failed"
'''),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: an Ansible filter plugin class", NOT_FLAGGED, '''class FilterModule:
    def filters(self):
        return {"grub_hash": grub_hash}
''', path="filter_plugins/grub_hash.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "receiver: an Ansible doc fragment", NOT_FLAGGED, '''class ModuleDocFragment:
    DOCUMENTATION = "options: {}"
''', path="plugins/doc_fragments/influxdb.py"),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: three modules of a folder answer the same loader", NOT_FLAGGED, '''async def async_setup_entry(hass, entry):
    return True
''', path="custom/charger/number.py", existing=(("custom/charger/sensor.py", "async def async_setup_entry(hass, entry):\n    return True\n"),
                                                ("custom/charger/switch.py", "async def async_setup_entry(hass, entry):\n    return True\n"))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: a settings file names the module of the hook", NOT_FLAGGED, '''def on_files(files, config):
    return files
''', path="site/hooks/redirects.py", existing=(("mkdocs.yml", "site_name: shop\nhooks:\n  - site/hooks/redirects.py\n"),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: a command of the CI only runs the script", FLAGGED, '''def total_price(rows):  # <-
    return sum(row.price for row in rows)
''', path="jobs/report.py", existing=((".gitlab-ci.yml", "report:\n  script:\n    - python jobs/report.py --all\n"),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: another class has the method too, one interface", NOT_FLAGGED, '''class LinuxWindow:
    def drop_shadow(self, handle):
        handle.shadow = None


WINDOW = LinuxWindow()
''', path="app/linux.py", existing=(("app/mac.py", "class MacWindow:\n    def drop_shadow(self, handle):\n        handle.layer = None\n\n\nWINDOW = MacWindow()\n"),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "strings: the class reads its members by a computed name", NOT_FLAGGED, '''class Runner:
    def handle(self, event, data):
        return getattr(self, event)(data)

    def runner_retry(self, data):
        return data["host"]


RUNNER = Runner().handle("ok", {})
''', path="app/runner.py"),
    Form("UNUSED_NEW_CODE/unused-method-hint", "wrapping: a second name of a method of the class", NOT_FLAGGED, '''class Text:
    def replace_all(self, old, new):
        return self.value.replace(old, new)

    def swap_every(self, old, new):
        return self.replace_all(old, new)


TEXT = Text().replace_all("a", "b")
''', path="app/text.py"),
    Form("UNUSED_NEW_CODE/unused-method-hint", "binding: a public method of a published library at the top of its repository", NOT_FLAGGED, '''class Role:
    def is_assignable(self, guild):
        return guild.top_role > self


ROLE = Role()
''', path="kitlib/role.py", existing=(("pyproject.toml", '''[project]
name = "kitlib"
classifiers = ["Programming Language :: Python :: 3"]
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "binding: the same project starts a service", FLAGGED, '''class Role:
    def is_assignable(self, guild):  # <-
        return guild.top_role > self


ROLE = Role()
''', path="kitlib/role.py", existing=(("pyproject.toml", '''[project]
name = "kitlib"
classifiers = ["Programming Language :: Python :: 3"]
'''), ("kitlib/wsgi.py", "application = None\n"))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "arguments: four forgotten methods of one new class prove nothing", FLAGGED, '''class Order:
    def freeze_total(self):  # <-
        self.total = round(self.total, 2)

    def mail_owner(self):
        self.owner.send("order")

    def warm_cache(self):
        self.cache = dict(self.rows)

    def drop_rows(self):
        self.rows = []


ORDER = Order()
''', path="app/order.py"),
    Form("UNUSED_NEW_CODE/unused-method-hint", "naming: a method of a used class nothing calls", FLAGGED, '''class Release:
    def next_release_number(self):  # <-
        return 1


RELEASE = Release()
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "arguments: three methods of one class nothing calls, a finished API", NOT_FLAGGED, '''class Release:
    def add_text_field(self, name):
        return ("text", name)

    def add_uuid_field(self, name):
        return ("uuid", name)

    def add_choice_field(self, name):
        return ("choice", name)
''', path="app/release/models.py", existing=(("app/release/views.py", "from app.release.models import Release\n\nRELEASE = Release()\n"),)),
    Form("UNUSED_NEW_CODE/unused-method", "strings: a setting names the class, its library calls the method", NOT_FLAGGED, INTAKE.replace("  # <-", ""), path="app/intake.py",
         existing=(*INTAKE_USED, ("app/settings.py", 'STEPS = {"app.intake.Intake": 550}\n'))),
    Form("UNUSED_NEW_CODE/unused-method", "strings: a setting names another class of the module", FLAGGED, INTAKE, path="app/intake.py",
         existing=(*INTAKE_USED, ("app/settings.py", 'STEPS = {"app.intake.OtherIntake": 550}\n'))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "arguments: two methods of one class nothing calls", FLAGGED, '''class Release:
    def add_text_field(self, name):  # <-
        return ("text", name)

    def add_uuid_field(self, name):  # <-
        return ("uuid", name)
''', path="app/release/models.py", existing=(("app/release/views.py", "from app.release.models import Release\n\nRELEASE = Release()\n"),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "naming: three unused methods without a common name are no set", FLAGGED, '''class Release:
    def annotations_lead_time(self):  # <-
        return self.finished - self.started

    def data_types_json(self):  # <-
        return dict(self.data_types)

    def is_shipped(self):  # <-
        return self.shipped
''', path="app/release/models.py", existing=(("app/release/views.py", "from app.release.models import Release\n\nRELEASE = Release()\n"),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "naming: a pair of opposites", NOT_FLAGGED, '''class Release:
    def encrypt_notes(self, key):
        return key.encrypt(self.notes)

    def decrypt_notes(self, key):
        return key.decrypt(self.notes)
''', path="app/release/models.py", existing=(("app/release/views.py", "from app.release.models import Release\n\nRELEASE = Release()\n"),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "strings: getattr of a name with a start and an end", NOT_FLAGGED, '''class Release:
    def load(self, kind):
        return getattr(self, f"get{kind.title()}s")()

    def getRecords(self):
        return self.records


LOADED = Release().load("record")
''', path="app/release/models.py"),
    Form("UNUSED_NEW_CODE/unused-method-hint", "strings: a name without the end that getattr adds", FLAGGED, '''class Release:
    def load(self, kind):
        return getattr(self, f"get{kind.title()}s")()

    def getRecord(self):  # <-
        return self.records[0]


LOADED = Release().load("record")
''', path="app/release/models.py"),
    Form("UNUSED_NEW_CODE/unused-method-hint", "strings: another module adds the class name to visit_", NOT_FLAGGED, '''from app.tree import NodeWalker


class StringWalker(NodeWalker):
    def visit_Constant(self, node):
        return node.value


WALKER = StringWalker()
''', path="app/release/strings.py", existing=(("app/tree.py", '''class NodeWalker:
    def visit(self, node):
        method = "visit_" + node.__class__.__name__
        return getattr(self, method, self.generic_visit)(node)

    def generic_visit(self, node):
        return node
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a mixin named on the second line of a class header", NOT_FLAGGED, '''class KeyMixin:
    def import_field(self, field, row):
        return field.clean(row)
''', path="app/release/mixins.py", existing=(("app/release/resources.py", '''from import_export import resources

from app.release.mixins import KeyMixin


class ReleaseResource(
    KeyMixin, resources.ModelResource, metaclass=type
):
    pass
'''), ("app/release/import_export.py", "FORMATS = ('csv',)\n"), ("app/__init__.py", ""), ("app/release/__init__.py", ""))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: Python calls the hooks of an importer", NOT_FLAGGED, '''import sys


class Aliases:
    def find_spec(self, fullname, path=None, target=None):
        return None

    def create_module(self, spec):
        return None


sys.meta_path.append(Aliases())
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: the name of an importer hook in a class that imports nothing", FLAGGED, '''class Course:
    def create_module(self, title):  # <-
        return title.strip()


print(Course())
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: the data model of a view, its library calls the method", NOT_FLAGGED, '''from PyQt5.QtCore import QSortFilterProxyModel


class Levels(QSortFilterProxyModel):
    def filterAcceptsRow(self, row, parent):
        return row > 2


print(Levels())
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: the data model of a view through the module of the library", NOT_FLAGGED, '''from PySide6 import QtCore


class Levels(QtCore.QAbstractTableModel):
    def rowCount(self, parent):
        return 2


print(Levels())
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a model of a neural network, its library calls the method", NOT_FLAGGED, '''from tensorflow import keras


class Net(keras.Model):
    def train_step(self, batch):
        return {"loss": sum(batch)}


print(Net())
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: the output of the program goes through an object", NOT_FLAGGED, '''import sys


class Tee:
    def write(self, text):
        return len(text)

    def flush(self):
        return None

    def isatty(self):
        return False


sys.stdout = Tee()
'''),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a file a program writes", NOT_FLAGGED, "# Created by: The Resource Compiler for PyQt5. Do not edit.\n" + QUIET_FUNCTION,
         path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a folder of dependencies somebody else writes", NOT_FLAGGED, QUIET_FUNCTION, path="external_deps/shop/prices.py",
         existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a folder of tools is no such file", FLAGGED, DEAD_FUNCTION, path="tools/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: an archive whose modules import one another", NOT_FLAGGED, QUIET_FUNCTION, path="deprecated/prices.py",
         existing=(("deprecated/orders.py", "from deprecated import prices\n"), *SERVICE)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a function that warns its callers", NOT_FLAGGED, '''import warnings


def price_with_tax(price):
    warnings.warn("use total_of", DeprecationWarning, stacklevel=2)
    return price * 1.2
''', path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function", "receiver: a function that warns its users of the price", FLAGGED, '''import warnings


def price_with_tax(price):  # <-
    warnings.warn("a high price", UserWarning, stacklevel=2)
    return price * 1.2
''', path="app/prices.py", existing=SERVICE),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: a keyword of a Robot Framework suite", NOT_FLAGGED, QUIET_FUNCTION, path="app/prices.py",
         existing=(("suites/prices.robot", "*** Test Cases ***\nTotal\n    Price With Tax    10\n"), *SERVICE)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "strings: a Robot Framework suite that calls another keyword", FLAGGED, DEAD_FUNCTION, path="app/prices.py",
         existing=(("suites/prices.robot", "*** Test Cases ***\nTotal\n    Price Without Tax    10\n"),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a module in __all__ of an installed package", NOT_FLAGGED, QUIET_FUNCTION, path="shop/prices.py",
         existing=(("setup.py", "from setuptools import setup\n\nsetup(name='shop', packages=['shop'])\n"), ("shop/__init__.py", "from . import prices\n\n__all__ = ['prices']\n"))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a module its package only imports", FLAGGED, DEAD_FUNCTION, path="shop/prices.py",
         existing=(("setup.py", "from setuptools import setup\n\nsetup(name='shop', packages=['shop'])\n"), ("shop/__init__.py", "from . import prices\n"))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a mixin that another file puts next to a library class", NOT_FLAGGED, '''class LevelFieldMixin:
    def label_from_instance(self, item):
        return "-" * item.level + item.name
''', path="app/release/mixins.py", existing=(("app/release/forms.py", '''from django.forms import ModelChoiceField

from app.release.mixins import LevelFieldMixin


class LevelField(LevelFieldMixin, ModelChoiceField):
    empty_label = None
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a base of the project over a library class", NOT_FLAGGED, '''from app.versions.base import AutoVersioning


class ReleaseVersioning(AutoVersioning):
    def determine_version(self, request, *args, **kwargs):
        return "v2"
''', path="app/versions/release.py", existing=(("app/versions/base.py", '''from rest_framework.versioning import URLPathVersioning


class AutoVersioning(URLPathVersioning):
    default_version = "v1"
'''), ("app/versions/views.py", "from app.versions.release import ReleaseVersioning\n\nVERSIONING = ReleaseVersioning\n"))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: only the name of the model stands next to a library class", FLAGGED, '''class Release:
    def dashboard_url(self):  # <-
        return "/releases/"
''', path="app/release/models.py", existing=(("app/release/admin.py", '''from django.contrib.admin import ModelAdmin

from app.release.models import Release


class ReleaseAdmin(ModelAdmin[Release]):
    list_display = ("name",)
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a mixin of the user model of the project", FLAGGED, '''class TokenMixin:
    def renew_token(self):  # <-
        self.token = self.next_token()
''', path="accounts/token.py", existing=(("accounts/__init__.py", ""),
                                          ("accounts/models.py", '''from django.contrib.auth.models import AbstractUser

from .token import TokenMixin


class User(TokenMixin, AbstractUser):
    token = None
'''))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a base of the project named by a relative import", FLAGGED, '''from ..core.models import WithMetadata


class Order(WithMetadata):
    def is_captured(self):  # <-
        return self.charged == self.total


ORDER = Order()
''', path="shop/order/models.py", existing=(("shop/__init__.py", ""), ("shop/order/__init__.py", ""), ("shop/core/__init__.py", ""),
                                            ("shop/core/models.py", "class WithMetadata:\n    metadata = None\n"))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: another app inherits from the class below a source folder that is a package too", FLAGGED, '''class Ticket:
    def hand_over(self, user):  # <-
        self.owner = user
''', path="apps/tickets/models.py", existing=(("apps/__init__.py", ""), ("apps/tickets/__init__.py", ""), ("apps/audits/__init__.py", ""),
                                              ("apps/audits/models.py", '''from tickets.models import Ticket


class TicketAudit(Ticket):
    kind = "audit"
'''))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "naming: a method of a package of the repository that PyPI lists", NOT_FLAGGED, '''class Client:
    def wait_until_started(self):
        return self.status == "started"
''', path="appkit/appkit/client.py", existing=(("appkit/setup.py", '''from setuptools import setup

setup(
    name="appkit",
    classifiers=["Programming Language :: Python :: 3"],
)
'''), ("appkit/appkit/__init__.py", "from appkit.client import Client\n\nCLIENT = Client()\n"))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "naming: a method of an app folder with a pyproject.toml of its own", FLAGGED, '''class Client:
    def wait_until_started(self):  # <-
        return self.status == "started"
''', path="workers/shared/client.py", existing=(("workers/pyproject.toml", '''[project]
name = "app-workers"
version = "1.0.0"
'''), ("workers/shared/__init__.py", "from shared.client import Client\n\nCLIENT = Client()\n"))),
    Form("UNUSED_NEW_CODE/unused-method-hint", "naming: a method of a helper in a testing folder", NOT_FLAGGED, '''class ImageGenerator:
    def generate(self):
        return self.canvas

    def draw_rectangle(self, left, top):
        self.canvas.append((left, top))
''', path="app/testing/image_generator.py", existing=(("app/testing/samples.py", '''from app.testing.image_generator import ImageGenerator

IMAGE = ImageGenerator().generate()
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "naming: the same method in a folder of the app", FLAGGED, '''class ImageGenerator:
    def generate(self):
        return self.canvas

    def draw_rectangle(self, left, top):  # <-
        self.canvas.append((left, top))
''', path="app/images/image_generator.py", existing=(("app/images/samples.py", '''from app.images.image_generator import ImageGenerator

IMAGE = ImageGenerator().generate()
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a method of an XML-RPC class with _dispatch", NOT_FLAGGED, '''class RemoteInterface:
    def _dispatch(self, method, params):
        return getattr(self, method)(*params)

    def copy_network_interface(self, name):
        return name
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "iteration: a file-like protocol method of a used class", NOT_FLAGGED, '''class OvaReader:
    def read(self, size):
        return b""

    def seekable(self):
        return False


upload(OvaReader())
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "arguments: a file-like method of a class nothing creates", FLAGGED, '''class StringBuffer:
    def read(self, size):
        return b""

    def readline(self, end=b"\\n"):  # <-
        return self.read(1)
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "async: an async method nothing awaits", FLAGGED, '''class Release:
    async def fetch_notes(self):  # <-
        return ""


RELEASE = Release()
'''),
    Form("UNUSED_NEW_CODE/unused-task", "naming: a task nothing delays", FLAGGED, '''from celery import shared_task


@shared_task
def cleanup_exports():  # <-
    return 0
''', path="app/tasks.py"),
    Form("UNUSED_NEW_CODE/unused-task", "naming: debug_task of the Celery setup prints its request", NOT_FLAGGED, '''from app.celery import app


@app.task(bind=True, ignore_result=True)
def debug_task(self):
    """Shows that a worker runs."""
    print(f"Request: {self.request!r}")
''', path="app/tasks.py"),
    Form("UNUSED_NEW_CODE/unused-task", "arguments: the decorator is the schedule", NOT_FLAGGED, '''from huey import crontab
from huey.contrib.djhuey import periodic_task


@periodic_task(crontab(minute="*/10"))
def expire_bookings():
    return 0
''', path="app/tasks.py"),
    Form("UNUSED_NEW_CODE/unused-task", "arguments: an interval of APScheduler", NOT_FLAGGED, '''from app.extensions import scheduler


@scheduler.task("interval", id="confirm", seconds=15)
def confirm_withdrawals():
    return 0
''', path="app/jobs.py"),
    Form("UNUSED_NEW_CODE/unused-task", "naming: a task that is still to be written", NOT_FLAGGED, '''from celery import shared_task


@shared_task
def cleanup_exports():
    raise NotImplementedError("exports come with the next step")
''', path="app/tasks.py"),
    Form("UNUSED_NEW_CODE/unused-task", "strings: a TODO in a finished task", FLAGGED, '''from celery import shared_task

from app.models import Export


@shared_task
def cleanup_exports():  # <-
    # TODO: make it faster
    Export.objects.filter(is_old=True).delete()
''', path="app/tasks.py"),
    Form("UNUSED_NEW_CODE/unused-task", "wrapping: the printed value is the work", FLAGGED, '''import logging

from celery import shared_task

from app.exports import refresh_exports

logger = logging.getLogger(__name__)


@shared_task
def refresh():  # <-
    logger.info(refresh_exports())
''', path="app/tasks.py"),
    Form("UNUSED_NEW_CODE/unused-task", "binding: @task of invoke makes a command", NOT_FLAGGED, '''from invoke import task


@task
def init_db(c):
    c.run("createdb shop")
''', path="tasks.py"),
    Form("UNUSED_NEW_CODE/unused-task", "arguments: a task with an explicit name= (scheduled by name)", NOT_FLAGGED, '''from celery import shared_task


@shared_task(name="app.cleanup")
def cleanup_exports():
    return 0
''', path="app/tasks.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a subclass of a plain base of the same module", FLAGGED, '''class Action:
    action = "run"


class WorkflowLaunch(Action):  # <-
    action = "launch"


ACTION = Action()
'''),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a base with a registry metaclass registers the subclass", NOT_FLAGGED, '''class RegistryMeta(type):
    registry = {}

    def __new__(mcs, name, bases, attrs):
        cls = super().__new__(mcs, name, bases, attrs)
        mcs.registry[attrs.get("action")] = cls
        return cls


class CustomAction(metaclass=RegistryMeta):
    action = None


class Launchable:
    resource = "jobs"


class WorkflowLaunch(Launchable, CustomAction):
    action = "launch"


def action_for(key):
    return RegistryMeta.registry[key]
'''),
    Form("UNUSED_NEW_CODE/unused-class-hint", "wrapping: a base with __init_subclass__ registers the subclass", NOT_FLAGGED, '''class Plugin:
    plugins = []

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        Plugin.plugins.append(cls)


class CsvPlugin(Plugin):
    kind = "csv"


PLUGINS = Plugin.plugins
'''),
    Form("UNUSED_NEW_CODE/unused-class-hint", "receiver: a subclass another module collects with isclass and issubclass", NOT_FLAGGED, '''from app.functions.base import DBFunction


class CurrentDate(DBFunction):
    id = "current_date"
''', path="app/functions/dates.py", existing=(("app/functions/base.py", '''class DBFunction:
    id = None
'''), ("app/functions/known.py", '''import inspect

from app.functions import base, dates
from app.functions.base import DBFunction


def _is_function(member):
    return inspect.isclass(member) and issubclass(member, DBFunction)


KNOWN = [member for module in (base, dates) for _, member in inspect.getmembers(module, _is_function)]
'''))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "naming: a class name suffix the package loader tests with endswith", NOT_FLAGGED, '''class NotificationsModel:
    def get_list(self):
        return []
''', path="app/model/notifications.py", existing=(("app/model/loader.py", '''import importlib
import inspect


def model_instances(module_names):
    found = []
    for module_name in module_names:
        module = importlib.import_module(module_name)
        for name, member in inspect.getmembers(module, inspect.isclass):
            if name.endswith('Model'):
                found.append(member())
    return found
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a hook of a library base whose name the project also uses", NOT_FLAGGED, '''from django.contrib.syndication.views import Feed


class RssFeed(Feed):
    def item_pubdate(self, item):
        return item.published_date


FEED = RssFeed()
''', path="app/views/rss_feed.py", existing=(("app/views/feed.py", '''class Feed:
    template = "feed.html"
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "receiver: a class with a library base nobody uses (only its methods are hooks)", FLAGGED, '''from django.db.models import Func


class TaskCorrelatedExpression(Func):  # <-
    template = "%(expressions)s"
''', path="app/expressions.py", existing=(("app/other.py", "class Func:\n    pass\n"),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "naming: a Django middleware hook", NOT_FLAGGED, '''class SecretMiddleware:
    def process_request(self, request):
        return None


MIDDLEWARE = SecretMiddleware()
'''),
    Form("UNUSED_NEW_CODE/unused-method-hint", "strings: a name prefix a base class of another module builds", NOT_FLAGGED, '''from app.mergers import Merger


class StringMerger(Merger):
    def _on_unicode(self, value, merge_with):
        return value + merge_with


MERGER = StringMerger()
''', path="app/m_str.py", existing=(("app/mergers.py", '''class Merger:
    def merge(self, source, merge_with):
        method_name = "_on_%s" % type(source).__name__.lower()
        if hasattr(self, method_name):
            return getattr(self, method_name)(source, merge_with)
        return source
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "strings: a prefix built in another module without a lookup", FLAGGED, '''class StringMerger:
    def _on_unicode(self, value, merge_with):  # <-
        return value + merge_with


MERGER = StringMerger()
''', path="app/m_str.py", existing=(("app/labels.py", '''def label(kind):
    return "_on_%s" % kind
'''),)),
    Form("UNUSED_NEW_CODE/unused-script-export", "naming: an exported component nothing imports", FLAGGED, '''export function CreateApiForm(props) {  // <-
  return props.children;
}
''', path="src/forms/ApiForm.tsx"),
    Form("UNUSED_NEW_CODE/unused-script-export", "naming: the seventh of a row of functions of one form", FLAGGED,
         "".join("export const %s_KEY = (slug) => `%s_${slug}`;%s\n" % (name, name, "  // <-" if name == "BILLS" else "") for name in ("ROOMS", "USERS", "LISTS", "TEAMS", "PLANS", "NOTES", "BILLS")),
         path="src/keys.ts", existing=(("src/main.ts", "import { ROOMS_KEY, USERS_KEY, LISTS_KEY, TEAMS_KEY, PLANS_KEY, NOTES_KEY } from './keys';\n"
                                                      "console.log(ROOMS_KEY(1), USERS_KEY(1), LISTS_KEY(1), TEAMS_KEY(1), PLANS_KEY(1), NOTES_KEY(1));\n"),)),
    Form("UNUSED_NEW_CODE/unused-script-export", "receiver: a folder of code put away on purpose", NOT_FLAGGED, 'export function CreateApiForm(props) {\n  return props.children;\n}\n',
         path="examples/retired/ApiForm.tsx"),
    Form("UNUSED_NEW_CODE/unused-function-hint", "receiver: a folder of retired code nothing imports", NOT_FLAGGED, QUIET_FUNCTION, path="app/retired/prices.py", existing=SERVICE_ALONE),
    Form("UNUSED_NEW_CODE/unused-script-export", "strings: a zero byte in the file, git takes it for a binary one", NOT_FLAGGED, '''const MARK = "\0";

export function fillValues(text, values) {
  return text.split(MARK).map((part, place) => part + (values[place] || "")).join("");
}

export default function render(text, values) {
  return "<b>" + fillValues(text, values) + "</b>";
}
''', path="src/render.js"),
    Form("UNUSED_NEW_CODE/unused-script-export", "wrapping: a JSDoc @deprecated right above the export", NOT_FLAGGED, '''/** @deprecated Use the useLocation hook instead. */
export function isFormRestHookRoute(uid) {
  return window.location.pathname === "/forms/" + uid;
}
''', path="src/router/routerUtils.ts"),
    Form("UNUSED_NEW_CODE/unused-script-export", "receiver: a TypeORM migration class the data source loads by pattern", NOT_FLAGGED, '''import { MigrationInterface, QueryRunner } from "typeorm";

export class AddStatusToAgentMessage1775001600000 implements MigrationInterface {
  public async up(queryRunner: QueryRunner): Promise<void> {
    await queryRunner.query("ALTER TABLE agent ADD status text");
  }
}
''', path="src/database/migrations/1775001600000-add-status.ts"),
    Form("UNUSED_NEW_CODE/unused-script-export-hint", "receiver: a part of a component set copied as a whole", FLAGGED, 'export function MenuShortcut(props) {  // <-\n  return props.children;\n}\n',
         path="src/components/ui/menu.tsx", existing=(("components.json", '{"aliases": {"components": "@/components", "ui": "@/components/ui"}}\n'),
                                                      ("tsconfig.json", '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}\n'))),
    Form("UNUSED_NEW_CODE/unused-script-export-hint", "receiver: a component beside the component set", NOT_FLAGGED, 'export function MenuShortcut(props) {\n  return props.children;\n}\n',
         path="src/components/orders/menu.tsx", existing=(("components.json", '{"aliases": {"components": "@/components", "ui": "@/components/ui"}}\n'),
                                                          ("tsconfig.json", '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}\n'))),
    Form("UNUSED_NEW_CODE/unused-script-export-hint", "naming: the other half of a function in use", FLAGGED, """const hooks = new Set();

export function registerHook(hook) {
  hooks.add(hook);
}

export function unregisterHook(hook) {  // <-
  hooks.delete(hook);
}
""", path="src/lib/hooks.ts", existing=(("src/main.ts", 'import { registerHook } from "./lib/hooks";\n\nregisterHook(console.log);\n'),)),
    Form("UNUSED_NEW_CODE/unused-script-export-hint", "comments: the author says that it is kept", FLAGGED, """/** Splits the ledger. Kept for backwards compatibility. */
export function parseLedger(text) {  // <-
  return text.split("\\n");
}
""", path="src/lib/ledger.ts"),
    Form("UNUSED_NEW_CODE/unused-script-export-hint", "comments: the comment only describes the work", NOT_FLAGGED, """/** Splits the ledger into its rows. */
export function parseLedger(text) {
  return text.split("\\n");
}
""", path="src/lib/ledger.ts"),
    Form("UNUSED_NEW_CODE/unused-namesake", "binding: the other module calls its own function of the name", FLAGGED, DEAD_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "def price_with_tax(price):\n    return price\n\n\ndef bill(price):\n    return price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake", "binding: the import leads to this module", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "def price_with_tax(price):\n    return price\n\n\ndef bill(price):\n    return price_with_tax(price)\n"),
          ("app/shop.py", "from app.prices import price_with_tax\n\n\ndef sell(price):\n    return price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake", "binding: the module is asked under a name", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "from app import prices as current\n\n\ndef price_with_tax(price):\n    return price\n\n\ndef bill(price):\n    return current.price_with_tax(price_with_tax(price))\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake", "binding: everything of the module is imported", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "def price_with_tax(price):\n    return price\n"), ("app/shop.py", "from app.prices import *\n\n\ndef sell(price):\n    return price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake", "naming: many define it and nobody reads it, a convention", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "def price_with_tax(price):\n    return price\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake", "naming: a step of a migration", NOT_FLAGGED, QUIET_FUNCTION, "app/alembic/prices.py",
         (*SERVICE, ("app/bills.py", "def price_with_tax(price):\n    return price\n\n\ndef bill(price):\n    return price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake-hint", "receiver: no module imports its module", FLAGGED, DEAD_FUNCTION, "app/prices.py",
         (*SERVICE_ALONE, ("app/bills.py", "def price_with_tax(price):\n    return price\n\n\ndef bill(price):\n    return price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake-hint", "comments: the module says that it only holds a place", NOT_FLAGGED, '"""Placeholder functions until the tax service is there."""\n\n\n' + QUIET_FUNCTION, "app/prices.py",
         (*SERVICE_ALONE, ("app/bills.py", "def price_with_tax(price):\n    return price\n\n\ndef bill(price):\n    return price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake-hint", "comments: the module says what it does", FLAGGED, '"""Prices of the shop."""\n\n\n' + DEAD_FUNCTION, "app/prices.py",
         (*SERVICE_ALONE, ("app/bills.py", "def price_with_tax(price):\n    return price\n\n\ndef bill(price):\n    return price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake-hint", "receiver: the module offers it in __all__", NOT_FLAGGED, "__all__ = [\n    \"price_with_tax\",\n]\n\n\n" + QUIET_FUNCTION, "app/prices.py",
         (*SERVICE_ALONE, ("app/bills.py", "def price_with_tax(price):\n    return price\n\n\ndef bill(price):\n    return price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: the package imports it and nobody takes it", FLAGGED, DEAD_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/__init__.py", "from app.prices import price_with_tax\n\n__all__ = [\"price_with_tax\"]\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: a comment speaks of it", FLAGGED, DEAD_FUNCTION, "app/prices.py", (*SERVICE, ("app/bills.py", "# price_with_tax() was called here\nRATE = 1\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: the package only lists it in __all__", FLAGGED, DEAD_FUNCTION, "app/prices.py", (*SERVICE, ("app/__init__.py", "__all__ = [\"price_with_tax\"]\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: a comment and a plan speak of it", FLAGGED, DEAD_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "# price_with_tax() was called here\nRATE = 1\n"), ("plan.md", "- `price_with_tax`, `RATE`\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: the call is commented out", FLAGGED, DEAD_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "def bill(price):\n    # return price_with_tax(price)\n    return price\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: the call is commented out, another one is not", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "from app import prices\n\n\ndef bill(price):\n    # return prices.price_with_tax(price)\n    return prices.price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: the importer hands it on", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "from app.prices import price_with_tax\n\nSTEPS = [price_with_tax]\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: imported under another name", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "from app.prices import price_with_tax as taxed\n\n\ndef bill(price):\n    return taxed(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "strings: a text names it", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py", (*SERVICE, ("app/bills.py", "RUN = \"app.prices.price_with_tax\"\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "receiver: no module imports its module", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py", (*SERVICE_ALONE, ("app/bills.py", "# price_with_tax() was called here\nRATE = 1\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake", "binding: an import replaces the definition of the other module", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/api.py", "def price_with_tax(price):\n    return price\n\n\ntry:\n    from app.prices import price_with_tax\nexcept ImportError:\n    pass\n"), ("app/shop.py", "from app.api import price_with_tax\n\n\ndef sell(price):\n    return price_with_tax(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake", "binding: a module between them imports everything", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/api.py", "from app.prices import *\n"), ("app/shop.py", "from app.api import price_with_tax\n\n\ndef sell(price):\n    return price_with_tax(price)\n"), ("old/app/api.py", "def price_with_tax(price):\n    return price\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake", "binding: a module between them hands it on", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/api.py", "from prices import price_with_tax\n"), ("app/shop.py", "from app.api import price_with_tax\n\n\ndef sell(price):\n    return price_with_tax(price)\n"), ("old/app/api.py", "def price_with_tax(price):\n    return price\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake", "naming: a handler a cloud calls by the path of its file", NOT_FLAGGED, QUIET_FUNCTION.replace("price_with_tax", "lambda_handler"), "app/prices.py",
         (*SERVICE, ("app/bills.py", "def lambda_handler(price):\n    return price\n\n\ndef bill(price):\n    return lambda_handler(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "strings: a comment gives the type", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "from app.prices import price_with_tax\n\nSTEPS = []  # type: list[price_with_tax]\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "receiver: the package is asked for all its functions", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/__init__.py", "from app.prices import price_with_tax\n"), ("steps.py", "import inspect\n\nimport app\n\nSTEPS = inspect.getmembers(app, inspect.isfunction)\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "receiver: the importer is asked for a name", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/bills.py", "from app.prices import price_with_tax\n\n\ndef run(kind, price):\n    return globals()[kind](price)\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "receiver: a server reads the names of the importer", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("gunicorn.conf.py", "from app.prices import price_with_tax\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "receiver: the importer is loaded by its path", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/desk.py", "from app.prices import price_with_tax\n\nRATE = 1\n"), ("web/run.py", "import importlib\n\n\ndef run(kind, price):\n    return getattr(importlib.import_module(\"app.desk\"), kind)(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "receiver: the path of the importer is put together", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/desk.py", "from app.prices import price_with_tax\n\nRATE = 1\n"), ("app/run.py", "import importlib\n\n\ndef run(part, kind, price):\n    steps = importlib.import_module(f\"app.{part}\")\n    return getattr(steps, kind)(price)\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: the import stands in a class, its heir calls it", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/desk.py", "class Desk:\n    from app.prices import price_with_tax\n"), ("app/shop.py", "from app.desk import Desk\n\n\nclass Shop(Desk):\n    def sell(self):\n        return self.price_with_tax()\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "receiver: a command line is made of all names of the importer", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/cli.py", "import fire\n\nfrom app.prices import price_with_tax\n\nif __name__ == \"__main__\":\n    fire.Fire()\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "binding: a star takes it from the importer", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/desk.py", "from app.prices import price_with_tax\n\nRATE = 1\n"), ("app/tools.py", "from app.desk import *\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "receiver: a file of imports only is there for its reader", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("features/environment.py", "from app.prices import price_with_tax\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "strings: an example that is run as a test", NOT_FLAGGED, QUIET_FUNCTION, "app/prices.py",
         (*SERVICE, ("app/desk.py", "def desk():\n    \"\"\"\n    >>> price_with_tax(1)\n    2\n    \"\"\"\n    return 1\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "naming: a framework calls it by its fixed name in each module of the folder", NOT_FLAGGED, QUIET_FUNCTION.replace("price_with_tax", "create_pipeline"), "app/pipelines/pay/pipeline.py",
         (*SERVICE, ("app/pipelines/pay/__init__.py", "from .pipeline import create_pipeline\n"), ("app/shop.py", "from app.pipelines.pay import pipeline\n\nRATE = pipeline.RATE\n"), ("app/registry.py", "from kedro.framework.project import find_pipelines\n\nALL = find_pipelines()\n"))),
    Form("UNUSED_NEW_CODE/unused-only-imported", "naming: the same name, no framework looks for it", FLAGGED, DEAD_FUNCTION.replace("price_with_tax", "create_pipeline"), "app/pipelines/pay/pipeline.py",
         (*SERVICE, ("app/pipelines/pay/__init__.py", "from .pipeline import create_pipeline\n"), ("app/shop.py", "from app.pipelines.pay import pipeline\n\nRATE = pipeline.RATE\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake-hint", "naming: the plugin of the guide calls it", NOT_FLAGGED, QUIET_FUNCTION.replace("price_with_tax", "define_env"), "guide/macros/tools.py",
         (*SERVICE_ALONE, ("app/bills.py", "def define_env(price):\n    return price\n\n\ndef bill(price):\n    return define_env(price)\n"), ("mkdocs.yml", "site_name: Shop\nplugins:\n  - search\n  - macros:\n      module_name: guide/macros/tools\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake-hint", "naming: a table built by the tool that runs the folder", NOT_FLAGGED, QUIET_FUNCTION.replace("price_with_tax", "model"), "warehouse/models/daily.py",
         (*SERVICE_ALONE, ("app/bills.py", "def model(price):\n    return price\n\n\ndef bill(price):\n    return model(price)\n"), ("warehouse/dbt_project.yml", "name: shop\nversion: 1.0.0\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake-hint", "naming: the menu of the guide has a page of the name, the plugin is not used", FLAGGED, DEAD_FUNCTION.replace("price_with_tax", "define_env"), "guide/macros/tools.py",
         (*SERVICE_ALONE, ("app/bills.py", "def define_env(price):\n    return price\n\n\ndef bill(price):\n    return define_env(price)\n"), ("mkdocs.yml", "site_name: Shop\nnav:\n  - macros: guide.md\n"))),
    Form("UNUSED_NEW_CODE/unused-namesake-hint", "naming: the folder is not one the tool runs", FLAGGED, DEAD_FUNCTION.replace("price_with_tax", "model"), "app/models/daily.py",
         (*SERVICE_ALONE, ("app/bills.py", "def model(price):\n    return price\n\n\ndef bill(price):\n    return model(price)\n"), ("warehouse/dbt_project.yml", "name: shop\nversion: 1.0.0\n"))),
    Form("UNUSED_NEW_CODE/unused-default-export", "binding: every import takes the name", FLAGGED, 'export function formatPrice(value) {\n  return value.toFixed(2);\n}\n\nexport default formatPrice;  // <-\n',
         path="src/lib/price.ts", existing=(("src/main.ts", 'import { formatPrice } from "./lib/price";\n\nconsole.log(formatPrice(2));\n'),)),
    Form("UNUSED_NEW_CODE/unused-default-export", "naming: every module of the folder does it", NOT_FLAGGED, "export function formatPrice(value) {\n  return value.toFixed(2);\n}\n\nexport default formatPrice;\n",
         path="src/lib/price.ts", existing=(("src/main.ts", 'import { formatPrice } from "./lib/price";\n\nconsole.log(formatPrice(2));\n'),
                                            ("src/lib/one.ts", "export const one = 1;\nexport default one;\n"),
                                            ("src/lib/two.ts", "export const two = 2;\nexport default two;\n"))),
    Form("UNUSED_NEW_CODE/unused-default-export", "binding: one import takes the default", NOT_FLAGGED, 'export function formatPrice(value) {\n  return value.toFixed(2);\n}\n\nexport default formatPrice;\n',
         path="src/lib/price.ts", existing=(("src/main.ts", 'import price from "./lib/price";\n\nconsole.log(price(2));\n'),)),
    Form("UNUSED_NEW_CODE/unused-default-export", "binding: the module is loaded when it is needed", NOT_FLAGGED, 'export function formatPrice(value) {\n  return value.toFixed(2);\n}\n\nexport default formatPrice;\n',
         path="src/lib/price.ts", existing=(("src/main.ts", 'import("./lib/price").then((price) => price.default(2));\n'),)),
    Form("UNUSED_NEW_CODE/unused-script-catalogue", "naming: eleven exports of a module, one finding", FLAGGED, "export function Icon0() {  // <-\n  return 0;\n}\n"
         + "".join("export function Icon%d() {\n  return %d;\n}\n" % (number, number) for number in range(1, 11)), path="src/icons.ts"),
    Form("UNUSED_NEW_CODE/unused-script-catalogue", "naming: eleven of thirty exports, less than half", NOT_FLAGGED,
         "".join("export function Icon%d() {\n  return %d;\n}\n" % (number, number) for number in range(30)), path="src/icons.ts",
         existing=(("src/main.ts", "import { %s } from './icons';\n\nconsole.log(%s);\n" % ((", ".join("Icon%d" % number for number in range(11, 30)),) * 2)),)),
    Form("UNUSED_NEW_CODE/unused-script-catalogue", "strings: a folder read with import.meta.glob", NOT_FLAGGED,
         "".join("export function Icon%d() {\n  return %d;\n}\n" % (number, number) for number in range(11)), path="src/icons/all.ts",
         existing=(("src/main.ts", "console.log(import.meta.glob('./icons/*.ts'));\n"),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "receiver: a method of an object of functions, another one is called", FLAGGED, ROOMS_API, path="src/rooms.ts",
         existing=(("src/main.ts", LISTS_ROOMS),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "async: a method of a class, another one is called", FLAGGED, ROOMS_CLIENT, path="src/rooms.ts",
         existing=(("src/main.ts", MAKES_A_CLIENT),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "receiver: the class extends one of a library", NOT_FLAGGED, ROOMS_CLIENT.replace("  // <-", "").replace("RoomsClient {", "RoomsClient extends Resource {"),
         path="src/rooms.ts", existing=(("src/main.ts", MAKES_A_CLIENT),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "receiver: the object is given to a function", NOT_FLAGGED, ROOMS_API.replace("  // <-", ""), path="src/rooms.ts",
         existing=(("src/main.ts", LISTS_ROOMS + "expose(roomsApi);\n"),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "receiver: the object is spread into another one", NOT_FLAGGED, ROOMS_API.replace("  // <-", ""), path="src/rooms.ts",
         existing=(("src/main.ts", LISTS_ROOMS + "window.api = { ...roomsApi };\n"),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "strings: a method is chosen by a value of the run", NOT_FLAGGED, ROOMS_API.replace("  // <-", ""), path="src/rooms.ts",
         existing=(("src/main.ts", LISTS_ROOMS + "roomsApi[location.hash.slice(1)]();\n"),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "strings: a text of the project has the name", NOT_FLAGGED, ROOMS_CLIENT.replace("  // <-", ""), path="src/rooms.ts",
         existing=(("src/main.ts", MAKES_A_CLIENT), ("src/menu.json", '{"action": "closeAll"}\n'))),
    Form("UNUSED_NEW_CODE/unused-script-member", "binding: a package other programs install", NOT_FLAGGED, ROOMS_CLIENT.replace("  // <-", ""), path="src/rooms.ts",
         existing=(("src/main.ts", MAKES_A_CLIENT), ("package.json", '{"name": "rooms", "main": "src/main.ts", "files": ["src"]}\n'))),
    Form("UNUSED_NEW_CODE/unused-script-member", "naming: the other half is called", NOT_FLAGGED, ROOMS_CLIENT.replace("  // <-", "").replace("list", "subscribe").replace("closeAll", "unsubscribe"),
         path="src/rooms.ts", existing=(("src/main.ts", MAKES_A_CLIENT.replace("list", "subscribe")),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "naming: register is called, remove is not", NOT_FLAGGED, ROOMS_CLIENT.replace("  // <-", "").replace("list", "registerRoom").replace("closeAll", "removeRoom"),
         path="src/rooms.ts", existing=(("src/main.ts", MAKES_A_CLIENT.replace("list", "registerRoom")),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "receiver: nobody takes the object at all", NOT_FLAGGED, ROOMS_API.replace("  // <-", ""), path="src/rooms.ts",
         existing=(("src/main.ts", "const users = { list: () => [] };\nconsole.log(users.list());\n"),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "comments: the head says where the code comes from", NOT_FLAGGED, "// Modified according to https://github.com/jane/rooms\n" + ROOMS_CLIENT.replace("  // <-", ""),
         path="src/rooms.ts", existing=(("src/main.ts", MAKES_A_CLIENT),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "comments: a file with the licence of its author among files without one", NOT_FLAGGED,
         "/*\n * Licensed under the Apache License, Version 2.0\n */\n" + ROOMS_CLIENT.replace("  // <-", ""), path="src/rooms.ts",
         existing=(("src/main.ts", MAKES_A_CLIENT), *(("src/part%d.ts" % number, "export const part = %d;\n" % number) for number in range(4)))),
    Form("UNUSED_NEW_CODE/unused-script-member", "naming: listeners are added, nothing tells them yet", NOT_FLAGGED,
         ROOMS_CLIENT.replace("  // <-", "").replace("list", "onRoomClosed").replace("closeAll", "roomClosed"),
         path="src/rooms.ts", existing=(("src/main.ts", MAKES_A_CLIENT.replace("list", "onRoomClosed")),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "js: a bundle a build has made", NOT_FLAGGED,
         "var __defProp = Object.defineProperty;\n" + ROOMS_CLIENT.replace("  // <-", ""), path="src/rooms.ts", existing=(("src/main.ts", MAKES_A_CLIENT),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "naming: a client has every HTTP method", NOT_FLAGGED,
         "export const http = {\n  get: (url) => fetch(url),\n  post: (url) => fetch(url, { method: 'POST' }),\n  put: (url) => fetch(url, { method: 'PUT' }),\n};\n",
         path="src/http.ts", existing=(("src/main.ts", "import { http } from './http';\n\nhttp.get('/rooms');\nhttp.post('/rooms');\n"),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "wrapping: a frozen object", FLAGGED, ROOMS_API.replace("= {", "= Object.freeze({").replace("\n};", "\n});"), path="src/rooms.ts",
         existing=(("src/main.ts", LISTS_ROOMS),)),
    Form("UNUSED_NEW_CODE/unused-script-member", "wrapping: a function only the export default of its module lists", FLAGGED,
         "function list() {\n  return fetch('/rooms');\n}\n\nfunction closeAll(ids) {  // <-\n  return fetch('/rooms/close', { body: ids });\n}\n\nexport default { list, closeAll };\n",
         path="src/rooms.ts", existing=(("src/main.ts", LISTS_ROOMS.replace("{ roomsApi }", "roomsApi")),)),
    Form("UNUSED_NEW_CODE/unused-script-module", "naming: another module of the project has the same name", FLAGGED, "export function pickRow(rows) {  // <-\n  return rows[0];\n}\n",
         path="src/lib/pick.ts", existing=(("src/lib/rows.ts", "export function pickRow(rows) {\n  return rows[1];\n}\n"),
                                           ("src/lib/size.ts", "export function sizeOf(rows) {\n  return rows.length;\n}\n"),
                                           ("src/main.ts", 'import { pickRow } from "./lib/rows";\nimport "./lib/size";\n\nconsole.log(pickRow([]));\n'))),
    Form("UNUSED_NEW_CODE/unused-script-module", "naming: nobody imports any file of the folder", NOT_FLAGGED, "export function pickRow(rows) {\n  return rows[0];\n}\n",
         path="src/theme/pick.ts", existing=(("src/rows.ts", "export function pickRow(rows) {\n  return rows[1];\n}\n"),
                                             ("src/main.ts", 'import { pickRow } from "./rows";\n\nconsole.log(pickRow([]));\n'))),
    Form("UNUSED_NEW_CODE/unused-script-module", "naming: Button.web.ts is imported as ./Button", NOT_FLAGGED, "export function pickRow(rows) {\n  return rows[0];\n}\n",
         path="src/lib/pick.web.ts", existing=(("src/lib/rows.ts", "export function pickRow(rows) {\n  return rows[1];\n}\n"),
                                               ("src/lib/size.ts", "export function sizeOf(rows) {\n  return rows.length;\n}\n"),
                                               ("src/main.ts", 'import { pickRow } from "./lib/rows";\nimport { sizeOf } from "./lib/size";\n\nconsole.log(pickRow([]), sizeOf([]));\n'))),
    Form("UNUSED_NEW_CODE/unused-script-module", "naming: a page calls the name and imports nothing, a tool does", NOT_FLAGGED, "export function pickRow(rows) {\n  return rows[0];\n}\n",
         path="src/lib/pick.ts", existing=(("src/lib/rows.ts", "export function pickRow(rows) {\n  return rows[1];\n}\n"),
                                           ("src/lib/size.ts", "export function sizeOf(rows) {\n  return rows.length;\n}\n"),
                                           ("src/main.ts", 'import { pickRow } from "./lib/rows";\nimport { sizeOf } from "./lib/size";\n\nconsole.log(pickRow([]), sizeOf([]));\n'),
                                           ("src/Page.vue", "<script setup>\nconst row = pickRow([]);\n</script>\n"))),
    Form("UNUSED_NEW_CODE/unused-script-module", "naming: a page has a method of the same name", FLAGGED, "export function pickRow(rows) {  // <-\n  return rows[0];\n}\n",
         path="src/lib/pick.ts", existing=(("src/lib/rows.ts", "export function pickRow(rows) {\n  return rows[1];\n}\n"),
                                           ("src/lib/size.ts", "export function sizeOf(rows) {\n  return rows.length;\n}\n"),
                                           ("src/main.ts", 'import { pickRow } from "./lib/rows";\nimport { sizeOf } from "./lib/size";\n\nconsole.log(pickRow([]), sizeOf([]));\n'),
                                           ("src/page.js", "export const page = {\n  pickRow() {\n    return 1;\n  },\n};\n// pickRow([])\n"),
                                           ("src/deps.ts", "export interface Deps {\n  pickRow(rows: number[]): number;\n}\n"))),
    Form("UNUSED_NEW_CODE/unused-script-module", "strings: a library loads the folder by the glob of its option", NOT_FLAGGED, "export class Row {\n  id = 1;\n}\n",
         path="src/tables/row.ts", existing=(("src/tables/size.ts", "export class Size {\n  id = 1;\n}\n"),
                                             ("src/main.ts", 'import { Size } from "./tables/size";\n\nstart({ tables: [resolve(process.cwd(), "src/tables/*.ts")], first: Size });\n'))),
    Form("UNUSED_NEW_CODE/unused-script-module", "strings: a worker started by its path", NOT_FLAGGED, "export function pickRow(rows) {\n  return rows[0];\n}\n",
         path="src/lib/pick.ts", existing=(("src/lib/rows.ts", "export function pickRow(rows) {\n  return rows[1];\n}\n"),
                                           ("src/lib/size.ts", "export function sizeOf(rows) {\n  return rows.length;\n}\n"),
                                           ("src/main.ts", 'import { pickRow } from "./lib/rows";\nimport "./lib/size";\n\nnew Worker(new URL("./lib/pick.ts", import.meta.url)).postMessage(pickRow([]));\n'))),
    Form("UNUSED_NEW_CODE/unused-script-export", "strings: a sample in a template string is no export", NOT_FLAGGED, '''export default function Snippet() {
  return show(`
import { Widget } from "widgets";

export const SampleWidget = () => {
  return Widget;
}
`);
}
''', path="src/docs/snippet.ts"),
    Form("UNUSED_NEW_CODE/unused-script-export", "strings: an export after a template string", FLAGGED, '''const TITLE = `a
b`;

export function buildTitleLine(name) {  // <-
  return TITLE + name;
}
''', path="src/docs/title.ts"),
    Form("UNUSED_NEW_CODE/unused-script-export", "wrapping: a decorator registers the class", NOT_FLAGGED, '''import { tag } from "elements";

@tag("side-nav")
export class SideNavElement {
  render() { return null; }
}
''', path="src/elements/side-nav.ts"),
    Form("UNUSED_NEW_CODE/unused-script-export", "wrapping: a decorator that only describes the class", FLAGGED, '''import { ApiSchema } from "@nestjs/swagger";

@ApiSchema({ name: "PollJobs" })
export class PollJobsRequest {  // <-
  limit: number;
}
''', path="src/jobs/poll.dto.ts"),
    Form("UNUSED_NEW_CODE/unused-script-export", "wrapping: a service nobody asks for", FLAGGED, '''import { Injectable } from "@nestjs/common";

@Injectable()
export class OrderMailerService {  // <-
  send() { return null; }
}
''', path="src/orders/order-mailer.service.ts"),
    Form("UNUSED_NEW_CODE/unused-script-export", "binding: a function of a page the framework calls", NOT_FLAGGED, '''export async function getServerSideProps(context) {
  return { props: { id: context.params.id } };
}
''', path="apps/web/src/pages/show/[id].tsx"),
    Form("UNUSED_NEW_CODE/unused-script-export", "binding: a framework entry name of a route file", NOT_FLAGGED, '''export async function GET(request) {
  return new Response("ok");
}
''', path="src/app/api/health/route.ts"),
    Form("UNUSED_NEW_CODE/unused-function-hint", "binding: a documented helper of the folder sample scripts import", NOT_FLAGGED, '''def get_alarm_refs(entity=None):
    """Return the moref and the status of every triggered alarm of the entity."""
    return [{"moref": alarm.key, "status": alarm.overallStatus} for alarm in entity.triggeredAlarmState]
''', "samples/tools/alarm.py", existing=(("samples/list_host_alarms.py", '''from tools import alarm, cli

alarm.print_triggered_alarms(entity=cli.get_host())
'''), ("samples/reboot_vm.py", '''from tools import cli


def main():
    cli.get_vm().RebootGuest()


if __name__ == "__main__":
    main()
'''))),
    Form("UNUSED_NEW_CODE/unused-function-hint", "binding: a documented helper of a runnable sample script", NOT_FLAGGED, '''def get_alarm_refs(entity=None):
    """Return the moref and the status of every triggered alarm of the entity."""
    return [{"moref": alarm.key, "status": alarm.overallStatus} for alarm in entity.triggeredAlarmState]


def main():
    print_alarms(get_host())


if __name__ == "__main__":
    main()
''', "samples/list_alarms.py", existing=(("samples/reboot_vm.py", '''from tools import cli


def main():
    cli.get_vm().RebootGuest()


if __name__ == "__main__":
    main()
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "naming: _cp_dispatch, the URL hook CherryPy looks up by name", NOT_FLAGGED, '''class Resource(object):
    def lookup(self, name):
        return self.children[name]

    def _cp_dispatch(self, vpath):
        return self.lookup(vpath.pop(0))
''', "app/control.py", existing=(("app/server.py", '''from app.control import Resource


def mount(name):
    return Resource().lookup(name)
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a library class in the module a setting names as text", NOT_FLAGGED, '''from ansible_base.resource_registry.registry import ServiceAPIConfig


class APIConfig(ServiceAPIConfig):
    service_type = "eda"
''', "app/api/resource_api.py", existing=(("app/settings.py", '''RESOURCE_CONFIG_MODULE = "app.api.resource_api"
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "strings: a library class in a module no text names, the library may ask for its heirs", NOT_FLAGGED, '''from ansible_base.resource_registry.registry import ServiceAPIConfig


class APIConfig(ServiceAPIConfig):
    service_type = "eda"
''', "app/api/resource_api.py", existing=(("app/settings.py", '''RESOURCE_CONFIG_MODULE = "app.api.resources"
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: an empty Create schema of the module's ...Base family", NOT_FLAGGED, '''class CaseNotesBase(DispatchBase):
    content: str


class CaseNotesCreate(CaseNotesBase):
    """Pydantic model for creating case notes."""

    pass


class CaseNotesRead(CaseNotesBase):
    id: int
''', "app/case/models.py", existing=(("app/case/views.py", '''from app.case.models import CaseNotesRead


def read_notes(notes) -> CaseNotesRead:
    return CaseNotesRead(**notes)
'''),)),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: an empty subclass of an exception that is not a ...Base", FLAGGED, '''class ActivationException(Exception):
    pass


class K8sActivationException(ActivationException):  # <-
    pass
''', "app/activation/exceptions.py", existing=(("app/activation/manager.py", '''from app.activation.exceptions import ActivationException


def start(activation):
    if activation is None:
        raise ActivationException("no activation")
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a method of the class an XML-RPC _dispatch serves", NOT_FLAGGED, '''class RemoteInterface:
    def __init__(self, api):
        self.api = api

    def copy_network_interface(self, name, new_name):
        return self.api.copy_interface(name, new_name)


class ProxiedInterface:
    def __init__(self, api, proxy_class):
        self.proxied = proxy_class(api)

    def _dispatch(self, method, params):
        return getattr(self.proxied, method)(*params)
''', "app/remote.py", existing=(("app/daemon.py", '''from app import remote


def serve(api, server):
    server.register_instance(remote.ProxiedInterface(api, remote.RemoteInterface))
'''),)),
    Form("UNUSED_NEW_CODE/unused-method-hint", "receiver: a method of a class no dispatcher is given", FLAGGED, '''class RemoteInterface:
    def __init__(self, api):
        self.api = api

    def copy_network_interface(self, name, new_name):  # <-
        return self.api.copy_interface(name, new_name)
''', "app/remote.py", existing=(("app/daemon.py", '''from app import remote


def serve(api):
    return remote.RemoteInterface(api)
'''),)),
    Form("UNUSED_NEW_CODE/unused-function-hint", "wrapping: a function of a semgrep rule test file", NOT_FLAGGED, '''def get_recipe(request, slug):
    # ruleid: missing-authz-check
    return Recipe.objects.get(slug=slug)
''', ".semgrep/authz.py"),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: only typed fields under the base its name ends with", NOT_FLAGGED, '''from app.models import Pagination


class AlertRead(DispatchBase):
    id: int


class AlertPagination(Pagination):
    items: list[AlertRead] = []
''', "app/alert/models.py", existing=(("app/alert/views.py", '''from app.alert.models import AlertRead


def read(alert) -> AlertRead:
    return AlertRead(**alert)
'''), ("app/models.py", '''class Pagination(DispatchBase):
    total: int
'''))),
    Form("UNUSED_NEW_CODE/unused-class-hint", "binding: a schema with a field of its own under a ...Base", FLAGGED, '''from app.base import DispatchBase


class RouteBase(DispatchBase):
    text: str


class RouteResponse(RouteBase):  # <-
    recommendation: str


class RouteRead(RouteBase):
    id: int
''', "app/route/models.py", existing=(("app/base.py", "class DispatchBase:\n    pass\n"), ("app/route/views.py", '''from app.route.models import RouteRead


def read(route) -> RouteRead:
    return RouteRead(**route)
'''),)),
    # new-only-in-tests: the shop of ci/unit/rc_shop.py
    Form("UNUSED_NEW_CODE/new-only-in-tests", "naming: a new function and its test", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "naming: the program calls it too", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/views.py": VIEWS.replace("charge, old_total", "charge, old_total, refund").replace(
            "    charge(order", "    refund(order)\n    charge(order")})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "wrapping: a decorator registers it", NOT_FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(", "@register\ndef refund("), "tests/test_refund.py": REFUND_TEST})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "strings: a table names it", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/steps.py": "STEPS = [\"refund\"]\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "binding: it stood there before the branch", NOT_FLAGGED, branch({
        "shop/services.py": REFUND.replace("return order", "return order.pk"), "tests/test_refund.py": REFUND_TEST}, {"shop/services.py": REFUND})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "naming: the program imports it under another name", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/views.py": VIEWS.replace("charge, old_total", "charge, old_total, refund as pay_back").replace(
            "    charge(order", "    pay_back(order)\n    charge(order")})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "naming: the program imports another module under that name", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST,
        "shop/views.py": "from shop.models import Order as refund_order\n" + VIEWS})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "naming: the test imports the same name from another module", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST.replace("shop.services", "shop.returns"), "shop/returns.py": "def refund(order):\n    return order\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "naming: the test takes it from the package", FLAGGED, branch({
        "shop/__init__.py": "from shop.services import charge\n", "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"),
        "tests/test_refund.py": "from shop import services\n\n\ndef test_refund():\n    assert services.refund(1) == 1\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: no part of the program imports the module yet", NOT_FLAGGED, branch({
        "shop/mailer.py": "def send(order):\n    return order\n", "tests/test_mailer.py": "from shop.mailer import send\n\n\ndef test_send():\n    assert send(1) == 1\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: the program imports another name of the module", FLAGGED, branch({
        "shop/mailer.py": "FROM = 1\n\n\ndef send(order):  # <-\n    return order\n", "shop/views.py": "from .mailer import FROM\n" + VIEWS.replace("True", "FROM"),
        "tests/test_mailer.py": "from shop.mailer import send\n\n\ndef test_send():\n    assert send(1) == 1\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: another module of the same short name is imported", NOT_FLAGGED, branch({
        "shop/mail/api.py": "def send(order):\n    return order\n", "shop/bank/api.py": "FEE = 1\n", "shop/views.py": "from shop.bank.api import FEE\n" + VIEWS.replace("True", "FEE"),
        "tests/test_mailer.py": "from shop.mail.api import send\n\n\ndef test_send():\n    assert send(1) == 1\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "binding: a fixture empties the store between two tests", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "\n\nKEPT = {}\n\n\ndef clear_kept():\n    KEPT.clear()\n",
        "tests/test_kept.py": "import pytest\n\nfrom shop.services import clear_kept\n\n\n@pytest.fixture(autouse=True)\ndef empty():\n    clear_kept()\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "binding: a test asks what the clearing does", FLAGGED, branch({
        "shop/services.py": SERVICES + "\n\nKEPT = {}\n\n\ndef clear_kept():  # <-\n    KEPT.clear()\n",
        "tests/test_kept.py": "from shop.services import KEPT, clear_kept\n\n\ndef test_clear():\n    KEPT[1] = 1\n    clear_kept()\n    assert not KEPT\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "binding: its text says it is for the tests", NOT_FLAGGED, branch({
        "shop/services.py": REFUND.replace("    return order\n", "    \"\"\"Only for tests.\"\"\"\n    return order\n"), "tests/test_refund.py": REFUND_TEST})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: a public name of a library", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST}, {"manage.py": "", "setup.py": "from setuptools import setup\n\nsetup(name=\"shop\", classifiers=[\"Topic :: Software Development :: Libraries\"])\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: a public name of a package with a command, described for a catalog", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST}, {"manage.py": "", "pyproject.toml": "[project]\nname = \"shop\"\nclassifiers = [\"Topic :: Office\"]\n\n[project.scripts]\nshop = \"shop:main\"\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: a public name of a program with a command", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST}, {"manage.py": "", "pyproject.toml": "[project]\nname = \"shop\"\n\n[project.scripts]\nshop = \"shop:main\"\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: a private name of a library", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def _refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST.replace("refund", "_refund").replace("test__", "test_")}, {"manage.py": "", "setup.py": "from setuptools import setup\n\nsetup(name=\"shop\", classifiers=[\"Topic :: Software Development :: Libraries\"])\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "strings: the program puts the name together", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/steps.py": "from shop import services\n\n\ndef run(kind, order):\n    return getattr(services, f\"ref{kind}\")(order)\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "strings: the program adds the end of the name", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/steps.py": "from shop import services\n\n\ndef run(kind, order):\n    return getattr(services, \"ref\" + kind)(order)\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "strings: the names it puts together are others", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST,
        "shop/steps.py": "from shop import services\n\n\ndef run(kind, order):\n    return getattr(services, \"charge_%s\" % kind)(order)\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: read from a module imported by its name", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/steps.py": "import importlib\n\n\ndef run(name, order):\n    module = importlib.import_module(name)\n    return module.refund(order)\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "wrapping: a class with a registered method", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "\n\nclass Refund:\n    @view_config(name=\"refund\")\n    def get(self):\n        return 1\n",
        "tests/test_refund.py": "from shop.services import Refund\n\n\ndef test_refund():\n    assert Refund().get() == 1\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "wrapping: a class with a property only", FLAGGED, branch({
        "shop/services.py": SERVICES + "\n\nclass Refund:  # <-\n    @property\n    def kind(self):\n        return 1\n",
        "tests/test_refund.py": "from shop.services import Refund\n\n\ndef test_refund():\n    assert Refund().kind == 1\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: read of a module that was passed on", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/steps.py": "def run(services, order):\n    return services.refund(order)\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: a method of another class has the name", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST,
        "shop/steps.py": "class Bank:\n    def refund(self):\n        return 1\n\n\ndef run(bank):\n    return bank.refund()\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "naming: the test file has one of its own", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": "def refund(order):\n    return order\n\n\ndef test_refund():\n    assert refund(1) == 1\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "naming: another module has the name, imported under another one", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "shop/returns.py": "def refund(order):\n    return order\n",
        "shop/steps.py": "from shop.returns import refund as pay_back\n\n\ndef run(order):\n    return pay_back(order)\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "strings: a value names what is taken from the module", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST,
        "shop/steps.py": "from shop import services\n\n\ndef run(name, order):\n    return getattr(services, name)(order)\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "strings: a value names what is taken from another module", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST,
        "shop/steps.py": "from shop import models\n\n\ndef run(name):\n    return getattr(models, name)\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "receiver: a file of the program is called like a test", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST,
        "shop/ab_test.py": "from shop.services import refund\n\n\ndef pick(order):\n    return refund(order)\n", "shop/views.py": "from shop.ab_test import pick\n" + VIEWS.replace("True", "pick(order)")})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "strings: the module looks its own names up", NOT_FLAGGED, branch({
        "shop/services.py": REFUND + "\n\ndef run(name, order):\n    return globals()[name](order)\n", "tests/test_refund.py": REFUND_TEST})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "strings: a value names what is taken from a neighbour of the same short name", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "bank/services.py": "FEE = 1\n",
        "bank/steps.py": "from . import services\n\n\ndef run(name):\n    return getattr(services, name)\n"})),
    Form("UNUSED_NEW_CODE/new-only-in-tests", "wrapping: a class with a base, who knows the base finds it", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "\n\nclass Refund(Step):\n    pass\n", "tests/test_refund.py": "from shop.services import Refund\n\n\ndef test_refund():\n    assert Refund()\n"})),
    # only-tests-use-it: the same shop, the code as it is
    Form("UNUSED_NEW_CODE/only-tests-use-it", "naming: a new function and its test", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "naming: the program calls it too", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/views.py": VIEWS.replace("charge, old_total", "charge, old_total, refund").replace(
            "    charge(order", "    refund(order)\n    charge(order")}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "naming: the program imports it under another name", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/views.py": VIEWS.replace("charge, old_total", "charge, old_total, refund as pay_back").replace(
            "    charge(order", "    pay_back(order)\n    charge(order")}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "naming: the test imports the same name from another module", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST.replace("shop.services", "shop.returns"), "shop/returns.py": "def refund(order):\n    return order\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "receiver: no part of the program imports the module yet", NOT_FLAGGED, branch({
        "shop/mailer.py": "def send(order):\n    return order\n", "tests/test_mailer.py": "from shop.mailer import send\n\n\ndef test_send():\n    assert send(1) == 1\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "receiver: the program imports another name of the module", FLAGGED, branch({
        "shop/mailer.py": "FROM = 1\n\n\ndef send(order):  # <-\n    return order\n", "shop/views.py": "from .mailer import FROM\n" + VIEWS.replace("True", "FROM"),
        "tests/test_mailer.py": "from shop.mailer import send\n\n\ndef test_send():\n    assert send(1) == 1\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: the program hands the file over by its name, put together", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/run.py": "HERE = Path(__file__).parent\nPROVIDERS = [f\"file://{HERE / 'services.py'}\"]\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: the program hands the file over by its path", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "bank/run.py": "CHECKS = [\"file://shop/services.py\"]\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: a configuration names a function of the file", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "bank/run.yaml": "providers:\n  - call: ../shop/services.py:refund\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: the program names a file of another folder", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "bank/run.py": "CHECKS = [\"file://bank/services.py\"]\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: a sentence names the file", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "bank/run.py": "NOTE = \"services.py holds the prices\"\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: a list of a linter names the file and a rule", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "setup.cfg": "[flake8]\nper-file-ignores =\n    shop/services.py:E225\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: a command starts the file", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "bank/run.py": "COMMAND = [\"python\", \"shop/services.py\"]\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: the address from the root is another file of the same name", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "api/shop/services.py": "FEE = 1\n", "bank/run.yaml": "providers:\n  - file://api/shop/services.py\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: a copy to another machine names the file", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "deploy.sh": "scp shop/services.py server:shop/services.py\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: the file handed over is the one beside, of the same name", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "bank/services.py": "FEE = 1\n", "bank/run.py": "HERE = Path(__file__).parent\nPROVIDERS = [f\"file://{HERE / 'services.py'}\"]\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: a configuration names another function of the file", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "bank/run.yaml": "providers:\n  - call: shop/services.py:charge\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: os.path.join puts the address together", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "bank/run.py": "PROVIDERS = [f\"file://{os.path.join(HERE, 'services.py')}\"]\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: the address begins with a variable of a configuration", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "bank/run.yaml": "providers:\n  - file://${ROOT}/shop/services.py\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: the address begins at the root of another machine", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "bank/run.yaml": "providers:\n  - file:///app/shop/services.py\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: only a test hands the file over", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST, "tests/test_run.py": "CHECKS = [\"file://shop/services.py\"]\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "receiver: a public name of a package with a command, described for a catalog", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST}, {"manage.py": "", "pyproject.toml": "[project]\nname = \"shop\"\nclassifiers = [\"Topic :: Office\"]\n\n[project.scripts]\nshop = \"shop:main\"\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "receiver: a public name of a program with a command", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST}, {"manage.py": "", "pyproject.toml": "[project]\nname = \"shop\"\n\n[project.scripts]\nshop = \"shop:main\"\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "receiver: read of a module that was passed on", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/steps.py": "def run(services, order):\n    return services.refund(order)\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "binding: a fixture empties the store between two tests", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "\n\nKEPT = {}\n\n\ndef clear_kept():\n    KEPT.clear()\n",
        "tests/test_kept.py": "import pytest\n\nfrom shop.services import clear_kept\n\n\n@pytest.fixture(autouse=True)\ndef empty():\n    clear_kept()\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "binding: a test asks what the clearing does", FLAGGED, branch({
        "shop/services.py": SERVICES + "\n\nKEPT = {}\n\n\ndef clear_kept():  # <-\n    KEPT.clear()\n",
        "tests/test_kept.py": "from shop.services import KEPT, clear_kept\n\n\ndef test_clear():\n    KEPT[1] = 1\n    clear_kept()\n    assert not KEPT\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "naming: its docstring says in Russian that it is for tests", NOT_FLAGGED, branch({
        "shop/services.py": REFUND.replace("    return order\n", "    \"\"\"Для тестов: вернуть как было.\"\"\"\n    return order\n"), "tests/test_refund.py": REFUND_TEST}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "naming: the comment above says that it is for the tests", NOT_FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "# for tests: put the originals back\ndef refund(order):"), "tests/test_refund.py": REFUND_TEST}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "naming: the comment above says it in Russian", NOT_FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "# только для тестов\ndef refund(order):"), "tests/test_refund.py": REFUND_TEST}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "naming: the comment above speaks of a test of something else", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "# test the order before the money goes back\ndef refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "naming: the only call of the program is commented out", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST,
        "shop/views.py": VIEWS.replace("    charge(order", "    # refund(order)\n    charge(order")}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: the program puts the name together", NOT_FLAGGED, branch({
        "shop/services.py": REFUND, "tests/test_refund.py": REFUND_TEST, "shop/steps.py": "from shop import services\n\n\ndef run(kind, order):\n    return getattr(services, f\"ref{kind}\")(order)\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "strings: the names it puts together are others", FLAGGED, branch({
        "shop/services.py": REFUND.replace("def refund(order):", "def refund(order):  # <-"), "tests/test_refund.py": REFUND_TEST,
        "shop/steps.py": "from shop import services\n\n\ndef run(kind, order):\n    return getattr(services, \"charge_%s\" % kind)(order)\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "wrapping: a class with a registered method", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "\n\nclass Refund:\n    @view_config(name=\"refund\")\n    def get(self):\n        return 1\n",
        "tests/test_refund.py": "from shop.services import Refund\n\n\ndef test_refund():\n    assert Refund().get() == 1\n"}), base="tree"),
    Form("UNUSED_NEW_CODE/only-tests-use-it", "wrapping: a class with a property only", FLAGGED, branch({
        "shop/services.py": SERVICES + "\n\nclass Refund:  # <-\n    @property\n    def kind(self):\n        return 1\n",
        "tests/test_refund.py": "from shop.services import Refund\n\n\ndef test_refund():\n    assert Refund().kind == 1\n"}), base="tree"),
]

ONLY_TESTS_AXES = {
        "arguments": "n/a: the arguments do not count",
        "iteration": "n/a: a call in a loop is a use like any other", "async": "n/a: an awaited call is a use like any other",
        "py2": "n/a: a file that does not parse keeps every name it holds alive", "js": "n/a: Python definitions only"}

# ---------- a saved report of these checks quotes the name of the function ----------
REPORT = ("Review checks: 0 blocking, 1 to check, in 3 files (whole project, not a branch: the code may be old).\n\nCHECK (the reviewer decides; drop false positives with a reason):\n"
          "app/prices.py:1 [UNUSED_NEW_CODE] function price_with_tax is not used anywhere in the repository (git grep).\n")
FORMS += [
    Form("UNUSED_NEW_CODE/unused-function", "naming: " + name, FLAGGED if flagged else NOT_FLAGGED, DEAD_FUNCTION if flagged else QUIET_FUNCTION, "app/prices.py", (*SERVICE, (path, text)))
    for name, path, text, flagged in (
        ("only a saved report names it", "review.txt", REPORT, True),
        ("a saved report without an ending, under a name of its own", "docs/last look", REPORT, True),
        ("a saved report with a mark of UTF-8, copies counted", "review.log", "\ufeff" + REPORT.replace("1 to check,", "1 to check (1 of them similar code),"), True),
        ("a saved report as a page", "app/report.html", REPORT, True),
        ("a text about the program quotes a report", "notes.txt", "How we read the report\n\n" + REPORT, False),
        ("a text names it", "notes.txt", "call price_with_tax by hand\n", False),
    )
]

AXES = {
    "UNUSED_NEW_CODE/only-tests-use-it": ONLY_TESTS_AXES, "UNUSED_NEW_CODE/new-only-in-tests": ONLY_TESTS_AXES,
    "UNUSED_NEW_CODE/unused-function-hint": {
        "iteration": "n/a: a definition, not a statement in a loop",
        "binding": "n/a: git grep counts every whole-word use, an alias import counts as a use",
        "async": "n/a: async def is the same definition (unused-method async form)",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
    },
    "UNUSED_NEW_CODE/unused-function": {
        "arguments": "n/a: the same search as unused-function-hint, whose forms hold this axis",
        "wrapping": "n/a: the same search as unused-function-hint, whose forms hold this axis",
        "iteration": "n/a: a definition, not a statement in a loop",
        "binding": "n/a: git grep counts every whole-word use, an alias import counts as a use",
        "async": "n/a: async def is the same definition (unused-method async form)",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
    },
    "UNUSED_NEW_CODE/unused-class-hint": {
        "arguments": "n/a: a class definition has no arguments that change the form",
        "iteration": "n/a: a definition, not a statement in a loop",
        "strings": "n/a: a name in a text is a use for git grep",
        "async": "n/a: classes are not async",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
    },
    "UNUSED_NEW_CODE/unused-namesake": {
        "iteration": "n/a: a definition, not a statement in a loop",
        "async": "n/a: async def is the same definition (unused-method async form)",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
        "arguments": "n/a: only the name and the module of a definition are asked about",
        "wrapping": "n/a: a decorated definition is no candidate, unused-function-hint holds this axis",
        "receiver": "n/a: who may use it from outside is unused-namesake-hint",
        "strings": "n/a: a name in a text is a use, unused-only-imported holds this axis",
    },
    "UNUSED_NEW_CODE/unused-namesake-hint": {
        "iteration": "n/a: a definition, not a statement in a loop",
        "async": "n/a: async def is the same definition (unused-method async form)",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
        "arguments": "n/a: only the name and the module of a definition are asked about",
        "wrapping": "n/a: a decorated definition is no candidate, unused-function-hint holds this axis",
        "naming": "n/a: the same search as unused-namesake, whose forms hold this axis",
        "binding": "n/a: the same search as unused-namesake, whose forms hold this axis",
        "strings": "n/a: a name in a text is a use, unused-only-imported holds this axis",
    },
    "UNUSED_NEW_CODE/unused-only-imported": {
        "iteration": "n/a: a definition, not a statement in a loop",
        "async": "n/a: async def is the same definition (unused-method async form)",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
        "arguments": "n/a: only the name and the module of a definition are asked about",
        "wrapping": "n/a: a decorated definition is no candidate, unused-function-hint holds this axis",
        "naming": "n/a: a name of another definition is unused-namesake",
    },
    "UNUSED_NEW_CODE/unused-class": {
        "binding": "n/a: the same search as unused-class-hint, whose forms hold this axis",
        "wrapping": "n/a: the same search as unused-class-hint, whose forms hold this axis",
        "arguments": "n/a: a class definition has no arguments that change the form",
        "iteration": "n/a: a definition, not a statement in a loop",
        "strings": "n/a: a name in a text is a use for git grep",
        "async": "n/a: classes are not async",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
    },
    "UNUSED_NEW_CODE/unused-method-hint": {
        "binding": "n/a: git grep counts every whole-word use (self.name, getattr text)",
        "wrapping": "n/a: a decorated method is not a candidate",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
    },
    "UNUSED_NEW_CODE/unused-hook": {
        "arguments": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "iteration": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "strings": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "async": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "wrapping": "n/a: the forms of unused-member hold this axis",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: Django and Django REST framework are Python",
    },
    "UNUSED_NEW_CODE/unused-member": {
        "arguments": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "iteration": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "async": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "naming": "n/a: the forms of wrapping hold get_ and on_ too",
        "binding": "n/a: git grep counts every whole-word use (self.name, getattr text)",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
    },
    "UNUSED_NEW_CODE/unused-member-hint": {
        "naming": "n/a: the forms of unused-member hold this axis",
        "arguments": "n/a: the forms of unused-member hold this axis",
        "binding": "n/a: the forms of unused-member hold this axis",
        "wrapping": "n/a: the forms of unused-member hold this axis",
        "async": "n/a: the forms of unused-member hold this axis",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
    },
    "UNUSED_NEW_CODE/unused-method": {
        "arguments": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "iteration": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "strings": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "async": "n/a: the same search as unused-method-hint, whose forms hold this axis",
        "binding": "n/a: git grep counts every whole-word use (self.name, getattr text)",
        "wrapping": "n/a: a decorated method is not a candidate",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: script exports are unused-script-export",
    },
    "UNUSED_NEW_CODE/unused-task": {
        "receiver": "n/a: a task is a module function, no receiver",
        "iteration": "n/a: a definition, not a statement in a loop",
        "strings": "n/a: a task name in a text is a use for git grep",
        "wrapping": "n/a: the task decorator is the form itself",
        "async": "n/a: queue tasks are plain functions",
        "py2": "n/a: a file that does not parse under Python 3 has no candidates",
        "js": "n/a: Python queue tasks only",
    },
    "UNUSED_NEW_CODE/unused-script-catalogue": {
        "receiver": "n/a: an export has no receiver",
        "arguments": "n/a: the parameters do not change the form",
        "iteration": "n/a: a definition, not a statement in a loop",
        "binding": "n/a: what counts as an export: forms of unused-script-export",
        "wrapping": "n/a: what counts as an export: forms of unused-script-export",
        "async": "n/a: async function is the same export",
        "comments": "n/a: a comment is no use of a name",
        "py2": "n/a: script files only",
        "js": "n/a: the sub-rule is the JavaScript form itself",
    },
    "UNUSED_NEW_CODE/unused-default-export": {
        "receiver": "n/a: an export has no receiver",
        "arguments": "n/a: the parameters do not change the form",
        "iteration": "n/a: a definition, not a statement in a loop",
        "strings": "n/a: the graph of imports, forms of unused-script-module",
        "naming": "n/a: the graph of imports, forms of unused-script-module",
        "wrapping": "n/a: the forms of unused-script-export",
        "async": "n/a: async function is the same export",
        "comments": "n/a: a comment is no import",
        "py2": "n/a: script files only",
        "js": "n/a: the sub-rule is the JavaScript form itself",
    },
    "UNUSED_NEW_CODE/unused-script-member": {
        "arguments": "n/a: the parameters do not change the form",
        "iteration": "n/a: a definition, not a statement in a loop",
        "py2": "n/a: script files only",
        "js": "n/a: the sub-rule is the JavaScript form itself",
    },
    "UNUSED_NEW_CODE/unused-script-module": {
        "receiver": "n/a: an export has no receiver",
        "arguments": "n/a: the parameters do not change the form",
        "iteration": "n/a: a definition, not a statement in a loop",
        "binding": "n/a: the graph of imports, forms of unused-default-export",
        "wrapping": "n/a: the forms of unused-script-export",
        "async": "n/a: async function is the same export",
        "comments": "n/a: a comment is no import",
        "py2": "n/a: script files only",
        "js": "n/a: the sub-rule is the JavaScript form itself",
    },
    "UNUSED_NEW_CODE/unused-script-export-hint": {
        "arguments": "n/a: the parameters do not change the form",
        "iteration": "n/a: a definition, not a statement in a loop",
        "binding": "n/a: the forms of unused-script-export",
        "strings": "n/a: the forms of unused-script-export",
        "wrapping": "n/a: the forms of unused-script-export",
        "async": "n/a: async function is the same export",
        "py2": "n/a: script files only",
        "js": "n/a: the sub-rule is the JavaScript form itself",
    },
    "UNUSED_NEW_CODE/unused-script-export": {
        "receiver": "n/a: an export has no receiver",
        "arguments": "n/a: the parameters do not change the form",
        "iteration": "n/a: a definition, not a statement in a loop",
        "strings": "n/a: a name in a text is a use for git grep",
        "wrapping": "n/a: export default is not a candidate",
        "async": "n/a: async function is the same export (binding form)",
        "py2": "n/a: script files only",
        "js": "n/a: the sub-rule is the JavaScript form itself (naming form)",
    },
}
