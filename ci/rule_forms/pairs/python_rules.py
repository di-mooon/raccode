"""Rules about errors, resources, tests, contracts and code that nobody needs."""
from rule_forms.pairs import also, harmless, harmless_places, repaired, rule

rule("ERROR_LOST_CAUSE", "app/service.py", '''class SearchError(Exception):
    pass


def search(embed, text):
    try:
        return embed(text)
    except Exception:
        raise SearchError("search failed") from None  # <-
''')
repaired("from the error", ("    except Exception:", "    except Exception as error:"), (" from None", " from error"))
repaired("the error in the text and the log", ("    except Exception:\n", "    except Exception as error:\n        logging.exception(\"embedding failed\")\n"), ("\"search failed\"", "\"search failed: {}\".format(error)"), ("class SearchError", "import logging\n\n\nclass SearchError"))
repaired("no from None: the context stays", (" from None", ""))
repaired("the error goes on as it is", ("        raise SearchError(\"search failed\") from None", "        raise"))
repaired("the error as an argument", ("    except Exception:", "    except Exception as error:"), ("SearchError(\"search failed\")", "SearchError(\"search failed\", error)"))
harmless("the text names the whole cause", ("    except Exception:", "    except KeyError:"), ("\"search failed\"", "\"no key {}\".format(text)"))
harmless_places("test", "generated")

rule("SWALLOWED_ERROR", "app/pay.py", """import logging

logger = logging.getLogger(__name__)


def finish_payment(order, charge):
    try:
        receipt = charge(order)
    except Exception:  # <-
        logger.exception("charge failed")
    order.receipt = receipt
    return order
""")
LOGGED = "        logger.exception(\"charge failed\")\n"
repaired("raised again", (LOGGED, LOGGED + "        raise\n"))
repaired("another error", (LOGGED, LOGGED + "        raise RuntimeError(order.pk) from None\n"))
repaired("the function ends", (LOGGED, LOGGED + "        return None\n"))
repaired("a value for this case", (LOGGED, LOGGED + "        receipt = None\n"))
repaired("a value before the try", ("    try:\n", "    receipt = None\n    try:\n"))
repaired("the rest in the else", ("    order.receipt = receipt\n", "    else:\n        order.receipt = receipt\n"))
repaired("no handler", ("    try:\n        receipt = charge(order)\n    except Exception:\n" + LOGGED, "    receipt = charge(order)\n"))
repaired("the error goes to the caller", (LOGGED, LOGGED + "        order.failed = True\n        return order\n"))
harmless("only a side effect", ("receipt = charge(order)", "charge(order)"), ("    order.receipt = receipt\n", ""))
harmless_places("generated")

WRITING = "    handle = open(path, \"w\")\n    for row in rows:\n        handle.write(render(row))\n    handle.close()\n"
rule("CONTEXT_MANAGER", "app/files.py", """from app.pages import render


def export(path, rows):
    handle = open(path, "w")  # <-
    for row in rows:
        handle.write(render(row))
    handle.close()
""", {"app/__init__.py": "", "app/pages.py": "def render(row):\n    return str(row[\"name\"])\n"})
repaired("with", (WRITING, "    with open(path, \"w\") as handle:\n        for row in rows:\n            handle.write(render(row))\n"))
repaired("try and finally", (WRITING, "    handle = open(path, \"w\")\n    try:\n        for row in rows:\n            handle.write(render(row))\n    finally:\n        handle.close()\n"))
repaired("contextlib.closing", (WRITING, "    with closing(open(path, \"w\")) as handle:\n        for row in rows:\n            handle.write(render(row))\n"), ("from app.pages", "from contextlib import closing\n\nfrom app.pages"))
repaired("Path.write_text", (WRITING, "    Path(path).write_text(\"\".join(render(row) for row in rows))\n"), ("from app.pages", "from pathlib import Path\n\nfrom app.pages"))
repaired("the caller closes it", ("    handle.close()\n", "    return handle\n"))
repaired("the object keeps it and closes it", ("def export(path, rows):\n" + WRITING, "class Writer:\n    def __init__(self, path):\n        self.handle = open(path, \"w\")\n\n    def __enter__(self):\n        return self\n\n    def write(self, row):\n        self.handle.write(render(row))\n\n    def __exit__(self, *error):\n        self.handle.close()\n"))
repaired("an ExitStack", (WRITING, "    with ExitStack() as stack:\n        handle = stack.enter_context(open(path, \"w\"))\n        for row in rows:\n            handle.write(render(row))\n"), ("from app.pages", "from contextlib import ExitStack\n\nfrom app.pages"))
harmless_places("generated")

rule("VALIDATOR_CHECKS_NOTHING", "app/checks.py", '''def validate_port(port):  # <-
    return port
''')
repaired("a check that raises", ("    return port", "    if not 0 < int(port) < 65536:\n        raise ValueError(port)\n    return port"))
repaired("another function checks", ("    return port", "    check_range(port, 1, 65535)\n    return port"), ("def validate_port", "def check_range(value, low, high):\n    if not low <= int(value) <= high:\n        raise ValueError(value)\n\n\ndef validate_port"))
repaired("an answer true or false", ("    return port", "    return 0 < int(port) < 65536"))
repaired("a pattern", ("    return port", "    if not re.fullmatch(r\"\\d{1,5}\", port):\n        raise ValueError(port)\n    return port"), ("def validate_port", "import re\n\n\ndef validate_port"))
repaired("a validator of a library", ("    return port", "    MaxValueValidator(65535)(int(port))\n    return port"), ("def validate_port", "from django.core.validators import MaxValueValidator\n\n\ndef validate_port"))
repaired("the base class checks first", ("def validate_port(port):\n    return port", "class PortForm(BaseForm):\n    def validate_port(self, port):\n        return super().validate_port(port)"), ("class PortForm", "from app.base import BaseForm\n\n\nclass PortForm"), {"app/base.py": "class BaseForm:\n    def validate_port(self, port):\n        if int(port) > 65535:\n            raise ValueError(port)\n        return port\n"})
harmless_places("generated")

rule("ASSERT_SWALLOWED", "tests/test_orders.py", '''def test_total():
    try:
        assert 1 == 2
    except AssertionError:  # <-
        pass
''')
repaired("no handler", ("    try:\n        assert 1 == 2\n    except AssertionError:\n        pass", "    assert 1 == 1"))
repaired("pytest.raises", ("    try:\n        assert 1 == 2\n    except AssertionError:\n        pass", "    with pytest.raises(AssertionError):\n        assert 1 == 2"), ("def test_total", "import pytest\n\n\ndef test_total"))
repaired("raised again with more text", ("    except AssertionError:\n        pass", "    except AssertionError as error:\n        raise AssertionError(\"totals differ\") from error"))
repaired("another error is expected", ("        assert 1 == 2\n    except AssertionError:", "        int(\"x\")\n    except ValueError:"))
repaired("the handler cleans up and raises", ("        pass", "        print(\"dump\")\n        raise"))
harmless("a program that retries a check", lambda path, text: ("app/orders.py", text.replace("test_total", "wait_total").replace("        pass", "        return False")))

rule("TEST_SKIPPED", "tests/test_orders.py", '''import pytest


@pytest.mark.skip  # <-
def test_total():
    assert 1 + 1 == 2
''')
repaired("the test runs", ("@pytest.mark.skip\n", ""), ("import pytest\n\n\n", ""))
repaired("skipped on one platform with a reason", ("@pytest.mark.skip\n", "@pytest.mark.skipif(sys.platform == \"win32\", reason=\"no fork on Windows\")\n"), ("import pytest\n", "import sys\n\nimport pytest\n"))
repaired("needs a program that is not there", ("@pytest.mark.skip\n", "@pytest.mark.skipif(shutil.which(\"docker\") is None, reason=\"needs docker\")\n"), ("import pytest\n", "import shutil\n\nimport pytest\n"))
repaired("a module that is not installed", ("@pytest.mark.skip\n", ""), ("import pytest\n", "import pytest\n\npytest.importorskip(\"psycopg\")\n"))
repaired("a database that lacks the feature", ("@pytest.mark.skip\ndef test_total():\n", "def test_total():\n    if not connection.features.supports_json_field:\n        pytest.skip(\"no JSON in this database\")\n"), ("import pytest\n", "import pytest\nfrom django.db import connection\n"))

rule("MOCK_RECURSION", "tests/test_orders.py", '''from unittest.mock import patch

from payments import stripe_service


def test_retry(event):
    with patch.object(stripe_service, "charge", side_effect=lambda order: stripe_service.charge(order)):  # <-
        stripe_service.handle(event)
''')
repaired("the real function is kept before", ("    with patch", "    real = stripe_service.charge\n    with patch"), ("lambda order: stripe_service.charge(order)", "lambda order: real(order)"))
repaired("wraps", ("side_effect=lambda order: stripe_service.charge(order)", "wraps=stripe_service.charge"))
repaired("a fixed answer", ("side_effect=lambda order: stripe_service.charge(order)", "return_value=True"))
repaired("a list of answers", ("side_effect=lambda order: stripe_service.charge(order)", "side_effect=[True, False]"))
repaired("the real one kept on the module level", ("def test_retry", "REAL_CHARGE = stripe_service.charge\n\n\ndef test_retry"), ("lambda order: stripe_service.charge(order)", "REAL_CHARGE"))

rule("CHANGED_RETURN", "app/items.py", '''def get_items() -> dict:
    return {}  # <-
''', {"app/items.py": "def get_items() -> list:\n    return []\n", "app/services.py": "from app.items import get_items\n\n\ndef first():\n    return get_items()[0]\n"})
repaired("the callers changed too", {"app/services.py": "from app.items import get_items\n\n\ndef first():\n    return next(iter(get_items().values()))\n"})
repaired("a new function for the new kind", ("def get_items() -> dict:\n    return {}", "def get_items() -> list:\n    return list(items_by_name().values())\n\n\ndef items_by_name() -> dict:\n    return {}"), {"app/services.py": "from app.items import get_items, items_by_name\n\n\ndef first():\n    return get_items()[0] or items_by_name()\n"})
repaired("the kind stays", ("-> dict:\n    return {}", "-> list:\n    return [1]"))
repaired("no caller is left", {"app/services.py": "def first():\n    return 1\n"})
repaired("the wrapper of the caller turns it into a list", {"app/services.py": "from app.items import get_items\n\n\ndef first():\n    return list(get_items().values())[0]\n"})
harmless_places("generated")

rule("OPTION_NEVER_PASSED", "app/utils.py", '''def rows(source, limit=0):  # <-
    found = list(source)
    if limit:
        return found[:limit]
    return found


def names(source):
    return [row.name for row in rows(source)]


def ids(source):
    return [row.pk for row in rows(source)]
''')
repaired("the option is gone", (", limit=0", ""), ("    if limit:\n        return found[:limit]\n", ""))
repaired("a caller passes it by name", ("    return [row.pk for row in rows(source)]", "    return [row.pk for row in rows(source, limit=10)]"))
repaired("a caller passes it by position", ("    return [row.pk for row in rows(source)]", "    return [row.pk for row in rows(source, 10)]"))
repaired("a caller in another file passes it", {"app/report.py": "from app.utils import rows\n\nTOP = rows([], limit=5)\n"})
repaired("a caller passes a dict of options", ("def ids(source):\n    return [row.pk for row in rows(source)]", "def ids(source, **options):\n    return [row.pk for row in rows(source, **options)]"))
repaired("partial passes it", ("def ids", "top = partial(rows, limit=3)\n\n\ndef ids"), ("def rows", "from functools import partial\n\n\ndef rows"))
harmless("a parameter that the framework gives", ("def rows(source, limit=0)", "@receiver(post_save)\ndef rows(source, limit=0)"), ("@receiver", "from django.db.models.signals import post_save\nfrom django.dispatch import receiver\n\n\n@receiver"))
harmless_places("generated")

rule("UNUSED_NEW_CODE", "app/prices.py", '''def price_with_tax(price):  # <-
    return round(price * 1.21, 2)


def price_text(price):
    return "{} EUR".format(price)
''', {"app/pages.py": "from app.prices import price_text\n\n\ndef page(order):\n    return price_text(order.price)\n"})
repaired("used in the same file", ("format(price)", "format(price_with_tax(price))"))
repaired("used in another file", {"app/pages.py": "from app.prices import price_text, price_with_tax\n\n\ndef page(order):\n    return price_text(price_with_tax(order.price))\n"})
repaired("used through the module", {"app/pages.py": "from app import prices\n\n\ndef page(order):\n    return prices.price_text(prices.price_with_tax(order.price))\n"})
repaired("registered by a decorator", ("def price_with_tax", "@register.filter\ndef price_with_tax"), ("@register", "from django import template\n\nregister = template.Library()\n\n\n@register"))
repaired("named in a text for the framework", {"config/settings.py": "PRICE_FUNCTION = \"app.prices.price_with_tax\"\n"})
repaired("removed", ("def price_with_tax(price):\n    return round(price * 1.21, 2)\n\n\n", ""))
repaired("the entry of a table of functions", ("def price_text", "KINDS = {\"tax\": price_with_tax}\n\n\ndef price_text"), ("format(price)", "format(KINDS[\"tax\"](price))"))
harmless_places("generated")

rule("WRAPPER_FUNCTION", "app/rekey.py", '''from app.host import client_address


def user_address(request):  # <-
    return client_address(request)


def log(request):
    return user_address(request)
''', {"app/host.py": "def client_address(request):\n    return request.META[\"REMOTE_ADDR\"]\n"})
repaired("the callers call the function itself", ("def user_address(request):\n    return client_address(request)\n\n\n", ""), ("return user_address(request)", "return client_address(request)"))
repaired("it adds a check", ("    return client_address(request)", "    if request.user.is_anonymous:\n        return \"\"\n    return client_address(request)"))
repaired("it fixes an argument", ("client_address(request)", "client_address(request, trusted=True)"), {"app/host.py": "def client_address(request, trusted=False):\n    return request.META[\"REMOTE_ADDR\" if trusted else \"HTTP_X\"]\n"})
repaired("it changes the result", ("return client_address(request)", "return client_address(request).split(\":\")[0]"))
repaired("it adds a cache", ("def user_address", "@lru_cache\ndef user_address"), ("from app.host", "from functools import lru_cache\n\nfrom app.host"))
harmless("the method of a base class", ("def user_address(request):\n    return client_address(request)", "class Rekey(Base):\n    def user_address(self, request):\n        return client_address(request)"), ("return user_address(request)", "return Rekey().user_address(request)"), ("class Rekey", "class Base:\n    def user_address(self, request):\n        raise NotImplementedError\n\n\nclass Rekey"))
harmless_places("generated")

rule("WRAPPER_CLASS", "app/clients.py", '''class OrderFinder:  # <-
    def find(self, orders, pk):
        return orders.get(pk=pk)


def order(orders, pk):
    return OrderFinder().find(orders, pk)
''')
repaired("a function instead", ("class OrderFinder:\n    def find(self, orders, pk):\n        return orders.get(pk=pk)", "def find(orders, pk):\n    return orders.get(pk=pk)"), ("OrderFinder().find", "find"))
repaired("the class keeps state", ("    def find(self, orders, pk):\n        return orders.get(pk=pk)", "    def __init__(self):\n        self.seen = []\n\n    def find(self, orders, pk):\n        self.seen.append(pk)\n        return orders.get(pk=pk)"))
repaired("two methods that share the state", ("    def find(self, orders, pk):\n        return orders.get(pk=pk)", "    def __init__(self, orders):\n        self.orders = orders\n\n    def find(self, pk):\n        return self.orders.get(pk=pk)\n\n    def last(self):\n        return self.orders.last()"), ("OrderFinder().find(orders, pk)", "OrderFinder(orders).find(pk)"))
repaired("one of several kinds with one interface", ("class OrderFinder:", "class Finder:\n    def find(self, orders, pk):\n        raise NotImplementedError\n\n\nclass OldFinder(Finder):\n    def find(self, orders, pk):\n        return orders.filter(old=True).get(pk=pk)\n\n\nclass OrderFinder(Finder):"), ("OrderFinder().find", "(OldFinder if pk < 10 else OrderFinder)().find"))
repaired("called in place", ("class OrderFinder:\n    def find(self, orders, pk):\n        return orders.get(pk=pk)\n\n\n", ""), ("OrderFinder().find(orders, pk)", "orders.get(pk=pk)"))
harmless_places("generated")

VIEW = '''from django.contrib.auth.decorators import login_required

from shop.models import Order


@login_required
def order_dump(request, order_id):  # <-
    return Order.objects.get(pk=order_id, user=request.user)
'''
BASE = {"shop/models.py": '''from django.conf import settings
from django.db import models


class Order(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
''', "shop/urls.py": '''from django.urls import path

from shop import views

urlpatterns = [path("orders/<int:order_id>/", views.order_dump, name="order-dump")]
''', "shop/tests/test_health.py": '''def test_health(client):
    assert client.get("/health/").status_code == 200
'''}
DENIED = '''from django.urls import reverse

from shop.models import Order


def test_order_of_another_user(client, other_user, order):
    client.force_login(other_user)
    assert client.get({}).status_code == {}
'''
rule("ENDPOINT_TESTS", "shop/views.py", VIEW, BASE)
repaired("a test with 404 by reverse", {"shop/tests/test_orders.py": DENIED.format("reverse(\"order-dump\", args=[order.pk])", "404")})
repaired("a test with 403 by the address", {"shop/tests/test_orders.py": DENIED.format("\"/orders/{}/\".format(order.pk)", "403")})
repaired("an f-string address", {"shop/tests/test_orders.py": DENIED.format("f\"/orders/{order.pk}/\"", "404")})
repaired("a TestCase with assertEqual", {"shop/tests/test_orders.py": "from django.test import TestCase\nfrom django.urls import reverse\n\n\nclass OrderTest(TestCase):\n    def test_foreign_order(self):\n        self.client.force_login(self.other)\n        response = self.client.get(reverse(\"order-dump\", kwargs={\"order_id\": self.order.pk}))\n        self.assertEqual(response.status_code, 404)\n"})
repaired("the status from a constant", {"shop/tests/test_orders.py": DENIED.format("reverse(\"order-dump\", args=[order.pk])", "HTTPStatus.NOT_FOUND").replace("from django.urls", "from http import HTTPStatus\n\nfrom django.urls")})
repaired("the address from a helper of the tests", {"shop/tests/test_orders.py": DENIED.format("url(order)", "404").replace("def test_order", "def url(order):\n    return reverse(\"order-dump\", args=[order.pk])\n\n\ndef test_order")})
harmless("a public page", ("@login_required\n", ""), ("get(pk=order_id, user=request.user)", "count()"), (", order_id", ""))

rule("DEAD_CHECK/never", "shop/closing.py", '''def settle(order, data):
    order.status = "paid"
    order.total = data["total"]
    if order.status == "new":  # <-
        order.number = None
    order.save()
''')
also("asked again after an early return", "def names(rows):\n    if not rows:\n        return []\n    found = [row.name for row in rows]\n    if not rows:\n        found.append(\"nobody\")\n    return found\n")
also("a flag that is never set", "def send(orders, mail):\n    is_sent = False\n    for order in orders:\n        mail.send(order.email)\n    if is_sent:\n        return \"sent\"\n    return \"nothing to send\"\n")
also("a counter that never grows", "def load(rows, store):\n    errors = 0\n    for row in rows:\n        try:\n            store.add(row)\n        except ValueError:\n            continue\n    if errors > 0:\n        return \"{} rows failed\".format(errors)\n    return \"ok\"\n")
also("two values at once", "def label(order):\n    if order.status == \"new\" and order.status == \"paid\":\n        return \"open\"\n    return \"closed\"\n")
also("the other answer inside the branch", "def price(order):\n    if order.is_paid:\n        total = order.total\n        if not order.is_paid:\n            total = 0\n        return total\n    return None\n")
also("a list that stays empty", "def check(rows):\n    errors = []\n    for row in rows:\n        if row.total < 0:\n            row.total = 0\n    if errors:\n        return errors\n    return None\n")
also("a result that is None only", "def find(rows, name):\n    found = None\n    for row in rows:\n        if row.name == name:\n            break\n    if found is not None:\n        return found.pk\n    return 0\n")
repaired("asked before the value is written", "def settle(order, data):\n    if order.status == \"new\":\n        order.number = None\n    order.status = \"paid\"\n    order.total = data[\"total\"]\n    order.save()\n")
repaired("the old value is kept", ("    order.status = \"paid\"\n", "    before = order.status\n    order.status = \"paid\"\n"), ("if order.status ==", "if before =="))
repaired("the check is deleted", ("    if order.status == \"new\":\n        order.number = None\n", ""))
repaired("the value comes from outside", ("order.status = \"paid\"", "order.status = data[\"status\"]"))
repaired("written only in one branch", ("    order.status = \"paid\"\n", "    if data[\"is_paid\"]:\n        order.status = \"paid\"\n"))
repaired("read again from the database", ("    if order.status", "    order.refresh_from_db()\n    if order.status"))
repaired("another field was meant", ("if order.status == \"new\"", "if order.kind == \"new\""))
harmless("a call changes the object", ("    if order.status", "    order.apply(data)\n    if order.status"))
harmless("the flag is set in the loop", "def send(orders, mail):\n    is_sent = False\n    for order in orders:\n        mail.send(order.email)\n        is_sent = True\n    if is_sent:\n        return \"sent\"\n    return \"nothing to send\"\n")
harmless("the counter grows in a nested function", "def load(rows, store):\n    errors = 0\n\n    def add(row):\n        nonlocal errors\n        if not store.add(row):\n            errors += 1\n    for row in rows:\n        add(row)\n    if errors > 0:\n        return \"{} rows failed\".format(errors)\n    return \"ok\"\n")
harmless("switched off on purpose", ("if order.status == \"new\"", "if False"))
harmless_places("test")
