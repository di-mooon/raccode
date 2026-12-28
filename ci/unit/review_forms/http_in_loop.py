"""Forms of the HTTP_IN_LOOP sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/sync.py",)

FORMS = [
    Form("HTTP_IN_LOOP/request-per-item", "iteration: requests.post to one URL for every row", FLAGGED, '''
import requests
from app.models import Order


def push_orders():
    for order in Order.objects.all():
        requests.post("https://erp.example/orders", json={"id": order.pk}, timeout=10)  # <-
'''),
    Form("HTTP_IN_LOOP/request-per-item", "naming: httpx.get with the item in the query", FLAGGED, '''
import httpx


def prices(items):
    result = {}
    for item in items:
        result[item] = httpx.get("https://api.example/price", params={"sku": item}, timeout=5)  # <-
    return result
'''),
    Form("HTTP_IN_LOOP/request-per-item", "iteration: the one host an if == picks", NOT_FLAGGED, '''
import requests


def shutdown(machine, hosts):
    for host in hosts:
        if machine.name == host["name"]:
            requests.post("https://fog/execute", json={"host": host["id"]}, timeout=10)  # <-
'''),
    Form("HTTP_IN_LOOP/request-per-item", "iteration: an if on a constant filters many items", FLAGGED, '''
import requests


def push(orders):
    for order in orders:
        if order.status == "new":
            requests.post("https://erp/orders", json={"id": order.id}, timeout=10)  # <-
'''),
    Form("HTTP_IN_LOOP/request-per-item", "binding: the host comes from a value of the item two steps away", NOT_FLAGGED, '''
import requests


def ping_all(credentials, load):
    for credential in credentials:
        inputs = load(credential.inputs)
        host = inputs["host"]
        url = f"{host}/api/v2/ping/"
        requests.get(url, timeout=3)  # <-
'''),
    Form("HTTP_IN_LOOP/request-per-item", "strings: the host of the URL comes from the loop (f-string)", NOT_FLAGGED, '''
import requests


def ping_all(controllers):
    for host in controllers:
        requests.get(f"{host}/api/v2/ping/", timeout=3)  # <-
'''),
    Form("HTTP_IN_LOOP/request-per-item", "binding: the URL is built in the loop from the node address ('http://%s')", NOT_FLAGGED, '''
import requests


def propagate(nodes, payload):
    for node in nodes:
        url = "http://%s:8000/apiv2/sync/" % node.ip
        requests.post(url, json=payload, timeout=10)  # <-
'''),
    Form("HTTP_IN_LOOP/request-per-item", "receiver: a loop over a constant list of the module", NOT_FLAGGED, '''
import requests

RULES_TO_CREATE = [{"name": "a"}, {"name": "b"}]


def create_demo_rules(base):
    for rule in RULES_TO_CREATE:
        requests.post(base + "/rules", json=rule, timeout=10)  # <-
'''),
    Form("HTTP_IN_LOOP/request-per-item", "wrapping: a benchmark script", NOT_FLAGGED, '''
import requests


def reset(passes, base):
    for name in passes:
        requests.post(base + "/reset", json={"pass": name}, timeout=10)  # <-
''', "scripts/benchmark.py"),
    Form("HTTP_IN_LOOP/request-per-item", "iteration: the first ten items only", NOT_FLAGGED, '''
import requests


def upload(request, base):
    names = request.POST.getlist("files")[:10]
    for name in names:
        requests.post(base + "/upload", json={"name": name}, timeout=10)
'''),
    Form("HTTP_IN_LOOP/request-per-item", "iteration: the variants are tried until one answers", NOT_FLAGGED, '''
import requests


def find_place(variants):
    for text in variants:
        found = requests.get("https://places.example.com/search", params={"q": text}, timeout=5)
        if found.ok:
            return found.json()
    return None
''', "places/search.py"),
    Form("HTTP_IN_LOOP/request-per-item", "iteration: a failure ends a loop over all items", FLAGGED, '''
import requests


def send_all(orders):
    for order in orders:
        answer = requests.post("https://api.example.com/orders", json={"id": order.id}, timeout=5)  # <-
        if answer.status_code != 200:
            break
''', "places/send.py"),
]

AXES = {
    "HTTP_IN_LOOP/request-per-item": {
        "arguments": "n/a: json/params/data arguments do not change the form; the URL is the strings axis",
        "async": "n/a: awaited httpx calls of an AsyncClient go through the same chain (client name not resolved)",
        "py2": "n/a: the visitor parses Python 3 only",
        "js": "n/a: fetch in a JS loop is not checked",
    },
}
