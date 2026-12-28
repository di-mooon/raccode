"""Forms of WRAPPER_FUNCTION sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged). Form(rule_id, "axis: variant", FLAGGED or NOT_FLAGGED, code of the new file, its path, existing): existing =
((path, text), ...) committed at the base."""
from collections import namedtuple

from rc_shop import alone

KEEP = """def store(row, name):
    return {name: row}


def keep(row):
    return store(row, "day")
"""

Form = namedtuple("Form", "rule_id axis_variant expected code path existing", defaults=("app/rekey.py", ()))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

STORE = ("app/store.py", '''def environment_path(view_root):
    return view_root + "/env"
''')

FORMS = [
    Form("WRAPPER_FUNCTION/second-name", "naming: a private wrapper of a project function", FLAGGED, '''from app.store import environment_path


def _rekey_env_path(view_root):  # <-
    return environment_path(view_root)


def rekey(view_root):
    return _rekey_env_path(view_root)
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/project-function", "naming: a public wrapper of a project function", FLAGGED, '''from app.store import environment_path


def rekey_path(view_root):  # <-
    return environment_path(view_root)


def rekey(view_root):
    return rekey_path(view_root)
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/project-function", "arguments: keyword arguments of the same names", FLAGGED, '''from app.host import get_client_ip


def user_ip(request):  # <-
    return get_client_ip(request=request)


def log(request):
    return user_ip(request)
''', existing=(("app/host.py", "def get_client_ip(request):\n    return request.META['REMOTE_ADDR']\n"),)),
    Form("WRAPPER_FUNCTION/project-function", "receiver: a function of a project module through the module", FLAGGED, '''from app import store


def env_path(view_root):  # <-
    return store.environment_path(view_root)


def rekey(view_root):
    return env_path(view_root)
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/project-function", "receiver: one of the module's facade functions over one store module", NOT_FLAGGED, '''from app import store


def enqueue_task(func, args):
    store.add(func, args)


def tasks_are_waiting():
    return store.tasks_are_waiting()


def remove_queued_tasks(job_id):
    return store.cancel_job_tasks(job_id)


def run(job_id):
    enqueue_task(len, ())
    return tasks_are_waiting() and remove_queued_tasks(job_id)
''', path="app/queue.py", existing=(("app/store.py", '''def add(func, args):
    return (func, args)


def tasks_are_waiting():
    return False


def cancel_job_tasks(job_id):
    return 0
'''),)),
    Form("WRAPPER_FUNCTION/project-function", "strings: named by a dotted text in a worker's function list", NOT_FLAGGED, '''from app.topology import process_topology


async def async_process_topology(*args, **kwargs):
    return process_topology(*args, **kwargs)
''', path="app/tasks/topology_task.py", existing=(("app/topology.py", "def process_topology(*args, **kwargs):\n    return args\n"),
                                                 ("app/worker.py", 'FUNCTIONS = ["app.tasks.topology_task.async_process_topology"]\n'))),
    Form("WRAPPER_FUNCTION/project-function", "binding: a method of an object (the facade binds its receiver)", NOT_FLAGGED, '''from app.registry import settings_registry


def register_validate(category, func):
    settings_registry.register_validate(category, func)
''', path="app/conf/__init__.py", existing=(("app/registry.py", '''class Registry:
    def register_validate(self, category, func):
        return (category, func)


def register_validate(category, func):
    return (category, func)


settings_registry = Registry()
'''),)),
    Form("WRAPPER_FUNCTION/project-function", "wrapping: a computed callee (load_func(setting)(...))", NOT_FLAGGED, '''from app.loading import load_func


def transition_name(entity_type, state):
    return load_func(settings.TRANSITION_NAME)(entity_type, state)
''', existing=(("app/loading.py", "def load_func(path):\n    return path\n"),)),
    Form("WRAPPER_FUNCTION/project-function", "iteration: main() of a script or an Ansible module", NOT_FLAGGED, '''from app.module import run_module


def main():
    run_module()


if __name__ == "__main__":
    main()
''', path="plugins/modules/dns.py", existing=(("app/module.py", "def run_module():\n    return 0\n"),)),
    Form("WRAPPER_FUNCTION/project-function", "strings: passed by name in another file (a URL route)", NOT_FLAGGED, '''from app.errors import raise_405


def misago_405(request):
    return raise_405(request)
''', path="app/views.py", existing=(("app/errors.py", "def raise_405(request):\n    return request\n"),
                                    ("app/urls.py", "from app import views\n\nurlpatterns = [path('405', views.misago_405)]\n"))),
    Form("WRAPPER_FUNCTION/project-function", "strings: the docstring says it is kept for compatibility", NOT_FLAGGED, '''from app.files import validate_uploaded_file


def validate_attachment_file(attachment):
    """Note: Retained for compatibility with existing database migrations."""
    validate_uploaded_file(attachment)


def check(attachment):
    validate_attachment_file(attachment)
    return attachment.name
''', existing=(("app/files.py", "def validate_uploaded_file(attachment):\n    return attachment\n"),)),
    Form("WRAPPER_FUNCTION/second-name", "async: an async wrapper awaiting a project function", FLAGGED, '''from app.store import fetch_environment


async def _fetch(view_root):  # <-
    return await fetch_environment(view_root)


async def rekey(view_root):
    return await _fetch(view_root)
''', existing=(("app/store.py", "async def fetch_environment(view_root):\n    return view_root\n"),)),
    Form("WRAPPER_FUNCTION/project-function", "async: it makes a coroutine of a plain call", NOT_FLAGGED, '''from app.store import environment_path


async def rekey_path(view_root):
    return environment_path(view_root)


async def rekey(view_root, gather):
    return await gather(rekey_path(view_root))
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/project-function", "strings: a test replaces it by its name", NOT_FLAGGED, '''from app.store import environment_path


def rekey_path(view_root):
    return environment_path(view_root)


def rekey(view_root):
    return rekey_path(view_root) + "/key"
''', existing=(STORE, ("tests/test_rekey.py", "from app import rekey\n\n\ndef test_rekey(monkeypatch):\n    monkeypatch.setattr(rekey, \"rekey_path\", lambda root: root)\n    assert rekey.rekey(1) == 1\n"))),
    Form("WRAPPER_FUNCTION/project-function", "strings: a test calls it", FLAGGED, '''from app.store import environment_path


def rekey_path(view_root):  # <-
    return environment_path(view_root)


def rekey(view_root):
    return rekey_path(view_root) + "/key"
''', existing=(STORE, ("tests/test_rekey.py", "from app import rekey\n\n\ndef test_rekey():\n    assert rekey.rekey_path(1) == rekey.rekey(1)\n"))),
    Form("WRAPPER_FUNCTION/second-name", "binding: the caller has a variable with the name of the called one", NOT_FLAGGED, '''from app.store import environment_path


def _environment_path(view_root):
    return environment_path(view_root)


def rekey(view_root):
    environment_path = _environment_path(view_root)
    return environment_path + "/key"
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/library-alias", "binding: the caller has a variable with the name of the library function", NOT_FLAGGED, '''from slugs import slugify


def _slug(text):
    return slugify(text)


def rekey(text):
    slugify = _slug(text)
    return slugify + "-key"
'''),
    Form("WRAPPER_FUNCTION/library-alias", "naming: a private alias of a library function", FLAGGED, '''from fastapi.encoders import jsonable_encoder


def _json_value(value):  # <-
    return jsonable_encoder(value)


def dump(value):
    return _json_value(value)
''', path="app/config.py"),
    Form("WRAPPER_FUNCTION/library-alias", "receiver: a public name over a library function (a named primitive)", NOT_FLAGGED, '''from uuid import uuid5


def make_id(namespace, name):
    return uuid5(namespace, name)
''', path="app/ids.py"),
    Form("WRAPPER_FUNCTION/library-alias", "arguments: a default bound (def f(value, mode=STRICT))", NOT_FLAGGED, '''from fastapi.encoders import jsonable_encoder


def _json_value(value, exclude=None):
    return jsonable_encoder(value, exclude)
''', path="app/config.py"),
    Form("WRAPPER_FUNCTION/second-name", "naming: a public name others may use", NOT_FLAGGED, '''from app.store import environment_path


def env_path(view_root):
    return environment_path(view_root)


def rekey(view_root):
    return env_path(view_root)
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/second-name", "strings: a comment above tells why there are two", NOT_FLAGGED, '''from app.store import environment_path


# kept apart: the next release reads it from the settings
def _env_path(view_root):
    return environment_path(view_root)


def rekey(view_root):
    return _env_path(view_root)
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/second-name", "wrapping: a test replaces it by its name", NOT_FLAGGED, '''from app.store import environment_path


def _env_path(view_root):
    return environment_path(view_root)


def rekey(view_root):
    return _env_path(view_root)
''', existing=(STORE, ("tests/test_rekey.py", 'from app import rekey\n\n\ndef test_rekey(monkeypatch):\n    monkeypatch.setattr(rekey, "_env_path", str)\n'))),
    Form("WRAPPER_FUNCTION/second-name", "iteration: every module of the project has its own one", NOT_FLAGGED, '''from app.store import environment_path


def _env_path(view_root):
    return environment_path(view_root)


def rekey(view_root):
    return _env_path(view_root)
''', existing=(STORE, ("app/other.py", "from app.store import environment_path\n\n\ndef _env_path(view_root):\n    return environment_path(view_root)\n\n\nHERE = _env_path(1)\n"))),
    Form("WRAPPER_FUNCTION/second-name", "async: it makes a coroutine of a plain answer", NOT_FLAGGED, '''from app.store import environment_path


async def _env_path(view_root):
    return environment_path(view_root)


async def rekey(view_root):
    return await _env_path(view_root)
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/second-name", "strings: a comment in the function tells why there are two", NOT_FLAGGED, '''from app.store import environment_path


def _env_place(view_root):
    # the place, not the address of the web server
    return environment_path(view_root)


def rekey(view_root):
    return _env_place(view_root)
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/second-name", "strings: a comment above a row of such functions", NOT_FLAGGED, '''from app.store import environment_path, log_path

# the old names, the scripts of the servers import them


def _log_path(view_root):
    return log_path(view_root)


def _env_path(view_root):
    return environment_path(view_root)


def rekey(view_root):
    return _env_path(view_root), _log_path(view_root)
''', existing=(("app/store.py", STORE[1] + "\n\ndef log_path(view_root):\n    return view_root + '/log'\n"),)),
    Form("WRAPPER_FUNCTION/second-name", "naming: a word of its own in several places", NOT_FLAGGED, '''from app.store import environment_path


def _env_place(view_root):
    return environment_path(view_root)


def rekey(view_root):
    return _env_place(view_root)


def again(view_root):
    return _env_place(view_root) + "/again"
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/second-name", "strings: the text of the function tells why there are two", NOT_FLAGGED, '''from app.store import environment_path


def _get_path(view_root):
    """The old name, kept for the scripts of the servers."""
    return environment_path(view_root)


def rekey(view_root):
    return _get_path(view_root)
''', existing=(STORE,)),
    Form("WRAPPER_FUNCTION/second-name", "receiver: a private method that gives its arguments on and has one caller", FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP + "\n\nclass Shelf:\n    def put(self, row):\n        return self._by_day(\"day\", row)\n\n    def _by_day(self, day, row):  # <-\n        return store(row, day)\n"})),
    Form("WRAPPER_FUNCTION/second-name", "receiver: the called one belongs to a computed object", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP + "\n\nclass Shelf:\n    def __init__(self, row):\n        self.row = row\n\n    def put(self):\n        return store(self.row, 1)\n\n\ndef two(row):\n    return _put(row)\n\n\ndef _put(row):\n    return Shelf(row).put()\n"})),
    Form("WRAPPER_FUNCTION/second-name", "iteration: a class that gives many calls on is a face", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP + "\n\nclass Shelf:\n    def put(self, row):\n        return self._by_day(\"day\", row)\n\n    def _by_day(self, day, row):\n        return store(row, day)\n\n"
                              "    def last(self, row):\n        return keep(row)\n\n    def first(self, row):\n        return keep(row)\n"})),
    Form("WRAPPER_FUNCTION/second-name", "iteration: another private function of the file does the same", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP + "\n\ndef put(row):\n    _check(row)\n    return _by_day(row, \"day\")\n\n\ndef _by_day(row, day):\n    return store(row, day)\n\n\ndef _check(row):\n    return keep(row)\n"})),
    # one-known-caller
    Form("WRAPPER_FUNCTION/one-known-caller", "naming: a function that gives its arguments on and has one caller", FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP.replace("store(row, \"day\")\n", "by_day(\"day\", row)\n") + "\n\ndef by_day(day, row):  # <-\n    return store(row, day)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "arguments: it computes an argument", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP.replace("store(row, \"day\")\n", "_by_day(row, \"day\")\n") + "\n\ndef _by_day(row, day):\n    return store(row, day.title())\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "arguments: a constant gives the call a name", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP.replace("store(row, \"day\")\n", "_of_day(row)\n") + "\n\ndef _of_day(row):\n    return store(row, \"day\")\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "iteration: two places call it", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP.replace("store(row, \"day\")\n", "_by_day(row, \"day\")\n") + "\n\ndef two(row):\n    return _by_day(row, \"day\"), row\n\n\ndef _by_day(row, day):\n    return store(row, day)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "naming: one step of a set with the same first word", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP.replace("store(row, \"day\")\n", "_by_day(\"day\", row)\n") + "\n\ndef _by_day(day, row):\n    return store(row, day)\n\n\ndef _by_week(row):\n    return row.week\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "strings: it is called by its name", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP.replace("store(row, \"day\")\n", "_by_day(row, \"day\")\n") + "\n\ndef _by_day(row, day):\n    return store(row, day)\n\n\nKEEPERS = [\"_by_day\"]\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "wrapping: a decorator gives it a meaning", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP.replace("store(row, \"day\")\n", "_by_day(row, \"day\")\n") + "\n\n@cached\ndef _by_day(row, day):\n    return store(row, day)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "async: it makes a coroutine of a plain answer", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP + "\n\nasync def run(rows, gather):\n    return await gather(put(\"day\", rows))\n\n\nasync def put(day, row):\n    return store(row, day)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "async: a coroutine that is given on", FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP + "\n\nasync def fetch(row, day):\n    return await row.get(day)\n\n\nasync def run(row):\n    return await put(\"day\", row)\n\n\nasync def put(day, row):  # <-\n    return await fetch(row, day)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "binding: the caller has a variable with the name of the function behind it", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/keep.py": KEEP + "\n\ndef run(row):\n    store = put(\"day\", row)\n    return store or row\n\n\ndef put(day, row):\n    return store(row, day)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "naming: the object behind it is private to its module", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/run.py": "from app.shelf import put\n\n\ndef run(row):\n    return put(\"day\", row)\n",
        "app/shelf.py": "class Shelf:\n    def add(self, row, day):\n        return [row, day]\n\n\n_shelf = Shelf()\n\n\ndef put(day, row):\n    return _shelf.add(row, day)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "naming: the function behind it is public", FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/run.py": "from app.shelf import put\n\n\ndef run(row):\n    return put(\"day\", row)\n", "app/shelf.py": "from app.keep import store\n\n\ndef put(day, row):  # <-\n    return store(row, day)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "naming: a package offers it", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/run.py": "from app.shelf import put\n\n\ndef run(row):\n    return put(\"day\", row)\n", "app/shelf/__init__.py": "from app.keep import store\n\n\ndef put(day, row):\n    return store(row, day)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "iteration: a function of another file does the same", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/run.py": "from app.shelf import put\n\n\ndef run(row):\n    return put(\"day\", row)\n", "app/shelf.py": "from app.keep import store\n\n\ndef put(day, row):\n    return store(row, day)\n",
        "app/week.py": "def shelve(day, row):\n    from app.keep import store\n    return store(row, day)\n\n\nprint(shelve(\"mon\", 1), shelve(\"tue\", 2))\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "strings: a test replaces it by its name", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/run.py": "from app import shelf\n\n\ndef run(row):\n    return shelf.put(\"day\", row)\n", "app/shelf.py": "from app.keep import store\n\n\ndef put(day, row):\n    return store(row, day)\n",
        "tests/test_run.py": "from app import shelf\nfrom app.run import run\n\n\ndef test_run(monkeypatch):\n    monkeypatch.setattr(shelf, \"put\", lambda day, row: day)\n    assert run(1) == \"day\"\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "naming: two names of one thing in capitals", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/run.py": "from app.shelf import putRow\n\n\ndef run(row):\n    return putRow(\"day\", row)\n",
        "app/shelf.py": "from app.keep import store\n\n\ndef putRow(day, row):\n    return store(row, day)\n\n\ndef putRowNames(rows):\n    return [row.name for row in rows]\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "iteration: another function begins with the same call and does more", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/run.py": "from app.shelf import put_day\n\n\ndef run(row):\n    return put_day(\"day\", row)\n", "app/shelf.py": "from app.keep import store\n\n\ndef put_day(day, row):\n    store(row, day)\n",
        "app/week.py": "from app.keep import store\n\n\ndef put_week(day, row):\n    store(row, day)\n    print(row)\n\n\nput_week(1, 2)\nput_week(2, 3)\n"})),
    Form("WRAPPER_FUNCTION/one-known-caller", "arguments: it calls a method of its argument", NOT_FLAGGED, alone({"app/keep.py": KEEP}, {
        "app/run.py": "from app.shelf import Shelf, rows_of\n\n\ndef run(day):\n    return rows_of(day, Shelf())\n",
        "app/shelf.py": "class Shelf:\n    def rows(self, day):\n        return [day]\n\n\ndef rows_of(day, shelf: Shelf):\n    return shelf.rows(day)\n"})),
]

AXES = {
    "WRAPPER_FUNCTION/one-known-caller": {
        "receiver": "n/a: a method whose receiver is not known at one call is never proven",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "WRAPPER_FUNCTION/project-function": {
        "py2": "n/a: a file that does not parse under Python 3 is not checked",
        "js": "n/a: Python definitions only",
    },
    "WRAPPER_FUNCTION/second-name": {
        "arguments": "n/a: the forms are those of project-function",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python definitions only",
    },
    "WRAPPER_FUNCTION/library-alias": {
        "iteration": "n/a: the body is one call, no loop",
        "strings": "n/a: the callback forms are those of project-function",
        "wrapping": "n/a: the computed callee form is that of project-function",
        "async": "n/a: the await form is that of project-function",
        "py2": "n/a: a file that does not parse under Python 3 is not checked",
        "js": "n/a: Python definitions only",
    },
}
