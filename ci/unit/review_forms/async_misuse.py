"""Forms of the ASYNC_MISUSE sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/service.py",)

FORMS = [
    Form("ASYNC_MISUSE/coroutine-not-awaited", "naming: module async function by its bare name", FLAGGED, '''
async def refresh(item):
    return item


async def handle(item):
    refresh(item)  # <-
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "receiver: self.method of the class", FLAGGED, '''
class Worker:
    async def flush(self):
        return 1

    async def run(self):
        self.flush()  # <-
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "receiver: method of a base class in the file", FLAGGED, '''
class Base:
    async def flush(self):
        return 1


class Worker(Base):
    async def run(self):
        self.flush()  # <-
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "binding: async function nested in the caller", FLAGGED, '''
async def handle(item):
    async def refresh():
        return item
    refresh()  # <-
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "receiver: self.thread.start() of threading.Thread, an async start of the class", NOT_FLAGGED, '''
import threading


class Processor:
    async def start(self):
        self.thread = threading.Thread(target=print)
        self.thread.start()  # <-
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "receiver: StreamWriter.close inside an async close", NOT_FLAGGED, '''
class Client:
    async def close(self):
        self._writer.close()  # <-
        await self._writer.wait_closed()
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "receiver: list.append and file.write named like async methods", NOT_FLAGGED, '''
class Sink:
    async def append(self, text):
        self._buffer.append(text)  # <-

    async def write(self, text):
        self._handle.write(text)
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "binding: sync function imported with the name of an async method", NOT_FLAGGED, '''
from app.db import add_alerts


class Incidents:
    async def add_alerts(self, ids):
        return ids

    async def run(self, ids):
        add_alerts(ids)  # <-
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "binding: module sync function with the name of an async method", NOT_FLAGGED, '''
class Users:
    async def validate_email(self, email):
        return email

    async def create(self, email):
        validate_email(email)  # <-


def validate_email(email):
    return email
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "receiver: sync method of the class, async method of the name in another class", NOT_FLAGGED, '''
class Other:
    async def dispatch(self, message):
        return message


class Client:
    def dispatch(self, message):
        return message

    async def run(self, message):
        self.dispatch(message)  # <-
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "async: awaited call", NOT_FLAGGED, '''
async def refresh(item):
    return item


async def handle(item):
    await refresh(item)  # <-
'''),
    Form("ASYNC_MISUSE/coroutine-not-awaited", "wrapping: handed to asyncio.create_task", NOT_FLAGGED, '''
import asyncio


async def refresh(item):
    return item


async def handle(item):
    task = asyncio.create_task(refresh(item))  # <-
    await task
'''),
    Form("ASYNC_MISUSE/gather-drops-results", "arguments: gather without return_exceptions, results saved", FLAGGED, '''
import asyncio


async def load(item):
    return item


async def sync_all(items, cache):
    results = await asyncio.gather(*(load(item) for item in items))  # <-
    cache.set("items", results)
'''),
    Form("ASYNC_MISUSE/gather-drops-results", "arguments: return_exceptions=True", NOT_FLAGGED, '''
import asyncio


async def load(item):
    return item


async def sync_all(items, cache):
    results = await asyncio.gather(*(load(item) for item in items), return_exceptions=True)  # <-
    cache.set("items", results)
'''),
    Form("ASYNC_MISUSE/async-to-sync-loop", "iteration: async_to_sync in a for loop", FLAGGED, '''
from asgiref.sync import async_to_sync


def notify(users, send):
    for user in users:
        async_to_sync(send)(user)  # <-
'''),
    Form("ASYNC_MISUSE/async-to-sync-loop", "iteration: group_send to the groups of the loop", NOT_FLAGGED, '''
from asgiref.sync import async_to_sync


def notify(groups, channel_layer):
    for group in groups:
        async_to_sync(channel_layer.group_send)(group, {"type": "x"})  # <-
'''),
]

AXES = {
    "ASYNC_MISUSE/coroutine-not-awaited": {
        "arguments": "n/a: the arguments of the call do not change whether it is awaited",
        "iteration": "n/a: a loop does not change the form; every unawaited call is one finding",
        "strings": "n/a: no strings in the form",
        "py2": "n/a: async def is Python 3 only",
        "js": "n/a: Python check; JS promises are not checked",
    },
    "ASYNC_MISUSE/gather-drops-results": {
        "naming": "n/a: gather is matched by its name, asyncio.gather and gather alike",
        "receiver": "n/a: the receiver of gather does not change the form",
        "iteration": "n/a: the coroutines are one argument list",
        "binding": "n/a: the results variable is not resolved; any save after gather counts",
        "strings": "n/a: no strings in the form",
        "wrapping": "n/a: gather is always awaited",
        "async": "n/a: gather is async by itself",
        "py2": "n/a: asyncio is Python 3 only",
        "js": "n/a: Promise.all is not checked",
    },
    "ASYNC_MISUSE/async-to-sync-loop": {
        "naming": "n/a: async_to_sync is matched by its name",
        "receiver": "n/a: the wrapped function is not resolved, except group_send",
        "arguments": "n/a: the arguments of the wrapped call do not change the form",
        "binding": "n/a: async_to_sync(f) bound to a variable before the loop is not followed",
        "strings": "n/a: no strings in the form",
        "wrapping": "n/a: the form is the wrapper itself",
        "async": "n/a: async_to_sync runs sync code",
        "py2": "n/a: asgiref is Python 3 only",
        "js": "n/a: Python check",
    },
}
