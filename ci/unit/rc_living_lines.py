"""Small programs in which every line runs (each was executed), though a reader of one function takes some of them for dead: data for
test_rc_decided.py, {what happens: the program}."""
PROGRAMS = {
    "self errors": '''class Checker:
    def check(self, row):
        if row < 0:
            self.errors.append(row)

    def run(self, rows):
        self.errors = []
        for row in rows:
            self.check(row)
        return self.errors


def show(rows):
    errors = Checker().run(rows)
    if errors:
        return "bad"
    return "good"
''',
    "dict alias": '''def collect(rows):
    errors = []
    context = {"errors": errors}
    for row in rows:
        context["errors"].append(row)
    return errors


def show(rows):
    errors = collect(rows)
    if errors:
        return "bad"
    return "good"
''',
    "closure append": '''def walk(rows, visit):
    for row in rows:
        visit(row)


def collect(rows):
    found = []

    def add(row):
        found.append(row)
    walk(rows, add)
    return found


def show(rows):
    found = collect(rows)
    if found:
        return "some"
    return "none"
''',
    "bound append": '''def collect(rows):
    found = []
    add = found.append
    for row in rows:
        add(row)
    return found


def show(rows):
    found = collect(rows)
    if found:
        return "some"
    return "none"
''',
    "dataclass sink": '''from dataclasses import dataclass


@dataclass
class Sink:
    rows: list

    def put(self, row):
        self.rows.append(row)


def collect(rows):
    found = []
    sink = Sink(found)
    for row in rows:
        sink.put(row)
    return found


def show(rows):
    found = collect(rows)
    if found:
        return "some"
    return "none"
''',
    "counter dict update": '''def mark(box, row):
    box.update(bad=row)


def count(rows):
    totals = {}
    totals["bad"] = 0
    for row in rows:
        mark(totals, row)
    return totals["bad"]


def show(rows):
    bad = count(rows)
    if bad:
        return "bad"
    return "good"
''',
    "objects dict": '''class Store:
    def __init__(self):
        self.objects = {}

    def put(self, key, value):
        self.objects[key] = value

    def find(self, key):
        return self.objects.get(key)


def show(key):
    store = Store()
    store.put("a", 1)
    found = store.find(key)
    if found is None:
        return "missing"
    return found
''',
    "inst attr": '''class Client:
    def __init__(self, load=None):
        if load is not None:
            self.load = load

    def load(self, key):
        row = {"key": key}
        return row

    def show(self, key):
        row = self.load(key)
        if row is None:
            return 0
        return row["key"]
''',
    "class attr": '''class Mode:
    name = None


def enable():
    vars(Mode)
    type.__setattr__(Mode, "name", "x")


def current():
    Mode.name = None
    enable()
    return Mode.name


def show():
    name = current()
    if name:
        return "on"
    return "off"
''',
    "own lock swallow": '''class SoftLock:
    def __enter__(self):
        return self

    def __exit__(self, *_rest):
        return True


lock = SoftLock()


def load(path):
    row = None
    with lock:
        row = {"a": path()}
        return row
    return row


def show(path):
    row = load(path)
    if row is None:
        return 0
    return row
''',
    "reload": '''def reload(order):
    order.refresh_from_db()


def pay(order):
    if order.status is None:
        return 0
    reload(order)
    return price(order)


def price(order):
    if order.status is None:
        return 1
    return len(order.status)
''',
    "apply setattr": '''def apply_changes(order, data):
    for key, value in data.items():
        setattr(order, key, value)


def pay(order, data):
    if order.status is None:
        return 0
    apply_changes(order, data)
    return price(order)


def price(order):
    if order.status is None:
        return 1
    return len(order.status)
''',
    "thread done": '''import threading
import time


def work(job):
    job.done = True


def start(job):
    threading.Thread(target=work, args=(job,)).start()


def run(job):
    job.done = False
    start(job)
    return wait(job)


def wait(job):
    time.sleep(1)
    if job.done:
        return "ready"
    return "late"
''',
    "generator later": '''def lines(order):
    if order.total is None:
        yield "empty"
        return
    yield str(order.total)


def show(order):
    if order.total is None:
        return []
    rows = lines(order)
    order.total = None
    return list(rows)
''',
    "task later": '''import asyncio


async def send(order):
    if order.total is None:
        return "empty"
    return str(order.total)


async def show(order):
    if order.total is None:
        return ""
    task = asyncio.create_task(send(order))
    order.total = None
    return await task
''',
    "computed name": '''import sys


def handle_paid(order):
    if order is None:
        return "empty"
    return "paid"


def show():
    return handle_paid({"a": 1})


def main(kind, order):
    return getattr(sys.modules[__name__], "handle_" + kind)(order)
''',
    "enter": '''class Twice(Exception):
    pass


class Guard:
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        if self.name == "busy":
            raise Twice(self.name)
        return self

    def __exit__(self, *_rest):
        return False


def save(row, guard):
    try:
        with guard:
            print(row)
    except Twice:
        return 409
    return 201


def main():
    return save(1, Guard("busy"))
''',
    "enter made": '''class Twice(Exception):
    pass


class Guard:
    def __enter__(self):
        raise Twice(1)

    def __exit__(self, *_rest):
        return False


def save(row):
    try:
        with Guard():
            print(row)
    except Twice:
        return 409
    return 201
''',
    "getitem": '''class Twice(Exception):
    pass


class Rows:
    def __getitem__(self, key):
        raise Twice(key)


def save(key):
    rows = Rows()
    try:
        row = rows[key]
    except Twice:
        return 409
    return row
''',
    "getattr": '''class Twice(Exception):
    pass


class Settings:
    def __getattr__(self, name):
        raise Twice(name)


def save():
    settings = Settings()
    try:
        return settings.colour
    except Twice:
        return 409
''',
    "iter": '''class Twice(Exception):
    pass


class Feed:
    def __iter__(self):
        return self

    def __next__(self):
        raise Twice(1)


def save():
    feed = Feed()
    try:
        for row in feed:
            print(row)
    except Twice:
        return 409
    return 201
''',
    "add": '''class Twice(Exception):
    pass


class Money:
    def __init__(self, unit):
        self.unit = unit

    def __add__(self, other):
        if self.unit != other.unit:
            raise Twice(other.unit)
        return self


def total(one, other):
    try:
        return one + other
    except Twice:
        return None


def main():
    return total(Money("a"), Money("b"))
''',
    "callobj": '''class Twice(Exception):
    pass


class Limit:
    def __call__(self, row):
        raise Twice(row)


class Service:
    def __init__(self):
        self.limit = Limit()

    def save(self, row):
        try:
            self.limit(row)
        except Twice:
            return 1
        return 2
''',
    "post init sub": '''class Twice(Exception):
    pass


class Plugin:
    def __init_subclass__(cls, **words):
        raise Twice(cls)


def main():
    try:
        class Mine(Plugin):
            pass
    except Twice:
        return 1
    return 2
''',
    "argparse": '''class Twice(Exception):
    pass


import argparse


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Twice(message)


def main(words):
    parser = Parser()
    try:
        return parser.parse_args(words)
    except Twice:
        return None
''',
    "html feed": '''class Twice(Exception):
    pass


from html.parser import HTMLParser


class Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        if tag == "script":
            raise Twice(tag)


def is_clean(text):
    parser = Links()
    try:
        parser.feed(text)
    except Twice:
        return False
    return True
''',
    "encoder": '''class Twice(Exception):
    pass


import json


class Encoder(json.JSONEncoder):
    def default(self, value):
        raise Twice(value)


def main(row):
    try:
        return json.dumps(row, cls=Encoder)
    except Twice:
        return None
''',
    "visitor": '''class Twice(Exception):
    pass


import ast


class Names(ast.NodeVisitor):
    def visit_Name(self, node):
        raise Twice(node.id)


def main(tree):
    try:
        Names().visit(tree)
    except Twice:
        return True
    return False
''',
    "drf validate": '''class Twice(Exception):
    pass


from rest_framework import serializers


class RowSerializer(serializers.Serializer):
    name = serializers.CharField()

    def validate_name(self, value):
        if value == "taken":
            raise Twice(value)
        return value


def save(data):
    serializer = RowSerializer(data=data)
    try:
        serializer.is_valid(raise_exception=True)
    except Twice:
        return 409
    return 201
''',
    "generator in try": '''class Twice(Exception):
    pass


def rows():
    yield 1
    raise Twice(1)


def main():
    feed = rows()
    try:
        for row in feed:
            print(row)
    except Twice:
        return 1
    return 2
''',
    "lazy map": '''class Twice(Exception):
    pass


def put(row):
    if row:
        raise Twice(row)
    return row


def main(rows):
    parts = (put(row) for row in rows)
    try:
        return list(parts)
    except Twice:
        return []
''',
    "contextmanager var": '''class Twice(Exception):
    pass


import contextlib


@contextlib.contextmanager
def guard():
    yield
    raise Twice(1)


def main(row):
    lock = guard()
    try:
        with lock:
            print(row)
    except Twice:
        return 1
    return 2
''',
    "await task": '''class Twice(Exception):
    pass


import asyncio


async def put(row):
    raise Twice(row)


async def main(row):
    task = asyncio.create_task(put(row))
    try:
        await task
    except Twice:
        return 1
    return 2
''',
    'import alias': '''### app/m.py
from app.store import Twice
from app.store import put as store_row


def save(row):
    try:
        store_row(row)
    except Twice:
        return 409
    return 201
### app/store.py
class Twice(Exception):
    pass


def check(row):
    if row < 0:
        raise Twice(row)


def put(row):
    check(row)
    return row
''',
    'dj super save': '''### app/models.py
from django.db import models


class Order(models.Model):
    total = models.IntegerField(null=True)
    log = []

    def save(self, *args, **kwargs):
        if self.pk is not None:
            super().save(*args, **kwargs)
            return
        super().save(*args, **kwargs)
        self.announce("new")

    def announce(self, word):
        if self.pk is None:
            self.log.append("not saved")
            return
        self.log.append(word)
''',
    'callback attr': '''class Twice(Exception):
    pass


def check(row):
    if row < 0:
        raise Twice(row)


def save_row(row):
    check(row)
    return row


class Importer:
    def __init__(self, target):
        self.target = target

    def run_one(self, row):
        try:
            self.target(row)
        except Twice:
            return "double"
        return "ok"


def main(row):
    return Importer(save_row).run_one(row)
''',
    'futures append': '''class Twice(Exception):
    pass


from concurrent.futures import ThreadPoolExecutor, as_completed


def check(row):
    if row < 0:
        raise Twice(row)


def work(row):
    check(row)
    return row


def main(rows):
    futures, done = [], []
    with ThreadPoolExecutor(2) as pool:
        for row in rows:
            futures.append(pool.submit(work, row))
        for future in as_completed(futures):
            try:
                done.append(future.result())
            except Twice:
                done.append(None)
    return done
''',
    'sa event': '''class Twice(Exception):
    pass


from sqlalchemy import Column, Integer, event
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    total = Column(Integer)


def check(order):
    if order.total < 0:
        raise Twice(order.total)


def before(mapper, connection, order):
    check(order)


event.listen(Order, "before_insert", before)


def create(session, total):
    session.add(Order(total=total))
    try:
        session.commit()
    except Twice:
        session.rollback()
        return 409
    return 201
''',
    'dj signal': '''### app/models.py
from django.db import models
from django.db.models.signals import pre_save


class LimitReached(Exception):
    pass


class Order(models.Model):
    total = models.IntegerField()


def check_limit(order):
    if order.total > 100:
        raise LimitReached(order.total)


def before_order(sender, instance, **kwargs):
    check_limit(instance)


pre_save.connect(before_order, sender=Order)


def create(total):
    order = Order(total=total)
    try:
        order.save()
    except LimitReached:
        return 409
    return 201
''',
    'prop from field': '''class Order:
    def __init__(self):
        self.lines = 0

    @property
    def note(self):
        return "many" if self.lines > 3 else None


def fill(order, lines):
    if order.note is not None:
        return "full"
    order.lines = lines
    return label(order)


def label(order):
    if order.note is None:
        return "small"
    return order.note
''',
    'relation id': '''### app/models.py
from django.db import models


class Team(models.Model):
    name = models.CharField(max_length=9)


class Player(models.Model):
    team = models.ForeignKey(Team, null=True, on_delete=models.CASCADE)


def join(player, team_id):
    if player.team is not None:
        return "has a team"
    player.team_id = team_id
    return label(player)


def label(player):
    if player.team is None:
        return "free"
    return player.team.name
''',
    'sa flush': '''from sqlalchemy import Column, Integer
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)


def create(session):
    order = Order()
    session.add(order)
    if order.id is not None:
        return "known"
    session.flush()
    return announce(order)


def announce(order):
    if order.id is None:
        return "no number"
    return "order " + str(order.id)
''',
    'dj form save': '''### app/models.py
from django import forms
from django.db import models


class Order(models.Model):
    email = models.CharField(max_length=50, null=True)


class OrderForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = ["email"]


def confirm(order, form):
    if order.email:
        return "has"
    if form.is_valid():
        form.save()
    return send(order)


def send(order):
    if order.email:
        return "sent " + order.email
    return "nowhere"
''',
    'dj values get': '''### app/models.py
from django.db import models


class Order(models.Model):
    total = models.IntegerField(null=True)


def total_of(pk):
    return Order.objects.values_list("total", flat=True).get(pk=pk)


def show(pk):
    total = total_of(pk)
    if total is None:
        return "no total"
    return str(total)
''',
    'getattr dispatch': '''class Form:
    fields = ("name", "email")

    def __init__(self, data):
        self.data = data

    def clean_name(self):
        if not self.data.get("name"):
            self.errors.append("name")

    def clean_email(self):
        if not self.data.get("email"):
            self.errors.append("email")

    def validate(self):
        self.errors = []
        for field in self.fields:
            getattr(self, "clean_" + field)()
        return self.answer()

    def answer(self):
        if self.errors:
            return 400
        return 200
''',
    'steps list': '''class Importer:
    def __init__(self, rows):
        self.rows = rows

    def load(self):
        self.total = len(self.rows)

    def check(self):
        if self.total == 0:
            self.error = "empty"

    def run(self):
        self.error = None
        for step in (self.load, self.check):
            step()
        return self.finish()

    def finish(self):
        if self.error:
            return "failed: " + self.error
        return "done"
''',
    'dj mixin override': '''class BaseList:
    def load(self):
        rows = {"rows": 1}
        return rows

    def show(self):
        rows = self.load()
        if rows is None:
            return "nothing"
        return "rows"


class ClosedMixin:
    def load(self):
        return None


class ClosedList(ClosedMixin, BaseList):
    pass
''',
    'class attr factory': '''class Twice(Exception):
    pass


class CsvParser:
    def __init__(self, text):
        if not text:
            raise Twice(text)
        self.text = text


class Upload:
    parser_class = CsvParser

    def read_text(self, text):
        try:
            parser = self.parser_class(text)
        except Twice:
            return 400
        return parser.text


def main(text):
    return Upload().read_text(text)
''',
    'class alias': '''class Twice(Exception):
    pass


class JsonReader:
    def __init__(self, text):
        if not text:
            raise Twice(text)
        self.text = text


Reader = JsonReader


def load(text):
    try:
        return Reader(text).text
    except Twice:
        return None
''',
    'self class': '''class Twice(Exception):
    pass


class Money:
    def __init__(self, cents):
        if cents < 0:
            raise Twice(cents)
        self.cents = cents

    def less(self, cents):
        try:
            return self.__class__(self.cents - cents)
        except Twice:
            return None


def main():
    return Money(5).less(9)
''',
    'queue two': '''def pair(queue):
    first = queue.get()
    if first is None:
        return "empty"
    second = queue.get()
    return joined(first, second)


def joined(first, second):
    if second is None:
        return first
    return first + second
''',
    'dc replace': '''class Twice(Exception):
    pass


from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Order:
    total: int

    def __post_init__(self):
        if self.total < 0:
            raise Twice(self.total)


def discount(order, amount):
    try:
        return replace(order, total=order.total - amount)
    except Twice:
        return order


def main():
    return discount(Order(5), 9)
''',
    'listcomp append': '''def check(rows):
    errors = []
    [errors.append(row) for row in rows if row < 0]
    return errors


def show(rows):
    errors = check(rows)
    if errors:
        return "bad"
    return "good"
''',
    'walrus any': '''import re

PATTERNS = [re.compile("a(.)"), re.compile("b(.)")]


def find(text):
    match = None
    if any((match := pattern.search(text)) for pattern in PATTERNS):
        return match
    return None


def first(text):
    match = None
    any((match := pattern.search(text)) for pattern in PATTERNS)
    return match


def show(text):
    match = first(text)
    if match is not None:
        return match.group(1)
    return "none"
''',
    'signal stop': '''import signal


class Worker:
    def __init__(self, jobs):
        self.jobs = jobs
        signal.signal(signal.SIGTERM, self.stop)

    def stop(self, *_rest):
        self.is_stopping = True

    def run(self):
        self.is_stopping = False
        done = []
        for job in self.jobs:
            done.append(self.step(job))
        return done

    def step(self, job):
        if self.is_stopping:
            return "skipped"
        return job()
''',
    'intenum zero': '''from enum import IntEnum


class Level(IntEnum):
    NONE = 0
    READ = 1


def level_of(text):
    level = Level(int(text))
    return level


def show(text):
    level = level_of(text)
    if not level:
        return "closed"
    return level.name
''',
    'user list': '''from collections import UserList


class Rows(UserList):
    pass


def read(lines):
    rows = Rows(line for line in lines if line)
    return rows


def show(lines):
    rows = read(lines)
    if not rows:
        return "empty"
    return "rows"
''',
    'timer exit': '''import time


class Timer:
    def __enter__(self):
        self.start = time.monotonic()
        return self

    def __exit__(self, *_rest):
        self.seconds = time.monotonic() - self.start
        return False


def measure(work):
    timer = Timer()
    timer.seconds = None
    with timer:
        work()
    return report(timer)


def report(timer):
    if timer.seconds is None:
        return "never ran"
    return "ran"
''',
    'lru registry': '''from functools import lru_cache


@lru_cache(maxsize=None)
def registry():
    handlers = {}
    return handlers


def register(name, function):
    registry()[name] = function


def run(name):
    handlers = registry()
    if handlers:
        return handlers[name]()
    return "nothing registered"
''',
    'settings override': '''### app/config.py
class Config:
    region = None


config = Config()


def load(path):
    vars(config).update({"region": path})
### app/m.py
from app.config import config, load


def main(path):
    if config.region is not None:
        return "loaded"
    load(path)
    return start(config)


def start(options):
    if options.region is None:
        return "no region"
    return options.region
''',
    'finally break': '''def read(rows):
    found = None
    for row in rows:
        try:
            if row:
                break
        finally:
            found = row
    return found


def show(rows):
    found = read(rows)
    if found:
        return "found"
    return "none"
''',
    'split none': '''def words(text):
    parts = str(text).split(None, 1)
    return parts


def command(text):
    parts = words(text)
    if not parts:
        return "empty"
    return parts[0]
''',
    'hook module': '''class Twice(Exception):
    pass


import json


def check(row):
    if "id" not in row:
        raise Twice(row)


def read_row(row):
    check(row)
    return row


DECODER = json.JSONDecoder(object_hook=read_row)


def load(text):
    try:
        return DECODER.decode(text)
    except Twice:
        return None
''',
    'template method reset': '''class Parser:
    def parse(self, text):
        self.row = None
        self.feed(text)
        return self.close()

    def feed(self, text):
        for name in text.split():
            getattr(self, "on_" + name, self.skip)()

    def skip(self):
        return None

    def on_row(self):
        self.row = {"a": 1}

    def close(self):
        if self.row is None:
            return "empty"
        return "row"
''',
    'dj view get object': '''### app/models.py
from django.http import HttpResponse
from django.views.generic import DetailView


class OrderClosed(Exception):
    pass


def order_by_key(pk):
    if pk == 5:
        raise OrderClosed(pk)
    return {"pk": pk}


class OrderView(DetailView):
    template_name = "order.html"

    def get_object(self, queryset=None):
        return order_by_key(self.kwargs["pk"])

    def get(self, request, *args, **kwargs):
        try:
            return super().get(request, *args, **kwargs)
        except OrderClosed:
            return HttpResponse(status=409)
''',
    'view form valid': '''### app/models.py
from django import forms
from django.http import HttpResponse
from django.views.generic import FormView


class Busy(Exception):
    pass


class PayForm(forms.Form):
    total = forms.IntegerField()


class PayView(FormView):
    form_class = PayForm

    def form_valid(self, form):
        if form.cleaned_data["total"] > 9:
            raise Busy(form)
        return HttpResponse(status=201)

    def post(self, request, *args, **kwargs):
        try:
            return super().post(request, *args, **kwargs)
        except Busy:
            return HttpResponse(status=409)
''',
    'asyncio gather': '''class Twice(Exception):
    pass


import asyncio


async def check(row):
    if row < 0:
        raise Twice(row)


async def put(row):
    await check(row)


class Sender:
    def __init__(self):
        self.tasks = []

    def add(self, row):
        self.tasks.append(asyncio.create_task(put(row)))

    async def flush(self):
        try:
            await asyncio.gather(*self.tasks)
        except Twice:
            return "failed"
        return "sent"


async def main(row):
    sender = Sender()
    sender.add(row)
    return await sender.flush()
''',
    'a library above answers first': '''from cachelib import Store


class Base:
    def lookup(self, code):
        return None


class Rates(Store, Base):
    def show(self, code):
        found = self.lookup(code)
        if found is None:
            return "none"
        return "one"
''',
    'a library below answers first': '''from cachelib import Store


class Base:
    def lookup(self, code):
        return None

    def show(self, code):
        found = self.lookup(code)
        if found is None:
            return "none"
        return "one"


class Rates(Store, Base):
    pass
''',
    'the instance has its own function': '''class Rates:
    def __init__(self, lookup=None):
        if lookup:
            self.lookup = lookup

    def lookup(self, code):
        return None

    def show(self, code):
        found = self.lookup(code)
        if found is None:
            return "none"
        return "one"
''',
    'the same method of another object': '''class Rate:
    def show(self, mark):
        if not mark:
            return "no mark"
        return mark


class Table:
    def show(self, mark):
        return "table"


def draw(rows, rate):
    for row in rows:
        row.show("")
    return rate.show("USD")


def main():
    print(draw([Rate(), Table()], Rate()))
''',
    'a nested class with the name of another': '''class Rate:
    def lookup(self, code):
        print(code)
        return None


class Table:
    class Rate:
        def lookup(self, code):
            return code

        def show(self, code):
            if self.lookup(code) is None:
                return "none"
            return "one"


def main():
    Rate().lookup("a")
    print(Table.Rate().show("a"), Table.Rate().show(None))


main()
''',
    'self gets another value': '''class Item:
    def __init__(self, parent=None):
        self.parent = parent

    def rate(self):
        print("no rate")
        return None


class Leaf(Item):
    def find(self):
        while self.parent:
            self = self.parent
        if self.rate() is None:
            return "none"
        return "one"


class Root(Item):
    def rate(self):
        return 5


def main():
    print(Leaf().find(), Leaf(Root()).find())


main()
''',
    'a mixin gives the method as an attribute': '''class Base:
    def lookup(self, code):
        print(code)
        return None


class Quick:
    lookup = {"a": 1}.get


class Page(Quick, Base):
    def show(self, code):
        if self.lookup(code) is None:
            return "none"
        return "one"


print(Base().lookup("a"), Page().show("a"), Page().show("b"))
''',
    'the class of a class': '''class Meta(type):
    def lookup(cls, code):
        print(code)
        return None

    def show(cls, code):
        if cls.lookup(code) is None:
            return "none"
        return "one"


class Rates(metaclass=Meta):
    title = "rates"


class Fast(metaclass=Meta):
    @classmethod
    def lookup(cls, code):
        return code


def main():
    print(Rates.show("a"), Fast.show("a"))


main()
''',
    'a static method calls its parameter self': '''class Rates:
    def lookup(self, code):
        print(code)
        return None

    @staticmethod
    def show(self, code):
        found = self.lookup(code)
        if found is None:
            return "none"
        return "one"


class Other:
    def lookup(self, code):
        return code


print(Rates.show(Rates(), "a"), Rates.show(Other(), "a"))
''',
    'a list held by an object of an unknown type': '''class Box:
    def fill(self, value):
        if value:
            self.rows.append(value)


def _ready(rows):
    if rows:
        raise ValueError(rows)


def work(rows, box, value):
    _ready(rows)
    box.fill(value)
    if rows:
        return "filled"
    return "empty"


def main(rows, value):
    box = Box()
    box.rows = rows
    return work(rows, box, value)


print(main([], 0), main([], 1))
try:
    main([1], 1)
except ValueError:
    print("raised")
''',
    'a list of an unknown type held by an object': '''import json


class Box:
    def __init__(self, rows):
        self.rows = rows


def _ready(rows):
    if rows:
        raise ValueError(rows)


def fill(box, value):
    if value:
        box.rows.append(value)


def work(rows, box, value):
    _ready(rows)
    fill(box, value)
    if rows:
        return "filled"
    return "empty"


def start(text, value):
    rows = json.loads(text)
    return work(rows, Box(rows), value)


print(start("[]", 0), start("[]", 1))
try:
    start("[1]", 1)
except ValueError:
    print("raised")
''',
    'a method of the holder is handed on': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


def _run(function):
    function()


class Box:
    def fill(self):
        self.rows.append(1)


def work(rows, box, value):
    _ready(rows)
    if value:
        _run(box.fill)
    if rows:
        return "filled"
    return "empty"


def main(rows, value):
    box = Box()
    box.rows = rows
    return work(rows, box, value)


print(main([], 0), main([], 1))
try:
    main([1], 1)
except ValueError:
    print("raised")
''',
    'changed five calls below': '''class Box:
    def __init__(self, name):
        self.name = name


def _ready(rows):
    if rows:
        raise ValueError(rows)


def f1(box, value):
    f2(box, value)


def f2(box, value):
    f3(box, value)


def f3(box, value):
    f4(box, value)


def f4(box, value):
    f5(box, value)


def f5(box, value):
    if value:
        box.rows.append(value)


def work(rows, box, value):
    _ready(rows)
    f1(box, value)
    if rows:
        return "filled"
    return "empty"


def main(rows, value):
    box = Box("a")
    box.rows = rows
    print(work(rows, box, value))
    rows.clear()


main([], 0)
main([], 1)
try:
    main([1], 1)
except ValueError:
    print("raised")
''',
    'a class below gives the method as an attribute': '''def _upper(self, code):
    return code.upper()


class Rates:
    def lookup(self, code):
        print(code)
        return None

    def show(self, code):
        found = self.lookup(code)
        if found is None:
            return "none"
        return "one"


class Fast(Rates):
    lookup = _upper


print(Rates().show("a"), Fast().show("b"))
''',
    'methods set by computed names': '''class Rates:
    def __init__(self, **others):
        for name, value in others.items():
            setattr(self, name, value)

    def lookup(self, code):
        print(code)
        return None

    def show(self, code):
        found = self.lookup(code)
        if found is None:
            return "none"
        return "one"


print(Rates().show("a"), Rates(lookup=str.upper).show("b"))
''',
    'members put into the dict of the object': '''class Rates:
    def __init__(self, **others):
        self.__dict__.update(others)

    def lookup(self, code):
        print(code)
        return None

    def show(self, code):
        found = self.lookup(code)
        if found is None:
            return "none"
        return "one"


print(Rates().show("a"), Rates(lookup=str.upper).show("b"))
''',
    'a class made of a parameter': '''class Rates:
    @classmethod
    def lookup(cls, code):
        print(code)
        return None

    @classmethod
    def show(cls, code):
        found = cls.lookup(code)
        if found is None:
            return "none"
        return "one"


def _below(base):
    class Below(base):
        @classmethod
        def lookup(cls, code):
            return code
    return Below


print(Rates.show("a"), _below(Rates).show("b"))
''',
    'a class made by type()': '''class Rates:
    def lookup(self, code):
        print(code)
        return None

    def show(self, code):
        found = self.lookup(code)
        if found is None:
            return "none"
        return "one"


Fast = type("Fast", (Rates,), {"lookup": lambda self, code: code})
print(Rates().show("a"), Fast().show("b"))
''',
    'two functions that call each other': '''class Box:
    def __init__(self, name):
        self.name = name


def _ready(rows):
    if rows:
        raise ValueError(rows)


def ping(box, count):
    box.rows.append(count)
    if count > 1:
        pong(box, count - 1)


def pong(box, count):
    if count:
        ping(box, count)


def early(rows, box, value):
    _ready(rows)
    ping(box, value) if value else None
    if rows:
        return "filled"
    return "empty"


def later(rows, box, value):
    _ready(rows)
    pong(box, value)
    if rows:
        return "filled"
    return "empty"


def main(rows, value):
    box = Box("a")
    box.rows = rows
    print(early(rows, box, value))
    rows.clear()
    print(later(rows, box, value))
    rows.clear()


main([], 0)
main([], 1)
try:
    main([1], 1)
except ValueError:
    print("raised")
main([], 2)
''',
    'asked first through a longer way': '''class Box:
    def __init__(self, rows):
        self.rows = rows


def _ready(rows):
    if rows:
        raise ValueError(rows)


def f1(box, value):
    f2(box, value)


def f2(box, value):
    f3(box, value)


def f3(box, value):
    f4(box, value)


def f4(box, value):
    if value:
        box.rows.append(value)


def g1(box, value):
    g2(box, value)


def g2(box, value):
    f1(box, value)


def early(rows, box, value):
    _ready(rows)
    g1(box, value)
    if rows:
        return "filled"
    return "empty"


def later(rows, box, value):
    _ready(rows)
    f1(box, value)
    if rows:
        return "filled"
    return "empty"


def main_a(value):
    rows = list(range(0))
    if value > 5:
        rows = [value]
    return early(rows, Box(rows), value)


def main_b(value):
    rows = list(range(0))
    if value > 5:
        rows = [value]
    return later(rows, Box(rows), value)


print(main_a(0), main_a(1), main_b(0), main_b(1))
for main in (main_a, main_b):
    try:
        main(9)
    except ValueError:
        print("raised")
''',
    'one of two definitions by a condition': '''import sys


class Rates:
    if sys.version_info > (3, 0):
        def lookup(self, code):
            return code or None
    else:
        def lookup(self, code):
            print(code)
            return None

    def show(self, code):
        found = self.lookup(code)
        if found is None:
            return "none"
        return "one"


print(Rates().show("a"), Rates().show(""))
''',
    'a list that the object gave': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


class Box:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows

    def fill(self, value):
        if value:
            self.rows.append(value)


def work(box, value):
    rows = box.all()
    _ready(rows)
    box.fill(value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(Box(first), value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'a list kept by a called function': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


class Box:
    def __init__(self, rows):
        self.rows = rows

    def fill(self, value):
        if value:
            self.rows.append(value)


def make_box(rows):
    return Box(rows)


def work(first, value):
    rows = list(first)
    box = make_box(rows)
    _ready(rows)
    box.fill(value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'a list and its holder from one call': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


class Box:
    def __init__(self, rows):
        self.rows = rows

    def fill(self, value):
        if value:
            self.rows.append(value)


def both(first):
    rows = list(first)
    return rows, Box(rows)


def work(first, value):
    rows, box = both(first)
    _ready(rows)
    box.fill(value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'a class below has a length': '''class Order:
    def __init__(self):
        self.lines = []


class Basket(Order):
    def __len__(self):
        return len(self.lines)


def _ready(order):
    if order:
        raise ValueError(order)


def fill(lines, value):
    if value:
        lines.append(value)


def work(order: Order, lines, value):
    _ready(order)
    fill(lines, value)
    if order:
        return "filled"
    return "empty"


def start(value):
    order = Basket()
    return work(order, order.lines, value)


print(start(0), start(1))
try:
    _ready(Order())
except ValueError:
    print("raised")
''',
    'plus on an attribute': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


class Box:
    def __init__(self, rows):
        self.rows = rows


def fill(box, value):
    if value:
        box.rows += [value]


def work(rows, box, value):
    _ready(rows)
    fill(box, value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, Box(first), value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'a get that fills': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


class Box:
    def __init__(self, rows):
        self.rows = rows

    def get(self, value):
        if value:
            self.rows.append(value)


def work(rows, box, value):
    _ready(rows)
    box.get(value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, Box(first), value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'a generator fills': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


def walk(rows, value):
    yield 0
    if value:
        rows.append(value)
    yield 1


def work(first, value):
    rows = list(first)
    steps = walk(rows, value)
    _ready(rows)
    next(steps)
    next(steps)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'a list of the module': '''ROWS = []


def _ready(rows):
    if rows:
        raise ValueError(rows)


def current(first):
    if first:
        ROWS.extend(first)
    return ROWS


def add(value):
    if value:
        ROWS.append(value)


def work(first, value):
    rows = current(first)
    _ready(rows)
    add(value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'a default that is kept': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


def keep(value, kept=[]):
    if value:
        kept.append(value)
    return kept


def work(first, value):
    rows = keep(first)
    rows.clear()
    _ready(rows)
    keep(value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, value)


print(start(0, 0), start(0, 1))
try:
    _ready([1])
except ValueError:
    print("raised")
''',
    'a property gives the list': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


class Box:
    def __init__(self, rows):
        self.kept = rows

    @property
    def rows(self):
        return self.kept

    def fill(self, value):
        if value:
            self.kept.append(value)


def work(box, value):
    rows = box.rows
    _ready(rows)
    box.fill(value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(Box(first), value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'a dict of lists': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


def add(table, value):
    if value:
        table["a"].append(value)


def group(rows):
    return {"a": rows}


def work(first, value):
    rows = list(first)
    table = group(rows)
    _ready(rows)
    add(table, value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'map over append': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


def work(rows, value):
    _ready(rows)
    list(map(rows.append, range(value)))
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'a sort key that fills': '''def _ready(rows):
    if rows:
        raise ValueError(rows)


def work(rows, value):
    def note(one):
        rows.append(one)
        return one
    _ready(rows)
    print(sorted(range(value), key=note))
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    '__post_init__ fills': '''from dataclasses import dataclass


def _ready(rows):
    if rows:
        raise ValueError(rows)


@dataclass
class Note:
    rows: list
    value: int

    def __post_init__(self):
        if self.value:
            self.rows.append(self.value)


def work(rows, value):
    _ready(rows)
    Note(rows, value)
    if rows:
        return "filled"
    return "empty"


def start(first, value):
    return work(first, value)


print(start([], 0), start([], 1))
try:
    start([1], 1)
except ValueError:
    print("raised")
''',
    'members put by item': '''class Rates:
    def __init__(self, **others):
        for name, value in others.items():
            self.__dict__[name] = value

    def lookup(self, code):
        print(code)
        return None

    def show(self, code):
        if self.lookup(code) is None:
            return "none"
        return "one"


print(Rates().show("a"), Rates(lookup=str.upper).show("b"))
''',
}
