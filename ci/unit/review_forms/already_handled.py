"""Forms of ALREADY_HANDLED: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged), over the shop of
ci/unit/rc_shop.py."""
from collections import namedtuple

from rc_shop import alone, branch, new_view

Form = namedtuple("Form", "rule_id axis_variant expected code path existing", defaults=("shop/views.py", ()))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

IMPORTS = "from shop.models import Order\nfrom shop.services import charge, total\n"
HANDLED = '''order = Order.objects.get(pk=pk)
try:
    charge(order, total(order))
except PaymentError as error:{}
    return JsonResponse({{"error": str(error)}}, status=400)
return JsonResponse({{"ok": True}})'''
CLIENT = '''import logging

import requests

log = logging.getLogger(__name__)


class ApiError(Exception):
    pass


def _fetch(url):
    answer = requests.get(url, timeout=5)
    if answer.status_code != 200:
        raise ApiError(url)
    return answer.json()


def fetch(url):
    try:
        return _read(url)
    except ApiError:
        return None


def _read(url):
{body}'''

CALLER = """from app.errors import ApiError
from app.{0} import lost
from app.read import read


def fetch(url):
    try:
        return read(url)
    except ApiError as error:
        return lost(error)
"""
READER = """import requests

from app.errors import ApiError
from app.{0} import lost


def read(url):
    try:
        answer = requests.get(url, timeout=5)
        if answer.status_code != 200:
            raise ApiError(url)
        return answer.json()
    except ApiError as error:  # <-
        return lost(error)
"""
TWO_FILES = CALLER.format("pages"), READER.format("feeds")
OWN_VALUE = tuple(text.format("pages").replace("lost(error)", "NOTHING").replace("from app.pages import lost\n", "").replace("\n\n\ndef", "\n\nNOTHING = ()\n\n\ndef", 1) for text in (CALLER, READER))
ONE_NAME = CALLER.format("pages"), READER.format("pages")
LOCAL = "    from app.pages import lost\n    try:"
CLASS = """import requests

from app.errors import ApiError


class Reader:
    parent: "Reader"

    def lost(self, error):
        return self.parent, error

    def read(self, url):
        try:
            answer = requests.get(url, timeout=5)
            if answer.status_code != 200:
                raise ApiError(url)
            return answer.json()
        except ApiError as error:  # <-
            return self.lost(error)


class Client(Reader):
    def fetch(self, url):
        try:
            return self.read(url)
        except ApiError as error:
            return self.lost(error)
"""
GUARDED = """import functools

import requests

from app.errors import ApiError


def safe(call):
    @functools.wraps(call)
    def wrapper(*args, **kwargs):
        try:
            return call(*args, **kwargs)
        except ApiError as error:
            return ANSWER
    return wrapper


@safe
def read(url):
    try:
        answer = requests.get(url, timeout=5)
        if answer.status_code != 200:
            raise ApiError(url)
        return answer.json()
    except ApiError as error:  # <-
        return ANSWER


class Tool:
    @classmethod
    @safe
    def size(cls):
        try:
            answer = requests.get("size", timeout=5)
            if answer.status_code != 200:
                raise ApiError("size")
            return answer.json()
        except ApiError as error:
            return cls, error
"""


def of_one_module(caller, reader):
    """The caller and the reader in one module."""
    return reader + caller[caller.index("\n\n\ndef"):]



IMPORTING = '''class AlreadyThere(Exception):
    pass


def put(rows, row):
    if row in rows:
        raise AlreadyThere(row)
    rows.append(row)


def check(row):
    return bool(row)


def save(rows, row):
    try:
        check(row)
    except AlreadyThere:{mark}
        return 409
    return 201
'''


def importing(mark="", replaced=(), more="", files=()):
    after = IMPORTING.format(mark=mark)
    for old, new in replaced:
        assert old in after, old
        after = after.replace(old, new)
    return alone({"app/put.py": after.split("def save(")[0]}, {"app/put.py": after + more, **dict(files)})


FORMS = [
    # same-handler-outside
    Form("ALREADY_HANDLED/same-handler-outside", "wrapping: the decorator gives the same answer", FLAGGED, branch({"shop/views.py": new_view(HANDLED.format("  # <-"), IMPORTS)})),
    Form("ALREADY_HANDLED/same-handler-outside", "naming: the caught error has another name", FLAGGED, branch({"shop/views.py": new_view(
        HANDLED.format("  # <-").replace("as error", "as problem").replace("str(error)", "str(problem)"), IMPORTS)})),
    Form("ALREADY_HANDLED/same-handler-outside", "arguments: another status than the decorator gives", NOT_FLAGGED, branch({"shop/views.py": new_view(
        HANDLED.format("").replace("status=400", "status=409"), IMPORTS)})),
    Form("ALREADY_HANDLED/same-handler-outside", "wrapping: the handler undoes its work first", NOT_FLAGGED, branch({"shop/views.py": new_view(
        HANDLED.format("").replace("    return JsonResponse({\"error\"", "    order.delete()\n    return JsonResponse({\"error\""), IMPORTS)})),
    Form("ALREADY_HANDLED/same-handler-outside", "receiver: the view has no such decorator", NOT_FLAGGED, branch({"shop/views.py": new_view(
        HANDLED.format(""), IMPORTS, decorators="@staff_only\n")})),
    Form("ALREADY_HANDLED/same-handler-outside", "wrapping: the try around it ends after the lock", NOT_FLAGGED, branch({"shop/ask.py": '''def ask(lock, send, stop):
    try:
        with lock:
            try:
                return send()
            except TimeoutError:
                stop()
                return None
    except TimeoutError:
        stop()
        return None
'''})),
    Form("ALREADY_HANDLED/same-handler-outside", "wrapping: the try around it answers the same", FLAGGED, branch({"shop/ask.py": '''def ask(first, send, stop):
    try:
        first()
        try:
            return send()
        except TimeoutError:  # <-
            stop()
            return None
    except TimeoutError:
        stop()
        return None
'''})),
    Form("ALREADY_HANDLED/same-handler-outside", "receiver: the only caller answers the same", FLAGGED, branch({"shop/ask.py": '''def ask(path, send):
    try:
        return _ask(path, send)
    except TimeoutError:
        return {"path": path}


def _ask(path, send):
    try:
        return send(path)
    except TimeoutError:  # <-
        return {"path": path}
'''})),
    Form("ALREADY_HANDLED/same-handler-outside", "arguments: the caller gives another value under the same name", NOT_FLAGGED, branch({"shop/ask.py": '''def ask(path, send):
    try:
        return _ask(path.resolve(), send)
    except TimeoutError:
        return {"path": path}


def _ask(path, send):
    try:
        return send(path)
    except TimeoutError:
        return {"path": path}
'''})),
    Form("ALREADY_HANDLED/same-handler-outside", "binding: the handler gives a value of its own function", NOT_FLAGGED, branch({"shop/ask.py": '''def ask(path, send):
    answer = {"path": path}
    try:
        return _ask(path, send)
    except TimeoutError:
        return answer


def _ask(path, send):
    answer = {"file": path}
    try:
        return send(path)
    except TimeoutError:
        return answer
'''})),
    # error-never-raised
    Form("ALREADY_HANDLED/error-never-raised", "receiver: first() never misses a row", FLAGGED, branch({"shop/find.py": '''from shop.models import Order


def find(pk):
    try:
        order = Order.objects.filter(pk=pk).first()
    except Order.DoesNotExist:  # <-
        order = None
    return order
'''})),
    Form("ALREADY_HANDLED/error-never-raised", "async: await afirst() never misses a row", FLAGGED, branch({"shop/find.py": '''from shop.models import Order


async def find(pk):
    try:
        order = await Order.objects.filter(pk=pk).afirst()
    except Order.DoesNotExist:  # <-
        order = None
    return order
'''})),
    Form("ALREADY_HANDLED/error-never-raised", "receiver: get() misses a row", NOT_FLAGGED, branch({"shop/find.py": '''from shop.models import Order


def find(pk):
    try:
        order = Order.objects.get(pk=pk)
    except Order.DoesNotExist:
        order = None
    return order
'''})),
    Form("ALREADY_HANDLED/error-never-raised", "wrapping: a call that is not known stands in the block", NOT_FLAGGED, branch({"shop/find.py": '''from shop.models import Order


def find(pk, load):
    try:
        order = load(Order.objects.filter(pk=pk).first())
    except Order.DoesNotExist:
        order = None
    return order
'''})),
    # no-raise-reaches-it
    Form("ALREADY_HANDLED/no-raise-reaches-it", "wrapping: the block calls the check and not the function that raises", FLAGGED, importing("  # <-")),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "naming: nothing raises the error at all", FLAGGED, importing("  # <-", [("        raise AlreadyThere(row)\n", "        return\n")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "async: an awaited check", FLAGGED, importing("  # <-", [("def check(", "async def check("), ("def save(", "async def save("), ("        check(row)", "        await check(row)")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "iteration: a generator that raises nothing", FLAGGED, importing("  # <-", [("    return bool(row)", "    yield bool(row)"), ("        check(row)", "        list(check(row))")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "binding: the change takes the call that raises out of the block", FLAGGED, alone(
        {"app/put.py": IMPORTING.format(mark="").replace("        check(row)", "        put(rows, row)")}, {"app/put.py": IMPORTING.format(mark="  # <-")})),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: the block reaches the function that raises", NOT_FLAGGED, importing(replaced=[("    return bool(row)", "    return put([], row)")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: a method of an unknown object with the name of a function that raises", NOT_FLAGGED, importing(replaced=[("        check(row)", "        rows.store.put(row)")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: a subclass raises it in its own method", NOT_FLAGGED, importing(replaced=[("        check(row)", "        rows.accept(row)")], more='''

class Rows:
    def accept(self, row):
        return row


class Strict(Rows):
    def accept(self, row):
        raise AlreadyThere(row)
''')),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "arguments: the block calls a function it was given", NOT_FLAGGED, importing(replaced=[("def save(rows, row)", "def save(rows, row, check)")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "arguments: the error is handed on as a value", NOT_FLAGGED, importing(more="\n\nERRORS = {409: AlreadyThere}\n")),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "strings: the block calls by a computed name", NOT_FLAGGED, importing(replaced=[("        check(row)", "        getattr(rows, row)()")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "strings: a class below the error is raised", NOT_FLAGGED, importing(replaced=[("    return bool(row)", "    raise Twice(row)")], more="\n\nclass Twice(AlreadyThere):\n    pass\n")),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "wrapping: an optional import, the error has two definitions", NOT_FLAGGED, alone({"app/put.py": ""}, {"app/put.py": '''try:
    from fastput import AlreadyThere, check
except ImportError:
    class AlreadyThere(Exception):
        pass

    def check(row):
        return row


def save(row):
    try:
        check(row)
    except AlreadyThere:
        return 409
    return 201
'''})),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "wrapping: the error is below one of a library", NOT_FLAGGED, importing(replaced=[("(Exception)", "(requests.HTTPError)"), ("class AlreadyThere", "import requests\n\n\nclass AlreadyThere")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "wrapping: a comment says why it is there", NOT_FLAGGED, importing(replaced=[("        return 409", "        # raised by the plugins of other teams\n        return 409")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: a method of a library written anew, the library runs it", NOT_FLAGGED, importing(replaced=[("        check(row)", "        json.dumps(row, cls=Own)")], more="""

class Own(json.JSONEncoder):
    def encode(self, row):
        put([], row)
        return super().encode(row)
""")),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "strings: attrgetter names the property that raises", NOT_FLAGGED, importing(replaced=[("        check(row)", "        sorted(rows, key=operator.attrgetter('total'))")], more="""

class Row:
    @property
    def total(self):
        raise AlreadyThere(self)
""")),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "iteration: the rows are made elsewhere and read in the block", NOT_FLAGGED, importing(replaced=[("        check(row)", "        list(rows)")], more="""

def save_all(rows):
    return save((put([], row) for row in rows), None)
""")),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: a public method below a class of a library that the program calls too", NOT_FLAGGED, importing(replaced=[("        check(row)", "        json.dumps(row, cls=Own)")], more="""

class Own(json.JSONEncoder):
    def default(self, row):
        return put([], row)


def plain(row):
    return Own().default(row)
""")),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: a plugin is there to raise it", NOT_FLAGGED, importing(replaced=[("        raise AlreadyThere(row)\n", "        return\n"), ("        check(row)", "        rows.plugin.check(row)")])),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: a method that others are to write", NOT_FLAGGED, importing(replaced=[("        raise AlreadyThere(row)\n", "        return\n"), ("        check(row)", "        rows.prepare(row)")], more='''

class Rows:
    def prepare(self, row):
        return row
''')),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: the class below it does the work and raises nothing", FLAGGED, importing("  # <-", replaced=[("        raise AlreadyThere(row)\n", "        return\n"), ("        check(row)", "        rows.prepare(row)")], more='''

import abc


class Rows(abc.ABC):
    @abc.abstractmethod
    def prepare(self, row):
        """Make it ready."""


class OwnRows(Rows):
    def prepare(self, row):
        self.last = str(row)
        return self.last
''')),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: the class below it does the work and raises the error", NOT_FLAGGED, importing(replaced=[("        raise AlreadyThere(row)\n", "        return\n"), ("        check(row)", "        rows.prepare(row)")], more='''

import abc


class Rows(abc.ABC):
    @abc.abstractmethod
    def prepare(self, row):
        """Make it ready."""


class OwnRows(Rows):
    def prepare(self, row):
        if not row:
            raise AlreadyThere(row)
        return str(row)
''')),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: only a test has a class below it", NOT_FLAGGED, importing(replaced=[("        raise AlreadyThere(row)\n", "        return\n"), ("        check(row)", "        rows.prepare(row)")], more='''

import abc


class Rows(abc.ABC):
    @abc.abstractmethod
    def prepare(self, row):
        """Make it ready."""
''', files={"tests/test_put.py": "from app.put import Rows\n\n\nclass FakeRows(Rows):\n    def prepare(self, row):\n        self.last = str(row)\n        return self.last\n"})),
    Form("ALREADY_HANDLED/no-raise-reaches-it", "receiver: the class below it leaves the method open too", NOT_FLAGGED, importing(replaced=[("        raise AlreadyThere(row)\n", "        return\n"), ("        check(row)", "        rows.prepare(row)")], more='''

import abc


class Rows(abc.ABC):
    @abc.abstractmethod
    def prepare(self, row):
        """Make it ready."""


class OwnRows(Rows):
    def prepare(self, row):
        raise NotImplementedError
''')),
    Form("ALREADY_HANDLED/same-handler-outside", "iteration: the end of a loop is no error", NOT_FLAGGED, alone({"app/rows.py": ""}, {
        "app/rows.py": "def show(rows):\n    try:\n        while True:\n            try:\n                row = next(rows)\n            except StopIteration:\n                return None\n"
                       "            print(row)\n    except StopIteration:\n        return None\n"})),
    Form("ALREADY_HANDLED/same-handler-outside", "wrapping: it keeps the error from the next handler", NOT_FLAGGED, alone({"app/page.py": ""}, {
        "app/page.py": "import web\n\n\ndef page(url):\n    try:\n        try:\n            return web.get(url)\n        except web.CertificateError:\n            raise\n"
                       "        except web.ClientError:\n            return web.get(url, again=True)\n    except web.CertificateError:\n        raise\n"})),
    # same-handler-hint
    Form("ALREADY_HANDLED/same-handler-hint", "strings: the handler writes a line to the log first", FLAGGED, alone({"app/client.py": CLIENT.format(body="    return _fetch(url)\n")}, {
        "app/client.py": CLIENT.format(body="    try:\n        return _fetch(url)\n    except ApiError:  # <-\n        log.error(\"no answer from %s\", url)\n        return None\n")})),
    Form("ALREADY_HANDLED/same-handler-outside", "receiver: each module has a value of its own under the name", FLAGGED, alone({"app/client.py": OWN_VALUE[0]}, {
        "app/client.py": OWN_VALUE[0], "app/read.py": OWN_VALUE[1]}), "app/read.py"),
    Form("ALREADY_HANDLED/same-handler-hint", "binding: the caller's module has another function under the name", FLAGGED, alone({"app/client.py": TWO_FILES[0]}, {
        "app/client.py": TWO_FILES[0], "app/read.py": TWO_FILES[1]}), "app/read.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "receiver: the caller's module imports the same function", FLAGGED, alone({"app/client.py": ONE_NAME[0]}, {
        "app/client.py": ONE_NAME[0], "app/read.py": ONE_NAME[1]}), "app/read.py"),
    Form("ALREADY_HANDLED/same-handler-hint", "strings: the handler gives another value", NOT_FLAGGED, alone({"app/client.py": CLIENT.format(body="    return _fetch(url)\n")}, {
        "app/client.py": CLIENT.format(body="    try:\n        return _fetch(url)\n    except ApiError:\n        log.error(\"no answer from %s\", url)\n        return {}\n")})),
    Form("ALREADY_HANDLED/same-handler-outside", "naming: caller and function import the same name inside of themselves", FLAGGED, alone({"app/client.py": ONE_NAME[0].replace("from app.pages import lost\n", "").replace("    try:", LOCAL)}, {
        "app/client.py": ONE_NAME[0].replace("from app.pages import lost\n", "").replace("    try:", LOCAL), "app/read.py": ONE_NAME[1].replace("from app.pages import lost\n", "").replace("    try:", LOCAL)}), "app/read.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "arguments: a parameter of the caller has the name of a value of the other module", NOT_FLAGGED, alone({"app/client.py": OWN_VALUE[0].replace("fetch(url)", "fetch(url, NOTHING)")}, {
        "app/client.py": OWN_VALUE[0].replace("fetch(url)", "fetch(url, NOTHING)"), "app/read.py": OWN_VALUE[1]}), "app/read.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "arguments: a lambda has a parameter of its own", FLAGGED, alone({"app/client.py": ONE_NAME[0].replace("lost(error)", "sorted(error.args, key=lambda part: str(part))")}, {
        "app/client.py": ONE_NAME[0].replace("lost(error)", "sorted(error.args, key=lambda part: str(part))"), "app/read.py": ONE_NAME[1].replace("lost(error)", "sorted(error.args, key=lambda part: str(part))")}), "app/read.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "receiver: only one of two callers means the same function", NOT_FLAGGED, alone({"app/client.py": ONE_NAME[0]}, {
        "app/client.py": ONE_NAME[0], "app/other.py": TWO_FILES[0].replace("pages", "feeds"), "app/read.py": ONE_NAME[1]}), "app/read.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "receiver: a method of the same object, the caller in a subclass", FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": CLASS}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "receiver: a method of another object of the class", NOT_FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": CLASS.replace("self.read(url)", "self.parent.read(url)")}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "naming: a parameter of the caller hides the value of the module", NOT_FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": of_one_module(OWN_VALUE[0].replace("fetch(url)", "fetch(url, NOTHING)"), OWN_VALUE[1])}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "naming: the function imports another one under the name inside of itself", NOT_FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": of_one_module(ONE_NAME[0], ONE_NAME[1].replace("    try:", LOCAL.replace("pages", "feeds")))}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "wrapping: a decorator, the answer has a name of its own inside", FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": GUARDED.replace("ANSWER", "[part for part in error.args]")}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "receiver: the caller is a function inside a method of the object", FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": CLASS.replace("""        try:\n            return self.read(url)\n        except ApiError as error:\n            return self.lost(error)\n""", """        def go():\n            try:\n                return self.read(url)\n            except ApiError as error:\n                return self.lost(error)\n        return go()\n""")}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "receiver: the base class called by its name with the object", FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": CLASS.replace("self.read(url)", "Reader.read(self, url)")}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "arguments: the function gives its parameter another value before the block", NOT_FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": GUARDED.replace("ANSWER", "url").replace("*args, **kwargs", "url").replace("def read(url):\n", "def read(url):\n    url = url.strip()\n")}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "naming: a case of the caller binds the name", NOT_FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": of_one_module(OWN_VALUE[0].replace("    try:", "    match url:\n        case [1, *NOTHING]:\n            pass\n    try:"), OWN_VALUE[1])}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "arguments: a static method, the answer names its parameter", FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": CLASS.replace("self.lost(error)", "url, error").replace("    def read(self, url)", "    @staticmethod\n    def read(url)")}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "wrapping: a decorator, the handler gives a name its value itself", FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": GUARDED.replace("            return ANSWER", "            data = str(error)\n            return data").replace("        return ANSWER", "        data = str(error)\n        return data")}), "app/tool.py"),
    Form("ALREADY_HANDLED/same-handler-outside", "wrapping: a decorator, both branches of the handler give the name its value", FLAGGED, alone({"app/tool.py": "A = 1\n"}, {"app/tool.py": GUARDED.replace("            return ANSWER", "            if error.args:\n                data = 1\n            else:\n                data = 2\n            return data").replace("        return ANSWER", "        if error.args:\n            data = 1\n        else:\n            data = 2\n        return data")}), "app/tool.py"),
]

AXES = {
    "ALREADY_HANDLED/same-handler-outside": {
        "iteration": "n/a: a decorator and a caller run once around the call",
        "binding": "n/a: the handlers are compared with the names of the function put in",
        "strings": "n/a: the texts of the answers are compared as they are",
        "async": "n/a: an awaited view is wrapped the same way",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_HANDLED/error-never-raised": {
        "naming": "n/a: the model is resolved, its name does not count",
        "arguments": "n/a: the arguments of filter() raise no DoesNotExist",
        "iteration": "n/a: a loop over a queryset raises no DoesNotExist",
        "binding": "n/a: nothing is bound",
        "strings": "n/a: nothing is read from a text",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_HANDLED/no-raise-reaches-it": {"py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_HANDLED/same-handler-hint": {
        "naming": "n/a: the forms are those of same-handler-outside",
        "receiver": "n/a: the forms are those of same-handler-outside",
        "arguments": "n/a: the forms are those of same-handler-outside",
        "iteration": "n/a: a decorator and a caller run once around the call",
        "binding": "n/a: the handlers are compared with the names of the function put in",
        "wrapping": "n/a: the forms are those of same-handler-outside",
        "async": "n/a: an awaited call is wrapped the same way",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
}
