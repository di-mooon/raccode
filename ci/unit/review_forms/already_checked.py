"""Forms of ALREADY_CHECKED: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged). The first ones are the small
shop of ci/unit/rc_shop.py, whose view repeats the check of its decorator."""
import re
from collections import namedtuple

from rc_shop import DECORATORS, alone, branch, new_view

Form = namedtuple("Form", "rule_id axis_variant expected code path existing", defaults=("shop/views.py", ()))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

STAFF = '''if not request.user.is_staff:{}
    return JsonResponse({{}}, status=403)
return JsonResponse({{"ok": Order.objects.get(pk=pk).total}})'''
CLASS_VIEW = '''from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse
from django.views import View


class Orders({bases}):
    def get(self, request):
        if not request.user.is_authenticated:{mark}
            return JsonResponse({{}}, status=401)
        return JsonResponse({{"orders": []}})
'''
LOOP = '''class Client:
    def __init__(self):
        self._player = None

    def chat(self, text):
        return text


class Loop:
    def __init__(self, client: Client):
        self.client = client

    def finish(self, text):
        return self.client.chat(text), getattr(self.client, "_player", None){}
'''
STAND_IN = '''from app.size import Loop


class Quiet:
{}    def chat(self, text):
        return text


def test_answer():
    client = Quiet()
    assert Loop(client).finish("a")[0] == "a"
'''
RATES = '''def report(rows, scale):
    if scale is None:
        return []
    return [_rate(row, scale) for row in rows]


def _rate(row, scale):
    return row / scale
'''
SERIALIZERS = '''from rest_framework import serializers


class PaySerializer(serializers.Serializer):
    amount = serializers.IntegerField(min_value=1)
    note = serializers.CharField(required=False, allow_null=True)
'''
PAY = '''from rest_framework.response import Response
from rest_framework.views import APIView

from shop.serializers import PaySerializer


class Pay(APIView):
    def post(self, request):
        serializer = PaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        {body}
        return Response({{}})
'''
PRICES = '''def show(rows):
    order = {{"rows": rows}}
    return price(order)


def price(order):
{asked}    return len(order)
'''
ASKED = "    if order is None:{}\n        return 0\n"
LOAD = '''RATES = {{}}


def load(code):
    if code not in RATES:
        raise KeyError(code)
    return Rate(code)


class Rate:
    def __init__(self, code):
        self.code = code


def show(code):
    rate = load(code)
{asked}    return rate.code
'''
NO_RATE = "    if rate is None:{}\n        return 0\n"
MODE = '''def show(rows):
    return _export(rows, True)


def show_all(rows):
    return _export(rows + rows, True)


def _export(rows, as_text):
    if not as_text:{}
        return rows
    return str(rows)
'''
OFFERED = MODE.replace("as_text):\n", "as_text):\n    '''as_text: False gives the rows themselves.'''\n")
SHEET = '''from app.levels import prepare


def export(rows, name):
    if rows.empty:
        raise ValueError(name)
    return _write(rows, name)


def _write(rows, name):
    prepare(name)
    head = rows.copy()
    if rows.empty:{}
        return None
    return rows.to_csv(name)
'''
PAGE = '''from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import render

from app.levels import prepare
from django.views import View


class Page({}View):
    def get(self, request):
        rows = prepare("rows")
        rights = False
        user = request.user
        if not user.is_anonymous:{}
            rights = user.may_edit(rows)
        return render(request, "page.html", {{"rights": rights}})
'''
PUSH = '''def push({}, queue):
    if not name:
        return False
    queue.append(name)
    return True


def run(name, queue):
    if name:
        push(name, queue)


def run_all(names, queue):
    for name in names:
        push(name, queue)
'''


def priced(asked=ASKED.format(""), **changes):
    """The program after the change; before it the function did not ask."""
    after = PRICES.format(asked=asked)
    for old, new in changes.get("replaced", ()):
        assert old in after, old
        after = after.replace(old, new)
    return alone({"app/prices.py": after.replace(asked, "")}, {"app/prices.py": after + changes.get("more", ""), **changes.get("files", {})})


def with_private(case):
    """The same program with the function price() called _price()."""
    if isinstance(case, str):
        return re.sub(r"\bprice\b", "_price", case)
    return {path: with_private(part) for path, part in case.items()} if isinstance(case, dict) else type(case)(map(with_private, case))


def loaded(asked=NO_RATE.format(""), more="", replaced=(), files=()):
    after = LOAD.format(asked=asked)
    for old, new in replaced:
        assert old in after, old
        after = after.replace(old, new)
    return alone({"app/rates.py": after.replace(asked, "")}, {"app/rates.py": after + more, **dict(files)})


MARKED, MARKED_RATE = ASKED.format("  # <-"), NO_RATE.format("  # <-")
SETTINGS = '''INSTALLED_APPS = ["shop"]
ROOT_URLCONF = "shop.urls"
MIDDLEWARE = []
PAGE = 50
'''

WITH_ORDER = '''from django.http import Http404, JsonResponse

from shop.models import Order


def with_order(view):
    def inner(request, pk):
        order = Order.objects.filter(pk=pk).first()
        if {asked}:
            raise Http404
        return view(request, order)
    return inner


@with_order
def show(request, order):
    if order is None:{mark}
        return JsonResponse({{}}, status=404)
    return JsonResponse({{"total": order.total}})
'''
HELPED = '''def run(jobs):
    if jobs:
        return _send(jobs)
    return None


def _send(jobs):
    if not jobs:{mark}
        return None
    return jobs.pop()
'''


def paid(body, fields="", more="", mark=""):
    """The view that asks for the amount again; fields: what the serializer has besides, body: what the view does before."""
    asked = 'if serializer.validated_data["amount"] < 1:{}\n            return Response({{}}, status=400)'.format(mark)
    return branch({"shop/views.py": PAY.format(body=body + asked) + more}, {"shop/serializers.py": SERIALIZERS + fields, "shop/views.py": PAY.format(body="")})


def signed_in(bases="LoginRequiredMixin, View", more="", mark=""):
    return branch({"shop/views.py": CLASS_VIEW.format(bases=bases, mark=mark) + more})


def helped(mark="  # <-", replaced=(), more="", files=()):
    after = HELPED.format(mark=mark)
    for old, new in replaced:
        assert old in after, old
        after = after.replace(old, new)
    return alone({"app/mail.py": ""}, {"app/mail.py": after + more, **dict(files)})


FORMS = [
    # decided-before-the-function
    Form("ALREADY_CHECKED/decided-before-the-function", "wrapping: the decorator returns 403 before the view runs", FLAGGED, branch({"shop/views.py": new_view(STAFF.format("  # <-"))})),
    Form("ALREADY_CHECKED/decided-before-the-function", "naming: the view calls the request another name", FLAGGED, branch({"shop/views.py": new_view(
        STAFF.format("  # <-").replace("request", "http")).replace("def pay(request", "def pay(http")})),
    Form("ALREADY_CHECKED/decided-before-the-function", "receiver: LoginRequiredMixin of the class asks in dispatch()", FLAGGED, branch({
        "shop/views.py": CLASS_VIEW.format(bases="LoginRequiredMixin, View", mark="  # <-")})),
    Form("ALREADY_CHECKED/decided-before-the-function", "receiver: a plain View asks nothing", NOT_FLAGGED, branch({"shop/views.py": CLASS_VIEW.format(bases="View", mark="")})),
    Form("ALREADY_CHECKED/decided-before-the-function", "arguments: the view asks another question than the decorator", NOT_FLAGGED, branch({
        "shop/views.py": new_view(STAFF.format("").replace("is_staff", "is_superuser"))})),
    Form("ALREADY_CHECKED/decided-before-the-function", "binding: the user is replaced after the decorator", NOT_FLAGGED, branch({
        "shop/views.py": new_view("request.user = Order.objects.get(pk=pk).owner\n" + STAFF.format(""))})),
    Form("ALREADY_CHECKED/decided-before-the-function", "wrapping: the decorator has a way around its check", NOT_FLAGGED, branch({"shop/views.py": new_view(STAFF.format(""))}, {
        "shop/decorators.py": DECORATORS.replace("if not request.user.is_staff:", "if not request.user.is_staff and not request.GET.get('token'):")})),
    Form("ALREADY_CHECKED/decided-before-the-function", "arguments: the decorator puts a row in that it has asked about", FLAGGED, alone({"shop/views.py": ""}, {"shop/views.py": WITH_ORDER.format(asked="order is None", mark="  # <-")})),
    Form("ALREADY_CHECKED/decided-before-the-function", "arguments: the decorator puts a row in and has asked nothing", NOT_FLAGGED, alone({"shop/views.py": ""}, {"shop/views.py": WITH_ORDER.format(asked="not request", mark="")})),
    Form("ALREADY_CHECKED/decided-before-the-function", "receiver: the mixin stands behind View, whose dispatch() does not go on to it", NOT_FLAGGED, signed_in("View, LoginRequiredMixin")),
    Form("ALREADY_CHECKED/decided-before-the-function", "receiver: dispatch() of the class leaves the mixin out", NOT_FLAGGED, signed_in(
        more="\n    def dispatch(self, request, *args, **kwargs):\n        return View.dispatch(self, request, *args, **kwargs)\n")),
    Form("ALREADY_CHECKED/decided-before-the-function", "receiver: another view runs the method itself", NOT_FLAGGED, signed_in(
        more="\n\nclass Open(View):\n    def get(self, request):\n        return Orders.get(self, request)\n")),
    Form("ALREADY_CHECKED/decided-before-the-function", "receiver: the user of the REST framework comes from the token, not from the session", NOT_FLAGGED, branch({"shop/views.py": CLASS_VIEW.replace(
        "from django.views import View", "from rest_framework.views import APIView").format(bases="LoginRequiredMixin, APIView", mark="")})),
    Form("ALREADY_CHECKED/decided-before-the-function", "wrapping: the decorator has two inner functions, one asks nothing", NOT_FLAGGED, alone({"shop/views.py": ""}, {"shop/views.py": WITH_ORDER.format(
        asked="order is None", mark="").replace("    def inner(request, pk):", "    if not Order:\n        def inner(request, pk):\n            return view(request, None)\n        return inner\n\n    def inner(request, pk):")})),
    Form("ALREADY_CHECKED/decided-before-the-function", "iteration: the lines of a generator run later", NOT_FLAGGED, alone({"shop/views.py": ""}, {"shop/views.py": WITH_ORDER.format(
        asked="order is None", mark="").replace('        return JsonResponse({}, status=404)\n    return JsonResponse({"total": order.total})', "        return\n    yield order.total")})),
    Form("ALREADY_CHECKED/decided-before-the-function", "receiver: the program makes the view itself and runs the method", NOT_FLAGGED, signed_in(more="\n\ndef show(request):\n    return Orders().get(request)\n")),
    Form("ALREADY_CHECKED/decided-before-the-function", "receiver: the urls open the class and nobody else names it", FLAGGED, signed_in(more="\n\nshow = Orders.as_view()\n", mark="  # <-")),
    Form("ALREADY_CHECKED/decided-before-the-function", "receiver: a class below puts another one in front", NOT_FLAGGED, signed_in(more="\n\nclass Open:\n    pass\n\n\nclass OpenOrders(Open, Orders):\n    pass\n")),
    # decided-by-the-callers
    Form("ALREADY_CHECKED/decided-by-the-callers", "arguments: the only caller has returned for None", FLAGGED, alone({"app/rates.py": RATES}, {
        "app/rates.py": RATES.replace("def _rate(row, scale)", "def _rate(row, scale=None)").replace("    return row / scale", "    if scale is None:  # <-\n        return 0\n    return row / scale")})),
    Form("ALREADY_CHECKED/decided-by-the-callers", "naming: the caller has another name for the value", FLAGGED, alone({"app/rates.py": RATES.replace("scale)", "size)", 1).replace(
        "if scale", "if size").replace("_rate(row, scale) for", "_rate(row, size) for")}, {"app/rates.py": RATES.replace("scale)", "size)", 1).replace("if scale", "if size").replace(
            "_rate(row, scale) for", "_rate(row, size) for").replace("def _rate(row, scale)", "def _rate(row, scale=None)").replace("    return row / scale", "    if scale is None:  # <-\n        return 0\n    return row / scale")})),
    Form("ALREADY_CHECKED/decided-by-the-callers", "arguments: another caller has not asked", NOT_FLAGGED, alone({"app/rates.py": RATES + "\n\ndef one(row, scale):\n    return _rate(row, scale)\n"}, {
        "app/rates.py": RATES.replace("    return row / scale", "    if scale is None:\n        return 0\n    return row / scale") + "\n\ndef one(row, scale):\n    return _rate(row, scale)\n"})),
    Form("ALREADY_CHECKED/decided-by-the-callers", "strings: the function is also found by its name", NOT_FLAGGED, alone({"app/rates.py": RATES}, {
        "app/rates.py": RATES.replace("    return row / scale", "    if scale is None:\n        return 0\n    return row / scale") + "\n\nRATE = globals()['_rate']\n"})),
    Form("ALREADY_CHECKED/decided-by-the-callers", "iteration: the function is given to map()", NOT_FLAGGED, alone({"app/rates.py": RATES}, {
        "app/rates.py": RATES.replace("    return row / scale", "    if scale is None:\n        return 0\n    return row / scale") + "\n\ndef every(rows, scales):\n    return list(map(_rate, rows, scales))\n"})),
    # caller-decides-it-hint: the function is public; no-caller-takes-it has the same forms with a private one (below)
    Form("ALREADY_CHECKED/caller-decides-it-hint", "arguments: the only caller gives a dictionary", FLAGGED, priced(MARKED)),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "strings: a public function tells every later caller what it needs", NOT_FLAGGED, priced(ASKED.format("").replace("return 0", "raise ValueError(order)"))),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "binding: what comes goes back", NOT_FLAGGED, priced(ASKED.format("").replace("return 0", "return order"))),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "wrapping: the text of the function promises the answer", NOT_FLAGGED, priced("    \"\"\"The price; 0 if the order is None.\"\"\"\n" + ASKED.format(""))),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "naming: the caller has another name for the value", FLAGGED, priced(MARKED, replaced=[("    order = {", "    basket = {"), ("price(order)\n\n", "price(basket)\n\n")])),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "arguments: given by its name", FLAGGED, priced(MARKED, replaced=[("price(order)\n\n", "price(order=order)\n\n")])),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "wrapping: the caller has returned for None", FLAGGED, priced(MARKED, replaced=[('    order = {"rows": rows}\n', "    order = rows.first()\n    if order is None:\n        return 0\n")])),
    Form("ALREADY_CHECKED/no-caller-takes-it", "receiver: a method that its own class calls", FLAGGED, alone({"app/till.py": "class Till:\n    pass\n"}, {"app/till.py": '''class Till:
    def show(self, rows):
        return self._price({"rows": rows})

    def _price(self, order):
        if order is None:  # <-
            return 0
        return len(order)
'''})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "async: an awaited call", FLAGGED, priced(MARKED, replaced=[("def show(", "async def show("), ("return price(", "return await price("), ("def price(", "async def price(")])),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "iteration: the call stands in a loop over the rows", FLAGGED, priced(MARKED, replaced=[("    return price(order)\n", "    return [price({row: 1}) for row in rows]\n")])),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "binding: an old question that the change of the caller has decided", FLAGGED, alone(
        {"app/prices.py": PRICES.format(asked=MARKED).replace('{"rows": rows}', "rows.first()")},
        {"app/prices.py": PRICES.format(asked=MARKED).replace('{"rows": rows}', "rows.first()").replace("    return price(order)\n", "    if order is None:\n        return 0\n    return price(order)\n")})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "wrapping: the text says what comes out for nothing", NOT_FLAGGED, priced("    \"\"\"The price, or 0 for an empty order.\"\"\"\n" + ASKED.format(""))),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "wrapping: the text says something else", FLAGGED, priced("    \"\"\"The price of all rows.\"\"\"\n" + MARKED)),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "receiver: the guard stands before a deletion", NOT_FLAGGED, alone({"app/drop.py": ""}, {"app/drop.py": '''def drop(rows):
    if not rows:
        return 0
    rows.delete()
    return 1


def run(rows):
    if not rows:
        return 0
    return drop(rows)
'''})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "receiver: nothing outside is asked below the guard", FLAGGED, alone({"app/drop.py": ""}, {"app/drop.py": '''def drop(rows):
    if not rows:  # <-
        return 0
    rows.reverse()
    return 1


def run(rows):
    if not rows:
        return 0
    return drop(rows)
'''})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "arguments: the last word of a choice in a helper", NOT_FLAGGED, alone({"app/rate.py": ""}, {"app/rate.py": '''def _rate(kind):
    if kind == "day":
        return 1
    if kind == "week":
        return 7
    return 0


def run():
    return _rate("day") + _rate("week")
'''})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "wrapping: the guard writes to the log", NOT_FLAGGED, priced("    if order is None:\n        audit(rows=0)\n        return 0\n")),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "strings: a document names the function", NOT_FLAGGED, priced(MARKED.replace("  # <-", ""), files={"docs/prices.md": "Call `price(order)` for the total.\n"})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "strings: a document names another function", FLAGGED, priced(MARKED, files={"docs/prices.md": "Call `price_of(order)` for the prices.\n"})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "strings: a test names the function", NOT_FLAGGED, priced(MARKED.replace("  # <-", ""), files={"tests/test_prices.py": "from app.prices import price\n\n\ndef test_some():\n    assert price({1: 2}) == 1\n"})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "strings: the package offers the function", NOT_FLAGGED, priced(MARKED.replace("  # <-", ""), files={"app/__init__.py": "from app.prices import price\n"})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "strings: __all__ lists the function", NOT_FLAGGED, priced(MARKED.replace("  # <-", ""), more="\n\n__all__ = ['price', 'show']\n")),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "arguments: another caller gives what may be None", NOT_FLAGGED, priced(more="\n\ndef first(rows):\n    return price(rows.first())\n")),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "arguments: a test gives None", NOT_FLAGGED, priced(files={"tests/test_prices.py": "from app.prices import price\n\n\ndef test_none():\n    assert price(None) == 0\n"})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "arguments: the parameter has a default", NOT_FLAGGED, priced(replaced=[("def price(order)", "def price(order=None)")])),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "arguments: the values come in a star", NOT_FLAGGED, priced(replaced=[("return price(order)", "return price(*order)")])),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "naming: the type says None is allowed", NOT_FLAGGED, priced(replaced=[("def price(order)", "def price(order: dict | None)")])),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "wrapping: a comment says why the question stands there", NOT_FLAGGED, priced("    # the caller may be another program\n" + ASKED.format(""))),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "wrapping: a trust boundary, the value comes from the request", NOT_FLAGGED, priced(replaced=[("def show(rows)", "def show(request)"), ('{"rows": rows}', 'request.GET.get("order")')])),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "wrapping: a check of rights stays where it is", NOT_FLAGGED, alone({"app/drop.py": ""}, {"app/drop.py": '''def drop(user, order):
    if not user.is_superuser:
        raise PermissionError
    return _drop(user, order)


def _drop(user, order):
    if not user.is_superuser:
        return False
    order.delete()
    return True
'''})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "receiver: a subclass has another method and calls it with super()", NOT_FLAGGED, alone({"app/till.py": "class Till:\n    pass\n"}, {"app/till.py": '''class Till:
    def show(self, rows):
        return self._price({"rows": rows})

    def _price(self, order):
        if order is None:
            return 0
        return len(order)


class Other(Till):
    def _price(self, order):
        return super()._price(order.get("rows"))
'''})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "strings: called by a computed name", NOT_FLAGGED, priced(more="\n\ndef call(name, order):\n    return globals()[name](order)\n")),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "iteration: the function is given to map()", NOT_FLAGGED, priced(more="\n\ndef every(orders):\n    return list(map(price, orders))\n")),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "async: the value may change while the function waits", NOT_FLAGGED, alone({"app/close.py": ""}, {"app/close.py": '''async def close(order, queue):
    if order.closed:
        return None
    return await _close(order, queue)


async def _close(order, queue):
    await queue.join()
    if order.closed:
        return None
    return order
'''})),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "binding: only TYPE_CHECKING and DEBUG are asked", NOT_FLAGGED, priced("    if DEBUG and order is None:\n        return 0\n", more="\n\nDEBUG = False\n")),
    Form("ALREADY_CHECKED/caller-decides-it-hint", "binding: filled by the first who asks", NOT_FLAGGED, alone({"app/kinds.py": ""}, {"app/kinds.py": '''class Kinds:
    def __init__(self):
        self.is_read = False

    def _read(self):
        self.is_read = True

    def show(self):
        if not self.is_read:
            self._read()
        return self._names()

    def _names(self):
        if not self.is_read:
            self._read()
        return []
'''})),
    # every-caller-asks-it
    Form("ALREADY_CHECKED/every-caller-asks-it", "wrapping: the only caller has asked", FLAGGED, helped()),
    Form("ALREADY_CHECKED/every-caller-asks-it", "naming: the caller has another name for the value", FLAGGED, helped(replaced=[("if jobs", "if left"), ("return _send(jobs)", "return _send(left)"), ("def run(jobs)", "def run(left)")])),
    Form("ALREADY_CHECKED/every-caller-asks-it", "receiver: a field of the object", FLAGGED, helped(replaced=[("if not jobs:", "if jobs.paused:"), ("if jobs:", "if not jobs.paused:")])),
    Form("ALREADY_CHECKED/every-caller-asks-it", "strings: the field has a name of its own in the helper", FLAGGED, helped(replaced=[("if jobs", "if jobs.ready"), ("    if not jobs", "    ready = jobs.ready\n    if not ready")])),
    Form("ALREADY_CHECKED/every-caller-asks-it", "strings: a method of a text in the question", NOT_FLAGGED, helped("", replaced=[("if not jobs:", "if not ' '.join(jobs).strip():")])),
    Form("ALREADY_CHECKED/every-caller-asks-it", "receiver: the property reads the clock", NOT_FLAGGED, helped("", replaced=[("if jobs:", "if jobs.left:"), ("if not jobs:", "if not jobs.left:")], more="""

class Jobs(list):
    @property
    def left(self):
        return time.time() < self.end
""")),
    Form("ALREADY_CHECKED/every-caller-asks-it", "wrapping: a script without .py calls it and does not ask", NOT_FLAGGED, helped("", files=[("bin/send", "#!/usr/bin/env python3\nfrom app.mail import _send\n\n_send([])\n")])),
    Form("ALREADY_CHECKED/every-caller-asks-it", "wrapping: a script without .py calls something else", FLAGGED, helped(files=[("bin/send", "#!/usr/bin/env python3\nfrom app.mail import run\n\nrun([])\n")])),
    Form("ALREADY_CHECKED/every-caller-asks-it", "arguments: a second caller that does not ask", NOT_FLAGGED, helped("", more="\n\ndef first(rows):\n    return _send(rows.first())\n")),
    Form("ALREADY_CHECKED/every-caller-asks-it", "arguments: nobody asks, the value is written in the call", NOT_FLAGGED, helped("", replaced=[("    if jobs:\n        return _send(jobs)\n    return None", "    return _send([jobs])")])),
    Form("ALREADY_CHECKED/every-caller-asks-it", "naming: a public function keeps its question", NOT_FLAGGED, helped("", replaced=[("return _send(", "return send("), ("def _send", "def send")])),
    Form("ALREADY_CHECKED/every-caller-asks-it", "wrapping: a public method guards itself", NOT_FLAGGED, alone({"app/disk.py": ""}, {"app/disk.py": '''class Disk:
    mounted = None

    def drop(self):
        if self.mounted:
            self.unmount()

    def unmount(self):
        if not self.mounted:
            return
        self.mounted.close()
'''})),
    Form("ALREADY_CHECKED/every-caller-asks-it", "wrapping: the last branch of a choice", NOT_FLAGGED, alone({"app/mail.py": ""}, {"app/mail.py": '''def run(kind, rows):
    if kind == "new" or kind == "old":
        return _send(kind, rows)
    return None


def _send(kind, rows):
    if kind == "new":
        return rows
    if kind == "old":
        return []
    raise ValueError(kind)
'''})),
    # callee-never-gives-it
    Form("ALREADY_CHECKED/callee-never-gives-it", "arguments: the called function raises for an unknown code", FLAGGED, loaded(MARKED_RATE)),
    Form("ALREADY_CHECKED/callee-never-gives-it", "naming: imported under another name", FLAGGED, alone({"app/rates.py": LOAD.format(asked="")}, {"app/rates.py": LOAD.format(asked=""), "app/views.py": '''from app.rates import load as read_rate


def show_rate(code):
    found = read_rate(code)
    if found is None:  # <-
        return 0
    return found.code
'''})),
    Form("ALREADY_CHECKED/callee-never-gives-it", "naming: the answer has a name of its own", FLAGGED, loaded("    is_missing = rate is None\n    if is_missing:  # <-\n        return 0\n")),
    Form("ALREADY_CHECKED/callee-never-gives-it", "async: an awaited call", FLAGGED, loaded(MARKED_RATE, replaced=[("def load(", "async def load("), ("def show(", "async def show("), ("= load(", "= await load(")])),
    Form("ALREADY_CHECKED/callee-never-gives-it", "iteration: the call stands in a loop", FLAGGED, alone({"app/rates.py": LOAD.format(asked="")}, {"app/rates.py": LOAD.format(asked="") + '''

def every(codes):
    for code in codes:
        rate = load(code)
        if not rate:  # <-
            continue
        yield rate
'''})),
    Form("ALREADY_CHECKED/callee-never-gives-it", "binding: an old question that the change of the called function has decided", FLAGGED, alone(
        {"app/rates.py": LOAD.format(asked=MARKED_RATE).replace("raise KeyError(code)", "return None")}, {"app/rates.py": LOAD.format(asked=MARKED_RATE)})),
    Form("ALREADY_CHECKED/callee-never-gives-it", "arguments: one way of the function gives None", NOT_FLAGGED, loaded(replaced=[("raise KeyError(code)", "return None")])),
    Form("ALREADY_CHECKED/callee-never-gives-it", "naming: the function says its result may be None", NOT_FLAGGED, loaded(replaced=[("def load(code)", "def load(code) -> 'Rate | None'")])),
    Form("ALREADY_CHECKED/callee-never-gives-it", "receiver: a subclass has another method", NOT_FLAGGED, alone({"app/bank.py": ""}, {"app/bank.py": '''class Bank:
    def load(self, code):
        return {"code": code}

    def show(self, code):
        rate = self.load(code)
        if rate is None:
            return 0
        return rate


class Closed(Bank):
    def load(self, code):
        return None
'''})),
    Form("ALREADY_CHECKED/callee-never-gives-it", "receiver: a new object that has a truth of its own", NOT_FLAGGED, loaded("    if not rate:\n        return 0\n", replaced=[("        self.code = code\n", "        self.code = code\n\n    def __bool__(self):\n        return self.code == 1\n")])),
    Form("ALREADY_CHECKED/callee-never-gives-it", "strings: a test puts another function in its place", NOT_FLAGGED, loaded(files={
        "tests/test_rates.py": "from unittest import mock\n\nfrom app.rates import show\n\n\ndef test_none():\n    with mock.patch('app.rates.load', return_value=None):\n        assert show(1) == 0\n"})),
    Form("ALREADY_CHECKED/callee-never-gives-it", "wrapping: a decorator may give something else", NOT_FLAGGED, loaded(replaced=[("def load(", "@quiet\ndef load("), ("RATES = {}\n", "from app.tools import quiet\n\nRATES = {}\n")], files={
        "app/tools.py": "def quiet(function):\n    def run(*values):\n        try:\n            return function(*values)\n        except KeyError:\n            return None\n    return run\n"})),
    Form("ALREADY_CHECKED/callee-never-gives-it", "wrapping: an optional import gives a second function", NOT_FLAGGED, alone({"app/fast.py": "def load(code):\n    return {1: code}\n"}, {"app/fast.py": "def load(code):\n    return {1: code}\n", "app/views.py": '''try:
    from app.fast import load
except ImportError:
    def load(code):
        return None


def show_rate(code):
    rate = load(code)
    if rate is None:
        return 0
    return rate
'''})),
    Form("ALREADY_CHECKED/callee-never-gives-it", "iteration: a generator is not its rows", NOT_FLAGGED, alone({"app/pages.py": ""}, {"app/pages.py": '''def pages(client):
    page = client.get(1)
    while page:
        yield page
        page = client.get(page["next"])


def first(client):
    found = next(pages(client), None)
    if found is None:
        return 0
    return found
'''})),
    # one-value-parameter
    Form("ALREADY_CHECKED/one-value-parameter", "arguments: every call gives True", FLAGGED, alone({"app/export.py": ""}, {"app/export.py": MODE.format("  # <-")})),
    Form("ALREADY_CHECKED/one-value-parameter", "arguments: one call gives False", NOT_FLAGGED, alone({"app/export.py": ""}, {"app/export.py": MODE.format("").replace("rows + rows, True", "rows, False")})),
    Form("ALREADY_CHECKED/one-value-parameter", "strings: the text of the function offers the parameter", NOT_FLAGGED, alone({"app/export.py": ""}, {
        "app/export.py": OFFERED.format("")})),
    Form("ALREADY_CHECKED/one-value-parameter", "wrapping: the call with the other value waits in a comment", NOT_FLAGGED, alone({"app/export.py": ""}, {
        "app/export.py": MODE.format("") + "\n\n# print(_export(ROWS, as_text=False))\n"})),
    Form("ALREADY_CHECKED/one-value-parameter", "naming: another text of the module explains the other value", NOT_FLAGGED, alone({"app/export.py": ""}, {
        "app/export.py": MODE.format("").replace("def show_all(rows):\n", "def show_all(rows):\n    \"\"\"All rows; as_text=False gives them as they are.\"\"\"\n")})),
    Form("ALREADY_CHECKED/one-value-parameter", "async: a lesson shows both ways", NOT_FLAGGED, alone({"tutorial/export.py": ""}, {"tutorial/export.py": MODE.format("")})),
    Form("ALREADY_CHECKED/one-value-parameter", "binding: the caller passes a variable somebody sets by hand", NOT_FLAGGED, alone({"app/export.py": ""}, {
        "app/export.py": "FULL = True\n\n\n" + MODE.format("").replace("rows + rows, True", "rows + rows, FULL")})),
    # decided-on-the-way
    Form("ALREADY_CHECKED/decided-on-the-way", "wrapping: an earlier call raises for it", FLAGGED, alone({"app/close.py": ""}, {"app/close.py": '''def check_open(order):
    if order.closed:
        raise ValueError(order)


def close(order):
    check_open(order)
    if order.closed:  # <-
        return None
    return order
'''})),
    Form("ALREADY_CHECKED/decided-on-the-way", "binding: a call in between may change it", NOT_FLAGGED, alone({"app/close.py": ""}, {"app/close.py": '''def check_open(order):
    if order.closed:
        raise ValueError(order)


def shut(order):
    order.closed = order.total > 0


def close(order):
    check_open(order)
    shut(order)
    if order.closed:
        return None
    return order
'''})),
    # decided-by-the-field
    Form("ALREADY_CHECKED/decided-by-the-field", "arguments: min_value=1 of the field", FLAGGED, branch({"shop/views.py": PAY.format(
        body='if serializer.validated_data["amount"] < 1:  # <-\n            return Response({}, status=400)')}, {"shop/serializers.py": SERIALIZERS, "shop/views.py": PAY.format(body="")})),
    Form("ALREADY_CHECKED/decided-by-the-field", "arguments: the field may be None", NOT_FLAGGED, branch({"shop/views.py": PAY.format(
        body='if serializer.validated_data.get("note") is None:\n            return Response({}, status=400)')}, {"shop/serializers.py": SERIALIZERS, "shop/views.py": PAY.format(body="")})),
    Form("ALREADY_CHECKED/decided-by-the-field", "receiver: the raw data of the request", NOT_FLAGGED, branch({"shop/views.py": PAY.format(
        body='if request.data["amount"] < 1:\n            return Response({}, status=400)')}, {"shop/serializers.py": SERIALIZERS, "shop/views.py": PAY.format(body="")})),
    Form("ALREADY_CHECKED/decided-by-the-field", "binding: the name gets a second serializer that nobody has checked", NOT_FLAGGED, paid(
        "serializer = PaySerializer(data=request.data['next'])\n        serializer.is_valid()\n        ")),
    Form("ALREADY_CHECKED/decided-by-the-field", "binding: the view puts another value in", NOT_FLAGGED, paid("serializer.validated_data['amount'] = request.data.get('other')\n        ")),
    Form("ALREADY_CHECKED/decided-by-the-field", "binding: the view puts another key in", FLAGGED, paid("serializer.validated_data['note'] = request.data.get('other')\n        ", mark="  # <-")),
    Form("ALREADY_CHECKED/decided-by-the-field", "receiver: is_valid() of the class does not raise", NOT_FLAGGED, paid(
        "", "\n    def is_valid(self, *, raise_exception=False):\n        return super().is_valid(raise_exception=False)\n")),
    Form("ALREADY_CHECKED/decided-by-the-field", "receiver: validate() of the class changes the value", NOT_FLAGGED, paid("", "\n    def validate(self, attrs):\n        attrs.update(amount=0)\n        return attrs\n")),
    Form("ALREADY_CHECKED/decided-by-the-field", "receiver: validate() of the class only asks", FLAGGED, paid(
        "", "\n    def validate(self, attrs):\n        if attrs['amount'] > 9:\n            raise serializers.ValidationError('amount')\n        return attrs\n", mark="  # <-")),
    Form("ALREADY_CHECKED/decided-by-the-field", "receiver: the constructor makes the check partial", NOT_FLAGGED, paid(
        "", "\n    def __init__(self, *args, **kwargs):\n        super().__init__(*args, partial=True, **kwargs)\n")),
    Form("ALREADY_CHECKED/decided-by-the-field", "arguments: a helper gets the serializer", NOT_FLAGGED, paid("relax(serializer)\n        ")),
    # decided-in-the-function
    Form("ALREADY_CHECKED/decided-in-the-function", "wrapping: a part of an or that has raised above", FLAGGED, '''def allowed(address):
    if address.is_link_local:
        raise ValueError(address)
    if address.is_private or address.is_link_local:  # <-
        return False
    return True
''', "app/net.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "binding: the value is another one in between", NOT_FLAGGED, '''def allowed(address, resolve):
    if address.is_link_local:
        raise ValueError(address)
    address = resolve(address)
    if address.is_private or address.is_link_local:
        return False
    return True
''', "app/net.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "iteration: the index moves on after a name was read by it", NOT_FLAGGED, '''def options(words, taken):
    index = 0
    while index < len(words):
        word = words[index]
        if word == "--size":
            index += 1
            if words[index] == "":
                raise ValueError("--size needs a number")
            taken.size = words[index]
        index += 1
''', "app/net.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "binding: the index stays where a name was read by it", FLAGGED, '''def option(words, index, taken):
    word = words[index]
    if word == "--size":
        taken.count += 1
        if words[index] == "":  # <-
            raise ValueError("--size needs a number")
        taken.size = word
''', "app/net.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "arguments: a fraction that may be no number at all", NOT_FLAGGED, '''def weather(text, rain):
    if rain >= 0.35:
        return "wet"
    if "day" in text or rain < 0.35:
        return "dry"
    return "unknown"
''', "app/net.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "arguments: a whole number the first question has let through", FLAGGED, '''def weather(text, rain):
    if rain >= 35:
        return "wet"
    if "day" in text or rain < 35:  # <-
        return "dry"
    return "unknown"
''', "app/net.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "binding: a function gives the global another value", NOT_FLAGGED, '''import threading

from conf import settings

LIMIT = 0
_gate = None
_lock = threading.Lock()


def gate():
    global LIMIT, _gate
    size = int(getattr(settings, "SIZE", 0) or 0)
    if size <= 0:
        return None
    if _gate is None or LIMIT != size:
        with _lock:
            if _gate is None or LIMIT != size:
                _gate, LIMIT = threading.BoundedSemaphore(size), size
    return _gate
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "binding: the number of the module never changes", FLAGGED, '''import threading

from conf import settings

LIMIT = 0
_gate = None
_lock = threading.Lock()


def gate():
    size = int(getattr(settings, "SIZE", 0) or 0)
    if size <= 0:
        return None
    if LIMIT != size:  # <-
        return threading.BoundedSemaphore(size)
    return _gate
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "receiver: a method gives the attribute of the class another value", NOT_FLAGGED, '''from conf import settings


class Gate:
    limit = 0

    def open(self):
        size = int(getattr(settings, "SIZE", 0) or 0)
        if size <= 0:
            return None
        if Gate.limit != size:
            Gate.limit = size
        return Gate.limit
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "strings: setattr() gives the attribute of the class another value", NOT_FLAGGED, '''from conf import settings


class Gate:
    limit = 0

    def open(self):
        size = int(settings.SIZE)
        if size <= 0:
            return None
        if Gate.limit != size:
            return size
        return 0


def swap(size):
    setattr(Gate, "limit", size)
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "strings: setattr() with a name made at run time", NOT_FLAGGED, '''from conf import settings


class Gate:
    limit = 0

    def open(self):
        size = int(settings.SIZE)
        if size <= 0:
            return None
        if Gate.limit != size:
            return size
        return 0


def swap(values):
    for name, value in values.items():
        setattr(Gate, name, value)
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "receiver: a class method gives the attribute another value", NOT_FLAGGED, '''from conf import settings


class Gate:
    limit = 0

    @classmethod
    def swap(cls, size):
        cls.limit = size

    def open(self):
        size = int(settings.SIZE)
        if size <= 0:
            return None
        if Gate.limit != size:
            return size
        return 0
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "receiver: a class method sets a name made at run time", NOT_FLAGGED, '''from conf import settings


class Gate:
    limit = 0

    @classmethod
    def swap(cls, values):
        for name, value in values.items():
            setattr(cls, name, value)

    def open(self):
        size = int(settings.SIZE)
        if size <= 0:
            return None
        if Gate.limit != size:
            return size
        return 0
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "wrapping: a comment names the setting of the class", FLAGGED, '''from conf import settings


class Gate:
    limit = 0

    def open(self):
        size = int(settings.SIZE)
        if size <= 0:
            return None
        if Gate.limit != size:  # <-
            return size
        return 0


class Door:
    # cls.limit = 5 was here, and setattr(Gate, name, 5)
    width = 1
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "wrapping: setattr() over several lines", NOT_FLAGGED, '''from conf import settings


class Gate:
    limit = 0

    def open(self):
        size = int(settings.SIZE)
        if size <= 0:
            return None
        if Gate.limit != size:
            return size
        return 0


def swap(size):
    setattr(
        Gate,
        "limit",
        size,
    )
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "strings: setattr() with a name put together of two texts", NOT_FLAGGED, '''from conf import settings


class Gate:
    limit = 0

    def open(self):
        size = int(settings.SIZE)
        if size <= 0:
            return None
        if Gate.limit != size:
            return size
        return 0


def swap(rest, size):
    setattr(Gate, "lim" + rest, size)
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "strings: a value of the module by a name in globals()", NOT_FLAGGED, '''from conf import settings

LIMIT = 0


def opened():
    size = int(settings.SIZE)
    if size <= 0:
        return None
    if LIMIT != size:
        return size
    return 0


def swap(name, size):
    globals()[name] = size
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "strings: a value of the module by its text in globals()", NOT_FLAGGED, '''from conf import settings

LIMIT = 0


def opened():
    size = int(settings.SIZE)
    if size <= 0:
        return None
    if LIMIT != size:
        return size
    return 0


def swap(size):
    globals()["LIMIT"] = size
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "strings: setattr() on the module itself", NOT_FLAGGED, '''import sys

from conf import settings

LIMIT = 0


def opened():
    size = int(settings.SIZE)
    if size <= 0:
        return None
    if LIMIT != size:
        return size
    return 0


def swap(name, size):
    setattr(sys.modules[__name__], name, size)
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "strings: globals() is only read", FLAGGED, '''from conf import settings

LIMIT = 0


def opened():
    size = int(settings.SIZE)
    if size <= 0:
        return None
    if LIMIT != size:  # <-
        return size
    return 0


def read(name):
    return globals()[name]
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "strings: setattr() on another object", FLAGGED, '''from conf import settings


class Gate:
    limit = 0

    def open(self):
        size = int(settings.SIZE)
        if size <= 0:
            return None
        if Gate.limit != size:  # <-
            return size
        return 0


def swap(row, name):
    setattr(row, name, 1)
''', "app/gate.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "async: a lock of the module over a value of the module", NOT_FLAGGED, '''import threading

_client = None
_turn = threading.Lock()


def client():
    global _client
    if _client is None:
        with _turn:
            if _client is None:
                _client = object()
    return _client
''', "app/client.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "async: a generator gives the turn away", NOT_FLAGGED, '''def steps(state):
    if state.done:
        return
    yield 1
    if state.done:
        return
    yield 2
''', "app/steps.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "async: a call that waits lets others change the value", NOT_FLAGGED, '''def finish(state, thread):
    if state.done:
        return
    thread.join()
    if state.done:
        return
    state.done = True
''', "app/finish.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "async: a lock of the object, the question is asked again", NOT_FLAGGED, '''class Store:
    def __init__(self, lock, ready):
        self._lock, self._ready = lock, ready
        self.rows, self.size = None, 0

    async def get(self, size):
        size = int(size)
        if self.rows is None or self.size != size:
            async with self._lock:
                if self.rows is None or self.size != size:
                    self.rows, self.size = [None] * size, size
        return self.rows
''', "app/store.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "wrapping: a condition of the object, the question is asked again", NOT_FLAGGED, '''class Store:
    def __init__(self, lock, ready):
        self._lock, self._ready = lock, ready
        self.rows, self.size = None, 0

    def get(self, size):
        size = int(size)
        if self.rows is None or self.size != size:
            with self._ready:
                if self.rows is None or self.size != size:
                    self.rows, self.size = [None] * size, size
        return self.rows
''', "app/store.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "wrapping: the lock is taken by a call, the question is asked again", NOT_FLAGGED, '''class Store:
    def __init__(self, lock, ready):
        self._lock, self._ready = lock, ready
        self.rows, self.size = None, 0

    def get(self, size):
        size = int(size)
        if self.rows is None or self.size != size:
            self._lock.acquire()
            if True:
                if self.rows is None or self.size != size:
                    self.rows, self.size = [None] * size, size
        return self.rows
''', "app/store.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "async: another task runs in between, the question is asked again", NOT_FLAGGED, '''class Store:
    def __init__(self, lock, ready):
        self._lock, self._ready = lock, ready
        self.rows, self.size = None, 0

    async def get(self, size):
        size = int(size)
        if self.rows is None or self.size != size:
            await self.pause()
            if True:
                if self.rows is None or self.size != size:
                    self.rows, self.size = [None] * size, size
        return self.rows
''', "app/store.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "async: nobody else has the local name", FLAGGED, '''async def send(size, push):
    size = int(size)
    if size > 10:
        return None
    await push()
    if size > 10:  # <-
        return 1
    return 2
''', "app/send.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "wrapping: asked again under the row lock", NOT_FLAGGED, '''from django.db import transaction

from shop.models import Order


def close(order):
    if order.total == 0:
        return False
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        if order.total == 0:
            return False
        order.delete()
    return True
''', "shop/close.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "async: asked again after an await", NOT_FLAGGED, '''async def close(order, queue):
    if order.closed:
        return False
    await queue.join()
    if order.closed:
        return False
    return True
''', "app/close.py"),
    Form("ALREADY_CHECKED/decided-in-the-function", "iteration: the loop changes the flag", NOT_FLAGGED, '''def first(rows, found=0):
    if found == 1:
        return rows
    for row in rows:
        if found == 1:
            break
        found = row
    return found
''', "app/first.py"),
    # asked-by-called-function
    Form("ALREADY_CHECKED/asked-by-called-function", "arguments: the called function returns at once without it", FLAGGED, '''def push(name, queue):
    if not name:
        return False
    queue.append(name)
    return True


def run(name, queue):
    if name:  # <-
        push(name, queue)


def run_all(names, queue):
    for name in names:
        push(name, queue)
''', "app/push.py"),
    Form("ALREADY_CHECKED/asked-by-called-function", "wrapping: a test counts the calls of a stand-in", NOT_FLAGGED, alone({"app/push.py": ""}, {
        "app/push.py": PUSH.format("name"), "tests/test_push.py": "from app import push as pushing\n\n\ndef test_run(monkeypatch):\n    calls = []\n"
        "    monkeypatch.setattr(pushing, \"push\", calls.append)\n    pushing.run(\"\", [])\n    assert calls == []\n"})),
    Form("ALREADY_CHECKED/asked-by-called-function", "naming: the called function declares a text, the value may be None", NOT_FLAGGED, alone(
        {"app/push.py": ""}, {"app/push.py": PUSH.format("name: str")})),
    Form("ALREADY_CHECKED/asked-by-called-function", "arguments: another argument is a property that does work", NOT_FLAGGED, '''def push(name, queue, keys):
    if not name:
        return
    queue.append((name, keys))


class Shelf:
    def __init__(self, client, queue):
        self.client, self.queue = client, queue

    @property
    def keys(self):
        return self.client.ask("keys")

    def add(self, name):
        if name:
            push(name, self.queue, self.keys)
'''),
    Form("ALREADY_CHECKED/asked-by-called-function", "wrapping: the caller does more under its if", NOT_FLAGGED, '''def push(name, queue):
    if not name:
        return False
    queue.append(name)
    return True


def run(name, queue):
    if name:
        push(name, queue)
        queue.sort()
''', "app/push.py"),
    # two-ifs-in-row
    Form("ALREADY_CHECKED/two-ifs-in-row", "wrapping: two ifs one after the other", FLAGGED, '''def keep(order, number, fields):
    if number:
        order.number = number
    if number:  # <-
        fields.append("number")
''', "app/keep.py"),
    Form("ALREADY_CHECKED/two-ifs-in-row", "binding: the first body gives the name a value", NOT_FLAGGED, '''def keep(order, number):
    if number is None:
        number = order.number
    if number is None:
        raise ValueError("number")
    return number
''', "app/keep.py"),
    Form("ALREADY_CHECKED/two-ifs-in-row", "iteration: in a loop the value of the first body reaches both", NOT_FLAGGED, '''def keep(orders, find):
    number = None
    for order in orders:
        if number is None:
            number = find(order)
        if number is None:
            order.skip()
            continue
        order.number = number
''', "app/keep.py"),
    # loop-in-an-if
    Form("ALREADY_CHECKED/loop-in-an-if", "iteration: an if around the loop over a list", FLAGGED, '''def names(rows):
    kept = [row for row in rows if row.name]
    if kept:  # <-
        for row in kept:
            row.show()
''', "app/names.py"),
    Form("ALREADY_CHECKED/loop-in-an-if", "binding: the value can be None", NOT_FLAGGED, '''def names(rows=None):
    if rows:
        for row in rows:
            row.show()
''', "app/names.py"),
    Form("ALREADY_CHECKED/loop-in-an-if", "wrapping: more than the loop stands under the if", NOT_FLAGGED, '''def names(rows, out):
    kept = [row for row in rows if row.name]
    if kept:
        out.write("names")
        for row in kept:
            row.show()
''', "app/names.py"),
    # same-default
    Form("ALREADY_CHECKED/same-default", "naming: no default and None", FLAGGED, "def read(data):\n    return data.get('email') if 'email' in data else None  # <-\n", "shop/page.py"),
    Form("ALREADY_CHECKED/same-default", "arguments: a default of its own", FLAGGED, "def read(data, unset):\n    return data.get('email', unset) if 'email' in data else unset  # <-\n", "shop/page.py"),
    Form("ALREADY_CHECKED/same-default", "receiver: an attribute of the request", FLAGGED, "def read(request):\n    return request.data.get('email', '') if 'email' in request.data else ''  # <-\n", "shop/page.py"),
    Form("ALREADY_CHECKED/same-default", "wrapping: an if with an else that assign one name", FLAGGED, "import os\n\n\ndef read():\n    if 'SHOP_URL' in os.environ:  # <-\n        url = os.environ.get('SHOP_URL', 'local')\n    else:\n        url = 'local'\n    return url\n", "shop/page.py"),
    Form("ALREADY_CHECKED/same-default", "wrapping: two returns", FLAGGED, "def read(data):\n    if 'email' in data:  # <-\n        return data.get('email', '')\n    else:\n        return ''\n", "shop/page.py"),
    Form("ALREADY_CHECKED/same-default", "arguments: another default", NOT_FLAGGED, "def read(data):\n    return data.get('names', []) if 'names' in data else None\n", "shop/page.py"),
    Form("ALREADY_CHECKED/same-default", "strings: another key", NOT_FLAGGED, "def read(data):\n    return data.get('mail') if 'email' in data else None\n", "shop/page.py"),
    Form("ALREADY_CHECKED/same-default", "receiver: another dictionary", NOT_FLAGGED, "def read(data, old):\n    return old.get('email') if 'email' in data else None\n", "shop/page.py"),
    Form("ALREADY_CHECKED/same-default", "wrapping: the condition asks more", NOT_FLAGGED, "def read(data, is_open):\n    return data.get('email') if 'email' in data and is_open else None\n", "shop/page.py"),
    Form("ALREADY_CHECKED/same-default", "wrapping: no else", NOT_FLAGGED, "def read(data, email):\n    if 'email' in data:\n        email = data.get('email')\n    return email\n", "shop/page.py"),
    # default-never-used
    Form("ALREADY_CHECKED/default-never-used", "receiver: the class of the object gives it the attribute", FLAGGED, '''class Row:
    def __init__(self, size):
        self.size = size


def show(row: Row):
    return getattr(row, "size", 0)  # <-
''', "app/size.py"),
    Form("ALREADY_CHECKED/default-never-used", "binding: the object is only said to be of the class", NOT_FLAGGED, '''from typing import cast


class Row:
    def __init__(self, size):
        self.size = size


def row_of(state) -> Row:
    return cast("Row", state["row"])


def show(state):
    row = row_of(state)
    return getattr(row, "size", 0)
''', "app/size.py"),
    Form("ALREADY_CHECKED/default-never-used", "receiver: a field gets an object that is only said to be of the class", NOT_FLAGGED, '''from dataclasses import dataclass
from typing import cast


class Row:
    def __init__(self, size):
        self.size = size


@dataclass
class Task:
    row: Row


def start(state):
    return stop(Task(row=cast(Row, state["row"])))


def stop(task: Task):
    return getattr(task.row, "size", 0)
''', "app/size.py"),
    Form("ALREADY_CHECKED/default-never-used", "arguments: a caller hands on an object that is only said to be of the class", NOT_FLAGGED, '''from typing import cast


class Row:
    def __init__(self, size):
        self.size = size


def start(state):
    return show(cast(Row, state["row"]))


def show(row: Row):
    return getattr(row, "size", 0)
''', "app/size.py"),
    Form("ALREADY_CHECKED/default-never-used", "naming: a method of the project is called cast", FLAGGED, '''class Row:
    def __init__(self, size):
        self.size = size


class Builder:
    def cast(self, row, kind) -> Row:
        return Row(kind)


def show(builder: Builder, row):
    made = builder.cast(row, 3)
    return getattr(made, "size", 0)  # <-
''', "app/size.py"),
    Form("ALREADY_CHECKED/default-never-used", "binding: another object is said to be of the class", FLAGGED, '''from typing import cast


class Row:
    def __init__(self, size):
        self.size = size


def name_of(state):
    return cast(Row, state["row"]).size


def show():
    row = Row(1)
    return getattr(row, "size", 0)  # <-
''', "app/size.py"),
    Form("ALREADY_CHECKED/default-never-used", "receiver: a setting the settings module gives a value", FLAGGED, branch({"shop/page.py": '''from django.conf import settings


def page_size():
    return getattr(settings, "PAGE", 20)  # <-
'''}, {"shop/settings.py": SETTINGS})),
    Form("ALREADY_CHECKED/default-never-used", "binding: another settings module cannot be parsed", NOT_FLAGGED, branch({"shop/page.py": '''from django.conf import settings


def size():
    return getattr(settings, "PAGE", 20)
'''}, {"shop/settings.py": SETTINGS, "live/settings.py": SETTINGS + "def (\n",
        "live/manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'live.settings')\n"})),
    Form("ALREADY_CHECKED/default-never-used", "binding: a test takes the setting away", NOT_FLAGGED, branch({"shop/page.py": '''from django.conf import settings


def page_size():
    return getattr(settings, "PAGE", 20)
'''}, {"shop/settings.py": SETTINGS, "tests/test_page.py": 'from django.conf import settings\n\nfrom shop.page import page_size\n\n\ndef test_page_size(monkeypatch):\n    monkeypatch.delattr(settings, "PAGE")\n    assert page_size() == 20\n'})),
    Form("ALREADY_CHECKED/default-never-used", "binding: a test takes another setting away", FLAGGED, branch({"shop/page.py": '''from django.conf import settings


def page_size():
    return getattr(settings, "PAGE", 20)  # <-
'''}, {"shop/settings.py": SETTINGS, "tests/test_page.py": 'from django.conf import settings\n\nfrom shop.page import page_size\n\n\ndef test_page_size(monkeypatch):\n    monkeypatch.delattr(settings, "OTHER")\n    assert page_size() == 20\n'})),
    Form("ALREADY_CHECKED/default-never-used", "strings: a setting nobody gives a value", NOT_FLAGGED, branch({"shop/page.py": '''from django.conf import settings


def page_size():
    return getattr(settings, "PAGES", 20)
'''}, {"shop/settings.py": SETTINGS})),
    Form("ALREADY_CHECKED/default-never-used", "binding: the key is taken out of the dictionary", NOT_FLAGGED, '''def size(rows):
    known = {"rows": len(rows)}
    known.pop("rows")
    return known.get("rows", 0)
''', "app/size.py"),
    Form("ALREADY_CHECKED/default-never-used", "receiver: a test gives the function an object without the attribute", NOT_FLAGGED, branch({"app/size.py": '''class Row:
    size = 0
    name = ""


def width(row: Row):
    return len(row.name) + getattr(row, "size", 1)
'''}, {"tests/test_size.py": '''from types import SimpleNamespace

from app.size import width


def test_width():
    assert width(SimpleNamespace(name="ab")) == 3
'''})),
    Form("ALREADY_CHECKED/default-never-used", "receiver: the object of the test has the attribute", FLAGGED, branch({"app/size.py": '''class Row:
    size = 0
    name = ""


def width(row: Row):
    return len(row.name) + getattr(row, "size", 1)  # <-
'''}, {"tests/test_size.py": '''from types import SimpleNamespace

from app.size import width


def test_width():
    assert width(SimpleNamespace(name="ab", size=1)) == 3
'''})),
    Form("ALREADY_CHECKED/default-never-used", "receiver: the object of the test lacks what the function always reads", FLAGGED, branch({"app/size.py": '''class Row:
    size = 0
    name = ""


def width(row: Row):
    return len(row.name) + getattr(row, "size", 1)  # <-
'''}, {"tests/test_size.py": '''from types import SimpleNamespace

from app.size import width


def test_width():
    # another kind of object
    assert width(SimpleNamespace(title="ab")) == 3
'''})),
    Form("ALREADY_CHECKED/default-never-used", "binding: a test runs the class without one of its methods", NOT_FLAGGED, branch({"app/size.py": '''class Row:
    def width(self):
        return 2

    def size(self):
        return getattr(self, "width", int)()
'''}, {"tests/test_size.py": 'import ast\nfrom pathlib import Path\n\n\ndef test_size():\n    tree = ast.parse(Path("app/size.py").read_text())\n    node = next(one for one in tree.body if getattr(one, "name", "") == "Row")\n    node.body = node.body[1:]\n    names = {}\n    exec(compile(ast.Module([node], []), "size", "exec"), names)\n    assert names["Row"]().size() == 0\n'})),
    Form("ALREADY_CHECKED/default-never-used", "binding: a test runs a part of another class", FLAGGED, branch({"app/size.py": '''class Row:
    def width(self):
        return 2

    def size(self):
        return getattr(self, "width", int)()  # <-
'''}, {"tests/test_size.py": 'import ast\nfrom pathlib import Path\n\n\ndef test_size():\n    tree = ast.parse(Path("app/size.py").read_text())\n    node = next(one for one in tree.body if getattr(one, "name", "") == "Column")\n    node.body = node.body[1:]\n    names = {}\n    exec(compile(ast.Module([node], []), "size", "exec"), names)\n    assert names["Column"]().size() == 0\n'})),
    Form("ALREADY_CHECKED/default-never-used", "binding: a test of another module says the name of the class in a sentence", FLAGGED, branch({"app/size.py": '''class Row:
    def width(self):
        return 2

    def size(self):
        return getattr(self, "width", int)()  # <-
'''}, {"tests/test_view.py": 'from pathlib import Path\n\n\ndef test_view():\n    names = {}\n    exec(compile(Path("app/view.py").read_text(), "view", "exec"), names)\n    assert names["show"]() == "<Row 1>"\n'})),
    Form("ALREADY_CHECKED/default-never-used", "receiver: a test of another module has a function of the same name", FLAGGED, branch({"app/size.py": '''class Row:
    size = 0
    name = ""


def get(row: Row):
    return len(row.name) + getattr(row, "size", 1)  # <-
'''}, {"tests/test_shop.py": '''from types import SimpleNamespace

from app import shop


def test_get():
    assert shop.get(SimpleNamespace(name="ab")) == 3
'''})),
    Form("ALREADY_CHECKED/default-never-used", "receiver: a class of the test stands for the real one", NOT_FLAGGED, branch({"app/size.py": '''class Row:
    size = 0
    name = ""


def width(row: Row):
    return len(row.name) + getattr(row, "size", 1)
'''}, {"tests/test_size.py": '''from app.size import width


class Fake:
    def __init__(self):
        self.name = "ab"


def test_width():
    assert width(Fake()) == 3
'''})),
    Form("ALREADY_CHECKED/default-never-used", "receiver: a test gives the constructor a stand-in", NOT_FLAGGED, branch({"app/size.py": LOOP.replace("{}", "")}, {
        "tests/test_size.py": STAND_IN.format("")})),
    Form("ALREADY_CHECKED/default-never-used", "receiver: the stand-in has the attribute", FLAGGED, branch({"app/size.py": LOOP.replace("{}", "  # <-")}, {
        "tests/test_size.py": STAND_IN.format("    _player = None\n\n")})),
    Form("ALREADY_CHECKED/default-never-used", "naming: the names tell kinds of rows apart", NOT_FLAGGED, branch({"app/size.py": '''class Rows:
    def __init__(self, parts):
        self.parts = parts

    def convert(self):
        return self.parts


def shown(rows: Rows):
    if hasattr(rows, "parts") and hasattr(rows, "convert"):
        return rows.convert()
    elif hasattr(rows, "parts"):
        return rows.parts
    return rows
'''}, {})),
    Form("ALREADY_CHECKED/default-never-used", "wrapping: one question asks for two names, no other branch does", FLAGGED, branch({"app/size.py": '''class Rows:
    def __init__(self, parts):
        self.parts = parts

    def convert(self):
        return self.parts


def shown(rows: Rows):
    if not hasattr(rows, "parts") or not hasattr(rows, "convert"):  # <-
        raise TypeError(rows)
    return rows.convert()
'''}, {})),
    Form("ALREADY_CHECKED/default-never-used", "receiver: the object is asked to be of another class", NOT_FLAGGED, branch({"app/size.py": '''class Row:
    size = 0
    name = ""


def width(row: Row):
    if not isinstance(row, Row):
        return getattr(row, "size", 1)
    return row.size
'''}, {"tests/test_size.py": '''from app.size import width
'''})),
    Form("ALREADY_CHECKED/default-never-used", "binding: a test makes the object without its constructor", NOT_FLAGGED, branch({"app/size.py": '''class Row:
    def __init__(self, size):
        self.size = size


def show(row: Row):
    return getattr(row, "size", 0)
'''}, {"tests/test_size.py": "from app.size import Row, show\n\n\ndef test_show():\n    assert show(Row.__new__(Row)) == 0\n"}), "app/size.py"),
    # asked-twice-hint
    Form("ALREADY_CHECKED/asked-twice-hint", "wrapping: the caller has asked for the same right", FLAGGED, '''def remove(user, plugin):
    if not user.is_superuser:
        raise PermissionError("remove")
    return _uninstall(user, plugin)


def _uninstall(user, plugin):
    if not user.is_superuser:  # <-
        return False
    plugin.delete()
    return True
''', "app/plugins.py"),
    Form("ALREADY_CHECKED/asked-twice-hint", "arguments: the caller asks for a weaker right", NOT_FLAGGED, '''def remove(user, plugin):
    if not user.is_staff:
        raise PermissionError("remove")
    return _uninstall(user, plugin)


def _uninstall(user, plugin):
    if not user.is_superuser:
        return False
    plugin.delete()
    return True
''', "app/plugins.py"),
    Form("ALREADY_CHECKED/asked-by-the-caller", "binding: the only caller has just asked", FLAGGED, SHEET.format("  # <-"), "app/sheet.py"),
    Form("ALREADY_CHECKED/asked-by-the-caller", "arguments: the caller asks about another one", NOT_FLAGGED, SHEET.format("").replace("if rows.empty:\n        raise", "if name.empty:\n        raise"), "app/sheet.py"),
    Form("ALREADY_CHECKED/asked-by-the-caller", "wrapping: a question of a right stays", NOT_FLAGGED, SHEET.format("").replace("rows.empty", "rows.is_superuser"), "app/sheet.py"),
    Form("ALREADY_CHECKED/asked-by-the-guard", "wrapping: the mixin asks for a login", FLAGGED, PAGE.format("LoginRequiredMixin, ", "  # <-"), "app/pages.py"),
    Form("ALREADY_CHECKED/asked-by-the-guard", "receiver: no guard above the view", NOT_FLAGGED, PAGE.format("", ""), "app/pages.py"),
]
FORMS += [form._replace(rule_id="ALREADY_CHECKED/no-caller-takes-it", code=with_private(form.code)) for form in FORMS
          if form.rule_id == "ALREADY_CHECKED/caller-decides-it-hint" and "def price(" in str(form.code) and form.axis_variant not in (
              "strings: a public function tells every later caller what it needs", "wrapping: the text says what comes out for nothing",
              "wrapping: the guard writes to the log", "strings: a document names the function", "strings: a test names the function", "strings: the package offers the function",
              "strings: __all__ lists the function",   # public only
              "wrapping: the caller has returned for None", "binding: an old question that the change of the caller has decided")]      # every-caller-asks-it
FORMS += [
    Form("ALREADY_CHECKED/no-caller-takes-it", "naming: a public function keeps its guard for the next caller", NOT_FLAGGED, priced()),
    Form("ALREADY_CHECKED/no-caller-takes-it", "strings: the last branch of a choice between words waits for the next word", NOT_FLAGGED, alone({"app/draw.py": ""}, {
        "app/draw.py": "def draw(rows):\n    return _name(rows, 'day'), _name(rows, 'week')\n\n\ndef _name(rows, kind):\n    if kind == 'day':\n        return rows[0]\n"
                       "    if kind == 'week':\n        return rows[1]\n    return None\n"})),
]

AXES = {
    "ALREADY_CHECKED/every-caller-asks-it": {
        "iteration": "n/a: the forms are those of no-caller-takes-it", "async": "n/a: the forms are those of no-caller-takes-it",
        "binding": "n/a: the forms are those of no-caller-takes-it",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/caller-decides-it-hint": {"py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/no-caller-takes-it": {
        "arguments": "n/a: built in FORMS from the forms of caller-decides-it-hint", "iteration": "n/a: built in FORMS from the forms of caller-decides-it-hint",
        "binding": "n/a: built in FORMS from the forms of caller-decides-it-hint", "wrapping": "n/a: built in FORMS from the forms of caller-decides-it-hint",
        "async": "n/a: built in FORMS from the forms of caller-decides-it-hint",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/callee-never-gives-it": {"py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/one-value-parameter": {
        "naming": "n/a: the forms are those of no-caller-takes-it", "receiver": "n/a: the forms are those of no-caller-takes-it",
        "iteration": "n/a: the forms are those of no-caller-takes-it", "binding": "n/a: the forms are those of no-caller-takes-it",
        "strings": "n/a: the forms are those of no-caller-takes-it", "wrapping": "n/a: the forms are those of no-caller-takes-it",
        "async": "n/a: the forms are those of no-caller-takes-it",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/decided-on-the-way": {
        "naming": "n/a: the forms are those of callee-never-gives-it", "receiver": "n/a: the forms are those of no-caller-takes-it",
        "arguments": "n/a: the forms are those of no-caller-takes-it", "iteration": "n/a: the forms are those of no-caller-takes-it",
        "strings": "n/a: the forms are those of no-caller-takes-it", "async": "n/a: an await ends the proof, the form is one of no-caller-takes-it",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/decided-before-the-function": {
        "iteration": "n/a: a decorator and a view run once per request",
        "strings": "n/a: the question is compared as a syntax tree, not as a text",
        "async": "n/a: the wrapper of an async view is read the same way",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/decided-by-the-callers": {
        "receiver": "n/a: a method with callers that are not known is the form of strings and iteration",
        "binding": "n/a: a value changed on the way is the form of decided-in-the-function",
        "wrapping": "n/a: a decorated function is never proven",
        "async": "n/a: an awaited call binds its arguments like any other",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/decided-by-the-field": {
        "naming": "n/a: the class of the serializer is resolved, its name does not count",
        "iteration": "n/a: a list of serializers (many=True) is never proven",
        "binding": "n/a: changed fields and data are forms of ci/unit/rc_already_forms.py",
        "strings": "n/a: the key is a constant of the subscript",
        "wrapping": "n/a: is_valid() without raise_exception is a form of ci/unit/rc_already_forms.py",
        "async": "n/a: serializers have no awaited form",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/decided-in-the-function": {
        "naming": "n/a: names are followed by their definitions",
        "receiver": "n/a: a call of a method that can change the object ends the proof, the form is binding",
        "arguments": "n/a: a condition has no arguments",
        "strings": "n/a: the question is compared as a syntax tree, not as a text",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/asked-by-called-function": {
        "naming": "n/a: the arguments are bound to the parameters, the names do not count",
        "receiver": "n/a: a method whose class is not known is never proven",
        "iteration": "n/a: the call in a loop is the same call",
        "binding": "n/a: the question has to stand first in the called function",
        "strings": "n/a: the question is compared as a syntax tree, not as a text",
        "async": "n/a: an awaited call binds its arguments like any other",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/two-ifs-in-row": {
        "naming": "n/a: both conditions stand in one function with the same names",
        "receiver": "n/a: a first body that calls a method of the object ends the proof",
        "arguments": "n/a: a condition has no arguments",
        "iteration": "n/a: a first body that leaves the loop is a form of ci/unit/rc_already_forms.py",
        "strings": "n/a: the question is compared as a syntax tree, not as a text",
        "async": "n/a: a first body that awaits ends the proof",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/loop-in-an-if": {
        "naming": "n/a: the loop and the condition have to name the same thing",
        "receiver": "n/a: the type of the value decides, a QuerySet is a form of ci/unit/rc_already_forms.py",
        "arguments": "n/a: a condition has no arguments",
        "strings": "n/a: nothing is read from a text",
        "async": "n/a: async for reads the same collection",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/same-default": {
        "iteration": "n/a: one expression is read, a loop around it changes nothing", "binding": "n/a: both sides of the same expression are compared as text",
        "async": "n/a: no async form", "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/default-never-used": {
        "naming": "n/a: the name is the constant that is looked up",
        "arguments": "n/a: getattr() with two arguments has no default",
        "iteration": "n/a: nothing is repeated",
        "wrapping": "n/a: a default that is computed is as needless as a constant one",
        "async": "n/a: nothing is awaited",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/asked-by-the-caller": {
        "naming": "n/a: the arguments are bound to the parameters, the names do not count",
        "receiver": "n/a: a method whose class is not known is never proven",
        "iteration": "n/a: a call in a loop is the same call",
        "strings": "n/a: the question is compared as a syntax tree, not as a text",
        "async": "n/a: an awaited call binds its arguments like any other",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/asked-by-the-guard": {
        "naming": "n/a: the forms are those of decided-before-the-function", "arguments": "n/a: a guard takes the request",
        "iteration": "n/a: the question of a right is asked once", "binding": "n/a: a replaced user is a form of decided-before-the-function",
        "strings": "n/a: the question is compared as a syntax tree, not as a text", "async": "n/a: the forms are those of decided-before-the-function",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "ALREADY_CHECKED/asked-twice-hint": {
        "naming": "n/a: the arguments are bound to the parameters, the names do not count",
        "receiver": "n/a: the forms of the receiver are those of decided-before-the-function",
        "iteration": "n/a: the question of a right is asked once",
        "binding": "n/a: a replaced user is a form of decided-before-the-function",
        "strings": "n/a: the question is compared as a syntax tree, not as a text",
        "async": "n/a: an awaited call binds its arguments like any other",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
}
