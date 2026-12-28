"""Forms of LEFT_BEHIND: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged). The proof is the difference
between the base (__base__) and the branch, over the shop of ci/unit/rc_shop.py."""
from collections import namedtuple

from rc_shop import SERVICES, alone, branch, new_view

Form = namedtuple("Form", "rule_id axis_variant expected code path existing", defaults=("shop/views.py", ()))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

PAY = "charge({}, total({}))\nreturn JsonResponse({{\"ok\": True}})"
NEW_VIEW = new_view("order = Order.objects.get(pk=pk)\n" + PAY.format("order", "order"), "from shop.models import Order\nfrom shop.services import charge, total\n")
# git diff has to touch the file a finding stands in: only changed lines are reported
MARKED = SERVICES.replace("def old_total(order):", "def old_total(order):  # <-")
LINES = '''from library.admin import TabularInline


class Lines(TabularInline):
    def get_formset(self, request):
        return sorted(super().get_formset(request))
'''
BOX = '''class Box:
    def __init__(self, rows, errors):
        self.rows = rows
        self.errors = errors{mark}

    def run(self, call):
{body}


def box(rows):
    return Box(rows, OSError).run(len)
'''
BOX_BEFORE = BOX.format(mark="", body="        try:\n            return call(self.rows)\n        except self.errors:\n            return 0")
BOX_AFTER = BOX.format(mark="  # <-", body="        return call(self.rows)")

NAMED = "class Box:\n    def check_size(self):\n        return 1\n\n    def check(self, name):\n        return getattr(self, 'check_' + name)()\n\n\nBox().check('size')\n"

CHAIN = "RATE = 3\n\n\ndef taxed(row):\n    return row * RATE\n\n\ndef whole(rows):\n    return sum(taxed(row) for row in rows)\n"
SEARCH = "from rest_framework.filters import SearchFilter\n\n\nclass Words(SearchFilter):\n    def filter_queryset(self, request, queryset, view):\n        return queryset.none()\n"
LISTING = """from rest_framework.generics import ListAPIView
from rest_framework.response import Response


class Orders(ListAPIView):
    def list(self, request):
        rows = self.filter_queryset(self.queryset)
        return Response(rows)
"""
QUERYSET = "\n    def get_queryset(self):\n        return self.queryset.all()\n\n    def first(self):\n"
MISSING = "from app.flows.start import started\n\n\ndef prepared():\n    return 1\n\n\nstarted()\n"
PAGES = "from django.shortcuts import render\n\n\ndef page(request, kind):\n    return render(request, NAME, {})\n"

POST = "class Box:\n    def put_letter(self, letter):\n        return letter\n\n\ndef send(box: Box):\n    return box.put_letter(1)\n"
FAKE = "from app import post\n\n\nclass FakeBox:\n    def put_letter(self, letter):\n        return 5\n\n\ndef test_send():\n    assert post.send(FakeBox()) == 5\n"

DOCKER = "from docker.errors import APIError\n\n\ndef prepared():\n    return APIError\n"
REPORT = "\n\ndef write(kind, text):\n    with open(f\"{kind}.html\", \"w\") as out:\n        out.write(text)\n"

FORMS = [
    # lost-its-last-use
    Form("LEFT_BEHIND/lost-its-last-use", "naming: the view calls total() now", FLAGGED, branch({"shop/views.py": NEW_VIEW, "shop/services.py": MARKED})),
    Form("LEFT_BEHIND/lost-its-last-use", "wrapping: its last call is commented out", NOT_FLAGGED, branch({
        "shop/views.py": NEW_VIEW + "\n\n# old_total(order)\n", "shop/services.py": MARKED.replace("  # <-", "")})),
    Form("LEFT_BEHIND/lost-its-last-use", "receiver: a value kept on self that nothing reads any more", FLAGGED, alone({"app/box.py": BOX_BEFORE}, {"app/box.py": BOX_AFTER})),
    Form("LEFT_BEHIND/lost-its-last-use", "receiver: another class reads a value of this name", NOT_FLAGGED, alone({
        "app/box.py": BOX_BEFORE, "app/form.py": "def told(form):\n    return form.errors\n"}, {"app/box.py": BOX_AFTER.replace("  # <-", "")})),
    Form("LEFT_BEHIND/lost-its-last-use", "wrapping: a method that extends the one of its library class", NOT_FLAGGED, alone(
        {"app/lines.py": LINES, "app/other.py": "from app.lines import Lines\n\n\ndef forms(request):\n    return Lines().get_formset(request)\n"},
        {"app/lines.py": LINES, "app/other.py": "from app.lines import Lines\n\n\ndef forms(request):\n    return Lines(), request\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "strings: a table names the function", NOT_FLAGGED, branch({"shop/views.py": NEW_VIEW, "shop/services.py": MARKED.replace("  # <-", "")}, {
        "shop/table.py": "COLUMNS = [\"id\", \"old_total\"]\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "strings: a template names the function", NOT_FLAGGED, branch({"shop/views.py": NEW_VIEW, "shop/services.py": MARKED.replace("  # <-", "")}, {
        "shop/templates/shop/pay.html": "{{ order|old_total }}\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "strings: the name is put together at run time", NOT_FLAGGED, alone(
        {"app/box.py": NAMED + "Box().check_size()\n"}, {"app/box.py": NAMED})),
    Form("LEFT_BEHIND/lost-its-last-use", "wrapping: a decorator registers the function", NOT_FLAGGED, branch({
        "shop/views.py": NEW_VIEW, "shop/services.py": MARKED.replace("  # <-", "").replace("def old_total", "@register.filter\ndef old_total")}, {
        "shop/services.py": SERVICES.replace("def old_total", "@register.filter\ndef old_total")})),
    Form("LEFT_BEHIND/lost-its-last-use", "naming: a stub declares the function", NOT_FLAGGED, branch({"shop/views.py": NEW_VIEW, "shop/services.py": MARKED.replace("  # <-", "")}, {
        "shop/api.pyi": "def old_total(order) -> int: ...\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "binding: it had no use before the branch either", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES.replace("def total(order):", "def tax(order):\n    return order.total // 5\n\n\ndef total(order):")}, {
        "shop/services.py": SERVICES.replace("def total(order):", "def tax(order):\n    return order.total // 6\n\n\ndef total(order):")})),
    Form("LEFT_BEHIND/lost-its-last-use", "naming: another file imports it under another name", NOT_FLAGGED, branch({"shop/views.py": NEW_VIEW, "shop/services.py": MARKED.replace("  # <-", "")}, {
        "shop/steps.py": "from shop.services import old_total as before\n\n\ndef run(order):\n    return before(order)\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "naming: another module has the name, imported under another one", FLAGGED, branch({"shop/views.py": NEW_VIEW, "shop/services.py": MARKED}, {
        "shop/steps.py": "from bank.services import old_total as before\n\n\ndef run(order):\n    return before(order)\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "wrapping: what only the lost function uses is told with it", FLAGGED, alone(
        {"app/sums.py": CHAIN, "app/run.py": "from app.sums import whole\n\nprint(whole([1]))\n"},
        {"app/sums.py": CHAIN.replace("def whole(rows):", "def whole(rows):  # <-"), "app/run.py": "print(sum([1]))\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "receiver: self of another class has a library method of this name", NOT_FLAGGED, alone(
        {"app/search.py": SEARCH, "app/views.py": LISTING}, {"app/search.py": SEARCH + "\n", "app/views.py": LISTING.replace("rows = self", "found = self").replace("(rows)", "(found)")})),
    Form("LEFT_BEHIND/lost-its-last-use", "receiver: the library calls the method of its class", NOT_FLAGGED, alone(
        {"app/views.py": LISTING + QUERYSET + "        return self.get_queryset()\n"}, {"app/views.py": LISTING + QUERYSET + "        return None\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "wrapping: a module of the program is not here", NOT_FLAGGED, alone(
        {"app/__init__.py": "", "app/run.py": MISSING + "\n\nprint(prepared())\n"}, {"app/__init__.py": "", "app/run.py": MISSING})),
    Form("LEFT_BEHIND/lost-its-last-use", "strings: the name of a template is put together", NOT_FLAGGED, alone(
        {"app/pages.py": PAGES.replace("NAME", "\"app/page_actions.html\""), "app/templates/app/page_actions.html": "<p></p>\n"},
        {"app/pages.py": PAGES.replace("NAME", "f\"app/page_{kind.replace('-', '_')}.html\""), "app/templates/app/page_actions.html": "<p></p>\n\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "receiver: a fake of the tests stands in for the class of the program", NOT_FLAGGED, alone(
        {"app/post.py": POST + "\n\ndef twice(box: Box):\n    return box.put_letter(2)\n", "tests/test_post.py": FAKE},
        {"app/post.py": POST, "tests/test_post.py": FAKE + "    assert True\n"})),
    Form("LEFT_BEHIND/lost-its-last-use", "wrapping: a folder is called like the library it asks", FLAGGED, alone(
        {"docker/run.py": DOCKER + "\n\nprint(prepared())\n"}, {"docker/run.py": DOCKER.replace("def prepared():", "def prepared():  # <-")})),
    Form("LEFT_BEHIND/lost-its-last-use", "strings: a report is written under a name put together", FLAGGED, alone(
        {"app/pages.py": PAGES.replace("NAME", "\"app/page_actions.html\"") + REPORT, "app/templates/app/page_actions.html": "<p></p>  <!-- # <- -->\n"},
        {"app/pages.py": PAGES.replace("NAME", "\"app/other.html\"") + REPORT, "app/templates/app/page_actions.html": "<p></p>  <!-- # <- -->\n\n"})),
    # only-tests-use-it
    Form("LEFT_BEHIND/only-tests-use-it", "naming: a test still calls it", FLAGGED, branch({"shop/views.py": NEW_VIEW, "shop/services.py": MARKED}, {
        "tests/test_total.py": "from shop.services import old_total\n\n\ndef test_total(order):\n    assert old_total(order) == 3\n"})),
    Form("LEFT_BEHIND/only-tests-use-it", "naming: a command calls it too", NOT_FLAGGED, branch({"shop/views.py": NEW_VIEW, "shop/services.py": MARKED.replace("  # <-", "")}, {
        "tests/test_total.py": "from shop.services import old_total\n\n\ndef test_total(order):\n    assert old_total(order) == 3\n",
        "shop/report.py": "from shop.services import old_total\n\n\ndef report(orders):\n    return sum(map(old_total, orders))\n"})),
    # closed-by-a-constant
    Form("LEFT_BEHIND/closed-by-a-constant", "binding: the flag has one value on every way", FLAGGED, branch({"shop/views.py": new_view(
        "order = Order.objects.get(pk=pk)\nlegacy_mode = False\namount = order.old\nif not legacy_mode:  # <-\n    amount = total(order)\ncharge(order, amount)\nreturn JsonResponse({\"ok\": True})",
        "from shop.models import Order\nfrom shop.services import charge, total\n")})),
    Form("LEFT_BEHIND/closed-by-a-constant", "strings: a lesson shows both ways", NOT_FLAGGED, '''def greet(name):
    logged_in = True
    if not logged_in:
        return None
    return name
''', "tutorial/examples/greet.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "binding: the call that fails after the name got another value", NOT_FLAGGED, '''def send(server, letter):
    accepted = False
    try:
        with server.open() as line:
            line.put(letter)
            accepted = True
            return "sent"
    except OSError:
        if accepted:
            return "sent, the line did not close"
        raise
''', "app/letters.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "strings: the comment in the line tells what the switch does", NOT_FLAGGED, '''def greet(name):
    logged_in = True  # False: the page of a guest
    if not logged_in:
        return None
    return name
''', "app/greet.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "strings: the comment says it is for now", NOT_FLAGGED, '''def greet(name):
    # TODO: ask the settings
    logged_in = True
    if not logged_in:
        return None
    return name
''', "app/greet.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "binding: the other value waits in a comment", NOT_FLAGGED, '''def greet(name):
    logged_in = True
    # logged_in = False
    if not logged_in:
        return None
    return name
''', "app/greet.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "strings: the comment says what to change the name to", NOT_FLAGGED, '''def pack(rows):
    # Change smaller to 0 to go back to the old tables
    smaller = 1
    if smaller:
        return sorted(rows)
    return rows
''', "app/pack.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "strings: the value is a placeholder of a template", NOT_FLAGGED, '''def clean(remove):
    license = "{{ project.license }}"
    if license == "None":
        remove("LICENSE")
''', "hooks/clean.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "naming: a name in capitals is a switch set by hand", NOT_FLAGGED, '''def fit(rows, plot):
    PLOT_ROWS = True
    if PLOT_ROWS:
        plot(rows)
    return rows
''', "app/fit.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "wrapping: only one way gives the name a value", NOT_FLAGGED, '''def run(connect, call):
    try:
        client = connect()
    except OSError:
        is_serial = True
    if is_serial:
        return call(None)
    return call(client)
''', "app/run.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "wrapping: every way that comes there gives the name the value", FLAGGED, '''def remove(room, call):
    is_gone = False
    try:
        room.delete()
        is_gone = True
    except KeyError:
        is_gone = True
    except OSError:
        call(None)
        return
    if is_gone:  # <-
        call(room)
''', "app/room.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "wrapping: the block that sets it ends or the function does", FLAGGED, '''def fit(rows, call):
    try:
        call(rows)
        is_fitted = True
    finally:
        rows.close()
    if is_fitted:  # <-
        rows.show()
''', "app/room.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "wrapping: the name gets its value above the block", FLAGGED, '''def run(rows, call):
    mode = "scan"
    for row in rows:
        if mode == "stare":  # <-
            call(row)
        elif row.is_new:
            row.show()
''', "app/run.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "naming: the other value goes to the same name in other letters", NOT_FLAGGED, '''def fit(rows, solve):
    isExact = True
    if len(rows) > 1000:
        isexact = False
    if not isExact:
        return rows[0]
    return solve(rows)
''', "app/fit.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "iteration: the loop changes the flag", NOT_FLAGGED, '''def any_paid(orders):
    paid = False
    for order in orders:
        if order.paid:
            paid = True
    if paid:
        return "paid"
    return ""
''', "app/paid.py"),
    Form("LEFT_BEHIND/closed-by-a-constant", "wrapping: a function inside changes the flag", NOT_FLAGGED, '''def run(call):
    done = False

    def finish():
        nonlocal done
        done = True
    call(finish)
    if done:
        return 1
    return 0
''', "app/run.py"),
    # filled-never-read
    Form("LEFT_BEHIND/filled-never-read", "iteration: a list that is only filled", FLAGGED, '''def show(rows):
    seen = []  # <-
    for row in rows:
        seen.append(row.pk)
        row.show()
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "arguments: the list is given to a call", NOT_FLAGGED, '''def show(rows, tell):
    seen = []
    for row in rows:
        seen.append(row.pk)
        row.show()
    tell(seen)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "wrapping: a function inside reads the counter", NOT_FLAGGED, '''def counter():
    count = 0

    def more():
        nonlocal count
        count += 1
        return count
    return more
''', "app/count.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: a dictionary of rows that the caller holds, a line changes one of them", NOT_FLAGGED, '''def show(rows):
    by_name = {row["name"]: row for row in rows}
    by_name["first"]["price"] = 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: the rows are put in one by one and changed there", NOT_FLAGGED, '''def show(rows):
    by_name = {}
    for row in rows:
        by_name[row["name"]] = row
    by_name["first"]["tags"].append("new")
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: the elements are made here, nobody else holds them", FLAGGED, '''def show(rows):
    by_name = {}  # <-
    for row in rows:
        by_name[row.name] = {"price": 0}
        by_name[row.name]["price"] = row.price
        row.show()
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: only the title is given, another key is changed", FLAGGED, '''def show(title):
    data = {"items": {}, "title": title}  # <-
    data["items"]["x"] = 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: the elements are made by a generator", FLAGGED, '''def show(rows):
    data = []  # <-
    data.extend({"n": n} for n in range(3))
    data[0]["x"] = 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: a new element has a name for one line", FLAGGED, '''def show(rows):
    data = {}  # <-
    for number, row in enumerate(rows):
        entry = {"n": number}
        data[number] = entry
        data[number]["x"] = 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: the rows of a call are added", NOT_FLAGGED, '''def show(load, others):
    rows = []
    rows.extend(load())
    rows += others
    rows[0]["price"] = 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: the row stands one level deeper", NOT_FLAGGED, '''def show(row):
    by_name = {}
    by_name["first"] = {"row": row}
    by_name["first"]["row"]["price"] = 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: a copy of the outer level keeps the inner lists", NOT_FLAGGED, '''def show(row):
    by_name = {}
    by_name["first"] = dict(row)
    by_name["first"]["tags"].append("new")
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: another name gets the element on the same line", NOT_FLAGGED, '''def show(tree, rows):
    by_name = {}
    for row in rows:
        by_name[row.name] = node = {"children": []}
        tree.append(node)
    by_name["first"]["children"].append(2)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "strings: the loop that reads the list is commented out", NOT_FLAGGED, '''def show(rows):
    seen = []
    for row in rows:
        seen.append(row.pk)
    # for pk in seen:
    #     print(pk)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "strings: the call that reads the list is commented out, on several lines", NOT_FLAGGED, '''def show(rows):
    seen = []
    for row in rows:
        seen.append(row.pk)
    # print(
    #     seen,
    # )
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "strings: words about the list that would parse as code", FLAGGED, '''def show(rows):
    # seen, rows
    # - seen
    # seen (ids)
    # TODO: seen
    # total (seen)
    seen = []  # <-
    for row in rows:
        seen.append(row.pk)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "strings: the count itself is commented out", FLAGGED, '''def show(rows):
    count = 0  # <-
    for row in rows:
        # count = count + 1
        count += 1
        row.show()
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "strings: a comment too deep for the parser", FLAGGED, '''def show(rows):
    # '''+"-" * 20000+''' seen
    seen = []  # <-
    for row in rows:
        seen.append(row.pk)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: a sorted copy, keys with one value, a slice", FLAGGED, '''def show(rows, names):
    by_name = {}  # <-
    by_name["a"] = sorted(names)
    by_name["a"].append("x")
    by_name["b"] = dict.fromkeys(names, 0)
    by_name["b"]["x"] = 1
    by_name["c"] = rows[:]
    by_name["c"].append(1)
    by_name["total"] = sum(rows)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: a new element is filled before it is put in", FLAGGED, '''def show(rows):
    by_name = {}  # <-
    for row in rows:
        entry: dict = {}
        if row.open:
            entry = {"open": True}
        entry["n"] = row.n
        by_name[row.name] = entry
        by_name[row.name]["x"] = 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: a new element holds the row it was filled with", NOT_FLAGGED, '''def show(rows):
    by_name = {}
    for row in rows:
        entry = {}
        entry["row"] = row
        by_name[row.name] = entry
        by_name[row.name]["row"]["price"] = 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "receiver: the new element goes into another list too", NOT_FLAGGED, '''def show(rows, shown):
    by_name = {}
    for row in rows:
        entry = {"n": row.n}
        shown.append(entry)
        by_name[row.name] = entry
        by_name[row.name]["x"] = 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "strings: only lines that fill it are commented out, and the description has it", FLAGGED, '''def show(rows):
    """Rows.

    # return seen
    """
    seen = []  # <-
    for row in rows:
        # seen.append(len(seen))
        # seen += extra(seen)
        seen.append(row.pk)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "binop: a very long sum is added", FLAGGED, '''def show(rows):
    text = ""  # <-
    text += ''' + " + ".join(['"a"'] * 1500) + '''
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: the list keeps its objects alive", NOT_FLAGGED, '''def show(rows):
    keep_alive = []
    for row in rows:
        buffer = row.buffer()
        keep_alive.append(buffer)
        row.start(buffer.address)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: the list keeps its objects alive, made by a call", NOT_FLAGGED, '''def show(rows):
    keep_alive = list()
    for row in rows:
        buffer = row.buffer()
        keep_alive.append(buffer)
        row.start(buffer.address)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "errors: remove() answers whether the name was there", NOT_FLAGGED, '''def show(rows, names):
    left = set(names)
    for row in rows:
        try:
            left.remove(row.name)
        except KeyError:
            return row
    return None
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "errors: the else of the try is the answer", NOT_FLAGGED, '''def show(rows, names):
    left = set(names)
    for row in rows:
        try:
            left.remove(row.name)
        except KeyError:
            pass
        else:
            continue
        return row
    return None
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "errors: a name that is not there is all the same", FLAGGED, '''def show(rows, names):
    left = set(names)  # <-
    for row in rows:
        try:
            left.remove(row.name)
        except KeyError:
            pass
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "errors: another error is caught", FLAGGED, '''def show(rows, names):
    left = set(names)  # <-
    for row in rows:
        try:
            left.remove(row.name)
        except OSError:
            return row
    return None
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "frames: the clock runs while the list is sorted", NOT_FLAGGED, '''import time


def show(rows):
    ordered = [row.pk for row in rows]
    start = time.perf_counter()
    ordered.sort()
    return time.perf_counter() - start
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "frames: a list is sorted and forgotten", FLAGGED, '''import time


def show(rows):
    ordered = [row.pk for row in rows]  # <-
    ordered.sort()
    return time.perf_counter()
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a comment says that the list holds the objects", NOT_FLAGGED, '''def show(rows, signal):
    # the signal holds its receivers weakly, so keep a reference to each of them
    receivers = []
    for row in rows:
        receivers.append(row.show)
        signal.connect(row.show)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a comment about bad lines", FLAGGED, '''def show(rows, signal):
    # skip garbage lines
    receivers = []  # <-
    for row in rows:
        receivers.append(row.show)
        signal.connect(row.show)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a comment about what a report needs", FLAGGED, '''def show(rows, signal):
    # keep references to the orders for the report below
    receivers = []  # <-
    for row in rows:
        receivers.append(row.show)
        signal.connect(row.show)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a comment about orders that are collected", FLAGGED, '''def show(rows, signal):
    # keep a reference to each order collected from the shop
    receivers = []  # <-
    for row in rows:
        receivers.append(row.show)
        signal.connect(row.show)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a comment about objects that stay alive", NOT_FLAGGED, '''def show(rows, signal):
    # keeps every socket object alive until the end
    receivers = []
    for row in rows:
        receivers.append(row.show)
        signal.connect(row.show)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a comment about a server that runs on", FLAGGED, '''def show(rows, signal):
    # keep the server alive while the jobs run
    receivers = []  # <-
    for row in rows:
        receivers.append(row.show)
        signal.connect(row.show)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a comment about the garbage collector", NOT_FLAGGED, '''def show(rows, signal):
    # otherwise the callbacks are garbage collected
    receivers = []
    for row in rows:
        receivers.append(row.show)
        signal.connect(row.show)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "wrapping: remove() beside another call in a try for every error", FLAGGED, '''def show(rows, names):
    left = set(names)  # <-
    for row in rows:
        try:
            left.remove(row.name)
            row.save()
        except Exception:
            print("not saved")
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a comment about keeping something else", FLAGGED, '''def show(rows, signal):
    # keep the order of the rows
    receivers = []  # <-
    for row in rows:
        receivers.append(row.show)
        signal.connect(row.show)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: settings of keepalive nobody passes on", FLAGGED, '''def show(host, idle):
    keepalive = {}  # <-
    keepalive["idle"] = idle
    return connect(host)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a list of hosts that are kept alive", FLAGGED, '''def show(rows):
    keep_alive_hosts = []  # <-
    for row in rows:
        keep_alive_hosts.append(row.host)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "naming: a counter of connections that are kept alive", FLAGGED, '''def show(rows):
    keep_alive = 0  # <-
    for row in rows:
        keep_alive += 1
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "strings: the line that reads the list is commented out", NOT_FLAGGED, '''def show(rows):
    seen = []
    for row in rows:
        seen.append(row.pk)
        row.show()
    # print("seen:", seen)
''', "app/show.py"),
    Form("LEFT_BEHIND/filled-never-read", "strings: a comment speaks of the list, another one fills it", FLAGGED, '''def show(rows):
    # seen
    seen = []  # <-
    for row in rows:
        # seen.append(row)
        seen.append(row.pk)
        # the seen rows (placed == seen) are shown
        row.show()
''', "app/show.py"),
]

AXES = {
    "LEFT_BEHIND/lost-its-last-use": {
        "arguments": "n/a: a parameter without a caller is OPTION_NEVER_PASSED",
        "iteration": "n/a: a call in a loop is a use like any other",
        "async": "n/a: an awaited call is a use like any other",
        "py2": "n/a: a file that does not parse keeps every name it holds alive", "js": "n/a: Python definitions only, a name in a script keeps them alive"},
    "LEFT_BEHIND/only-tests-use-it": {
        "receiver": "n/a: the forms are those of lost-its-last-use", "arguments": "n/a: the forms are those of lost-its-last-use",
        "iteration": "n/a: the forms are those of lost-its-last-use", "binding": "n/a: the forms are those of lost-its-last-use",
        "strings": "n/a: the forms are those of lost-its-last-use", "wrapping": "n/a: the forms are those of lost-its-last-use",
        "async": "n/a: an awaited call is a use like any other",
        "py2": "n/a: a file that does not parse keeps every name it holds alive", "js": "n/a: Python definitions only"},
    "LEFT_BEHIND/closed-by-a-constant": {
        "naming": "n/a: the values of the name decide, not its text", "receiver": "n/a: only names of the function are read, no attributes",
        "arguments": "n/a: a parameter has the values of the callers: ALREADY_CHECKED/decided-by-the-callers",
        "strings": "n/a: nothing is read from a text", "async": "n/a: an await does not change a name of the function",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "LEFT_BEHIND/filled-never-read": {
        "naming": "n/a: the uses of the name decide, not its text", "receiver": "n/a: only names of the function are read, no attributes",
        "binding": "n/a: a second name for the list is a read", "async": "n/a: an await does not change a name of the function",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
}
