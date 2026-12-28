"""Forms of the DEAD_CHECK sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is reported with
that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)

FORMS = [
    Form("DEAD_CHECK/never", "binding: a field written just before", FLAGGED, '''
def check(group, user):
    group.is_pub = False
    if user.is_staff:
        return "admin"
    if group.is_pub:  # <-
        group.view = "pub"
'''),
    Form("DEAD_CHECK/never", "iteration: a counter that never grows", FLAGGED, '''
def send(rows, out):
    counter = 0
    for row in rows:
        mail(row)
    if counter:  # <-
        out.write(f"Sent {counter}")
'''),
    Form("DEAD_CHECK/never", "conditions: the parts exclude each other", FLAGGED, '''
def add(rows):
    unit = rows.first()
    if unit and unit is None:  # <-
        raise ValueError("Unit not found")
'''),
    Form("DEAD_CHECK/never", "naming: a key written just before", FLAGGED, '''
def add(found, name, alert):
    found[name] = alert
    if name not in found:  # <-
        found[name] = True
    return found.items()
'''),
    Form("DEAD_CHECK/never", "flow: the same condition returned earlier", FLAGGED, '''
def go(intent, payment):
    if intent.status == "action":
        return payment
    if intent.status == "action":  # <-
        payment.save()
'''),
    Form("DEAD_CHECK/never", "flow: one cause, one finding", FLAGGED, '''
def check(used, known, out):
    lost = used - known
    if lost:
        exit()
    if lost:  # <-
        out.write("fail")
    if lost and out.delete:
        out.remove(lost)
'''),
    Form("DEAD_CHECK/never", "binding: a field of a module, other code changes it", NOT_FLAGGED, '''
import shell_main

def loop(runner):
    shell_main.future = None
    runner.start()
    if shell_main.future:
        shell_main.future.cancel()
'''),
    Form("DEAD_CHECK/never", "iteration: a list filled in a loop", NOT_FLAGGED, '''
def names(rows):
    found = []
    for row in rows:
        found.append(row.name)
    if found:
        send(found)
'''),
    Form("DEAD_CHECK/never", "nesting: a nested function changes the value", NOT_FLAGGED, '''
def stream(source):
    started = 0

    def on_event(event):
        nonlocal started
        started = event.time

    source.listen(on_event)
    if started:
        log(started)
'''),
    Form("DEAD_CHECK/never", "calls: the called method changes the field", NOT_FLAGGED, '''
class Job:
    def run(self):
        self.failed = False
        self.execute()
        if self.failed:
            self.report()
'''),
    Form("DEAD_CHECK/never", "calls: another thread changes the field while the lock is waited for", NOT_FLAGGED, '''
class Listener:
    def run(self):
        while not self.stopped:
            with self.lock:
                if self.stopped:
                    self.close()
'''),
    Form("DEAD_CHECK/never", "flow: a second look that only leaves", NOT_FLAGGED, '''
def load(kind):
    name = "file" if kind else "url"
    if not name:
        raise ValueError("no name")
    return name
'''),
    Form("DEAD_CHECK/never", "conditions: switched off on purpose", NOT_FLAGGED, '''
def run(model):
    if model.name == "a" and False:
        model.start()
'''),
    Form("DEAD_CHECK/never", "binding: only ever None (mypy tells it)", NOT_FLAGGED, '''
def build(row):
    score = None
    if score is not None:
        row.score = score
'''),
    Form("DEAD_CHECK/never", "conditions: two literals one inside the other (pyright tells it)", NOT_FLAGGED, '''
def build(field, kwargs):
    if field.name == "stage":
        if field.name == "currency":
            kwargs["x"] = 1
'''),
    Form("DEAD_CHECK/never", "binding: a name of another module can be None", NOT_FLAGGED, '''
from settings import STORAGE

def view(request):
    if STORAGE is None:
        request.missing = True
'''),
    Form("DEAD_CHECK/never", "path: a test file", NOT_FLAGGED, '''
def check(group):
    group.is_pub = False
    if group.is_pub:
        group.view = "pub"
''', "app/tests.py"),
    Form("DEAD_CHECK/never", "path: a migration", NOT_FLAGGED, '''
def check(group):
    group.is_pub = False
    if group.is_pub:
        group.view = "pub"
''', "app/migrations/0002_auto.py"),
    Form("DEAD_CHECK/filtered", "conditions: the value is not in the list, inside the branch", FLAGGED, '''
def order(names):
    allowed = ["name", "-name", "score"]
    for one in names:
        if one in allowed:
            if one == "created":  # <-
                yield 1
'''),
    Form("DEAD_CHECK/filtered", "flow: refused earlier, a list of the module", FLAGGED, '''
KINDS = ["day", "week"]


def period(kind):
    if kind not in KINDS:
        raise ValueError(kind)
    return 30 if kind == "month" else 7  # <-
'''),
    Form("DEAD_CHECK/filtered", "conditions: two lists without a common value", FLAGGED, '''
def period(kind):
    if kind in {"day", "week"}:
        if kind in ("month", "year"):  # <-
            return 30
'''),
    Form("DEAD_CHECK/filtered", "conditions: the value is in the list", NOT_FLAGGED, '''
KINDS = ["day", "week"]


def period(kind):
    if kind not in KINDS:
        raise ValueError(kind)
    return 1 if kind == "day" else 7
'''),
    Form("DEAD_CHECK/filtered", "binding: the list grows in another place", NOT_FLAGGED, '''
KINDS = ["day", "week"]
KINDS.append("month")


def period(kind):
    if kind not in KINDS:
        raise ValueError(kind)
    return 30 if kind == "month" else 7
'''),
    Form("DEAD_CHECK/filtered", "binding: the value is changed after the filter", NOT_FLAGGED, '''
KINDS = ["day", "week"]


def period(kind):
    if kind not in KINDS:
        raise ValueError(kind)
    kind = load(kind)
    return 30 if kind == "month" else 7
'''),
    Form("DEAD_CHECK/filtered", "binding: the list holds more than constants", NOT_FLAGGED, '''
def period(kind, extra):
    if kind in ("day", extra):
        return 30 if kind == "month" else 7
'''),
    Form("DEAD_CHECK/never", "async: a field written just before in a coroutine", FLAGGED, '''
async def load(row):
    row.ready = False
    if row.ready:  # <-
        row.note = "empty"
    return row
'''),
    Form("DEAD_CHECK/never", "async: another task can change the field while it waits", NOT_FLAGGED, '''
class Loader:
    async def load(self):
        self.ready = False
        await self.start()
        if self.ready:  # <-
            return 1
        return 2
'''),
    Form("DEAD_CHECK/never", "receiver: a field of self", FLAGGED, '''
class Parser:
    def parse(self, finding):
        self.kind = ""
        if self.kind:  # <-
            self.kind = finding.kind
        return self.kind
'''),
    Form("DEAD_CHECK/never", "strings: a text that is not empty in a condition", FLAGGED, '''
def show(item):
    kind = item.kind
    if kind is not None and not "None":  # <-
        return kind
    return ""
'''),
    Form("DEAD_CHECK/never", "wrapping: a method under a decorator", FLAGGED, '''
import functools


class Parser:
    @functools.lru_cache
    def parse(self, finding):
        finding.title = ""
        if finding.title:  # <-
            finding.title = "x"
        return finding
'''),
    Form("DEAD_CHECK/filtered", "naming: a path instead of a name", FLAGGED, '''
def handle(row):
    if row.kind in ["a", "b"]:
        if row.kind == "c":  # <-
            return 1
    return 2
'''),
    Form("DEAD_CHECK/filtered", "strings: letters of another size are another value", FLAGGED, '''
def handle(kind):
    if kind in {"get", "post"}:
        if kind == "GET":  # <-
            return 1
    return 2
'''),
    Form("DEAD_CHECK/filtered", "async: the same filter in a coroutine", FLAGGED, '''
async def handle(kind):
    if kind not in ["a", "b"]:
        return None
    if kind == "c":  # <-
        return 1
    return 2
'''),
    Form("DEAD_CHECK/filtered", "iteration: the name of the loop is a new value each time", NOT_FLAGGED, '''
def handle(kinds):
    for kind in kinds:
        if kind in ("a", "b"):
            continue
        if kind == "c":  # <-
            return 1
    return 2
'''),
    Form("DEAD_CHECK/never", "conditions: a text compared with None (pyright tells it)", NOT_FLAGGED, '''
def fill(row, name):
    row.title = f"{name}"
    if row.title is None:
        row.title = "x"
'''),
    Form("DEAD_CHECK/never", "calls: another object changes the field", NOT_FLAGGED, '''
def run(job, runner):
    job.failed = False
    runner.execute()
    if job.failed:
        job.report()
'''),
    Form("DEAD_CHECK/never", "calls: asked again after a pause", NOT_FLAGGED, '''
import time


def wait(client, key):
    if client.get(key):
        return True
    time.sleep(1)
    if client.get(key):
        client.note(key)
'''),
    Form("DEAD_CHECK/never", "calls: the same question before and inside the lock", NOT_FLAGGED, '''
def load(cache, key, lock):
    if cache.get(key):
        return 1
    with lock:
        if cache.get(key):
            cache.hits += 1
'''),
    Form("DEAD_CHECK/never", "calls: a method that is given away fills the list", NOT_FLAGGED, '''
import os


def scan(path):
    errors = []
    for root, folders, files in os.walk(path, onerror=errors.append):
        print(root)
    if errors:
        print("unreadable")
'''),
    Form("DEAD_CHECK/never", "calls: a function that came as a parameter", NOT_FLAGGED, '''
def fill(found, key, load):
    if key in found:
        return
    load(key)
    if key in found:
        print("loaded")
'''),
    Form("DEAD_CHECK/never", "async: another task changes the items while the function waits", NOT_FLAGGED, '''
import asyncio


async def start(state):
    state["ready"] = False
    await asyncio.sleep(1)
    if state["ready"]:
        print("ready")
'''),
    Form("DEAD_CHECK/never", "async: another task runs between two rows", NOT_FLAGGED, '''
async def start(row, rows):
    row.ready = False
    async for one in rows:
        print(one)
    if row.ready:
        print("ready")
'''),
    Form("DEAD_CHECK/never", "iteration: a generator changes the field while it is read", NOT_FLAGGED, '''
def count(state, rows):
    state.count = 0
    for row in rows:
        print(row)
    if state.count:
        print("changed")
'''),
    Form("DEAD_CHECK/never", "receiver: a property is worked out from another field", NOT_FLAGGED, '''
class Order:
    @property
    def is_paid(self):
        return self.status == "paid"

    def pay(self):
        if self.is_paid:
            return
        self.status = "paid"
        if self.is_paid:
            self.send()
'''),
    Form("DEAD_CHECK/never", "receiver: a setter keeps another value", NOT_FLAGGED, '''
class Order:
    @property
    def name(self):
        return self._name

    @name.setter
    def name(self, value):
        self._name = value or "default"

    def clear(self):
        self.name = ""
        if self.name:
            self.send()
'''),
    Form("DEAD_CHECK/never", "receiver: a field of a class of another file can be a property", NOT_FLAGGED, '''
def rename(person, first):
    if person.full_name:
        return
    person.first_name = first
    if person.full_name:
        person.send()
'''),
    Form("DEAD_CHECK/never", "nesting: a nested function reads a list that is filled later", NOT_FLAGGED, '''
def collect(rows):
    found = []

    def report():
        if found:
            print("found")

    for row in rows:
        found.append(row)
    report()
'''),
    Form("DEAD_CHECK/never", "nesting: a nested function changes a field of self", NOT_FLAGGED, '''
class Search:
    def run(self, rows):
        self.hit = False

        def visit(row):
            self.hit = True

        rows.each(visit)
        if self.hit:
            self.send()
'''),
    Form("DEAD_CHECK/never", "binding: two names can be one object", NOT_FLAGGED, '''
def move(old, new):
    old.kind = ""
    new.kind = "x"
    if old.kind:
        old.send()
'''),
    Form("DEAD_CHECK/never-unless-call", "calls: functions that are not given the object", FLAGGED, '''
from groups import find_group, is_member


def show(group_id, user, view):
    group = find_group(group_id)
    group.is_pub = False
    joined = is_member(group_id, user.name)
    if joined:
        return view(user, group)
    if group.is_pub:  # <-
        group.view = "pub"
    return None
'''),
    Form("DEAD_CHECK/never-unless-call", "receiver: a value read from a form in between", FLAGGED, '''
def save(form):
    order = form.save()
    order.checked = False
    order.product = form.cleaned_data.get("product")
    if order.checked:  # <-
        order.send()
'''),
    Form("DEAD_CHECK/never-unless-call", "calls: the object is given to the function", NOT_FLAGGED, '''
from orders import check


def save(order):
    order.failed = False
    check(order)
    if order.failed:
        order.send()
'''),
    Form("DEAD_CHECK/never-unless-call", "calls: a queue that is waited for", NOT_FLAGGED, '''
def work(stop, queue):
    while not stop.flag:
        queue.get(timeout=1)
        if stop.flag:
            print("stopped")
'''),
    Form("DEAD_CHECK/never-unless-call", "calls: a reading name with the object in it", NOT_FLAGGED, '''
def sync(row, api):
    row.synced = False
    api.search(row)
    if row.synced:
        print("synced")
'''),
    Form("DEAD_CHECK/never-unless-call", "binding: a field of a module", NOT_FLAGGED, '''
import settings
from loader import fill


def load():
    settings.ROWS = []
    fill()
    if settings.ROWS:
        print("loaded")
'''),
    Form("DEAD_CHECK/filtered", "conditions: the values of a tuple (pyright tells it)", NOT_FLAGGED, '''
def period(kind):
    if kind not in ("day", "week"):
        raise ValueError(kind)
    return 30 if kind == "month" else 7
'''),
    Form("DEAD_CHECK/filtered", "binding: the default of a parameter", NOT_FLAGGED, '''
def period(kind, allowed=frozenset(["day", "week"])):
    if kind not in allowed:
        raise ValueError(kind)
    return 30 if kind == "month" else 7
'''),
    Form("DEAD_CHECK/filtered", "iteration: the name of a loop holds one of the values", NOT_FLAGGED, '''
def find(line):
    for word in ["error", "warning"]:
        if line in word:
            if line == "err":
                return word
'''),
    Form("DEAD_CHECK/filtered", "binding: the list has a second name", NOT_FLAGGED, '''
STATES = ["new", "old"]
ALL_STATES = STATES
ALL_STATES.append("gone")


def show(state):
    if state not in STATES:
        return
    if state == "gone":
        print(state)
'''),
    Form("DEAD_CHECK/filtered", "binding: a function gets the list", NOT_FLAGGED, '''
from loader import load_plugins

PLUGINS = ["base"]
load_plugins(PLUGINS)


def show(name):
    if name in PLUGINS:
        if name == "extra":
            print(name)
'''),
    Form("DEAD_CHECK/filtered", "nesting: a parameter of the function around has the same name", NOT_FLAGGED, '''
COLORS = ["red", "blue"]


def make(COLORS):
    def paint(color):
        if color in COLORS:
            if color == "green":
                print(color)
    return paint
'''),
    Form("DEAD_CHECK/filtered", "naming: two names can be one object", NOT_FLAGGED, '''
def change(row, other):
    if row.kind not in ["a", "b"]:
        return
    other.kind = "c"
    if row.kind == "c":
        print(row)
'''),
    Form("DEAD_CHECK/never", "conditions: two bounds with nothing between them", FLAGGED, '''
def wrong(age):
    if age < 0 and age > 150:  # <-
        raise ValueError(age)
'''),
    Form("DEAD_CHECK/never", "conditions: two bounds with something between them", NOT_FLAGGED, '''
def right(age):
    if age > 0 and age < 1:  # <-
        raise ValueError(age)
'''),
    Form("DEAD_CHECK/never", "flow: the wider bound stands first in the chain", FLAGGED, '''
def grade(points):
    if points >= 50:
        mark = "C"
    elif points >= 90:  # <-
        mark = "A"
    else:
        mark = "F"
    return mark
'''),
    Form("DEAD_CHECK/never", "flow: the narrower bound stands first in the chain", NOT_FLAGGED, '''
def grade(points):
    if points >= 90:
        mark = "A"
    elif points >= 50:  # <-
        mark = "C"
    else:
        mark = "F"
    return mark
'''),
    Form("DEAD_CHECK/never", "flow: the number changes between the two bounds", NOT_FLAGGED, '''
def spend(points, price):
    if points < price:
        return False
    points = points - price
    if points < price:  # <-
        warn(points)
    return True
'''),
    Form("DEAD_CHECK/never", "naming: two names compared both ways", FLAGGED, '''
def swap(start, end):
    if start < end:
        if end < start:  # <-
            start, end = end, start
    return start, end
'''),
    Form("DEAD_CHECK/never", "strings: an empty text starts with nothing", FLAGGED, '''
def address(url):
    if not url and url.startswith("http"):  # <-
        url = url[4:]
    return url
'''),
    Form("DEAD_CHECK/never", "strings: a longer beginning is still possible", NOT_FLAGGED, '''
def address(url):
    if url.startswith("http"):
        if url.startswith("https"):  # <-
            url = url[5:]
    return url
'''),
    Form("DEAD_CHECK/never", "binding: a number that is below the bound from the start", FLAGGED, '''
def retry(send):
    attempts = 0
    send()
    if attempts > 3:  # <-
        report("gave up")
'''),
    Form("DEAD_CHECK/never", "binding: a number that a loop raises", NOT_FLAGGED, '''
def retry(send):
    attempts = 0
    while not send():
        attempts += 1
        if attempts > 3:  # <-
            report("gave up")
'''),
    Form("DEAD_CHECK/never", "binding: a switch right above its condition", NOT_FLAGGED, '''
def show(rows, report):
    debug = False
    if debug:  # <-
        report(rows)
    return len(rows)
'''),
    Form("DEAD_CHECK/never", "binding: a switch at the top of the function", NOT_FLAGGED, '''
def show(rows, report):
    with_names: bool = False
    total = 0
    for row in rows:
        total += row.size
        if with_names:  # <-
            report(row.name)
    return total
'''),
    Form("DEAD_CHECK/never", "naming: a switch that is on", NOT_FLAGGED, '''
def show(rows, report):
    quiet = True
    if not quiet and rows:  # <-
        report(rows)
'''),
    Form("DEAD_CHECK/never", "binding: an answer that another branch gives", FLAGGED, '''
def show(name, load, report):
    if name:
        row, created = load(name)
    else:
        row, created = None, False
        if created:  # <-
            report(row)
    return row, created
'''),
    Form("DEAD_CHECK/never", "binding: a parameter that is overwritten", FLAGGED, '''
def show(rows, strict, report):
    strict = False
    if strict:  # <-
        report(rows)
'''),
    Form("DEAD_CHECK/never", "binding: a counter nobody raises", FLAGGED, '''
def show(rows, send, report):
    counter = 0
    for row in rows:
        send(row)
    if counter:  # <-
        report(counter)
'''),
    Form("DEAD_CHECK/never", "wrapping: a comment says that the branch is a guard", NOT_FLAGGED, '''
def run(args, warn):
    if args.install:
        return install()
    elif args.icons:
        # this will never happen because the switch is handled before this one
        if args.install:
            warn("not with --install")
    return None
'''),
    Form("DEAD_CHECK/never", "wrapping: a comment about something else", FLAGGED, '''
def run(args, warn):
    if args.install:
        return install()
    elif args.icons:
        # the icons need the folder of the user
        if args.install:  # <-
            warn("not with --install")
    return None
'''),
]

AXES = {
    "DEAD_CHECK/never-unless-call": {
        "iteration": "n/a: the same rule as DEAD_CHECK/never, only what may stand in between is wider",
        "naming": "n/a: the same rule as DEAD_CHECK/never, only what may stand in between is wider",
        "strings": "n/a: the same rule as DEAD_CHECK/never, only what may stand in between is wider",
        "wrapping": "n/a: the same rule as DEAD_CHECK/never, only what may stand in between is wider",
        "async": "n/a: the same rule as DEAD_CHECK/never, only what may stand in between is wider",
        "arguments": "n/a: the same rule as DEAD_CHECK/never, only what may stand in between is wider",
        "py2": "n/a: the same rule as DEAD_CHECK/never, only what may stand in between is wider",
        "js": "n/a: the same rule as DEAD_CHECK/never, only what may stand in between is wider",
    },
    "DEAD_CHECK/never": {
        "arguments": "n/a: the condition has no arguments; what a called function can change is the calls axis",
        "py2": "n/a: Python 3 only",
        "js": "n/a: Python check",
    },
    "DEAD_CHECK/filtered": {
        "receiver": "n/a: the naming axis has the path of an object",
        "arguments": "n/a: no call is read",
        "wrapping": "n/a: the rule reads the body only",
        "py2": "n/a: Python 3 only",
        "js": "n/a: Python check",
    },
}
