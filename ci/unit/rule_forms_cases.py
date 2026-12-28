"""Code for test_rule_forms_check.py, found by a check that tried to break the transformations.

REFUSED: (transformation, code with the marked line, other files): the new code would do something else, or it is in doubt.
KEPT: the same, but the transformation has a right way to write it.
NOTICED: (before, after): changes of meaning the trace has to see."""

HEAD = "import requests\nfrom shop.models import Order\nfrom shop import tasks\n\n\n"


def body(*lines, given="order"):
    """A function of these lines behind the imports."""
    return HEAD + "def step({}):\n".format(given) + "".join("    {}\n".format(line) for line in lines)


REFUSED = [
    ("arguments-from-dict", body("return Order.objects.filter(pk=order.pk).first() if order else None  # <-"), {}),
    ("arguments-from-dict", body("return order and tasks.get(pk=order.parent.pk)  # <-"), {}),
    ("arguments-from-dict", body("return form.save().send(pk=form.instance.pk)  # <-", given="form"), {}),
    ("inline-variable", HEAD + '''_client = None


def step(order):
    global _client
    _client = tasks.Client()  # <-
    return _client
''', {}),
    ("inline-variable", body("saved = form.save()  # <-", "return tasks.render(form.instance.pk, saved)", given="form"), {}),
    ("inline-variable", body("ids = {row.pk for row in order}  # <-", 'return tasks.log(f"ids {ids}")'), {}),
    ("inline-variable", body("total = order.total()  # <-", 'return tasks.log(f"{total=}")'), {}),
    ("helper-loop-body", body("for row in order:", "    tasks.on_commit(lambda: tasks.send(row.pk))  # <-"), {}),
    ("helper-loop-body", body("later = []", "for row in order:", "    later.append(lambda: tasks.send(row.pk))  # <-", "for run in later:", "    run()"), {}),
    ("helper-other-module", '''from shop import tasks
try:
    import ujson as json
except ImportError:
    json = None


def step(order):
    data = json.dumps(order.data)  # <-
    return data
''', {}),
    ("helper-other-module", '''from shop import tasks
try:
    import ujson as json
except ImportError:
    import json


def step(order):
    data = json.dumps(order.data)  # <-
    return data
''', {}),
    ("helper-other-module", body("logger = tasks.getLogger(__name__)  # <-", "logger.info(order)"), {}),
    ("for-to-comprehension", body("seen = {}", "for row in order:", "    if row.pk not in seen:", "        seen[row.pk] = row.name  # <-", "return seen"), {}),
    ("for-to-comprehension", body("for row in order:", "    session.add(row.pk)  # <-", "session.commit()", given="order, session"), {}),
    ("for-to-comprehension", body("try:", "    names = []", "    for row in order:", "        names.append(tasks.parse(row))  # <-", "except ValueError:", "    tasks.log(names)"), {}),
    ("comprehension-to-for", body("names = None", "try:", "    names = [tasks.parse(row) for row in order]  # <-", "except ValueError:", "    tasks.log(1)", "return names"), {}),
    ("comprehension-to-for", body("names = None", "try:", "    names = [tasks.p(row) for row in order]  # <-", "except ValueError:", "    tasks.log(1)", "return names"), {}),
    ("comprehension-to-for", body("tasks.start(order)", "names = [tasks.pk for tasks in order]  # <-", "return names"), {}),
    ("for-to-while", body("rows = tasks.reader(order)", "for row in rows:", "    header = row  # <-", "    break", "for row in rows:", "    tasks.send(header, row)"), {}),
    ("for-to-while", HEAD + '''def pages(order):
    for number in range(3):
        yield tasks.load(order, number)


def step(order):
    for page in pages(order):
        tasks.save(page)  # <-
        if page.is_last:
            break
''', {}),
    ("for-to-while", body("for row in order.lines:", "    if row.is_empty:", "        order.lines.remove(row)  # <-"), {}),
    ("walrus", body("pair = order.a, order.b  # <-", "if pair:", "    return pair"), {}),
    ("flip-compare", body("return order.status == order.advance()  # <-"), {}),
    ("if-to-match", body("if order.kind == tasks.KINDS[0].name:  # <-", "    return 1", "return 2"), {}),
    ("swap-independent", body("saved = False", "try:", "    order.save()  # <-", "    saved = True", "finally:", "    if not saved:", "        tasks.cleanup(order)"), {}),
    ("swap-independent", body("saved = False", "try:", "    order.store()  # <-", "    saved = True", "finally:", "    if not saved:", "        tasks.cleanup(order)"), {}),
    ("swap-independent", body("old = {**data}  # <-", "data.update(order)", "return tasks.diff(old, data)", given="order, data"), {}),
    ("swap-independent", HEAD + '''ready = False


def step(order):
    global ready
    ready = True  # <-
    tasks.start(order)
''', {}),
    ("swap-independent", HEAD + '''ready = False


def begin(order):
    tasks.start(order, ready)


def step(order):
    global ready
    ready = True  # <-
    begin(order)
''', {}),
    ("format-to-f-string", body('return tasks.log("%s" % order.args)  # <-'), {}),
    ("format-to-f-string", HEAD + '''def pair():
    return (1,)


def step(order):
    return tasks.log("%s" % pair())  # <-
''', {}),
    ("extract-value", HEAD + '''def step(order):
    rows = order.raw("""
        SELECT a  # <-
    """)
    return rows
''', {}),
    ("extract-argument", HEAD + '''def step(order):
    rows = order.execute(tasks.text("""
        SELECT a  # <-
    """)).fetchall()
    return rows
''', {}),
    ("split-chain", HEAD + '''def step(order):
    rows = order.execute(tasks.text("""
        SELECT a  # <-
    """)).fetchall()
    return rows
''', {}),
    ("split-chain", body("return tasks.send(order.status, order.advance().first())  # <-"), {}),
    ("extract-value", HEAD + '''def make(model):
    class Form(tasks.Form):
        kind = 5
        owner = tasks.Field(kind).bind(model)  # <-
    return Form
''', {}),
    ("insert-between", HEAD + '''def make(model):
    class Form(tasks.Form):
        kind = 5
        owner = tasks.Field(kind).bind(model)  # <-
    return Form
''', {}),
    ("helper-same-module", HEAD + '''def make(model):
    class Form(tasks.Form):
        kind = 5
        owner = tasks.Field(kind).bind(model)  # <-
    return Form
''', {}),
    ("extract-value", HEAD + '''def walk(node):
    total = 0
    def visit(item):
        nonlocal total
        total += 1
        return 1
    total += visit(node)  # <-
    return total
''', {}),
    ("keyword-arguments", HEAD + '''def send(rows):
    tasks.send(rows)


def step(order):
    send(row.pk for row in order)  # <-
''', {}),
    ("keyword-arguments", '''from outside.api import notify
from shop import tasks


def step(order):
    return notify(order, 5)  # <-
''', {"shop/other.py": "def notify(user, text):\n    return user\n"}),
    ("keyword-arguments", '''from flask import Response


def step(order):
    return Response(order.text, 404)  # <-
''', {}),
    ("keyword-arguments", HEAD + '''def send(rows):
    tasks.send(rows)


def step(order, send):
    send(order)  # <-
''', {}),
    ("arguments-from-dict", body("return tasks.send(pk=order.a, *order.args, kind=2)  # <-"), {}),
    ("arguments-from-dict", body("return tasks.send(pk=order.a, *order.args)  # <-"), {}),
    ("import-module", '''import config
from shop import tasks


def step(order):
    config.debug = True  # <-
    tasks.a(order)
''', {}),
    ("import-module", '''from shop import views2
from shop import tasks


def step(order):
    return views2.go(order)  # <-
''', {"shop/views2.py": "def go(order):\n    return order.pk\n"}),
    ("import-alias", '''from shop.models import Order


def step(order):
    return Order.objects.get(pk=order)  # <-
''', {"shop/urls.py": "from shop.views import Order\n"}),
    ("import-alias", '''import json
from shop import tasks
try:
    import ujson as json
except ImportError:
    pass


def step(order):
    return json.dumps(order)  # <-
''', {}),
    ("import-inside", '''import json
from shop import tasks
try:
    import ujson as json
except ImportError:
    pass


def step(order):
    return json.dumps(order)  # <-
''', {}),
    ("mixin", '''from django.contrib import admin
from shop import tasks


class OrderAdmin(admin.ModelAdmin):
    def total(self, row):
        return row.lines.count()  # <-
    total.short_description = "Total"
''', {}),
    ("mixin", '''from django.contrib import admin
from shop import tasks


class OrderAdmin(admin.ModelAdmin):
    class Kind(tasks.TextChoices):
        NEW = "new"

    kind = tasks.CharField(choices=Kind.choices)  # <-
''', {}),
    ("mixin", '''from django.contrib import admin
from shop import tasks


class OrderAdmin(admin.ModelAdmin):
    limit = 5  # <-
    limits = [limit, 10]
''', {}),
    ("mixin", '''from django.contrib import admin
from shop import tasks


class OrderAdmin(admin.ModelAdmin):
    def __load(self, row):
        return tasks.load(row)  # <-

    def get(self, row):
        return self.__load(row)
''', {}),
    ("mixin", '''from dataclasses import dataclass
from shop import tasks


@dataclass
class Point:
    x: int
    y: int = 5  # <-


def step(order):
    return tasks.send(Point(order, 2).y)
''', {}),
    ("mixin", '''from enum import Enum
from shop import tasks


class Kind(Enum):
    NEW = "new"  # <-
    OLD = "old"


def step(order):
    return tasks.send(Kind.NEW.value)
''', {}),
    ("mixin", '''from rest_framework import serializers
from shop import tasks


class OrderSerializer(serializers.ModelSerializer):
    owner = serializers.CharField(source="user.email")  # <-

    class Meta:
        fields = ["owner"]

    def get(self, row):
        return tasks.a(row)
''', {}),
    ("mixin", '''from django.db import models
from shop.base import TimeStamped


class Order(TimeStamped):
    owner = models.ForeignKey("User", on_delete=models.CASCADE)  # <-
''', {}),
    ("base-between", '''from django.db import models
from shop.base import TimeStamped


class Order(TimeStamped):
    owner = models.ForeignKey("User", on_delete=models.CASCADE)  # <-
''', {}),
    ("base-between", '''from typing import NamedTuple
from shop import tasks


class Point(NamedTuple):
    x: int  # <-
    y: int


def step(order):
    return tasks.send(Point(order, 2).y)
''', {}),
    ("mixin", '''from typing import NamedTuple
from shop import tasks


class Point(NamedTuple):
    x: int  # <-
    y: int


def step(order):
    return tasks.send(Point(order, 2).y)
''', {}),
    ("base-between", '''from typing import Generic, TypeVar
from shop import tasks
T = TypeVar("T")


class Repo(Generic[T]):
    def load(self, pk):
        return tasks.load(pk)  # <-


class Orders(Repo[int]):
    pass
''', {}),
    ("mixin-other-module", '''from shop import tasks
try:
    import ujson as json
except ImportError:
    import json


class View(tasks.Base):
    def get(self, request):
        return json.dumps(request.data)  # <-
''', {}),
    ("rename-locals", body("row = tasks.first(order)  # <-", 'return tasks.log(f"{row.pk=}")'), {}),
    ("rename-locals", body("row = tasks.first(order)  # <-", 'return tasks.log(f"{row = }")'), {}),
    ("annotated-assignment", HEAD + '''ready = False


def step(order):
    global ready
    ready = tasks.start(order)  # <-
''', {}),
    ("count-compare", body("return order.having(tasks.func.count(order.pk) == 0)  # <-"), {}),
    ("count-compare", body("return order.having(tasks.func.count(order.pk) > 0)  # <-"), {}),
    ("augmented-assignment", body("order = order + 1  # <-", "return order"), {}),
    ("class-view-to-function", '''from rest_framework.views import APIView
from django.urls import path


class Detail(APIView):
    def get(self, request, pk):
        return request.user.get(pk)  # <-


urlpatterns = [path("x", Detail.as_view())]
''', {}),
    ("function-to-staticmethod", HEAD + '''__cache = {}


def step(order):
    return __cache.get(order)  # <-
''', {}),
    ("move-body", HEAD + '''def get_db():
    db = tasks.Session()
    try:
        yield db  # <-
    finally:
        db.close()
''', {}),
    ("helper-same-module", body("tasks.on_commit(lambda: tasks.send(total))  # <-", "total = total + 1", "return total", given="total"), {}),
    ("lambda-to-def", HEAD + '''def step(order):
    return order.annotate(lambda row: row.raw("""a
    b"""))  # <-
''', {}),
    ("helper-loop-body", body("for row in order:", "    def later():", "        tasks.send(1)", "    tasks.on_commit(later)  # <-"), {}),
    ("helper-loop-body", body("for row in order:", "    from shop import slow", "    slow.send(row)  # <-"), {}),
    ("helper-same-module", body("if order.a:", "    first = tasks.x()", "return tasks.show(first) if order.a else tasks.none()  # <-"), {}),
    ("inline-variable", HEAD + '''def make(order):
    class Form(tasks.Form):
        model = tasks.model(order)  # <-
        fields = tasks.fields(model)
    return Form().model
''', {}),
    ("positional-arguments", '''from outside.api import notify


def step(order):
    return notify(user=order, text=5)  # <-
''', {"shop/other.py": "def notify(user, text):\n    return user\n"}),
    ("for-to-while", '''import itertools
from shop import tasks


def step(order):
    for attempt in itertools.count():
        if tasks.ready(order, attempt):  # <-
            return attempt
        if attempt > 3:
            return None
''', {}),
    ("extract-argument", body("return order.total - tasks.show(order.recalculate())  # <-"), {}),
    ("import-module", '''from shop.go import go


def step(order):
    return go(order)  # <-
''', {"shop/__init__.py": "from shop.go import go\n", "shop/go.py": "def go(order):\n    return order.pk\n"}),
    ("import-module", '''from concurrent import futures


def step(order):
    return futures.wait(order)  # <-
''', {}),
    ("else-after-return", body("for row in order:", "    if row.a:", "        tasks.a(row)", "        continue", "    @tasks.b", "    def go():", "        return row", "    tasks.c(go)  # <-", "return 1"), {}),
]
KEPT = [
    ("guard-to-nesting", body("if (row := tasks.first(order)) is None:", "    return None", "return tasks.send(row)  # <-"), {}),
    ("guard-to-nesting", body("if order.kind != (order.other or 5):", "    return", "order.delete()  # <-"), {}),
    ("guard-to-nesting", body("if order.pk not in (order.ids or []):", "    return", "order.delete()  # <-"), {}),
    ("nesting-to-guard", body("if (row := tasks.first(order)) is not None:", "    tasks.send(row)  # <-"), {}),
    ("helper-same-module", HEAD + '''def logged(func):
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)  # <-
        return tasks.log(result)
    return wrapper
''', {}),
    ("helper-other-module", HEAD + '''def logged(func):
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)  # <-
        return tasks.log(result)
    return wrapper
''', {}),
    ("helper-loop-body", HEAD + '''def outer(order):
    def inner(rows):
        for row in rows:
            tasks.send(row, order)  # <-
    return inner
''', {}),
    ("helper-same-module", body("return tasks.show(row, [row.pk for row in row.children.all()])  # <-", given="row"), {}),
    ("for-to-comprehension", body("for row in order:", "    row.append(1)  # <-"), {}),
    ("for-to-comprehension", body("table = {}", "for row in order:", "    table[row.x, row.y] = row.value  # <-", "return table"), {}),
    ("for-to-comprehension", body("table = {}", "for row in order:", "    table[row.x] = row.value, row.y  # <-", "return table"), {}),
    ("for-to-comprehension", body("names = []", "for row in order if order else []:", "    names.append(row.pk)  # <-", "return names"), {}),
    ("for-to-comprehension", body("names = []", "for row in order.a, order.b:", "    names.append(row.pk)  # <-", "return names"), {}),
    ("for-to-comprehension", body("names = other = []", "for row in order:", "    names.append(row.pk)  # <-", "return other"), {}),
    ("for-to-while", body("for row in order.a, order.b:", "    tasks.send(row)  # <-"), {}),
    ("for-enumerate", body("for row in order.a, order.b:", "    tasks.send(row)  # <-"), {}),
    ("guard-to-nesting", body("for row in order:", "    for line in row.lines:", "        if line.bad:", "            break", "    else:", "        if row.old:", "            continue", "        tasks.a(row)  # <-", "    tasks.b(row)"), {}),
    ("if-to-ternary", body("if order.is_new:", "    return order.pk, True  # <-", "else:", "    return order.pk, False"), {}),
    ("if-to-ternary", body("if order.is_new:", "    pair = order.pk, 1  # <-", "else:", "    pair = order.pk, 2", "return pair"), {}),
    ("if-to-ternary", body("if row := tasks.first(order):", "    return row.pk  # <-", "else:", "    return None"), {}),
    ("if-to-ternary", body("if order.a:", "    return order.pk  # <-", "else:", "    return order.pk, 1"), {}),
    ("f-string-to-format", body('name = f"{order.first} {order.last}".strip()  # <-', "return name"), {}),
    ("f-string-to-format", body('name = f"{order.first} {order.last}"[:10]  # <-', "return name"), {}),
    ("f-string-to-format", body('order.write(f"GET {order.path}\\r\\n")  # <-'), {}),
    ("f-string-to-format", body('return tasks.log(f"{order.a, order.b}")  # <-'), {}),
    ("extract-value", body("row = (  # <-", "    Order.objects", "    .filter(a=order)", '    .order_by("pk")[0]', ")", "return row"), {}),
    ("helper-same-module", body("row = (  # <-", "    Order.objects", "    .filter(a=order)", '    .order_by("pk")[0]', ")", "return row"), {}),
    ("extract-argument", body("return tasks.send(order.status, order.advance(order.pk + 1))  # <-"), {}),
    ("extract-argument", body("order.log(old=order.status, new=tasks.show(order.advance()))  # <-"), {}),
    ("extract-argument", body('return tasks.log(f"{len(order.lines.all())=}")  # <-'), {}),
    ("keyword-arguments", HEAD + '''def send(rows):
    tasks.send(rows)


def step(order):
    send((order.a or order.b))  # <-
''', {}),
    ("positional-arguments", HEAD + '''def send(rows, kind):
    tasks.send(rows, kind)


def step(order):
    send(rows=(order.a or order.b), kind=1)  # <-
''', {}),
    ("arguments-from-dict", body("return tasks.send(pk=(order.a or order.b))  # <-"), {}),
    ("import-module", '''import gzip
from shop import tasks


def step(path):
    with gzip.open(path) as source:  # <-
        tasks.a(source)
    with open(path) as source:
        tasks.b(source)
''', {}),
    ("rename-locals", HEAD + '''delay = 5


@tasks.retry(delay)
def step(order):
    delay = order.delay  # <-
    return delay
''', {}),
    ("rename-locals", HEAD + '''limit = 5


def step(order, size=limit):
    limit = order.limit  # <-
    return limit + size
''', {}),
    ("lines-split", body("return tasks.send((order.a or order.b), kind=(order.c or 1), *order.x)  # <-"), {}),
    ("literal-to-constant", body('return tasks.send("a" "b")  # <-'), {}),
    ("extract-value", body("for row in[order.a, order.b]:  # <-", "    tasks.a(row)"), {}),
    ("ternary-to-if", body("return (order.a, 1) if (row := tasks.first()) else (order.b, 2)  # <-"), {}),
    ("else-after-return", body("if order.a:", "    return 1", "# note", "tasks.a()  # <-", "return 2"), {}),
    ("wrap-try", body("if order.a:", "    return tasks.a(order)  # <-", "return 2"), {}),
    ("decorator-to-call", HEAD + '''@tasks.a
@tasks.b(1)
async def step(order):
    return tasks.a(order)  # <-
''', {}),
    ("helper-loop-body", body("for row in order:", "    try:", "        tasks.send(row)  # <-", "    except ValueError as error:", "        tasks.log(error)"), {}),
    ("helper-same-class", HEAD + '''class A(tasks.Base):
    def get(self, row):
        return tasks.show(row, [row.pk for row in self.rows()])  # <-
''', {}),
    ("decorator-to-call", HEAD + '''@(tasks.a or tasks.b)
def step(order):
    return 1  # <-
''', {}),
    ("extract-value", body("yield from tasks.rows(order)  # <-"), {}),
    ("split-chain", HEAD + '''class A(tasks.Base):
    def get(self, row):
        return tasks.x(row).get(row)  # <-
''', {}),
    ("function-view-to-class", '''from rest_framework.decorators import api_view, permission_classes
from shop import tasks


@api_view(["POST"])
@permission_classes([tasks.Admin])
def detail(request, pk=None):
    def inner():
        return request.user
    return inner().get(pk)  # <-
''', {}),
    ("wrap-try", body("try:", "    tasks.a(order)", "except KeyError:", "    if order.b:", "        raise_it = tasks.b(order)  # <-", "    raise", "return 1"), {}),
    ("annotated-signature", HEAD + '''async def step(order, size = 5, *rest, name=None):
    return tasks.a(order, size)  # <-
''', {}),
    ("literal-to-constant", HEAD + '''class A(tasks.Base):
    @tasks.b("x")
    def get(self, row):
        return row.raw("""a
  b""", -5)  # <-
''', {}),
    ("lines-split", body("return tasks.a(lambda a, b=1: a, *order.x, key=lambda: (1, 2), **order.y)  # <-"), {}),
    ("import-inside", HEAD + '''def step(order):
    """Text."""
    global ready
    ready = [Order(pk=pk) for pk in order]  # <-
    return ready
''', {}),
    ("nesting-to-guard", body("while order.x():", "    if not order.a and order.b:", "        tasks.a()  # <-", "        return 1"), {}),
    ("import-relative", '''from shop.models import (
    Order,
    Line,
)


def step(order):
    return Order.objects.get(pk=order)  # <-
''', {}),
    ("decorator-to-call", HEAD + '''def outer(func):
    @tasks.wraps(func)
    def inner(*args):
        return func(*args)  # <-
    return inner
''', {}),
]
NOTICED = [
    (body("row = Order(user=order, total=5)", "row.save()"), body("row = Order(user=order, total=50)", "row.save()")),
    ('''from dataclasses import dataclass


@dataclass
class P:
    x: int
    y: int


def step(order):
    return P(1, 2)
''', '''from dataclasses import dataclass


@dataclass
class P:
    x: int
    y: int


def step(order):
    return P(2, 1)
'''),
    (body("row = tasks.first(order)", "if row is None:", "    tasks.a(order)", "return row"), body("row = tasks.first(order)", "if row is None:", "    tasks.b(1)", "return row")),
    (body("try:", "    return tasks.get(order)", "except tasks.DoesNotExist:", "    tasks.a(order)"), body("try:", "    return tasks.get(order)", "except tasks.DoesNotExist:", "    tasks.b(1)")),
    (body("try:", "    return tasks.get(order)", "except KeyError:", "    tasks.a(order)"), body("try:", "    return tasks.get(order)", "except KeyError:", "    tasks.b(1)")),
    (body("try:", "    return Order.objects.get(pk=order)", "except Order.DoesNotExist:", "    tasks.a(order)"), body("try:", "    return Order.objects.get(pk=order)", "except Order.DoesNotExist:", "    tasks.b(1)")),
    (body("return tasks.a(order, limit)", given="order, limit=5"), body("return tasks.a(order, limit)", given="order, limit=50")),
    ('''import functools
from shop import tasks


@functools.lru_cache
def step(order):
    return tasks.a(order)
''', '''import functools
from shop import tasks


@functools.lru_cache
def step(order):
    return tasks.b(order)
'''),
    ('''import functools
from shop import tasks


class A(tasks.Base):
    @functools.cached_property
    def step(self):
        return tasks.a(self)
''', '''import functools
from shop import tasks


class A(tasks.Base):
    @functools.cached_property
    def step(self):
        return tasks.b(self)
'''),
    ('''import contextlib
from shop import tasks


@contextlib.contextmanager
def step(order):
    yield tasks.a(order)
''', '''import contextlib
from shop import tasks


@contextlib.contextmanager
def step(order):
    yield tasks.b(order)
'''),
    ('''import functools
from shop import tasks


def logged(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        tasks.log(1)
        return func(*args, **kwargs)
    return wrapper


@logged
def step(order):
    return tasks.a(order)
''', '''import functools
from shop import tasks


def logged(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        tasks.log(1)
        return func(*args, **kwargs)
    return wrapper


@logged
def step(order):
    return tasks.b(order)
'''),
    ('''import functools
from shop import tasks


def logged(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        tasks.log(1)
        return func(*args, **kwargs)
    return wrapper


def step(order):
    return tasks.a(order)
''', '''import functools
from shop import tasks


def logged(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        tasks.drop(2)
        return func(*args, **kwargs)
    return wrapper


def step(order):
    return tasks.a(order)
'''),
    ('''from shop import tasks


class A(tasks.Base):
    def get(self, request, *args, **kwargs):
        pk = kwargs['pk']
        return tasks.a(pk)
''', '''from shop import tasks


class A(tasks.Base):
    def get(self, request, *args, **kwargs):
        pk = kwargs['pk']
        return tasks.b(pk)
'''),
    ('''from shop import tasks


class A(tasks.Base):
    def __load(self, pk):
        return tasks.a(pk)
''', '''from shop import tasks


class A(tasks.Base):
    def __load(self, pk):
        return tasks.b(pk)
'''),
    ('''from shop import tasks


class A(tasks.Base):
    class B:
        def load(self, pk):
            return tasks.a(pk)
''', '''from shop import tasks


class A(tasks.Base):
    class B:
        def load(self, pk):
            return tasks.b(pk)
'''),
    ('''from shop import tasks
if tasks.x is not 1:
    def step(order):
        return tasks.a(order)
''', '''from shop import tasks
if tasks.x is not 1:
    def step(order):
        return tasks.b(order)
'''),
    (body("return tasks.map(lambda a, b: tasks.a(a, b))"), body("return tasks.map(lambda a, b: tasks.b(a, b))")),
    ('''from shop import tasks


class A(tasks.APIView):
    permission_classes = [tasks.IsAdmin]

    class Meta:
        fields = ['a']

    def get(self, request):
        return tasks.a(request)
''', '''from shop import tasks


class A(tasks.APIView):

    class Meta:
        fields = ['a']

    def get(self, request):
        return tasks.a(request)
'''),
    ('''from shop import tasks


class A(tasks.APIView):
    permission_classes = [tasks.IsAdmin]

    class Meta:
        fields = ['a']

    def get(self, request):
        return tasks.a(request)
''', '''from shop import tasks


class A(tasks.APIView):
    permission_classes = [tasks.IsAdmin]

    class Meta:
        fields = '__all__'

    def get(self, request):
        return tasks.a(request)
'''),
    ('''from shop import tasks


class A(tasks.APIView):
    permission_classes = [tasks.IsAdmin]

    class Meta:
        fields = ['a']

    def get(self, request):
        return tasks.a(request)
''', '''from shop import tasks


class A(tasks.Other):
    permission_classes = [tasks.IsAdmin]

    class Meta:
        fields = ['a']

    def get(self, request):
        return tasks.a(request)
'''),
    (HEAD + '''@tasks.login
@tasks.exempt
def step(order):
    return tasks.a(order)
''', HEAD + '''@tasks.exempt
@tasks.login
def step(order):
    return tasks.a(order)
'''),
    (HEAD + '''@tasks.login
def one(order):
    return tasks.a(order)


def two(order):
    return tasks.b(order)
''', HEAD + '''def one(order):
    return tasks.a(order)


@tasks.login
def two(order):
    return tasks.b(order)
'''),
    ('''from shop import tasks
urlpatterns = [tasks.view]
''', '''from shop import tasks
urlpatterns = [tasks.other]
'''),
    (body("global ready", "ready = True"), body("global ready", "pass")),
    (body("a = tasks.fetch()", "b = tasks.fetch()", "return tasks.send(a, b)"), body("a = tasks.fetch()", "b = tasks.fetch()", "return tasks.send(b, a)")),
    (body("old = order.status", "order.refresh()", "return tasks.send(old)"), body("order.refresh()", "old = order.status", "return tasks.send(old)")),
    (body("rows = tasks.rows()", "for row in rows:", "    tasks.a(row)", "return 1"), body("rows = tasks.rows()", "list(rows)", "for row in rows:", "    tasks.a(row)", "return 1")),
    (body("raise ValueError('xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx a')"), body("raise ValueError('xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx b')")),
    (body("if isinstance(order, str):", "    tasks.a(order)", "return 1"), body("if isinstance(order, str):", "    tasks.b(order)", "return 1")),
    (body("try:", "    tasks.a(order)", "except ValueError as error:", "    raise tasks.MyError('x') from error"), body("try:", "    tasks.a(order)", "except ValueError as error:", "    raise tasks.MyError('x') from None")),
    (body("for number, row in enumerate(order):", "    if number == 2:", "        tasks.a(row)"), body("for number, row in enumerate(order):", "    if number == 2:", "        tasks.b(row)")),
]
