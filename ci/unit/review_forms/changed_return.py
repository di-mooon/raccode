"""Forms of the CHANGED_RETURN sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker. A code dict
with "__base__" is committed first: the branch changes it to the other files."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)

FORMS = [
    Form("CHANGED_RETURN/callers-use-old-value", "binding: a list became a dict, a caller takes len() and [0]", FLAGGED, {
        "__base__": {"app/items.py": '''
def get_items():
    return []
''', "app/services.py": '''
from app.items import get_items


def first():
    items = get_items()
    return items[0] if len(items) else None
'''},
        "app/items.py": '''
def get_items():
    return {}  # <-
''',
        "app/services.py": '''
from app.items import get_items


def first():
    items = get_items()
    return items[0] if len(items) else None
'''}),
    Form("CHANGED_RETURN/callers-use-old-value", "binding: the return did not change", NOT_FLAGGED, {
        "__base__": {"app/items.py": '''
def get_items():
    return []
''', "app/services.py": '''
from app.items import get_items


def first():
    items = get_items()
    return items[0] if len(items) else None
'''},
        "app/items.py": '''
def get_items():
    rows = []
    return rows  # <-
''',
        "app/services.py": '''
from app.items import get_items


def first():
    items = get_items()
    return items[0] if len(items) else None
'''}),
    Form("CHANGED_RETURN/return-kind-changed", "naming: the return annotation changes kind, the caller cannot be followed", FLAGGED, {
        "__base__": {"app/items.py": '''
def get_items() -> list:
    return []
''', "app/services.py": '''
from app.items import get_items


def first(handle):
    handle(get_items())
'''},
        "app/items.py": '''
def get_items() -> dict:
    return {}  # <-
''',
        "app/services.py": '''
from app.items import get_items


def first(handle):
    handle(get_items())
'''}),
    Form("CHANGED_RETURN/return-kind-changed", "naming: no caller", NOT_FLAGGED, {
        "__base__": {"app/items.py": '''
def get_items() -> list:
    return []
'''},
        "app/items.py": '''
def get_items() -> dict:  # <-
    return {}
'''}),
    Form('CHANGED_RETURN/return-kind-changed', 'wrapping: made a context manager, the caller enters it', NOT_FLAGGED, {
        "__base__": {'app/items.py': '''
def connect() -> Link:
    return Link()
''', 'app/services.py': '''
from app.items import connect


def ask():
    with connect() as link:
        return link.ask()
'''},
        'app/items.py': '''
import contextlib


@contextlib.contextmanager
def connect() -> Iterator[Link]:
    yield Link()  # <-
''', 'app/services.py': '''
from app.items import connect


def ask():
    with connect() as link:
        return link.ask()
'''}),
    Form('CHANGED_RETURN/return-kind-changed', 'wrapping: made a context manager, the caller does not enter it', FLAGGED, {
        "__base__": {'app/items.py': '''
def connect() -> Link:
    return Link()
''', 'app/services.py': '''
from app.items import connect


def ask(handle):
    return handle(connect())
'''},
        'app/items.py': '''
import contextlib


@contextlib.contextmanager
def connect() -> Iterator[Link]:
    yield Link()  # <-
''', 'app/services.py': '''
from app.items import connect


def ask(handle):
    return handle(connect())
'''}),
    Form('CHANGED_RETURN/return-kind-changed', 'naming: the caller imports a module of the same name from another package', NOT_FLAGGED, {
        "__base__": {'app/items.py': '''
def mask(text) -> str:
    return text
''', 'features/__init__.py': '''
''', 'features/items.py': '''
def mask(text) -> str:
    return text
''', 'app/services.py': '''
from features import items


def ask(handle, text):
    handle(items.mask(text))
'''},
        'app/items.py': '''
def mask(text) -> Masked:
    return Masked(text)  # <-
''', 'features/__init__.py': '''
''', 'features/items.py': '''
def mask(text) -> str:
    return text
''', 'app/services.py': '''
from features import items


def ask(handle, text):
    handle(items.mask(text))
'''}),
    Form('CHANGED_RETURN/return-kind-changed', 'naming: the caller imports the changed module, another one has the same name', FLAGGED, {
        "__base__": {'app/items.py': '''
def mask(text) -> str:
    return text
''', 'features/__init__.py': '''
''', 'features/items.py': '''
def mask(text) -> str:
    return text
''', 'app/services.py': '''
from app import items


def ask(handle, text):
    handle(items.mask(text))
'''},
        'app/items.py': '''
class Masked:
    def __init__(self, text):
        self.text = text


def mask(text) -> Masked:
    return Masked(text)  # <-
''', 'features/__init__.py': '''
''', 'features/items.py': '''
def mask(text) -> str:
    return text
''', 'app/services.py': '''
from app import items


def ask(handle, text):
    handle(items.mask(text))
'''}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: the same annotation in quotes', NOT_FLAGGED, {
        "__base__": {'app/items.py': '''
def find(name) -> Item | None:
    return look(name)
''', 'app/services.py': '''
from app.items import find


def ask(handle):
    handle(find('a'))
'''},
        'app/items.py': '''
def find(name) -> Optional['Item']:
    return look(name) or None  # <-
''', 'app/services.py': '''
from app.items import find


def ask(handle):
    handle(find('a'))
'''}),
    Form('CHANGED_RETURN/return-kind-changed', 'binding: the branch changed the function around the call too', NOT_FLAGGED, {
        "__base__": {'app/items.py': '''
def get_items() -> list:
    return []
''', 'app/services.py': '''
from app.items import get_items


def ask(handle):
    handle(get_items())
    return 1
'''},
        'app/items.py': '''
def get_items() -> dict:
    return {}  # <-
''', 'app/services.py': '''
from app.items import get_items


def ask(handle):
    handle(get_items())
    return 2
'''}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: the items of a dict are named', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'def get_items(load) -> dict:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'from typing import Any\n\n\ndef get_items(load) -> dict[str, Any]:\n    return load(1)\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'binding: only the annotation was corrected', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'def get_items(load) -> list:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'def get_items(load) -> dict:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: the items of a dict became others, a type checker follows them', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'def get_items(load) -> dict[str, int]:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'def get_items(load) -> dict[str, list]:\n    return load(1)\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'receiver: another class has a method of this name', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'class Box:\n    def find(self, name) -> str:\n        return name\n\n\nclass Shelf:\n    def find(self, name) -> dict:\n        return load(name)\n', 'app/services.py': "from app.items import Box, Shelf\n\n\ndef ask(handle):\n    box = Box()\n    handle(box.find('a'))\n    return 2\n"},
        'app/items.py': 'class Box:\n    def find(self, name) -> str:\n        return name\n\n\nclass Shelf:\n    def find(self, name) -> list:\n        return load(name, 1)\n', 'app/services.py': "from app.items import Box, Shelf\n\n\ndef ask(handle):\n    box = Box()\n    handle(box.find('a'))\n    return 2\n"}),
    Form('CHANGED_RETURN/return-kind-changed', 'receiver: another class has a method of this name, and the changed one is called too', FLAGGED, {
        '__base__': {'app/items.py': 'class Box:\n    def find(self, name) -> str:\n        return name\n\n\nclass Shelf:\n    def find(self, name) -> dict:\n        return load(name)\n', 'app/services.py': "from app.items import Box, Shelf\n\n\ndef ask(handle):\n    box = Box()\n    handle(box.find('a'))\n    handle(Shelf().find('a'))\n    return 2\n"},
        'app/items.py': 'class Box:\n    def find(self, name) -> str:\n        return name\n\n\nclass Shelf:\n    def find(self, name) -> list:\n        return load(name, 1)  # <-\n', 'app/services.py': "from app.items import Box, Shelf\n\n\ndef ask(handle):\n    box = Box()\n    handle(box.find('a'))\n    handle(Shelf().find('a'))\n    return 2\n"}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: a text became a list', FLAGGED, {
        '__base__': {'app/items.py': 'def get_items(load) -> str:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'def get_items(load) -> list[str]:\n    return load(1)  # <-\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: a pair became a triple', FLAGGED, {
        '__base__': {'app/items.py': 'def get_items(load) -> tuple[str, int]:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'def get_items(load) -> tuple[str, int, int]:\n    return load(1)  # <-\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: a pair became an object of a library', FLAGGED, {
        '__base__': {'app/items.py': 'from psycopg import Connection\n\n\ndef get_items(load) -> tuple[str, str]:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'from psycopg import Connection\n\n\ndef get_items(load) -> Connection:\n    return load(1)  # <-\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: one more class is allowed', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'from app.loaders import QuickLoader, Loader\n\n\ndef get_items(load) -> Loader:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'from app.loaders import QuickLoader, Loader\n\n\ndef get_items(load) -> Loader | QuickLoader:\n    return load(1)\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: anything may come', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'from typing import Any\n\n\ndef get_items(load) -> list[str]:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'from typing import Any\n\n\ndef get_items(load) -> Any:\n    return load(1)\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: a number of a library', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'import numpy as np\n\n\ndef get_items(load) -> float:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'import numpy as np\n\n\ndef get_items(load) -> np.float64:\n    return load(1)\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: a path for a text', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'from pathlib import Path\n\n\ndef get_items(load) -> str:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'from pathlib import Path\n\n\ndef get_items(load) -> Path:\n    return load(1)\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'strings: a list became a class of the project that has a length and is gone through', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'class Items:\n    def __init__(self, rows):\n        self.rows = rows\n\n    def __len__(self):\n        return len(self.rows)\n\n    def __iter__(self):\n        return iter(self.rows)\n\n\ndef get_items(load) -> list[str]:\n    return load()\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'},
        'app/items.py': 'class Items:\n    def __init__(self, rows):\n        self.rows = rows\n\n    def __len__(self):\n        return len(self.rows)\n\n    def __iter__(self):\n        return iter(self.rows)\n\n\ndef get_items(load) -> Items:\n    return Items(load(1))\n', 'app/services.py': 'from app.items import get_items\n\n\ndef ask(handle):\n    handle(get_items())\n    return 2\n'}),
    Form('CHANGED_RETURN/return-kind-changed', 'wrapping: a generator of a context manager became a function that gives one', NOT_FLAGGED, {
        '__base__': {'app/items.py': 'import contextlib\nimport warnings\n\n\n@contextlib.contextmanager\ndef quiet():\n    with warnings.catch_warnings():\n        yield\n', 'app/services.py': 'from app.items import quiet\n\n\ndef ask(handle):\n    with quiet():\n        handle(1)\n'},
        'app/items.py': 'import warnings\n\n\ndef quiet():\n    return warnings.catch_warnings()\n', 'app/services.py': 'from app.items import quiet\n\n\ndef ask(handle):\n    with quiet():\n        handle(1)\n'}),
]

AXES = {
    "CHANGED_RETURN/callers-use-old-value": {
        "naming": "n/a: the function is found by its name in the call sites",
        "receiver": "n/a: module functions and methods are one call-site helper",
        "arguments": "n/a: arguments do not change the returned kind",
        "iteration": "n/a: a loop over the value is one of the uses",
        "strings": "n/a: no strings decide the form",
        "wrapping": "n/a: decorators are not followed",
        "async": "n/a: awaited calls are the same call node",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "CHANGED_RETURN/return-kind-changed": {
        "receiver": "n/a: module functions and methods are one call-site helper",
        "arguments": "n/a: arguments do not change the returned kind",
        "iteration": "n/a: a loop over the value is one of the uses",
        "async": "n/a: awaited calls are the same call node",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}
