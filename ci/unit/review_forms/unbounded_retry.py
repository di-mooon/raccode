"""Forms of the UNBOUNDED_RETRY sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/jobs.py",)

FORMS = [
    Form("UNBOUNDED_RETRY/max-retries-none", "arguments: @task(max_retries=None)", FLAGGED, '''
from app.celery import app


@app.task(bind=True, max_retries=None)  # <-
def sync(self, item_id):
    return item_id
'''),
    Form("UNBOUNDED_RETRY/max-retries-none", "arguments: retry_kwargs={'max_retries': None}", FLAGGED, '''
from app.celery import app


@app.task(autoretry_for=(OSError,), retry_kwargs={"max_retries": None})  # <-
def sync(item_id):
    return item_id
'''),
    Form("UNBOUNDED_RETRY/max-retries-none", "arguments: max_retries=5", NOT_FLAGGED, '''
from app.celery import app


@app.task(bind=True, max_retries=5)  # <-
def sync(self, item_id):
    return item_id
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "iteration: while True around an attempt with a constant name", FLAGGED, '''
import os


def link(target):
    while True:  # <-
        try:
            os.symlink(target, "boot.tmp")
            break
        except FileExistsError:
            pass
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "binding: the except cuts the input of the attempt (value = value[:-1])",
         NOT_FLAGGED, '''
def safe_truncate(raw):
    decoded = False
    while not decoded:  # <-
        try:
            text = raw.decode("utf-8")
            decoded = True
        except UnicodeDecodeError:
            raw = raw[:-1]
    return text
''', "app/text_a.py"),
    Form("UNBOUNDED_RETRY/retry-loop", "binding: each pass deletes a key of the document it saves", NOT_FLAGGED, '''
def save_report(report, insert, largest_key):
    failed = True
    while failed:  # <-
        del report[largest_key(report)]
        try:
            insert(report)
            failed = False
        except ValueError:
            pass
''', "app/text_b.py"),
    Form("UNBOUNDED_RETRY/retry-loop", "iteration: each failure pops a candidate the next attempt reads", NOT_FLAGGED,
         '''
def connect_any(hosts, connect):
    while True:  # <-
        try:
            return connect(hosts[0])
        except OSError:
            hosts.pop(0)
''', "app/text_d.py"),
    Form("UNBOUNDED_RETRY/retry-loop", "binding: the except slices another name, the attempt input stays", FLAGGED, '''
def safe_decode(raw, log):
    decoded = False
    while not decoded:  # <-
        try:
            text = raw.decode("utf-8")
            decoded = True
        except UnicodeDecodeError:
            log = log[:-1]
    return text
''', "app/text_c.py"),
    Form("UNBOUNDED_RETRY/retry-loop", "iteration: for _ in itertools.count() around an attempt", FLAGGED, '''
import itertools


def create_admin(make):
    for _ in itertools.count():  # <-
        try:
            make()
            break
        except Exception:
            continue
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "iteration: a fresh name each attempt from itertools.count()", NOT_FLAGGED, '''
import itertools


def atomic_open(path):
    for index in itertools.count():  # <-
        tmp = "{}.tmp{}".format(path, index)
        try:
            return open(tmp, "x")
        except FileExistsError:
            continue
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "binding: a new random name built before the try", NOT_FLAGGED, '''
import os


def unique_fd(uniquename):
    while True:  # <-
        name = uniquename()
        try:
            return os.open(name, os.O_CREAT | os.O_EXCL)
        except FileExistsError:
            continue
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "binding: a constant name built with os.path.join before the try", FLAGGED, '''
import os


def link(folder):
    while True:  # <-
        temp_link = os.path.join(folder, "label.efi.tmp")
        try:
            os.symlink("../label.efi", temp_link)
            break
        except FileExistsError:
            pass
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "binding: the except builds a new unique name", NOT_FLAGGED, '''
import os


def unique_fd(path, uniquename):
    current = path
    while True:  # <-
        try:
            return os.open(current, os.O_CREAT | os.O_EXCL)
        except FileExistsError:
            current = path + "_" + str(uniquename())
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "receiver: next(sleeps) of a finite iterator ends the loop", NOT_FLAGGED, '''
import time


def recv_key(fetch, sleeps):
    while True:  # <-
        try:
            return fetch()
        except OSError:
            time.sleep(next(sleeps))
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "arguments: input() of an operator", NOT_FLAGGED, '''
def ask_username(validate):
    username = None
    while not username:  # <-
        try:
            username = validate(input("Username: "))
        except ValueError:
            username = None
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "strings: a comment says it waits on purpose", NOT_FLAGGED, '''
import time


def connect(sock, address):
    # keep trying until the host is up: the analyzer cannot work without it
    while True:  # <-
        try:
            sock.connect(address)
            break
        except OSError:
            time.sleep(1)
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "wrapping: a management command that waits for the database", NOT_FLAGGED, '''
import time
from django.db import connections


def wait_for_db():
    while True:  # <-
        try:
            connections["default"].cursor()
            break
        except Exception:
            time.sleep(1)
''', "app/management/commands/wait_for_db.py"),
    Form("UNBOUNDED_RETRY/recursive-retry", "receiver: self.get(request, *args, **kwargs) from its except", FLAGGED, '''
class InvoiceDownload:
    def get(self, request, *args, **kwargs):
        try:
            return self.render(request)
        except FileNotFoundError:
            return self.get(request, *args, **kwargs)  # <-
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "wrapping: the handler makes what was missing before the second attempt", NOT_FLAGGED, '''
class InvoiceDownload:
    def get(self, request, *args, **kwargs):
        try:
            return self.render(request)
        except FileNotFoundError:
            self.build(request)
            return self.get(request, *args, **kwargs)
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "naming: a list another thread changed", NOT_FLAGGED, '''
def titles(queue):
    try:
        return [item.title for item in queue]
    except RuntimeError:
        return titles(queue)
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "naming: a module function calls itself with the same arguments", FLAGGED, '''
def fetch(url):
    try:
        return download(url)
    except OSError:
        return fetch(url)  # <-


def download(url):
    return url
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "arguments: the retry passes first_try=False", NOT_FLAGGED, '''
def process(batch, first_try=True):
    try:
        return save(batch)
    except ValueError:
        if first_try:
            return process(batch, first_try=False)  # <-
        raise


def save(batch):
    return batch
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "arguments: half of the batch", NOT_FLAGGED, '''
def ingest(events):
    try:
        return send(events)
    except ValueError:
        middle = len(events) // 2
        return ingest(events[:middle])  # <-


def send(events):
    return events
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "binding: the handler changes the parameter before the call", NOT_FLAGGED, '''
def retrieve(request_kwargs):
    try:
        return execute(request_kwargs)
    except KeyError:
        request_kwargs.pop("pageToken", None)
        return retrieve(request_kwargs)  # <-


def execute(request_kwargs):
    return request_kwargs
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "receiver: a bare name in a method is the module function", NOT_FLAGGED, '''
from rest_framework.fields import get_attribute


class CountField:
    def get_attribute(self, instance):
        try:
            return instance.count
        except AttributeError:
            return get_attribute(instance, self.fallback)  # <-
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "naming: except InterruptedError: continue around os.waitpid", NOT_FLAGGED, '''
import os


def wait_child(pid):
    while True:  # <-
        try:
            return os.waitpid(pid, 0)
        except InterruptedError:
            continue
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "flow: each round tries the next candidate (attempt += 1)", NOT_FLAGGED, '''
def lower_email(connection, user_id, name, domain, IntegrityError):
    email = f"{name.lower()}@{domain}"
    attempt = 1
    while True:  # <-
        try:
            connection.execute("UPDATE users SET email = %s WHERE id = %s", (email, user_id))
            break
        except IntegrityError:
            email = f"{name.lower()}_{attempt}@{domain}"
            attempt += 1
'''),
    Form("UNBOUNDED_RETRY/retry-loop", "flow: only the delay grows, the same connect is repeated", FLAGGED, '''
import random
import time


class Sender:
    def reopen(self):
        delay = 1
        while True:  # <-
            try:
                self.connect()
                return
            except Exception:
                pass
            delay = min(delay * 2, 60)
            wait = delay + random.uniform(0, delay)
            try:
                time.sleep(wait)
            except KeyboardInterrupt:
                raise
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "wrapping: every attempt asks a person", NOT_FLAGGED, '''
def select_camera(cameras):
    answer = input("camera: ")
    try:
        return cameras[int(answer)]
    except ValueError:
        return select_camera(cameras)
''', "shop/select_camera.py"),
    Form("UNBOUNDED_RETRY/recursive-retry", "arguments: the second attempt leaves out the parameter that allows it", NOT_FLAGGED, '''
def get_style(name, default=None):
    try:
        return parse(name)
    except StyleError:
        if default is not None:
            return get_style(default)
        raise
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "arguments: the parameter that allows it is passed on", FLAGGED, '''
def get_style(name, default=None):
    try:
        return parse(name)
    except StyleError:
        if default is not None:
            return get_style(name, default)  # <-
        raise
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "binding: a counter of the object is raised before the attempt", NOT_FLAGGED, '''
class Socket:
    def connect(self, url):
        self.attempts += 1
        try:
            return self.open(url)
        except OSError:
            if self.attempts < 5:
                return self.connect(url)
            raise
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "binding: the failed item is off the queue", NOT_FLAGGED, '''
class Uploader:
    def upload(self):
        if not self.waiting:
            return
        item = self.waiting.pop(0)
        try:
            self.send(item)
        except OSError:
            self.upload()
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "binding: the handler switches to another way", NOT_FLAGGED, '''
class Model:
    def load(self, path):
        try:
            return self.readers[self.backend](path)
        except ImportError:
            self.backend = "cpu"
            return self.load(path)
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "arguments: a parameter a branch asks for is left out", NOT_FLAGGED, '''
def field_of(rows, name, partial=""):
    if partial:
        try:
            return rows[partial + name]
        except KeyError:
            return field_of(rows, name)
    return rows[name]
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "naming: the handler waits as long as the server asks", NOT_FLAGGED, '''
import time


def create(channel):
    try:
        return channel.create()
    except FloodError as error:
        time.sleep(error.seconds)
        return create(channel)
'''),
    Form("UNBOUNDED_RETRY/recursive-retry", "binding: a local name of the handler changes nothing", FLAGGED, '''
def create(channel):
    try:
        return channel.create()
    except OSError as error:
        text = str(error)
        print(text)
        return create(channel)  # <-
'''),
]

ROW_AXES = {
    "naming": "n/a: the types of the rows decide, not names",
    "receiver": "n/a: the row is known by its model",
    "iteration": "n/a: a loop is the same form",
    "binding": "n/a: the flow of the function follows the variables",
    "strings": "n/a: no text decides the form",
    "wrapping": "n/a: a call around it does not change the write",
    "async": "n/a: the async ORM has the same calls with an a in front",
    "py2": "n/a: the project model reads Python 3 only",
    "js": "n/a: Python only",
}
AXES = {
    "UNBOUNDED_RETRY/retry-without-pause": ROW_AXES,
    "UNBOUNDED_RETRY/max-retries-none": {
        "naming": "n/a: the decorator name does not matter, its keywords do",
        "receiver": "n/a: the app of the task is not resolved",
        "iteration": "n/a: no loop in the form",
        "binding": "n/a: the keywords are literal",
        "strings": "n/a: the key max_retries is the only string",
        "wrapping": "n/a: the form is the decorator",
        "async": "n/a: Celery tasks are sync",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "UNBOUNDED_RETRY/retry-loop": {
        "naming": "n/a: the loop is found by its form, not by names",
        "async": "n/a: async for over count() is the same form (one helper)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "UNBOUNDED_RETRY/recursive-retry": {
        "iteration": "n/a: the form is a call, not a loop",
        "strings": "n/a: no strings in the form",
        "async": "n/a: an awaited recursive call is the same call node",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}


# ---------- an attempt that starts again at once ----------
SENDING = "def send(channel, body):\n    sent = False\n    while not sent:  # <-\n        try:\n            channel.publish(body)\n            sent = True\n        except Exception as error:\n            print(error)\n"
FORMS += [
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: until the flag is set", FLAGGED, SENDING),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: while True with return", FLAGGED,
         "import requests\n\n\ndef load(url):\n    while True:  # <-\n        try:\n            return requests.get(url, timeout=9).json()\n        except requests.RequestException:\n            continue\n"),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: the call waits itself until its timeout", NOT_FLAGGED,
         "def wait(future):\n    while True:  # <-\n        try:\n            return future.result(timeout=5)\n        except TimeoutError:\n            print('still running')\n"),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: the call waits, the time stands without its name", NOT_FLAGGED,
         "def wait(future):\n    while True:  # <-\n        try:\n            return future.result(0.05)\n        except TimeoutError:\n            print('still running')\n"),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: a limit of nothing is no wait", FLAGGED,
         "def wait(future, client, parts, job, asyncio, work):\n    while True:  # <-\n        try:\n            return future.result(0)\n        except TimeoutError:\n            print('still running')\n"),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: no limit, the error is of the work itself", FLAGGED,
         "def wait(future, client, parts, job, asyncio, work):\n    while True:  # <-\n        try:\n            return future.result(None)\n        except TimeoutError:\n            print('still running')\n"),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: join of texts is no wait", FLAGGED,
         "def wait(future, client, parts, job, asyncio, work):\n    while True:  # <-\n        try:\n            return client.send(', '.join(parts))\n        except TimeoutError:\n            print('still running')\n"),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: a job of a pool waits", NOT_FLAGGED,
         "def wait(future, client, parts, job, asyncio, work):\n    while True:  # <-\n        try:\n            return job.get(5)\n        except TimeoutError:\n            print('still running')\n"),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: wait_for has the time as its second argument", NOT_FLAGGED,
         "def wait(future, client, parts, job, asyncio, work):\n    while True:  # <-\n        try:\n            return asyncio.wait_for(work, 5)\n        except TimeoutError:\n            print('still running')\n"),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: a queue gives the next job", NOT_FLAGGED,
         "def work(queue):\n    while True:  # <-\n        try:\n            job = queue.get()\n            if job is None:\n                break\n            job()\n        except Exception as error:\n            print(error)\n"),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: a pause", NOT_FLAGGED, "import time\n\n\n" + SENDING.replace("print(error)", "time.sleep(5)")),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: a counter", NOT_FLAGGED, SENDING.replace("print(error)", "number += 1\n            if number > 5:\n                raise")),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: it takes the next item", NOT_FLAGGED, SENDING.replace("channel.publish(body)", "channel.publish(body.pop())")),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: the error leaves the loop", NOT_FLAGGED, SENDING.replace("print(error)", "break")),
    Form("UNBOUNDED_RETRY/retry-without-pause", "arguments: the error says what to try next", NOT_FLAGGED, SENDING.replace("Exception as error", "KeyError").replace("print(error)", "body = b''")),
]
