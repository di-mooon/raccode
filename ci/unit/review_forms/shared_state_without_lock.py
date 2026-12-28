"""Forms of the SHARED_STATE_WITHOUT_LOCK sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/workers.py",)

FORMS = [
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "binding: a cache returned while fresh, rebuilt when stale",
         NOT_FLAGGED, '''
import datetime

updates = {}


def latest_updates(check_version):
    next_check = datetime.datetime.now() - datetime.timedelta(days=1)
    if updates and updates["timestamp"] > next_check:
        return updates
    updates.update(check_version())  # <-
    updates["timestamp"] = datetime.datetime.now()
''', "app/updates_a.py"),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "naming: a counter that caps how often a warning shows",
         NOT_FLAGGED, '''
import warnings

_warning_count = 0
_MAX_WARNING_COUNT = 20


def validate(version):
    global _warning_count
    if _warning_count < _MAX_WARNING_COUNT:
        warnings.warn("old version %s" % version)
        _warning_count += 1  # <-
''', "app/updates_c.py"),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "arguments: the cap written first (MAX > n), a logger call",
         NOT_FLAGGED, '''
import logging

logger = logging.getLogger(__name__)
_warned = 0
_MAX_WARNED = 5


def warn_once(name):
    global _warned
    if _MAX_WARNED > _warned:
        logger.warning("deprecated: %s", name)
        _warned = _warned + 1  # <-
''', "app/updates_e.py"),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "binding: the age of the cache is a name of its own",
         NOT_FLAGGED, '''
import time

_cache = {}
_loaded_at = 0


def settings(load):
    global _loaded_at
    if _cache and _loaded_at + 60 > time.time():
        return _cache
    _cache.update(load())  # <-
    _loaded_at = time.time()
    return _cache
''', "app/updates_f.py"),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "naming: a capped counter that also sends a message",
         FLAGGED, '''
import warnings

_sent_count = 0
_MAX_SENT = 20


def notify(send, text):
    global _sent_count
    if _sent_count < _MAX_SENT:
        send(text)
        _sent_count += 1  # <-
''', "app/updates_d.py"),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "binding: a counter returned at its limit, then increased",
         FLAGGED, '''
state = {"n": 0}


def take(limit):
    if state["n"] >= limit:
        return state
    state["n"] = state["n"] + 1  # <-
    return state
''', "app/updates_b.py"),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "binding: check then change a module counter", FLAGGED, '''
_message_count = {"n": 0}


def check_limit(limit):
    if _message_count["n"] >= limit:
        return False
    _message_count["n"] = _message_count["n"] + 1  # <-
    return True
'''),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "iteration: a thread target counts into a module dict", FLAGGED, '''
import threading

counts = {}


def work(item):
    counts[item] = counts.get(item, 0) + 1  # <-


def run(items):
    for item in items:
        threading.Thread(target=work, args=(item,)).start()
'''),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "wrapping: the change is under a lock", NOT_FLAGGED, '''
import threading

_LOCK = threading.Lock()
_message_count = {"n": 0}


def check_limit(limit):
    with _LOCK:
        if _message_count["n"] >= limit:
            return False
        _message_count["n"] = _message_count["n"] + 1  # <-
    return True
'''),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "receiver: __init_subclass__ runs once at class creation", NOT_FLAGGED, '''
registry = {}


class Base:
    def __init_subclass__(cls, **kwargs):
        if cls.__name__ in registry:
            return
        registry[cls.__name__] = registry.get(cls.__name__, 0) + 1  # <-
'''),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "naming: a single-threaded script (if __name__ == '__main__')", NOT_FLAGGED, '''
ids = {"n": 0}


def next_id():
    if ids["n"] > 100:
        return None
    ids["n"] = ids["n"] + 1  # <-
    return ids["n"]


if __name__ == "__main__":
    next_id()
''', "tools/generate.py"),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "arguments: each call removes its own item (a parameter)", NOT_FLAGGED, '''
absent = []


def release(machine):
    if machine.label in absent:
        absent.remove(machine.label)  # <-
'''),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "arguments: an item not from a parameter is checked and removed", FLAGGED, '''
absent = []


def reader(queue):
    label = queue.get()
    if label in absent:
        absent.remove(label)  # <-
'''),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "binding: a thread target writes the key of its own parameter", NOT_FLAGGED, '''
import threading

pools = {}


def create(name):
    pools[name] = {"size": 0}  # <-


def run(names):
    for name in names:
        threading.Thread(target=create, args=(name,)).start()
'''),
    Form("SHARED_STATE_WITHOUT_LOCK/shared-module-state", "arguments: a reset to False is the last write", NOT_FLAGGED, '''
import threading

scaling = {}


def scale(platform):
    if scaling.get(platform):
        scaling[platform] = False  # <-


def run(platforms):
    for platform in platforms:
        threading.Thread(target=scale, args=(platform,)).start()
'''),
    Form("SHARED_STATE_WITHOUT_LOCK/self-state-in-threads", "iteration: a method submitted to a pool in a loop does self.total += x", FLAGGED, '''
from concurrent.futures import ThreadPoolExecutor


class Counter:
    def add(self, value):
        self.total += value  # <-

    def run(self, values):
        with ThreadPoolExecutor() as pool:
            for value in values:
                pool.submit(self.add, value)
'''),
    Form("SHARED_STATE_WITHOUT_LOCK/self-state-in-threads", "wrapping: the change is under self._lock", NOT_FLAGGED, '''
from concurrent.futures import ThreadPoolExecutor


class Counter:
    def add(self, value):
        with self._lock:
            self.total += value  # <-

    def run(self, values):
        with ThreadPoolExecutor() as pool:
            for value in values:
                pool.submit(self.add, value)
'''),
]

AXES = {
    "SHARED_STATE_WITHOUT_LOCK/shared-module-state": {
        "strings": "n/a: no strings decide the form",
        "async": "n/a: async functions need an await between check and write (one helper), not tested here",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "SHARED_STATE_WITHOUT_LOCK/self-state-in-threads": {
        "naming": "n/a: any self attribute",
        "receiver": "n/a: self only",
        "arguments": "n/a: the submitted arguments do not change the form",
        "binding": "n/a: the executor bound in the method is the binding",
        "strings": "n/a: no strings decide the form",
        "async": "n/a: async functions need an await between check and write (one helper), not tested here",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}
