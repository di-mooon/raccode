"""Forms of the SWALLOWED_ERROR sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/views.py",)

FORMS = [
    Form("SWALLOWED_ERROR/suppress-broad", "naming: contextlib.suppress(Exception) around a database read", FLAGGED, '''
from contextlib import suppress


def report(db, task_id, render):
    task = None
    with suppress(Exception):  # <-
        task = db.view_task(task_id)
    if task is None:
        return render("The analysis does not exist.")
    return render(task)
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "receiver: suppress(Exception) around an attribute the code keeps", FLAGGED, '''
from contextlib import suppress


def authenticate(request, backend):
    with suppress(Exception):  # <-
        result = backend().authenticate(request)
        if result:
            request.user, request.auth = result
    return request.user
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "arguments: suppress(KeyError) of the expected error", NOT_FLAGGED, '''
from contextlib import suppress


def drop(cache, key):
    value = None
    with suppress(KeyError):  # <-
        value = cache.pop(key)
    return value
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "binding: a default set before and tested after", NOT_FLAGGED, '''
from contextlib import suppress


def worker_ip(task, lookup):
    ip = None
    with suppress(Exception):  # <-
        ip = lookup(task.id)
    if ip:
        return ip
    return "127.0.0.1"
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "receiver: an optional key of a parameter dict is filled", NOT_FLAGGED, '''
from contextlib import suppress


def enrich(file_info, parse_exif, path):
    with suppress(Exception):  # <-
        file_info["msi"] = parse_exif(path)
    return file_info
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "wrapping: a return in the block, another attempt after it", NOT_FLAGGED, '''
from contextlib import suppress


def encode(obj):
    with suppress(Exception):  # <-
        return dict(obj)
    return str(obj)
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "strings: a comment says why going on is right", NOT_FLAGGED, '''
from contextlib import suppress


def preview(info, parse, path):
    # best effort: the parsers of untrusted samples may fail
    with suppress(Exception):  # <-
        info["msi"] = parse(path)
    return info
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "iteration: inside a loop over items", NOT_FLAGGED, '''
from contextlib import suppress


def sizes(paths, stat):
    result = []
    for path in paths:
        with suppress(Exception):  # <-
            result.append(stat(path))
    return result
'''),
    Form("SWALLOWED_ERROR/log-and-continue", "binding: the result of the try is used after the logged failure", FLAGGED, '''
import logging

logger = logging.getLogger(__name__)


def finish_payment(order, charge):
    try:
        receipt = charge(order)
    except Exception:  # <-
        logger.exception("charge failed")
    order.receipt = receipt
    return order
'''),
    Form("SWALLOWED_ERROR/log-and-continue", "binding: the names are read only in the other branch of the if",
         NOT_FLAGGED, '''
import logging

log = logging.getLogger(__name__)


def log_event(client, kind, user_id, save):
    source = "Slack message"
    if kind == "incident":
        try:
            bot = client.user_info(user_id)
            source = "Slack message from " + bot["name"]
        except Exception as error:  # <-
            log.error("bot info failed: %s", error)
        save(source=source)
    elif kind == "case":
        try:
            bot = client.user_info(user_id)
            source = "Slack message from " + bot["name"]
        except Exception as error:
            log.error("bot info failed: %s", error)
        save(source=source)
''', "app/events_a.py"),
    Form("SWALLOWED_ERROR/log-and-continue", "wrapping: the names are read only in another case of a match",
         NOT_FLAGGED, '''
import logging

log = logging.getLogger(__name__)


def log_event(client, kind, user_id, save):
    match kind:
        case "incident":
            try:
                bot = client.user_info(user_id)
            except Exception as error:  # <-
                log.error("bot info failed: %s", error)
                return
        case _:
            bot = {"name": "unknown"}
            save(source=bot["name"])
''', "app/events_c.py"),
    Form("SWALLOWED_ERROR/log-and-continue", "binding: the try result is read later in the same branch", FLAGGED, '''
import logging

log = logging.getLogger(__name__)


def log_event(client, kind, user_id, save):
    if kind == "incident":
        try:
            bot = client.user_info(user_id)
        except Exception as error:  # <-
            log.error("bot info failed: %s", error)
        save(source=bot["name"])
    else:
        save(source="unknown")
''', "app/events_b.py"),
    Form("SWALLOWED_ERROR/log-and-continue", "strings: the log says it falls back", NOT_FLAGGED, '''
import logging

logger = logging.getLogger(__name__)


def upload(send_cert, send_oidc, data):
    try:
        result = send_cert(data)
    except Exception as error:  # <-
        logger.warning("certificate upload failed: %s, falling back to OIDC", error)
    result = send_oidc(data)
    return result
'''),
    Form("SWALLOWED_ERROR/log-and-continue", "receiver: the handler tells the user (respond)", NOT_FLAGGED, '''
import logging

log = logging.getLogger(__name__)


def remind(save, respond, delay):
    try:
        reminder = save(delay)
    except Exception as error:  # <-
        log.exception(error)
        respond(text="Something went wrong, try again")
    return reminder
'''),
    Form("SWALLOWED_ERROR/log-and-continue", "strings: a comment at the end of the handler body", NOT_FLAGGED, '''
import logging

logger = logging.getLogger(__name__)


def process(check, run, item):
    skip = None
    try:
        skip = check(item)
    except Exception as error:  # <-
        logger.warning("duplicate check failed: %s", error)
        # Continue with normal processing if the check fails
    return run(item, skip)
'''),
    Form("SWALLOWED_ERROR/log-and-continue", "wrapping: the handler re-raises", NOT_FLAGGED, '''
import logging

logger = logging.getLogger(__name__)


def post(request, charge, Response):
    try:
        result = charge(request.data)
    except Exception:  # <-
        logger.exception("charge failed")
        raise
    return Response({"result": result}, status=201)
'''),
    Form("SWALLOWED_ERROR/log-and-continue", "strings: a comment in the handler documents the choice", NOT_FLAGGED, '''
import logging

logger = logging.getLogger(__name__)


def post(request, check, Response):
    result = None
    try:
        result = check(request.data)
    except Exception:  # <-
        # the duplicate check is optional: go on with normal processing
        logger.warning("check failed")
    return Response({"result": result}, status=201)
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "flow: an attempt that returns, another attempt after the block", NOT_FLAGGED, '''
from contextlib import suppress


def host_of(lines, parse_url):
    with suppress(Exception):  # <-
        url = parse_url(lines[0].split()[1])
        if url:
            return url.host
    for line in lines[1:]:
        if line.startswith("host:"):
            return line[5:].strip()
    return None
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "flow: the block is the last one of an if, return False after the if", NOT_FLAGGED, '''
from contextlib import suppress


def is_encrypted(path, opener, has_library):
    if has_library:
        with suppress(Exception):  # <-
            with open(path, "rb") as file:
                return bool(opener(file).is_encrypted())
    return False
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "flow: a yes/no function falls to None after the block", NOT_FLAGGED, '''
from contextlib import suppress


def is_private(address, to_number, networks):
    with suppress(Exception):  # <-
        number = to_number(address)
        for low, high in networks:
            if low <= number <= high:
                return True
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "flow: the input goes back unchanged after the block", NOT_FLAGGED, '''
from contextlib import suppress


def decode(match):
    with suppress(Exception):  # <-
        return chr(int(match.group(1)) - int(match.group(2)))
    return match.group()
'''),
    Form("SWALLOWED_ERROR/suppress-broad", "flow: return {} after a block that returns data", FLAGGED, '''
from contextlib import suppress


class Processor:
    def network_map(self):
        with suppress(Exception):  # <-
            raw = self.results.get("behavior", {}).get("network_map") or {}
            if not raw:
                return {}
            return {item["host"]: item["info"] for item in raw["hosts"]}
        return {}
'''),
    Form("SWALLOWED_ERROR/log-and-continue", "flow: the handler prints and exits the program", NOT_FLAGGED, '''
import sys


def decrypt(value, keyring, decrypt_with):
    try:
        text = decrypt_with(keyring, value)
    except Exception as error:  # <-
        print(f"Error decrypting value: {error}")
        sys.exit(1)
    print(text)
''', "scripts/decrypt.py"),
    Form("SWALLOWED_ERROR/log-and-continue", "flow: the default is the first line of the try", NOT_FLAGGED, '''
import logging

logger = logging.getLogger(__name__)


def extract_text(data, load):
    try:
        pages = []
        pages = [page.content for page in load(data)]
    except Exception as error:  # <-
        logger.warning("Unable to extract text: %s", error, exc_info=True)
    return pages
''', "app/views.py"),
    Form("SWALLOWED_ERROR/log-and-continue", "flow: a flag of the try chooses the fallback after it", NOT_FLAGGED, '''
import logging

log = logging.getLogger(__name__)


def file_info(sample, find_cached):
    cached = False
    try:
        info = find_cached(sample.sha256)
        cached = True
    except Exception as error:  # <-
        log.exception(error)
    if not cached:
        info = sample.get_all()
    return info["type"]
''', "app/views.py"),
    Form("SWALLOWED_ERROR/log-and-continue", "flow: the try result is read after without a default", FLAGGED, '''
def check(cluster, service, spec):
    try:
        status = service.check(spec, cluster)
    except Exception as error:  # <-
        print("Runtime error during resource check: %s" % error)
    if status is None:
        return False
    return status.ok
''', "app/views.py"),
    # validity-not-read
    Form("SWALLOWED_ERROR/validity-not-read", "binding: a formset, the rows with an error are passed over", FLAGGED, "from shop.forms import LineFormSet\nfrom shop.models import Line\n\n\ndef save_order(request, order):\n    lines = LineFormSet(request.POST)\n    lines.is_valid()  # <-\n    for form in lines:\n        if form.cleaned_data.get('product'):\n            Line.objects.create(order=order, **form.cleaned_data)\n    return order\n", "shop/views.py"),
    Form("SWALLOWED_ERROR/validity-not-read", "iteration: over the forms of the formset", FLAGGED, "from shop.forms import LineFormSet\nfrom shop.models import Line\n\n\ndef save_order(request, order):\n    lines = LineFormSet(request.POST)\n    lines.is_valid()  # <-\n    for form in lines.forms:\n        if form.cleaned_data.get('product'):\n            Line.objects.create(order=order, **form.cleaned_data)\n    return order\n", "shop/views.py"),
    Form("SWALLOWED_ERROR/validity-not-read", "binding: the answer is read", NOT_FLAGGED, "from shop.forms import LineFormSet\nfrom shop.models import Line\n\n\ndef save_order(request, order):\n    lines = LineFormSet(request.POST)\n    if not lines.is_valid():\n        return None\n    for form in lines:\n        if form.cleaned_data.get('product'):\n            Line.objects.create(order=order, **form.cleaned_data)\n    return order\n", "shop/views.py"),
    Form("SWALLOWED_ERROR/validity-not-read", "wrapping: the errors are read below", NOT_FLAGGED, "from shop.forms import LineFormSet\nfrom shop.models import Line\n\n\ndef save_order(request, order):\n    lines = LineFormSet(request.POST)\n    lines.is_valid()\n    if any(lines.errors):\n        return None\n    for form in lines:\n        if form.cleaned_data.get('product'):\n            Line.objects.create(order=order, **form.cleaned_data)\n    return order\n", "shop/views.py"),
    Form("SWALLOWED_ERROR/validity-not-read", "wrapping: each row is asked for its errors", NOT_FLAGGED, "from django.shortcuts import render\n\nfrom shop.forms import LineFormSet\nfrom shop.models import Line\n\n\ndef save_order(request, order):\n    lines = LineFormSet(request.POST)\n    lines.is_valid()\n    for form in lines:\n        if form.errors:\n            raise ValueError(form.errors)\n        if form.cleaned_data.get('product'):\n            Line.objects.create(order=order, **form.cleaned_data)\n    return order\n", "shop/views.py"),
    Form("SWALLOWED_ERROR/validity-not-read", "wrapping: each row is asked again, the answer is read", NOT_FLAGGED, "from django.shortcuts import render\n\nfrom shop.forms import LineFormSet\nfrom shop.models import Line\n\n\ndef save_order(request, order):\n    lines = LineFormSet(request.POST)\n    lines.is_valid()\n    for form in lines:\n        if not form.is_valid():\n            continue\n        if form.cleaned_data.get('product'):\n            Line.objects.create(order=order, **form.cleaned_data)\n    return order\n", "shop/views.py"),
    Form("SWALLOWED_ERROR/validity-not-read", "wrapping: the formset goes to the page, which shows the errors", NOT_FLAGGED, "from django.shortcuts import render\n\nfrom shop.forms import LineFormSet\nfrom shop.models import Line\n\n\ndef save_order(request, order):\n    lines = LineFormSet(request.POST)\n    lines.is_valid()\n    for form in lines:\n        if form.cleaned_data.get('product'):\n            Line.objects.create(order=order, **form.cleaned_data)\n    return render(request, 'order.html', {'lines': lines})\n", "shop/views.py"),
    Form("SWALLOWED_ERROR/validity-not-read", "wrapping: the errors are counted", NOT_FLAGGED, "from django.shortcuts import render\n\nfrom shop.forms import LineFormSet\nfrom shop.models import Line\n\n\ndef save_order(request, order):\n    lines = LineFormSet(request.POST)\n    lines.is_valid()\n    for form in lines:\n        if form.cleaned_data.get('product'):\n            Line.objects.create(order=order, **form.cleaned_data)\n    return lines.total_error_count()\n", "shop/views.py"),
    Form("SWALLOWED_ERROR/validity-not-read", "receiver: one form", NOT_FLAGGED, "from shop.forms import LineFormSet\nfrom shop.models import Line\n\n\ndef save_order(request, order):\n    lines = LineFormSet(request.POST)\n    lines.is_valid()\n    Line.objects.create(order=order, title=lines.cleaned_data['title'])\n    return order\n", "shop/views.py"),
]

ROW_AXES = {
    "naming": "n/a: the types of the rows decide, not names",
    "receiver": "n/a: the row is known by its model",
    "iteration": "n/a: a loop is the same form",
    "strings": "n/a: no text decides the form",
    "wrapping": "n/a: a decorator does not change the answer",
    "async": "n/a: the async ORM has the same calls with an a in front",
    "py2": "n/a: the project model reads Python 3 only",
    "js": "n/a: Python only",
}
FILE_AXES = {
    "receiver": "n/a: the file is told by its path, whoever holds it", "iteration": "n/a: a loop over what was read is a question before the write (arguments)", "wrapping": "n/a: a decorator that changes the answer is not followed",
    "async": "n/a: aiofiles has no parser of its own, the text goes to json.loads() as in the plain form", "py2": "n/a: the project model reads Python 3 code only", "js": "n/a: Python only"}
AXES = {
    "SWALLOWED_ERROR/unread-file-emptied": FILE_AXES,
    "SWALLOWED_ERROR/validity-not-read": {
        "naming": "n/a: is_valid() and cleaned_data are names of Django",
        "arguments": "n/a: is_valid() takes no arguments",
        "strings": "n/a: no text is read",
        "async": "n/a: is_valid() has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "SWALLOWED_ERROR/failed-write-hidden": ROW_AXES,
    "SWALLOWED_ERROR/gathered-errors-dropped": ROW_AXES,
    "SWALLOWED_ERROR/suppress-broad": {
        "async": "n/a: async with suppress is not a form of contextlib.suppress",
        "wrapping": "n/a: a decorator does not change the with block",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "SWALLOWED_ERROR/log-and-continue": {
        "naming": "n/a: logger, logging, log and print-like calls are one helper (is_logging_call)",
        "receiver": "n/a: the logger receiver is not resolved",
        "arguments": "n/a: the log arguments do not change the form",
        "iteration": "n/a: inside a loop over items the handler is skipped (one item fails, the rest go on)",
        "binding": "n/a: the try results used after it are the form",
        "async": "n/a: an async view is the same handler form",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}

WRITE_FILES = {
    "manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'proj.settings')\n", "proj/__init__.py": "", "shop/__init__.py": "",
    "proj/settings.py": "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\n",
    "proj/urls.py": "from django.urls import path\nfrom shop import views\n\nurlpatterns = [path('add/', views.go)]\n",
    "shop/models.py": "from django.db import models\n\n\nclass Note(models.Model):\n    text = models.TextField()\n\n\nclass Visit(models.Model):\n    text = models.TextField()\n",
}


def written(*lines):
    return {**WRITE_FILES, "shop/views.py": "import logging\nfrom django.contrib import messages\nfrom django.shortcuts import redirect\nfrom shop.models import Note, Visit\n\nlogger = logging.getLogger(__name__)\n\n\n"
            "def go(request):\n" + "".join("    " + line + "\n" for line in lines)}


WRITE_IT = ("try:", "    Note.objects.create(text=request.POST['text'])")
FORMS += [
    Form("SWALLOWED_ERROR/failed-write-hidden", "arguments: only the log knows", FLAGGED, written(*WRITE_IT, "except Exception as error:  # <-", "    logger.error(error)", "return redirect('/')")),
    Form("SWALLOWED_ERROR/failed-write-hidden", "arguments: a bare except and pass", FLAGGED, written(*WRITE_IT, "except:  # <-", "    pass", "return redirect('/')")),
    Form("SWALLOWED_ERROR/failed-write-hidden", "arguments: the visitor is told", NOT_FLAGGED, written(*WRITE_IT, "except Exception as error:  # <-", "    messages.error(request, 'Not saved')", "return redirect('/')")),
    Form("SWALLOWED_ERROR/failed-write-hidden", "arguments: success returns in else", NOT_FLAGGED, written(
        *WRITE_IT, "except Exception as error:  # <-", "    logger.error(error)", "else:", "    return redirect('/')", "return redirect('/failed/')")),
    Form("SWALLOWED_ERROR/failed-write-hidden", "arguments: status is no statistics", FLAGGED, written(
        "try:", "    Note.objects.filter(pk=1).update(text='status')", "except Exception as error:  # <-", "    logger.error(error)", "return redirect('/')")),
    Form("SWALLOWED_ERROR/failed-write-hidden", "arguments: another answer", NOT_FLAGGED, written(*WRITE_IT, "except Exception as error:  # <-", "    logger.error(error)", "    return redirect('/failed/')", "return redirect('/')")),
    Form("SWALLOWED_ERROR/failed-write-hidden", "arguments: the main row is written before", NOT_FLAGGED, written(
        "Note.objects.create(text='main')", *WRITE_IT, "except Exception as error:  # <-", "    logger.error(error)", "return redirect('/')")),
    Form("SWALLOWED_ERROR/failed-write-hidden", "arguments: a count of visits is side work", NOT_FLAGGED, written(
        "try:", "    Visit.objects.create(text='x')", "except Exception as error:  # <-", "    logger.error(error)", "return redirect('/')")),
    Form("SWALLOWED_ERROR/failed-write-hidden", "arguments: only a unique clash is expected", NOT_FLAGGED, written(*WRITE_IT, "except IntegrityError:  # <-", "    pass", "return redirect('/')")),
    Form("SWALLOWED_ERROR/failed-write-hidden", "binding: a flag set in the try is read after it", NOT_FLAGGED, written(
        "done = False", *WRITE_IT, "    done = True", "except Exception as error:  # <-", "    logger.error(error)", "return redirect('/' if done else '/failed/')")),
]

GATHER_HEAD = "import asyncio\n\n\nasync def send(session, hook):\n    await session.post(hook, json={})\n\n\nasync def careful(session, hook):\n    try:\n        await session.post(hook, json={})\n    except Exception as error:\n        print(error)\n\n\n"
FORMS += [
    Form("SWALLOWED_ERROR/gathered-errors-dropped", "arguments: a comprehension", FLAGGED, GATHER_HEAD
         + "async def all_of(session, hooks):\n    await asyncio.gather(*(send(session, hook) for hook in hooks), return_exceptions=True)  # <-\n"),
    Form("SWALLOWED_ERROR/gathered-errors-dropped", "binding: a list of tasks", FLAGGED, GATHER_HEAD
         + "async def all_of(session, hooks):\n    tasks = [asyncio.create_task(send(session, hook)) for hook in hooks]\n    await asyncio.gather(*tasks, return_exceptions=True)  # <-\n"),
    Form("SWALLOWED_ERROR/gathered-errors-dropped", "iteration: a list filled in a loop", FLAGGED, GATHER_HEAD
         + "async def all_of(session, hooks):\n    tasks = []\n    for hook in hooks:\n        tasks.append(send(session, hook))\n    await asyncio.gather(*tasks, return_exceptions=True)  # <-\n"),
    Form("SWALLOWED_ERROR/gathered-errors-dropped", "arguments: the coroutine keeps its errors itself", NOT_FLAGGED, GATHER_HEAD
         + "async def all_of(session, hooks):\n    await asyncio.gather(*(careful(session, hook) for hook in hooks), return_exceptions=True)  # <-\n"),
    Form("SWALLOWED_ERROR/gathered-errors-dropped", "binding: the answers are taken", NOT_FLAGGED, GATHER_HEAD
         + "async def all_of(session, hooks):\n    return await asyncio.gather(*(send(session, hook) for hook in hooks), return_exceptions=True)  # <-\n"),
    Form("SWALLOWED_ERROR/gathered-errors-dropped", "binding: the tasks are asked later", NOT_FLAGGED, GATHER_HEAD
         + "async def all_of(session, hooks):\n    tasks = [asyncio.create_task(send(session, hook)) for hook in hooks]\n    await asyncio.gather(*tasks, return_exceptions=True)  # <-\n    return [task.exception() for task in tasks]\n"),
    Form("SWALLOWED_ERROR/gathered-errors-dropped", "arguments: the tasks are stopped here", NOT_FLAGGED, GATHER_HEAD
         + "async def all_of(session, hooks):\n    tasks = [asyncio.create_task(send(session, hook)) for hook in hooks]\n    for task in tasks:\n        task.cancel()\n    await asyncio.gather(*tasks, return_exceptions=True)  # <-\n"),
    Form("SWALLOWED_ERROR/gathered-errors-dropped", "arguments: the first error is raised", NOT_FLAGGED, GATHER_HEAD
         + "async def all_of(session, hooks):\n    await asyncio.gather(*(send(session, hook) for hook in hooks))  # <-\n"),
]


def stored(load="    except Exception:\n        return {}  # <-\n", change="    users[name] = role\n", before="", save='    with open(USERS_FILE, "w") as file:\n        json.dump(users, file)\n', more="", name="load_users", head='USERS_FILE = "users.json"\n'):
    """A file of accounts: read, one of them changed, written back."""
    return {"app/__init__.py": "", "app/users.py": "import json\nimport os\n\n" + head + "\n\ndef " + name + "():\n    try:\n        with open(USERS_FILE) as file:\n            return json.load(file)\n" + load
            + "\n\ndef save_users(users):\n" + save + "\n\ndef set_role(name, role):\n    users = " + name + "()\n" + before + change + "    save_users(users)\n",
            "app/main.py": "from app.users import set_role\n\n\ndef main(name, role):\n    set_role(name, role)\n", **({"tests/test_users.py": more} if more else {})}


INLINE = ("import json\nfrom pathlib import Path\n\n\ndef main(name, role):\n    path = Path.home() / 'accounts.json'\n    accounts = {}\n    try:\n        accounts = json.loads(path.read_text())\n    except (OSError, ValueError):  # <-\n        pass\n"
          "    accounts[name] = role\n    path.write_text(json.dumps(accounts))\n")
FORMS += [
    Form("SWALLOWED_ERROR/unread-file-emptied", "binding: load() gives {}, set_role() writes all of it", FLAGGED, stored(), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "binding: the empty value is set before the try", FLAGGED, INLINE, "app/main.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "binding: the empty value is set in the handler and returned", FLAGGED, stored("    except (OSError, ValueError):\n        found = {}  # <-\n    return found\n"), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "naming: a helper writes a new file and puts it in the place of the old one", FLAGGED, stored(save='    write_whole(USERS_FILE, json.dumps(users))\n\n\ndef write_whole(path, text):\n    with open(path + ".tmp", "w") as file:\n        file.write(text)\n    os.replace(path + ".tmp", path)\n'), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "arguments: a question that an empty value answers with yes", FLAGGED, stored(before="    if name in users:\n        return\n"), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "arguments: only a missing file is empty", NOT_FLAGGED, stored("    except FileNotFoundError:\n        return {}  # <-\n"), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "arguments: the broken file is kept", NOT_FLAGGED, stored('    except ValueError:\n        os.rename(USERS_FILE, USERS_FILE + ".bak")\n        return {}  # <-\n'), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "arguments: an empty value never comes to the write", NOT_FLAGGED, stored(before="    if name not in users:\n        return\n"), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "arguments: another file is written", NOT_FLAGGED, stored(save='    with open("export.json", "w") as file:\n        json.dump(users, file)\n'), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "arguments: the write sets the only key of the file", NOT_FLAGGED, stored(change='    users["admin"] = role\n'), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "strings: one key of a file under the home folder", FLAGGED, stored(change='    users["admin"] = role\n', head='USERS_FILE = os.path.expanduser("~/accounts.json")\n'), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "strings: one key of a file in a hidden folder", FLAGGED, stored(change='    users["admin"] = role\n', head='USERS_FILE = os.path.join(os.getcwd(), ".editor", "accounts.json")\n'), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "strings: one key of a hidden file of settings", FLAGGED, stored(change='    users["admin"] = role\n', head='USERS_FILE = ".accounts.json"\n'), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "strings: a cache is made again", NOT_FLAGGED, stored(head='USERS_FILE = "cache.json"\n'), "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "strings: the docstring says that a damaged file counts as empty", NOT_FLAGGED, {**stored(), "app/users.py": stored()["app/users.py"].replace("load_users():\n", 'load_users():\n    """A corrupt file counts as empty."""\n')}, "app/users.py"),
    Form("SWALLOWED_ERROR/unread-file-emptied", "strings: a test decides what a broken file is", NOT_FLAGGED, stored(more='from app import users\n\n\ndef test_broken_file(tmp_path):\n    (tmp_path / "users.json").write_text("not json")\n    users.set_role("ann", "admin")\n'), "app/users.py"),
]
