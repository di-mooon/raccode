"""The defects of the other files the way people write them: a finding of the rule has to come for each."""
from rule_forms.pairs import again, also, harmless

ORDERS = "from shop.models import Customer, Order\n\n\n"

again("QUERY_IN_LOOP")
also("a helper of the module asks", ORDERS + '''def order_count(customer):
    return Order.objects.filter(customer=customer).count()


def newest():
    result = {}
    for customer in Customer.objects.all():
        result[customer.pk] = order_count(customer)
    return result
''')
also("a method of the class asks", ORDERS + '''class Report:
    def order_count(self, customer):
        return Order.objects.filter(customer=customer).count()

    def newest(self):
        result = {}
        for customer in Customer.objects.all():
            result[customer.pk] = self.order_count(customer)
        return result
''')
also("a function of another module asks", "from shop.counts import order_count\n" + ORDERS + '''def newest():
    return {customer.pk: order_count(customer) for customer in Customer.objects.all()}
''', {"shop/counts.py": "from shop.models import Order\n\n\ndef order_count(customer):\n    return Order.objects.filter(customer=customer).count()\n"})
also("a dict comprehension", ORDERS + '''def newest():
    return {customer.pk: Order.objects.filter(customer=customer).count() for customer in Customer.objects.all()}
''')
also("the related manager", ORDERS + '''def newest():
    result = {}
    for customer in Customer.objects.all():
        result[customer.pk] = customer.orders.filter(status="paid").count()
    return result
''')
also("one row for each key", ORDERS + '''def load(keys):
    rows = []
    for key in keys:
        rows.append(Order.objects.get(pk=key))
    return rows
''')
also("get_object_or_404 for each key", "from django.shortcuts import get_object_or_404\n\n" + ORDERS + '''def load(request):
    return [get_object_or_404(Order, pk=key) for key in request.POST.getlist("key")]
''')
also("a queryset made in one line and run in the next", ORDERS + '''def newest():
    result = {}
    for customer in Customer.objects.all():
        orders = Order.objects.filter(customer=customer)
        result[customer.pk] = orders.count()
    return result
''')
also("the key of sorted", ORDERS + '''def by_orders():
    return sorted(Customer.objects.all(), key=lambda customer: Order.objects.filter(customer=customer).count())
''')
also("a loop over pages", "from django.core.paginator import Paginator\n\n" + ORDERS + '''def page_counts(number):
    found = []
    for customer in Paginator(Customer.objects.order_by("pk"), 50).page(number):
        found.append(Order.objects.filter(customer=customer).count())
    return found
''')

again("N_PLUS_ONE")
HEAD = "from shop.models import Order\n\n\n"
also("a list comprehension", HEAD + '''def names():
    return [order.customer.name for order in Order.objects.filter(total__gt=0)]
''')
also("rows in a variable", HEAD + '''def names():
    orders = Order.objects.filter(total__gt=0).order_by("pk")
    return [order.customer.name for order in orders]
''')
also("rows in a list", HEAD + '''def names():
    orders = list(Order.objects.filter(total__gt=0))
    result = []
    for order in orders:
        result.append(order.customer.name)
    return result
''')
also("numbered rows", HEAD + '''def names():
    result = []
    for number, order in enumerate(Order.objects.filter(total__gt=0), 1):
        result.append("{}. {}".format(number, order.customer.name))
    return result
''')
also("an f-string", HEAD + '''def names():
    for order in Order.objects.all():
        print(f"{order.pk}: {order.customer.name}")
''')
also("rows of a function", HEAD + '''def paid():
    return Order.objects.filter(status="paid")


def names():
    return [order.customer.name for order in paid()]
''')
also("a helper reads the relation", HEAD + '''def line(order):
    return "{} {}".format(order.pk, order.customer.name)


def names():
    return [line(order) for order in Order.objects.all()]
''')
also("a row of a csv file", "import csv\n\n" + HEAD + '''def export(handle):
    writer = csv.writer(handle)
    for order in Order.objects.iterator():
        writer.writerow([order.pk, order.customer.name])
''')
also("dicts for a template", "from django.shortcuts import render\n\n" + HEAD + '''def page(request):
    rows = [{"id": order.pk, "customer": order.customer.name} for order in Order.objects.all()[:50]]
    return render(request, "orders.html", {"rows": rows})
''')
also("the relation in a condition", HEAD + '''def of_user(user):
    result = []
    for order in Order.objects.all():
        if order.customer.user == user:
            result.append(order)
    return result
''')

again("COUNT_FOR_EXISTS")
also("the count in a variable", HEAD + '''def has_paid():
    number = Order.objects.filter(status="paid").count()
    if number > 0:
        return True
    return False
''')
also("returned", HEAD + "def has_paid():\n    return Order.objects.filter(status=\"paid\").count() > 0\n")
also("only the truth of it", HEAD + "def has_paid():\n    return bool(Order.objects.filter(status=\"paid\").count())\n")
also("no comparison", HEAD + "def has_paid():\n    if Order.objects.filter(status=\"paid\").count():\n        return 1\n    return 2\n")
also("none of them", HEAD + "def is_new(customer):\n    return customer.orders.count() == 0\n")
also("not", HEAD + "def is_new(customer):\n    if not customer.orders.count():\n        return True\n    return False\n")
also("at least one", HEAD + "def has_paid():\n    return Order.objects.filter(status=\"paid\").count() >= 1\n")
also("len of the rows", HEAD + "def has_paid():\n    if len(Order.objects.filter(status=\"paid\")) > 0:\n        return 1\n    return 2\n")

again("SAVE_IN_LOOP")
also("update for each key", HEAD + '''def close(keys):
    for key in keys:
        Order.objects.filter(pk=key).update(status="closed")
''')
also("create for each row", HEAD + '''def add(customer, totals):
    for total in totals:
        Order.objects.create(customer=customer, total=total)
''')
also("a list of new rows", HEAD + '''def add(customer, totals):
    return [Order.objects.create(customer=customer, total=total) for total in totals]
''')
also("a method that saves", "from shop.models import Order\n\n\ndef close(order):\n    order.status = \"closed\"\n    order.save()\n\n\n" + '''def close_all():
    for order in Order.objects.filter(status="paid"):
        close(order)
''')
also("save with update_fields", HEAD + '''def close_all():
    for order in Order.objects.filter(status="paid"):
        order.status = "closed"
        order.save(update_fields=["status"])
''')
also("delete for each row", HEAD + '''def drop_all():
    for order in Order.objects.filter(status="new"):
        order.delete()
''')

again("LEN_OF_QUERYSET")
also("the rows in a variable", HEAD + "def paid():\n    orders = Order.objects.filter(status=\"paid\")\n    return len(orders)\n")
also("a list of them", HEAD + "def paid():\n    return len(list(Order.objects.filter(status=\"paid\")))\n")
also("the related manager", HEAD + "def lines(order):\n    return len(order.lines.all())\n")
also("in a text", HEAD + "def text(customer):\n    return \"{} orders\".format(len(customer.orders.filter(total__gt=0)))\n")

again("AGGREGATE_IN_PYTHON")
also("added in a loop", HEAD + '''def income():
    total = 0
    for order in Order.objects.filter(status="paid"):
        total += order.total
    return total
''')
also("a list of values", HEAD + "def income():\n    return sum([order.total for order in Order.objects.filter(status=\"paid\")])\n")
also("values_list", HEAD + "def income():\n    return sum(Order.objects.filter(status=\"paid\").values_list(\"total\", flat=True))\n")
also("the largest", HEAD + "def largest():\n    return max(order.total for order in Order.objects.all())\n")

NOTES = '''from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from notes.models import Note


'''
again("OBJECT_NOT_FILTERED")
also("get_object_or_404", "from django.shortcuts import get_object_or_404\n" + NOTES + '''class NoteView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        note = get_object_or_404(Note, pk=pk)
        return Response({"title": note.title})
''')
also("filter and first", NOTES + '''class NoteView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        note = Note.objects.filter(pk=pk).first()
        return Response({"title": note.title if note else ""})
''')
also("a function view", '''from django.contrib.auth.decorators import login_required
from django.http import JsonResponse

from notes.models import Note


@login_required
def show(request, pk):
    note = Note.objects.get(pk=pk)
    return JsonResponse({"title": note.title})
''')
also("the key from the body", NOTES + '''class NoteView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        note = Note.objects.get(id=request.data["note_id"])
        note.title = request.data["title"]
        note.save()
        return Response({"title": note.title})
''')
also("the key from kwargs", NOTES + '''class NoteView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, *args, **kwargs):
        Note.objects.filter(pk=self.kwargs["pk"]).delete()
        return Response(status=204)
''')
also("a function of the module reads it", NOTES + '''def load_note(pk):
    return Note.objects.get(pk=pk)


class NoteView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        return Response({"title": load_note(pk).title})
''')
also("a service of another module reads it", '''from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from notes.services import load_note


class NoteView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        return Response({"title": load_note(pk).title})
''', {"notes/services.py": "from notes.models import Note\n\n\ndef load_note(pk):\n    return Note.objects.get(pk=pk)\n"})
also("a method of the view reads it", NOTES + '''class NoteView(APIView):
    permission_classes = [IsAuthenticated]

    def load(self, pk):
        return Note.objects.get(pk=pk)

    def get(self, request, pk):
        return Response({"title": self.load(pk).title})
''')
also("in a try", NOTES + '''class NoteView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            note = Note.objects.get(pk=pk)
        except Note.DoesNotExist:
            return Response(status=404)
        return Response({"title": note.title})
''')

again("QUERYSET_NOT_FILTERED")
SETS = "from rest_framework import generics, viewsets\nfrom rest_framework.permissions import IsAuthenticated\n\nfrom notes.models import Note\nfrom notes.serializers import NoteSerializer\n\n\n"
also("a view set", SETS + '''class NoteViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    queryset = Note.objects.all()
    serializer_class = NoteSerializer
''')
also("get_queryset gives all", SETS + '''class NoteList(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = NoteSerializer

    def get_queryset(self):
        return Note.objects.all()
''')
also("ordered only", SETS + '''class NoteList(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    queryset = Note.objects.select_related("user").order_by("-pk")
    serializer_class = NoteSerializer
''')
also("filtered by something else", SETS + '''class NoteList(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = NoteSerializer

    def get_queryset(self):
        return Note.objects.filter(title__icontains=self.request.GET.get("q", ""))
''')

again("UNUSED_NEW_CODE")
PRICES = "\n\ndef price_text(price):\n    return \"{} EUR\".format(price)\n"
also("a class", "class PriceWithTax:\n    def __init__(self, price):\n        self.price = round(price * 1.21, 2)\n" + PRICES)
also("a method", "class Prices:\n    def with_tax(self, price):\n        return round(price * 1.21, 2)\n\n    def text(self, price):\n        return \"{} EUR\".format(price)\n" + PRICES + "\n\nPRICES = Prices()\nTEXT = PRICES.text(1)\n")
also("only a test calls it", "def price_with_tax(price):\n    return round(price * 1.21, 2)\n" + PRICES,
     {"tests/test_prices.py": "from app.prices import price_with_tax\n\n\ndef test_tax():\n    assert price_with_tax(100) == 121\n"})
also("two that call each other", "def with_tax(price, depth):\n    return less(price, depth) if depth else price\n\n\ndef less(price, depth):\n    return with_tax(price - 1, depth - 1)\n" + PRICES)
also("async", "async def price_with_tax(price):\n    return round(price * 1.21, 2)\n" + PRICES)
also("named in its own docstring", "def price_with_tax(price):\n    \"\"\"price_with_tax(100) gives 121.\"\"\"\n    return round(price * 1.21, 2)\n" + PRICES)

also("an exception nobody raises", "class PriceMissing(Exception):\n    pass\n" + PRICES)
also("a serializer nobody names", "from rest_framework import serializers\n\n\nclass PriceWithTax(serializers.Serializer):\n    price = serializers.IntegerField()\n" + PRICES)
harmless("a class the library finds by its base", "from scrapy import Spider\n\n\nclass PriceSpider(Spider):\n    name = \"prices\"\n" + PRICES)
harmless("a library base above a base of the project", "from app.spiders import ShopSpider\n\n\nclass PriceSpider(ShopSpider):\n    name = \"prices\"\n" + PRICES,
         {"app/spiders.py": "from scrapy import Spider\n\n\nclass ShopSpider(Spider):\n    country = \"de\"\n"})
harmless("a base that registers its heirs", "class Rule:\n    known = []\n\n    def __init_subclass__(cls):\n        Rule.known.append(cls)\n\n\nclass PriceRule(Rule):\n    limit = 3\n" + PRICES)
harmless("a case unittest finds", "import unittest\n\n\nclass PriceRegression(unittest.TestCase):\n    def test_tax(self):\n        self.assertEqual(price_text(1), \"1 EUR\")\n" + PRICES)

harmless("a method that two classes answer", "class Prices:\n    def with_tax(self, price):\n        return round(price * 1.21, 2)\n\n\nclass FreePrices:\n    def with_tax(self, price):\n        return price - price\n" + PRICES
         + "\n\nALL = [Prices(), FreePrices()]\n", {"app/old_prices.py": "class OldPrices:\n    def with_tax(self, price):\n        return price * 2\n\n\nOLD = OldPrices()\n"})
harmless("a function a loader asks three modules for", "def setup_prices(app):\n    return app\n" + PRICES,
         {"app/orders.py": "def setup_prices(app):\n    return app\n", "app/people.py": "def setup_prices(app):\n    return app\n"})

again("DUPLICATE_FUNCTION")
SMALL = "def customer_name(customer):\n    parts = [customer.title, customer.first_name, customer.last_name]\n    return \" \".join(part for part in parts if part).strip() or customer.email\n"
also("a method that is the old function", "class Prices:\n" + "".join("    " + line if line.strip() else line for line in '''def price_lines(self, order, currency, rate):
    lines = []
    for item in order.items:
        if item.is_free or item.amount <= 0:
            continue
        price = round(item.price * item.amount * rate, 2)
        discount = price * item.discount / 100 if item.discount else 0
        lines.append({"name": item.name, "price": price - discount, "currency": currency})
    lines.sort(key=lambda line: line["price"], reverse=True)
    return lines
'''.splitlines(True)))
also("a short function", SMALL.replace("customer_name(customer)", "full_name(user)").replace("customer.", "user."), {"billing/names.py": SMALL})
also("with a docstring and types", '''def price_lines(order: "Order", currency: str, rate: float) -> list[dict]:
    """The lines of an order with their prices."""
    lines: list[dict] = []
    for item in order.items:
        if item.is_free or item.amount <= 0:
            continue
        price = round(item.price * item.amount * rate, 2)
        discount = price * item.discount / 100 if item.discount else 0
        lines.append({"name": item.name, "price": price - discount, "currency": currency})
    lines.sort(key=lambda line: line["price"], reverse=True)
    return lines
''')
also("other names everywhere", '''def cart_rows(cart, money, factor):
    rows = []
    for entry in cart.items:
        if entry.is_free or entry.amount <= 0:
            continue
        cost = round(entry.price * entry.amount * factor, 2)
        minus = cost * entry.discount / 100 if entry.discount else 0
        rows.append({"name": entry.name, "price": cost - minus, "currency": money})
    rows.sort(key=lambda row: row["price"], reverse=True)
    return rows
''')
also("sorted at the end", '''def price_lines(order, currency, rate):
    lines = []
    for item in order.items:
        if item.is_free or item.amount <= 0:
            continue
        price = round(item.price * item.amount * rate, 2)
        discount = price * item.discount / 100 if item.discount else 0
        lines.append({"name": item.name, "price": price - discount, "currency": currency})
    return sorted(lines, key=lambda line: line["price"], reverse=True)
''')

again("OPTION_NEVER_PASSED")
also("of a method", '''class Store:
    def rows(self, source, limit=0):
        found = list(source)
        return found[:limit] if limit else found

    def names(self, source):
        return [row.name for row in self.rows(source)]

    def ids(self, source):
        return [row.pk for row in self.rows(source)]


NAMES = Store().names([])
IDS = Store().ids([])
''')
also("None as the default", '''def rows(source, limit=None):
    found = list(source)
    if limit is not None:
        return found[:limit]
    return found


def names(source):
    return [row.name for row in rows(source)]


def ids(source):
    return [row.pk for row in rows(source)]
''')
also("only by keyword", '''def rows(source, *, limit=0):
    found = list(source)
    return found[:limit] if limit else found


def names(source):
    return [row.name for row in rows(source)]


def ids(source):
    return [row.pk for row in rows(source)]
''')
also("callers in other modules", '''def rows(source, limit=0):
    found = list(source)
    return found[:limit] if limit else found
''', {"app/names.py": "from app.utils import rows\n\n\ndef names(source):\n    return [row.name for row in rows(source)]\n", "app/ids.py": "from app import utils\n\n\ndef ids(source):\n    return [row.pk for row in utils.rows(source)]\n"})
also("always the default itself", '''def rows(source, limit=0):
    found = list(source)
    return found[:limit] if limit else found


def names(source):
    return [row.name for row in rows(source, limit=0)]


def ids(source):
    return [row.pk for row in rows(source)]
''')
also("a switch that is never on", '''def text(order, short=False):
    if short:
        return order.name
    return "{} {}".format(order.name, order.total)


def mail(order):
    return "Hello " + text(order)


def page(order):
    return "<p>" + text(order) + "</p>"
''')

again("CONTEXT_MANAGER")
RENDER = "from app.pages import render\n\n\n"
also("a socket", "import socket\n\n\ndef ask(address, text):\n    line = socket.create_connection(address, timeout=5)\n    line.sendall(text)\n    answer = line.recv(1024)\n    line.close()\n    return answer\n")
also("an archive", "import zipfile\n\n" + RENDER + "def pack(path, rows):\n    archive = zipfile.ZipFile(path, \"w\")\n    for row in rows:\n        archive.writestr(row[\"name\"], render(row))\n    archive.close()\n")
also("a connection with a cursor", "import sqlite3\n\n\ndef names(path):\n    connection = sqlite3.connect(path)\n    rows = connection.execute(\"select name from pages\").fetchall()\n    connection.close()\n    return [row[0] for row in rows]\n")
also("a temporary folder", "import shutil\nimport tempfile\n\n" + RENDER + "def build(rows, pack):\n    folder = tempfile.mkdtemp()\n    for row in rows:\n        pack(folder, render(row))\n    shutil.rmtree(folder)\n")
also("a file opened by Path", "from pathlib import Path\n\n" + RENDER + "def export(path, rows):\n    handle = Path(path).open(\"w\")\n    for row in rows:\n        handle.write(render(row))\n    handle.close()\n")
also("closed in both branches", RENDER + "def export(path, rows):\n    handle = open(path, \"w\")\n    if not rows:\n        handle.close()\n        return\n    for row in rows:\n        handle.write(render(row))\n    handle.close()\n")
again("HTTP_WITHOUT_TIMEOUT")
also("a session made in the function", "import requests\n\n\ndef load(number):\n    session = requests.Session()\n    session.headers[\"X-Shop\"] = \"1\"\n    return session.get(\"https://erp/orders/{}\".format(number)).json()\n")
also("a session of the object", "import requests\n\n\nclass Client:\n    def __init__(self):\n        self.session = requests.Session()\n\n    def load(self, number):\n        return self.session.get(\"https://erp/orders/{}\".format(number)).json()\n")
also("a session in a with", "import requests\n\n\ndef load(number):\n    with requests.Session() as session:\n        return session.post(\"https://erp/orders\", json={\"id\": number}).json()\n")
also("session.request", "import requests\n\nSESSION = requests.Session()\n\n\ndef load(method, number):\n    return SESSION.request(method, \"https://erp/orders/{}\".format(number)).json()\n")
also("urlopen", "from urllib.request import urlopen\n\n\ndef load(url):\n    return urlopen(url).read()\n")
also("urlopen with a request", "import urllib.request\n\n\ndef load(url):\n    wanted = urllib.request.Request(url, headers={\"X-Shop\": \"1\"})\n    with urllib.request.urlopen(wanted) as answer:\n        return answer.read()\n")
also("a mail server", "import smtplib\n\n\ndef send(host, text):\n    with smtplib.SMTP(host, 25) as server:\n        server.sendmail(\"a@shop\", [\"b@shop\"], text)\n")
also("a session from a property", "import requests\n\n\nclass Client:\n    @property\n    def session(self):\n        made = requests.Session()\n        made.headers[\"X-Shop\"] = \"1\"\n        return made\n\n    def load(self, number):\n        return self.session.get(\"https://erp/orders/{}\".format(number)).json()\n")
also("a session of a base class", "import requests\n\n\nclass Base:\n    def __init__(self):\n        self.session = requests.Session()\n\n\nclass Client(Base):\n    def load(self, number):\n        return self.session.get(\"https://erp/orders/{}\".format(number)).json()\n")
also("the session is a parameter", "import requests\n\n\ndef load(session: requests.Session, number):\n    return session.get(\"https://erp/orders/{}\".format(number)).json()\n")
also("timeout is None", "import requests\n\nSESSION = requests.Session()\n\n\ndef load(number):\n    return SESSION.get(\"https://erp/orders/{}\".format(number), timeout=None).json()\n")

again("SWALLOWED_ERROR")
LOG = "import logging\n\nlogger = logging.getLogger(__name__)\n\n\n"
also("a warning", LOG + "def finish_payment(order, charge):\n    try:\n        order.receipt = charge(order)\n        order.paid = True\n    except Exception as error:\n        logger.warning(\"charge failed: %s\", error)\n    order.save()\n    return {\"status\": \"ok\"}\n")
also("two kinds of errors", LOG + "def finish_payment(order, charge):\n    try:\n        receipt = charge(order)\n    except (ValueError, Exception):\n        logger.exception(\"charge failed\")\n    order.receipt = receipt\n    return order\n")
also("BaseException", LOG + "def finish_payment(order, charge):\n    try:\n        receipt = charge(order)\n    except BaseException:\n        logger.exception(\"charge failed\")\n    order.receipt = receipt\n    return order\n")
also("the answer says ok", LOG + "def pay(request, charge):\n    try:\n        charge(request.order)\n    except Exception:\n        logger.exception(\"charge failed\")\n    return {\"status\": \"ok\"}\n")

again("ERROR_LOST_CAUSE")
ERROR = "class SearchError(Exception):\n    pass\n\n\n"
also("the name is bound and not used", ERROR + "def search(embed, text):\n    try:\n        return embed(text)\n    except Exception as error:\n        raise SearchError(\"search failed\") from None\n")
again("TASK_BEFORE_COMMIT")
TASKS = "from django.db import transaction\n\nfrom shop.tasks import build_archive\n\n\n"
also("a decorator", TASKS + "@transaction.atomic\ndef export(order):\n    order.status = \"exported\"\n    order.save()\n    build_archive.delay(order.pk)\n")
also("apply_async", TASKS + "def export(order):\n    with transaction.atomic():\n        order.status = \"exported\"\n        order.save()\n        build_archive.apply_async(args=[order.pk], countdown=5)\n")
also("a helper sends the task", TASKS + "def start(order):\n    build_archive.delay(order.pk)\n\n\ndef export(order):\n    with transaction.atomic():\n        order.status = \"exported\"\n        order.save()\n        start(order)\n")
also("a new row", "from django.db import transaction\n\nfrom shop.models import Order\nfrom shop.tasks import build_archive\n\n\ndef add(name):\n    with transaction.atomic():\n        order = Order.objects.create(status=name)\n        build_archive.delay(order.pk)\n    return order\n")
also("the task through its module", "from django.db import transaction\n\nfrom shop import tasks\n\n\ndef export(order):\n    with transaction.atomic():\n        order.status = \"exported\"\n        order.save()\n        tasks.build_archive.delay(order.pk)\n")
also("in a signal of a saved row", "from django.db.models.signals import post_save\nfrom django.dispatch import receiver\n\nfrom shop.models import Order\nfrom shop.tasks import build_archive\n\n\n@receiver(post_save, sender=Order)\ndef order_saved(sender, instance, created, **kwargs):\n    if created:\n        build_archive.delay(instance.pk)\n",
     {"config/settings.py": "DATABASES = {\"default\": {\"ENGINE\": \"django.db.backends.postgresql\", \"ATOMIC_REQUESTS\": True}}\n"})

again("NO_TRANSACTION")
PAY = "from shop.models import Order, Payment\n\n\n"
also("a method of a service", PAY + "class Payments:\n    def pay(self, order_id, amount):\n        order = Order.objects.get(pk=order_id)\n        order.total = order.total - amount\n        order.save()\n        Payment.objects.create(order=order, amount=amount)\n")
also("the row by a queryset", PAY + "def pay(order_id, amount):\n    order = Order.objects.filter(pk=order_id).first()\n    order.total -= amount\n    order.save(update_fields=[\"total\"])\n    Payment.objects.create(order=order, amount=amount)\n")
also("two rows change", PAY + "def move(first_id, second_id, amount):\n    first = Order.objects.get(pk=first_id)\n    second = Order.objects.get(pk=second_id)\n    first.total -= amount\n    second.total += amount\n    first.save()\n    second.save()\n")
also("the payment first", PAY + "def pay(order_id, amount):\n    order = Order.objects.get(pk=order_id)\n    Payment.objects.create(order=order, amount=amount)\n    order.total -= amount\n    order.save()\n")
also("a state, not a number", PAY + "def pay(order_id, amount):\n    order = Order.objects.get(pk=order_id)\n    order.status = \"paid\"\n    order.save()\n    Payment.objects.create(order=order, amount=amount)\n")
also("a new row and its lines", PAY + "def place(rows):\n    order = Order.objects.create(status=\"new\")\n    for row in rows:\n        Payment.objects.create(order=order, amount=row[\"amount\"])\n    return order\n")

again("UNBOUNDED_RETRY")
CLIENT = "import time\n\nimport requests\n\n\n"
also("the function calls itself", CLIENT + "def load(url):\n    try:\n        return requests.get(url, timeout=5).json()\n    except requests.RequestException:\n        time.sleep(1)\n        return load(url)\n")
also("a flag", CLIENT + "def load(url):\n    answer = None\n    while answer is None:\n        try:\n            answer = requests.get(url, timeout=5).json()\n        except requests.RequestException:\n            time.sleep(1)\n    return answer\n")
also("continue in the handler", CLIENT + "def load(url):\n    while True:\n        try:\n            answer = requests.get(url, timeout=5)\n        except requests.RequestException:\n            time.sleep(1)\n            continue\n        return answer.json()\n")
also("itertools.count", "import itertools\n" + CLIENT + "def load(url):\n    for number in itertools.count():\n        try:\n            return requests.get(url, timeout=5).json()\n        except requests.RequestException:\n            time.sleep(number)\n")

again("EXTERNAL_IN_TRANSACTION")
SEND = "import requests\nfrom django.db import transaction\n\n\n"
also("a decorator", SEND + "@transaction.atomic\ndef send(order):\n    order.save()\n    requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)\n")
also("a helper calls the service", SEND + "def tell(order):\n    requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)\n\n\ndef send(order):\n    with transaction.atomic():\n        order.save()\n        tell(order)\n")
also("a client of the project", "from django.db import transaction\n\nfrom shop.erp import push_order\n\n\ndef send(order):\n    with transaction.atomic():\n        order.save()\n        push_order(order)\n", {"shop/erp.py": "import requests\n\n\ndef push_order(order):\n    requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)\n"})
also("a mail", "from django.core.mail import send_mail\nfrom django.db import transaction\n\n\ndef send(order):\n    with transaction.atomic():\n        order.save()\n        send_mail(\"Your order\", \"It is on its way\", \"a@shop\", [order.email])\n")

SERIALIZER = "from rest_framework import serializers, viewsets\n\nfrom shop.models import Customer, Order\n\n\n"
again("DRF_N_PLUS_ONE")
SHOW = "\n\nclass OrderViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Order.objects.all()\n    serializer_class = RowSerializer\n"
also("a nested serializer", SERIALIZER + "class CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = [\"id\", \"name\"]\n\n\nclass RowSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = [\"id\", \"customer\"]\n" + SHOW)
also("a method field reads the relation", SERIALIZER + "class RowSerializer(serializers.ModelSerializer):\n    customer_name = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Order\n        fields = [\"id\", \"customer_name\"]\n\n    def get_customer_name(self, order):\n        return order.customer.name\n" + SHOW)
also("a text field of a relation", SERIALIZER + "class RowSerializer(serializers.ModelSerializer):\n    customer = serializers.StringRelatedField()\n\n    class Meta:\n        model = Order\n        fields = [\"id\", \"customer\"]\n" + SHOW.replace("Order.objects.all()", "Order.objects.order_by(\"pk\")"),
     {"shop/models.py": "from django.db import models\n\n\nclass Region(models.Model):\n    name = models.CharField(max_length=50)\n\n\nclass Customer(models.Model):\n    name = models.CharField(max_length=100)\n    region = models.ForeignKey(Region, on_delete=models.CASCADE)\n\n    def __str__(self):\n        return self.name\n\n\nclass Order(models.Model):\n    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name=\"orders\")\n    total = models.IntegerField(default=0)\n    status = models.CharField(max_length=20)\n"})
also("the lines of each row", SERIALIZER.replace("Customer, Order", "Line, Order") + "class LineSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Line\n        fields = [\"id\", \"amount\"]\n\n\nclass RowSerializer(serializers.ModelSerializer):\n    lines = LineSerializer(many=True)\n\n    class Meta:\n        model = Order\n        fields = [\"id\", \"lines\"]\n" + SHOW)
also("get_queryset", SERIALIZER + "class RowSerializer(serializers.ModelSerializer):\n    customer_name = serializers.CharField(source=\"customer.name\")\n\n    class Meta:\n        model = Order\n        fields = [\"id\", \"customer_name\"]\n\n\nclass OrderViewSet(viewsets.ReadOnlyModelViewSet):\n    serializer_class = RowSerializer\n\n    def get_queryset(self):\n        return Order.objects.filter(total__gt=0)\n")
also("a serializer made by hand", SERIALIZER.replace("from rest_framework import serializers, viewsets\n", "from rest_framework import serializers\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n") + "class RowSerializer(serializers.ModelSerializer):\n    customer_name = serializers.CharField(source=\"customer.name\")\n\n    class Meta:\n        model = Order\n        fields = [\"id\", \"customer_name\"]\n\n\nclass OrderList(APIView):\n    def get(self, request):\n        return Response(RowSerializer(Order.objects.filter(status=\"paid\"), many=True).data)\n")

again("SERIALIZER_QUERY")
FIELD = "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    has_orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = [\"id\", \"has_orders\"]\n\n"
also("exists", FIELD + "    def get_has_orders(self, customer):\n        return customer.orders.exists()\n")
also("a query of the model", FIELD + "    def get_has_orders(self, customer):\n        return Order.objects.filter(customer=customer).exists()\n")
also("the last row", FIELD + "    def get_has_orders(self, customer):\n        order = customer.orders.order_by(\"-created_at\").first()\n        return order.total if order else None\n")
also("to_representation", "from rest_framework import serializers\n\nfrom shop.models import Customer\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = [\"id\"]\n\n    def to_representation(self, instance):\n        data = super().to_representation(instance)\n        data[\"orders\"] = instance.orders.count()\n        return data\n")
also("a helper of the serializer", FIELD + "    def get_has_orders(self, customer):\n        return self.count_orders(customer) > 0\n\n    def count_orders(self, customer):\n        return Order.objects.filter(customer=customer).count()\n")
also("a method of the model", FIELD + "    def get_has_orders(self, customer):\n        return customer.has_orders()\n",
     {"shop/models.py": "from django.db import models\n\n\nclass Customer(models.Model):\n    name = models.CharField(max_length=100)\n\n    def has_orders(self):\n        return self.orders.filter(status=\"paid\").exists()\n\n\nclass Order(models.Model):\n    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name=\"orders\")\n    total = models.IntegerField(default=0)\n    status = models.CharField(max_length=20)\n"})
also("the field with a method name", FIELD.replace("SerializerMethodField()", "SerializerMethodField(method_name=\"orders_exist\")") + "    def orders_exist(self, customer):\n        return customer.orders.exists()\n")

again("TEST_SKIPPED")
SKIP = "import unittest\n\nimport pytest\n\n\n"
also("unittest.skip", SKIP + "class OrderTests(unittest.TestCase):\n    @unittest.skip(\"broken\")\n    def test_total(self):\n        self.assertEqual(1 + 1, 2)\n")
also("the whole class", SKIP + "@pytest.mark.skip\nclass TestOrders:\n    def test_total(self):\n        assert 1 + 1 == 2\n")
also("skip in the body", SKIP + "def test_total():\n    pytest.skip(\"broken\")\n    assert 1 + 1 == 2\n")
also("skipTest", SKIP + "class OrderTests(unittest.TestCase):\n    def test_total(self):\n        self.skipTest(\"broken\")\n        self.assertEqual(1 + 1, 2)\n")
also("the whole module", SKIP.rstrip() + "\n\npytestmark = pytest.mark.skip(\"broken\")\n\n\ndef test_total():\n    assert 1 + 1 == 2\n")
also("a condition that is always true", SKIP + "@pytest.mark.skipif(True, reason=\"broken\")\ndef test_total():\n    assert 1 + 1 == 2\n")
also("expected to fail", SKIP + "@pytest.mark.xfail\ndef test_total():\n    assert 1 + 1 == 3\n")

again("ASYNC_MISUSE")
also("a method", "class Shop:\n    async def refresh(self, item):\n        return item\n\n    async def handle(self, item):\n        self.refresh(item)\n        return item\n")
also("another module", "from shop.refresh import refresh\n\n\nasync def handle(item):\n    refresh(item)\n    return item\n", {"shop/refresh.py": "async def refresh(item):\n    return item\n"})

again("BLOCKING_IN_ASYNC")
also("a helper of the module", "from shop.models import Order\n\n\ndef load(pk):\n    return Order.objects.get(pk=pk)\n\n\nasync def profile(request):\n    return load(request.GET[\"id\"])\n")
also("a loop over a queryset", "from shop.models import Order\n\n\nasync def names(request):\n    return [order.status for order in Order.objects.filter(total__gt=0)]\n")
also("save", "from shop.models import Order\n\n\nasync def close(request):\n    order = await Order.objects.aget(pk=request.GET[\"id\"])\n    order.status = \"closed\"\n    order.save()\n    return order\n")
