"""Forms of the THREAD_LIFECYCLE sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/workers.py",)

FORMS = [
    Form("THREAD_LIFECYCLE/future-dropped", "receiver: executor.submit(...) as a statement", FLAGGED, '''
from concurrent.futures import ThreadPoolExecutor

POOL = ThreadPoolExecutor()


def release(lock):
    POOL.submit(lock.release)  # <-
'''),
    Form("THREAD_LIFECYCLE/future-dropped", "binding: futures kept in a list nobody reads", FLAGGED, '''
from concurrent.futures import ThreadPoolExecutor


def load_all(items, load):
    with ThreadPoolExecutor() as pool:
        futures = [pool.submit(load, item) for item in items]  # <-
    return len(items)
'''),
    Form("THREAD_LIFECYCLE/future-dropped", "wrapping: the submitted function catches its own errors", NOT_FLAGGED, '''
import logging
from concurrent.futures import ThreadPoolExecutor

POOL = ThreadPoolExecutor()
logger = logging.getLogger(__name__)


def in_slot(job, slot):
    with slot:
        try:
            job()
        except Exception:
            logger.exception("job failed")


def start(job, slot):
    POOL.submit(in_slot, job, slot)  # <-
'''),
    Form("THREAD_LIFECYCLE/map-not-consumed", "iteration: pool.map(...) result thrown away", FLAGGED, '''
from concurrent.futures import ThreadPoolExecutor


def warm(urls, fetch):
    with ThreadPoolExecutor() as pool:
        pool.map(fetch, urls)  # <-
'''),
    Form("THREAD_LIFECYCLE/map-not-consumed", "iteration: list(pool.map(...))", NOT_FLAGGED, '''
from concurrent.futures import ThreadPoolExecutor


def warm(urls, fetch):
    with ThreadPoolExecutor() as pool:
        return list(pool.map(fetch, urls))  # <-
'''),
    Form("THREAD_LIFECYCLE/thread-at-import", "wrapping: Thread(...).start() in AppConfig.ready()", FLAGGED, '''
import threading
from django.apps import AppConfig


def poll():
    return None


class CoreConfig(AppConfig):
    def ready(self):
        threading.Thread(target=poll, daemon=True).start()  # <-
''', "app/apps.py"),
    Form("THREAD_LIFECYCLE/thread-at-import", "wrapping: a thread started in a plain function", NOT_FLAGGED, '''
import threading


def poll():
    return None


def start_polling():
    threading.Thread(target=poll, daemon=True).start()  # <-
'''),
    Form("THREAD_LIFECYCLE/thread-in-request", "receiver: a thread started in a view method", FLAGGED, '''
import threading
from rest_framework.views import APIView


def export(data):
    return data


class ExportView(APIView):
    def post(self, request):
        threading.Thread(target=export, args=(request.data,), daemon=True).start()  # <-
        return None
''', "app/views.py"),
    Form("THREAD_LIFECYCLE/thread-in-request", "receiver: the same start outside a request handler", NOT_FLAGGED, '''
import threading


def export(data):
    return data


def export_later(data):
    threading.Thread(target=export, args=(data,), daemon=True).start()  # <-
'''),
    Form("THREAD_LIFECYCLE/thread-not-joined", "arguments: a non-daemon thread whose target waits on a FIFO", FLAGGED, '''
import threading


def swap_write(path, data):
    with open(path, "w") as fifo:
        fifo.write(data)


def feed(path, data):
    threading.Thread(target=swap_write, args=(path, data)).start()  # <-
'''),
    Form("THREAD_LIFECYCLE/thread-not-joined", "binding: the target calls a function of the file that posts", FLAGGED, '''
import threading
import requests


def upload(reports):
    requests.post("https://stats", json=reports)


def run_analytics(reports):
    upload(reports)


def start(reports):
    threading.Thread(target=run_analytics, args=(reports,)).start()  # <-
'''),
    Form("THREAD_LIFECYCLE/thread-not-joined", "arguments: daemon=True", NOT_FLAGGED, '''
import threading


def swap_write(path, data):
    with open(path, "w") as fifo:
        fifo.write(data)


def feed(path, data):
    threading.Thread(target=swap_write, args=(path, data), daemon=True).start()  # <-
'''),
    Form("THREAD_LIFECYCLE/thread-not-joined", "binding: the target is short and ends by itself (no loop, no wait)", NOT_FLAGGED, '''
import threading


def run_maintenance(sessions):
    sessions.filter(expired=True).delete()


def maintain(sessions):
    threading.Thread(target=run_maintenance, args=(sessions,)).start()  # <-
'''),
    Form("THREAD_LIFECYCLE/stale-db-connection", "iteration: a thread loop queries the database without close_old_connections", FLAGGED, '''
import threading
import time
from app.models import Job


def watch():
    while True:  # <-
        Job.objects.filter(done=False).count()
        time.sleep(5)


def start():
    threading.Thread(target=watch, daemon=True).start()
'''),
    Form("THREAD_LIFECYCLE/stale-db-connection", "iteration: close_old_connections in the loop", NOT_FLAGGED, '''
import threading
import time
from django.db import close_old_connections
from app.models import Job


def watch():
    while True:  # <-
        close_old_connections()
        Job.objects.filter(done=False).count()
        time.sleep(5)


def start():
    threading.Thread(target=watch, daemon=True).start()
'''),
    Form("THREAD_LIFECYCLE/future-dropped", "wrapping: an invoke task a developer runs from a terminal", NOT_FLAGGED, '''
import concurrent.futures

from invoke import task


@task
def debug(context):
    with concurrent.futures.ThreadPoolExecutor() as executor:
        executor.submit(dump_ports, context)  # <-
        context.run("docker compose up")
'''),
    Form("THREAD_LIFECYCLE/future-dropped", "wrapping: a task of the file that wraps invoke's task", NOT_FLAGGED, '''
import concurrent.futures

from invoke import task as invoke_task


def task(function=None, **kwargs):
    return invoke_task(**kwargs)(function)


@task
def debug(context):
    with concurrent.futures.ThreadPoolExecutor() as executor:
        executor.submit(dump_ports, context)  # <-
        context.run("docker compose up")
'''),
    Form("THREAD_LIFECYCLE/future-dropped", "wrapping: a Celery task is a worker, not a terminal", FLAGGED, '''
import concurrent.futures

from celery import shared_task


@shared_task
def sync(items):
    with concurrent.futures.ThreadPoolExecutor() as executor:
        executor.submit(load, items)  # <-
'''),
]

ROW_AXES = {
    "naming": "n/a: the types and the calls decide, not names",
    "receiver": "n/a: the receiver is known by its type",
    "iteration": "n/a: a loop is one of the forms",
    "binding": "n/a: a call that is kept in a name is read by the older check",
    "strings": "n/a: no text decides the form",
    "wrapping": "n/a: a call around it does not change the work",
    "async": "n/a: the same calls",
    "py2": "n/a: the project model reads Python 3 only",
    "js": "n/a: Python only",
}
AXES = {
    "THREAD_LIFECYCLE/pool-error-unseen": ROW_AXES,
    "THREAD_LIFECYCLE/future-dropped": {
        "naming": "n/a: submit is matched on an executor receiver",
        "arguments": "n/a: submit arguments",
        "iteration": "n/a: a comprehension of submits is the binding form",
        "strings": "n/a: no strings decide the form",
        "async": "n/a: asyncio tasks are not threads (ASYNC_MISUSE covers them)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "THREAD_LIFECYCLE/map-not-consumed": {
        "naming": "n/a: map of an executor",
        "receiver": "n/a: the with-bound executor",
        "arguments": "n/a: map arguments",
        "binding": "n/a: a name never read is the same as a statement",
        "strings": "n/a: no strings decide the form",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: asyncio tasks are not threads (ASYNC_MISUSE covers them)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "THREAD_LIFECYCLE/thread-at-import": {
        "naming": "n/a: Thread(...).start()",
        "receiver": "n/a: threading.Thread",
        "arguments": "n/a: daemon does not matter at import",
        "iteration": "n/a: no loop",
        "binding": "n/a: no binding",
        "strings": "n/a: no strings decide the form",
        "async": "n/a: asyncio tasks are not threads (ASYNC_MISUSE covers them)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "THREAD_LIFECYCLE/thread-in-request": {
        "naming": "n/a: Thread(...).start()",
        "arguments": "n/a: daemon does not matter in a request",
        "iteration": "n/a: no loop",
        "binding": "n/a: no binding",
        "strings": "n/a: no strings decide the form",
        "wrapping": "n/a: view decorators are one helper",
        "async": "n/a: asyncio tasks are not threads (ASYNC_MISUSE covers them)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "THREAD_LIFECYCLE/thread-not-joined": {
        "naming": "n/a: Thread(...).start()",
        "receiver": "n/a: threading.Thread",
        "iteration": "n/a: a loop of starts is the same form",
        "strings": "n/a: no strings decide the form",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: asyncio tasks are not threads (ASYNC_MISUSE covers them)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "THREAD_LIFECYCLE/stale-db-connection": {
        "naming": "n/a: Thread targets and Thread.run are one helper",
        "receiver": "n/a: Model.objects",
        "arguments": "n/a: no arguments",
        "binding": "n/a: the target name is the binding",
        "strings": "n/a: no strings decide the form",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: asyncio tasks are not threads (ASYNC_MISUSE covers them)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}

POOL_HEAD = "from concurrent.futures import ThreadPoolExecutor\n\nimport requests\n\n\ndef load(url):\n    page = requests.get(url, timeout=5)\n    page.raise_for_status()\n    save(page.text)\n\n\n" \
            "def careful(url):\n    try:\n        save(requests.get(url, timeout=5).text)\n    except Exception as error:\n        print(error)\n\n\ndef save(text):\n    print(text)\n\n\n"
FORMS += [
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: submit() in a loop", FLAGGED, POOL_HEAD
         + "def load_all(urls):\n    with ThreadPoolExecutor() as pool:\n        for url in urls:\n            pool.submit(load, url)  # <-\n    return True\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: map() without a reader", FLAGGED, POOL_HEAD
         + "def load_all(urls):\n    with ThreadPoolExecutor() as pool:\n        pool.map(load, urls)  # <-\n    return True\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: the function keeps its errors itself", NOT_FLAGGED, POOL_HEAD
         + "def load_all(urls):\n    with ThreadPoolExecutor() as pool:\n        for url in urls:\n            pool.submit(careful, url)  # <-\n    return True\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: the function only calls one that keeps its errors", NOT_FLAGGED, POOL_HEAD
         + "def outer(url):\n    careful(url)\n\n\ndef load_all(urls):\n    with ThreadPoolExecutor() as pool:\n        for url in urls:\n            pool.submit(outer, url)  # <-\n    return True\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: the function logs the error and lets it out", FLAGGED, POOL_HEAD
         + "def told(url):\n    try:\n        requests.get(url, timeout=5)\n    except Exception as error:\n        print(error)\n        raise\n\n\n"
           "def load_all(urls):\n    with ThreadPoolExecutor() as pool:\n        for url in urls:\n            pool.submit(told, url)  # <-\n    return True\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "binding: a pool of the module, nobody waits for the work", NOT_FLAGGED, POOL_HEAD
         + "WORKERS = ThreadPoolExecutor(max_workers=2)\n\n\ndef later(url):\n    WORKERS.submit(load, url)  # <-\n    return True\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: apply_async() without error_callback", FLAGGED, POOL_HEAD.replace("from concurrent.futures import ThreadPoolExecutor", "from multiprocessing import Pool")
         + "def load_all(urls):\n    with Pool() as pool:\n        for url in urls:\n            pool.apply_async(load, (url,))  # <-\n        pool.close()\n        pool.join()\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: apply_async() tells its errors", NOT_FLAGGED, POOL_HEAD.replace("from concurrent.futures import ThreadPoolExecutor", "from multiprocessing import Pool")
         + "def load_all(urls):\n    with Pool() as pool:\n        for url in urls:\n            pool.apply_async(load, (url,), error_callback=print)  # <-\n        pool.close()\n        pool.join()\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: map() of processes raises itself", NOT_FLAGGED, POOL_HEAD.replace("from concurrent.futures import ThreadPoolExecutor", "from multiprocessing import Pool")
         + "def load_all(urls):\n    with Pool() as pool:\n        pool.map(load, urls)  # <-\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: a function that it calls keeps the errors of the network", NOT_FLAGGED, POOL_HEAD
         + "def fetch(url):\n    try:\n        return requests.get(url, timeout=5).text\n    except requests.RequestException as error:\n        print(error)\n        return ''\n\n\ndef keep(url):\n    save(fetch(url))\n\n\n"
           "def load_all(urls):\n    with ThreadPoolExecutor() as pool:\n        for url in urls:\n            pool.submit(keep, url)  # <-\n    return True\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "binding: the pool has a name first, shutdown() waits", FLAGGED, POOL_HEAD
         + "def keep(url):\n    save(requests.get(url, timeout=5).text)\n\n\ndef load_all(urls):\n    pool = ThreadPoolExecutor()\n    for url in urls:\n        pool.submit(keep, url)  # <-\n    pool.shutdown()\n    return True\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "receiver: map() of multiprocessing raises the error itself", NOT_FLAGGED, "from multiprocessing import Pool\n" + POOL_HEAD
         + "def keep(url):\n    save(requests.get(url, timeout=5).text)\n\n\ndef load_all(urls):\n    pool = Pool(3)\n    pool.map(keep, urls)  # <-\n    pool.close()\n    pool.join()\n    return True\n"),
    Form("THREAD_LIFECYCLE/pool-error-unseen", "arguments: the results are read", NOT_FLAGGED, POOL_HEAD
         + "def load_all(urls):\n    with ThreadPoolExecutor() as pool:\n        return list(pool.map(load, urls))  # <-\n"),
]
