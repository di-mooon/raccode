"""Forms of the STALE_SAVE sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)

FORMS = [
    Form("STALE_SAVE/save-after-slow-call", "binding: x = Model.objects.get(); requests.post(); x.save()", FLAGGED, '''
import requests
from app.models import Webhook


def send(webhook_id, payload):
    webhook = Webhook.objects.get(pk=webhook_id)
    response = requests.post(webhook.url, json=payload, timeout=30)
    webhook.last_status = response.status_code
    webhook.save()  # <-
'''),
    Form("STALE_SAVE/save-after-slow-call", "receiver: the row was read with select_for_update", NOT_FLAGGED, '''
import requests
from app.models import Webhook


def send(webhook_id, payload):
    webhook = Webhook.objects.select_for_update().get(pk=webhook_id)
    response = requests.post(webhook.url, json=payload, timeout=30)
    webhook.last_status = response.status_code
    webhook.save()  # <-
'''),
    Form("STALE_SAVE/save-after-slow-call", "arguments: save(update_fields=[...])", NOT_FLAGGED, '''
import requests
from app.models import Webhook


def send(webhook_id, payload):
    webhook = Webhook.objects.get(pk=webhook_id)
    response = requests.post(webhook.url, json=payload, timeout=30)
    webhook.last_status = response.status_code
    webhook.save(update_fields=["last_status"])  # <-
'''),
    Form("STALE_SAVE/stale-guard-in-method", "receiver: a model method checks self.status, a caller loads, waits, calls it", FLAGGED, {
        "app/models.py": '''
from django.db import models


class Order(models.Model):
    status = models.CharField(max_length=20)

    def mark_paid(self):
        if self.status == "cancelled":  # <-
            return
        self.status = "paid"
        self.save()
''',
        "app/services.py": '''
import requests
from app.models import Order


def pay(order_id):
    order = Order.objects.get(pk=order_id)
    requests.post("https://psp/charge", json={"id": order_id}, timeout=30)
    order.mark_paid()
'''}),
    Form("STALE_SAVE/stale-guard-in-method", "binding: the caller reloads the row after the slow call", NOT_FLAGGED, {
        "app/models.py": '''
from django.db import models


class Order(models.Model):
    status = models.CharField(max_length=20)

    def mark_paid(self):
        if self.status == "cancelled":  # <-
            return
        self.status = "paid"
        self.save()
''',
        "app/services.py": '''
import requests
from app.models import Order


def pay(order_id):
    order = Order.objects.get(pk=order_id)
    requests.post("https://psp/charge", json={"id": order_id}, timeout=30)
    order.refresh_from_db()
    order.mark_paid()
'''}),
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
    "STALE_SAVE/other-field-lost": ROW_AXES,
    "STALE_SAVE/save-after-slow-call": {
        "naming": "n/a: get/first/last/get_object_or_404 are one helper (LOAD_METHODS)",
        "iteration": "n/a: a loop does not change the form",
        "strings": "n/a: no strings in the form",
        "wrapping": "n/a: on_commit and atomic do not change the stale save",
        "async": "n/a: the async ORM is not followed",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "STALE_SAVE/stale-guard-in-method": {
        "naming": "n/a: the method is found by the call in the caller",
        "arguments": "n/a: no arguments",
        "iteration": "n/a: a loop does not change the form",
        "strings": "n/a: no strings in the form",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: the async ORM is not followed",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}


# ---------- forms in a small Django project: another request writes another field ----------
STALE_FILES = {
    "manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'proj.settings')\n", "proj/__init__.py": "", "shop/__init__.py": "",
    "proj/settings.py": "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\n",
    "proj/urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('send/', views.send), path('stop/', views.stop)]\n",
    "shop/models.py": "from django.db import models\n\n\nclass Hook(models.Model):\n    url = models.URLField()\n    enabled = models.BooleanField(default=True)\n    answer = models.IntegerField(null=True)\n",
}
STALE_HEAD = "import requests\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404\n\nfrom shop.models import Hook\n\n\n"
STALE_STOP = "def stop(request):\n    hook = get_object_or_404(Hook, pk=request.POST['pk'])\n    hook.enabled = False\n    hook.save()\n    return HttpResponse()\n\n\n"


def stale(*lines, stop=STALE_STOP):
    return STALE_HEAD + stop + "def send(request):\n" + "".join("    " + line + "\n" for line in lines) + "    return HttpResponse()\n"


STALE_READ, STALE_ASK = "hook = Hook.objects.get(pk=request.POST['pk'])", "hook.answer = requests.post(hook.url, timeout=30).status_code"
STALE_FORMS = [
    Form("STALE_SAVE/other-field-lost", "arguments: another view sets another field", FLAGGED, stale(STALE_READ, STALE_ASK, "hook.save()  # <-")),
    Form("STALE_SAVE/other-field-lost", "arguments: another view updates it in the database", FLAGGED, stale(
        STALE_READ, STALE_ASK, "hook.save()  # <-", stop="def stop(request):\n    Hook.objects.filter(pk=request.POST['pk']).update(enabled=False)\n    return HttpResponse()\n\n\n")),
    Form("STALE_SAVE/other-field-lost", "iteration: the rows of a loop, a function asks", FLAGGED, stale(
        "for hook in Hook.objects.all():", "    hook.answer = ask(hook.url)", "    hook.save()  # <-", stop=STALE_STOP + "def ask(url):\n    return requests.get(url, timeout=30).status_code\n\n\n")),
    Form("STALE_SAVE/other-field-lost", "arguments: only the fields it sets", NOT_FLAGGED, stale(STALE_READ, STALE_ASK, "hook.save(update_fields=['answer'])  # <-")),
    Form("STALE_SAVE/other-field-lost", "arguments: read again after the call", NOT_FLAGGED, stale(
        STALE_READ, "answer = requests.post(hook.url, timeout=30).status_code", "hook.refresh_from_db()", "hook.answer = answer", "hook.save()  # <-")),
    Form("STALE_SAVE/other-field-lost", "arguments: nobody writes another field", NOT_FLAGGED, stale(
        STALE_READ, STALE_ASK, "hook.save()  # <-", stop="def stop(request):\n    return HttpResponse()\n\n\n")),
    Form("STALE_SAVE/other-field-lost", "arguments: the other place makes a new row", NOT_FLAGGED, stale(
        STALE_READ, STALE_ASK, "hook.save()  # <-", stop="def stop(request):\n    hook = Hook(url='x')\n    hook.enabled = False\n    hook.save()\n    return HttpResponse()\n\n\n")),
    Form("STALE_SAVE/other-field-lost", "arguments: the call and save() stand in two branches", NOT_FLAGGED, stale(
        STALE_READ, "if request.GET:", "    requests.post(hook.url, timeout=30)", "else:", "    hook.answer = 1", "    hook.save()  # <-")),
    Form("STALE_SAVE/other-field-lost", "arguments: it goes on only when the field is set already", NOT_FLAGGED, stale(
        STALE_READ, "if not hook.enabled:", "    return HttpResponse()", STALE_ASK, "hook.save()  # <-")),
    Form("STALE_SAVE/other-field-lost", "arguments: the other place starts this work after its write", NOT_FLAGGED, stale(
        STALE_READ, STALE_ASK, "hook.save()  # <-", stop=STALE_STOP.replace("return HttpResponse()", "return send(request)"))),
    Form("STALE_SAVE/other-field-lost", "arguments: the row is made here", NOT_FLAGGED, stale("hook = Hook(url='x')", STALE_ASK, "hook.save()  # <-")),
]
FORMS += [form._replace(code={**STALE_FILES, "shop/views.py": form.code}) for form in STALE_FORMS]
