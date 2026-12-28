"""Forms of the EXTERNAL_IN_TRANSACTION sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked
# <- is reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)

FORMS = [
    Form("EXTERNAL_IN_TRANSACTION/http-call", "naming: requests.post in with transaction.atomic()", FLAGGED, '''
import requests
from django.db import transaction


def send(hook, payload):
    with transaction.atomic():
        hook.save()
        requests.post(hook.url, json=payload, timeout=30)  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/http-call", "receiver: stripe.Refund.create of the payment SDK in atomic", FLAGGED, '''
import stripe
from django.db import transaction


def refund(payment, amount):
    with transaction.atomic():
        payment.state = "refunded"
        payment.save()
        stripe.Refund.create(payment_intent=payment.intent_id, amount=amount)  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/http-call", "receiver: stripe.set_app_info is configuration, not an API call", NOT_FLAGGED, '''
import stripe
from django.db import transaction


def configure(settings_row):
    with transaction.atomic():
        settings_row.save()
        stripe.set_app_info("shop")  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/http-call", "wrapping: HTTP call in a function of the file, under @transaction.atomic", FLAGGED, '''
import requests
from django.db import transaction


def download(url):
    return requests.get(url, timeout=10)


@transaction.atomic
def initialize(task, url):
    task.save()
    download(url)  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/http-call", "receiver: self.session.post of an HTTP session", FLAGGED, '''
from django.db import transaction


class Client:
    def push(self, row):
        with transaction.atomic():
            row.save()
            self.session.post("https://x", json={}, timeout=5)  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/http-call", "binding: session is a row loaded with Model.objects.get, session.delete() deletes it", NOT_FLAGGED, '''
from django.db import transaction
from app.models import CheckoutSession


def place(order, cart_id):
    with transaction.atomic():
        session = CheckoutSession.objects.get(cart_id=cart_id)
        session.delete()  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/http-call", "wrapping: HTTP call inside a nested function passed to on_commit", NOT_FLAGGED, '''
import requests
from django.db import transaction


def place(order):
    with transaction.atomic():
        order.save()

        def ping():
            requests.post("https://x", timeout=5)  # <-
        transaction.on_commit(ping)
'''),
    Form("EXTERNAL_IN_TRANSACTION/http-call", "wrapping: functools.partial passed to on_commit", NOT_FLAGGED, '''
import functools
import requests
from django.db import transaction


def place(order):
    with transaction.atomic():
        order.save()

        def ping(url):
            requests.post(url, timeout=5)  # <-
        transaction.on_commit(functools.partial(ping, "https://x"))
'''),
    Form("EXTERNAL_IN_TRANSACTION/http-call", "wrapping: nested function decorated with @transaction.on_commit", NOT_FLAGGED, '''
import requests
from django.db import transaction


def place(order):
    with transaction.atomic():
        order.save()

        @transaction.on_commit
        def ping():
            requests.post("https://x", timeout=5)  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/http-call", "arguments: atomic(using=REPLICA) writes nothing", NOT_FLAGGED, '''
import requests
from django.db import transaction


def mirror(url):
    with transaction.atomic(using="replica"):
        requests.get(url, timeout=5)  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/mail", "naming: send_mail of django.core.mail", FLAGGED, '''
from django.core.mail import send_mail
from django.db import transaction


def register(user):
    with transaction.atomic():
        user.save()
        send_mail("hi", "body", None, [user.email])  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/mail", "receiver: mail.send_mail of the module", FLAGGED, '''
from django.core import mail
from django.db import transaction


def register(user):
    with transaction.atomic():
        user.save()
        mail.send_mail("hi", "body", None, [user.email])  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/mail", "receiver: order.send_mail of a model method that queues on commit", NOT_FLAGGED, '''
from django.db import transaction


def expire(order):
    with transaction.atomic():
        order.status = "expired"
        order.save()
        order.send_mail("expired", context={})  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/queued-task", "wrapping: a function of the file that queues a task, called in the block", FLAGGED, '''
from django.db import transaction
from app.tasks import notify


def queue_notice(order):
    notify.delay(order.id)


def place(order):
    with transaction.atomic():
        order.save()
        queue_notice(order)  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/queued-task", "receiver: the function only queues a task that waits for the commit", NOT_FLAGGED, {
        "app/tasks.py": '''
from app.celery import app, TransactionAwareProfiledEventTask


@app.task(base=TransactionAwareProfiledEventTask)
def transmit_invoice(invoice_id):
    return invoice_id
''',
        "app/services.py": '''
from django.db import transaction
from app.tasks import transmit_invoice


def cancel(order):
    transmit_invoice.apply_async(args=(order.pk,))


def run(order):
    with transaction.atomic():
        order.save()
        cancel(order)  # <-
'''}),
    Form("EXTERNAL_IN_TRANSACTION/cache-write", "receiver: cache.set in the block, not the last statement", FLAGGED, '''
from django.core.cache import cache
from django.db import transaction


def rename(item, name):
    with transaction.atomic():
        cache.set("item-name", name)  # <-
        item.name = name
        item.save()
'''),
    Form("EXTERNAL_IN_TRANSACTION/cache-write", "receiver: cache.set as the last statement of the block", NOT_FLAGGED, '''
from django.core.cache import cache
from django.db import transaction


def rename(item, name):
    with transaction.atomic():
        item.name = name
        item.save()
        cache.set("item-name", name)  # <-
'''),
    Form("EXTERNAL_IN_TRANSACTION/lock-whole-table", "naming: select_for_update().all()", FLAGGED, '''
from django.db import transaction
from app.models import Job


def drain():
    with transaction.atomic():
        jobs = Job.objects.select_for_update().all()  # <-
        return list(jobs)
'''),
    Form("EXTERNAL_IN_TRANSACTION/lock-whole-table", "arguments: select_for_update().filter(...)", NOT_FLAGGED, '''
from django.db import transaction
from app.models import Job


def drain(ids):
    with transaction.atomic():
        jobs = Job.objects.select_for_update().filter(pk__in=ids)  # <-
        return list(jobs)
'''),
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
    "EXTERNAL_IN_TRANSACTION/effect-before-rollback": ROW_AXES,
    "EXTERNAL_IN_TRANSACTION/lock-held-while-waiting": ROW_AXES,
    "EXTERNAL_IN_TRANSACTION/http-call": {
        "iteration": "n/a: a call in a loop of the block is the same form",
        "strings": "n/a: the URL text does not change the form",
        "async": "n/a: async views do not run inside transaction.atomic",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "EXTERNAL_IN_TRANSACTION/mail": {
        "arguments": "n/a: the arguments of send_mail do not change the form",
        "iteration": "n/a: a call in a loop of the block is the same form",
        "binding": "n/a: send_mail bound to another name is not followed",
        "strings": "n/a: no strings that change the form",
        "wrapping": "n/a: on_commit and nested functions are covered by the http-call forms (one helper)",
        "async": "n/a: async views do not run inside transaction.atomic",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "EXTERNAL_IN_TRANSACTION/queued-task": {
        "naming": "n/a: a direct task.delay() in the block is TASK_BEFORE_COMMIT; this sub-rule is the task in a helper",
        "arguments": "n/a: the arguments of the task do not change the form",
        "iteration": "n/a: a call in a loop of the block is the same form",
        "binding": "n/a: the helper is found by its name in the file or its import",
        "strings": "n/a: no strings in the form",
        "async": "n/a: Celery calls are sync",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "EXTERNAL_IN_TRANSACTION/cache-write": {
        "naming": "n/a: cache, caches, redis and redis_client are matched by name",
        "arguments": "n/a: a key with revoke/lock/ban in it is a guard on purpose (not tested here)",
        "iteration": "n/a: a call in a loop of the block is the same form",
        "binding": "n/a: the cache client is not resolved",
        "strings": "n/a: the key text is not read except the guard words",
        "wrapping": "n/a: on_commit is covered by the http-call forms (one helper)",
        "async": "n/a: async views do not run inside transaction.atomic",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "EXTERNAL_IN_TRANSACTION/lock-whole-table": {
        "receiver": "n/a: the model manager is not resolved",
        "iteration": "n/a: a loop over the locked rows is the same form",
        "binding": "n/a: a queryset variable is not followed",
        "strings": "n/a: no strings in the form",
        "wrapping": "n/a: the decorator form is the same helper as the with-block",
        "async": "n/a: async views do not run inside transaction.atomic",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}


# ---------- forms in a small Django project ----------
OPEN_FILES = {
    "manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'proj.settings')\n", "proj/__init__.py": "", "shop/__init__.py": "",
    "proj/settings.py": "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\n",
    "proj/urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('go/', views.go)]\n",
    "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    charge = models.CharField(max_length=20)\n    state = models.CharField(max_length=20)\n",
}
OPEN_HEAD = "import requests\nimport stripe\nfrom django.core.mail import EmailMessage, send_mail\nfrom django.db import transaction\nfrom django.http import HttpResponse\n\nfrom shop.models import Order\n\n\n" \
            "def refund(charge):\n    return stripe.Refund.create(charge=charge)\n\n\ndef rate():\n    return requests.get('https://rates.example.org', timeout=30).json()\n\n\n"


def opened(*lines):
    return {**OPEN_FILES, "shop/views.py": OPEN_HEAD + "def go(request):\n" + "".join("    " + line + "\n" for line in lines) + "    return HttpResponse()\n"}


OPEN_READ, OPEN_LOCK = "order = Order.objects.get(pk=request.POST['pk'])", "    order = Order.objects.select_for_update().get(pk=request.POST['pk'])"
OPEN_NAMED = opened("with transaction.atomic():", "    charge_customer_update(3)  # <-", "    Order.objects.create()")
FORMS += [
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: money goes back, then the row is saved", FLAGGED, opened(
        OPEN_READ, "with transaction.atomic():", "    refund(order.charge)  # <-", "    order.state = 'refunded'", "    order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: a mail before a new row", FLAGGED, opened(
        "with transaction.atomic():", "    send_mail('a', 'b', None, ['c@example.org'])  # <-", "    Order.objects.create(state='new')")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: send_mail() of the project waits for the commit", NOT_FLAGGED, {**opened(
        OPEN_READ, "with transaction.atomic():", "    order.send_mail('x')  # <-", "    order.save()"), "shop/models.py": OPEN_FILES["shop/models.py"].replace("from django.db import models", "from django.core.mail import send_mail\nfrom django.db import models, transaction")
        + "\n    def send_mail(self, text):\n        transaction.on_commit(lambda: send_mail(text, text, None, ['a@example.org']))\n"}),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: a message object is sent", FLAGGED, opened(
        OPEN_READ, "with transaction.atomic():", "    message = EmailMessage('a', 'b')", "    message.send()  # <-", "    order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: the save stands in another case", NOT_FLAGGED, opened(
        OPEN_READ, "with transaction.atomic():", "    match order.pk:", "        case 1:", "            requests.post('https://example.org', json={})  # <-", "        case _:", "            order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: only a failed call gets to the save", NOT_FLAGGED, opened(
        OPEN_READ, "with transaction.atomic():", "    try:", "        requests.post('https://example.org', json={})  # <-", "        return None", "    except ValueError:", "        pass", "    order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "naming: the library under another name", FLAGGED, opened(
        "import requests as outside", OPEN_READ, "with transaction.atomic():", "    outside.post('https://example.org', json={})  # <-", "    order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: a second cancel does nothing more", NOT_FLAGGED, opened(
        OPEN_READ, "with transaction.atomic():", "    stripe.Subscription.cancel(order.charge)  # <-", "    order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/lock-held-while-waiting", "arguments: only the row of the visitor is locked", NOT_FLAGGED, opened(
        "with transaction.atomic():", "    Order.objects.select_for_update().get(user=request.user)", "    price = rate()  # <-", "    print(price)")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: a queue in the table sends again by design", NOT_FLAGGED, opened(
        "with transaction.atomic():", "    order = Order.objects.select_for_update(skip_locked=True).first()", "    send_mail('a', 'b', None, ['c@example.org'])  # <-", "    order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: nothing is written after it", NOT_FLAGGED, opened(
        OPEN_READ, "with transaction.atomic():", "    order.state = 'refunded'", "    order.save()", "    refund(order.charge)  # <-")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "naming: a word inside the name says nothing", FLAGGED, {**OPEN_NAMED, "shop/views.py": OPEN_NAMED["shop/views.py"] + (
        "\n\ndef charge_customer_update(number):\n    if not isinstance(number, int):\n        raise TypeError(number)\n    requests.post('https://example.org/pay', json={'number': number}, timeout=5)\n")}),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: it only reads", NOT_FLAGGED, opened(
        OPEN_READ, "with transaction.atomic():", "    order.state = rate()['state']  # <-", "    order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: after the commit", NOT_FLAGGED, opened(
        OPEN_READ, "with transaction.atomic():", "    transaction.on_commit(lambda: refund(order.charge))  # <-", "    order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/effect-before-rollback", "arguments: the write stands in the other branch", NOT_FLAGGED, opened(
        OPEN_READ, "with transaction.atomic():", "    if order.state == 'paid':", "        refund(order.charge)  # <-", "    else:", "        order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/lock-held-while-waiting", "arguments: a request asks while the row is locked", FLAGGED, opened(
        "with transaction.atomic():", OPEN_LOCK, "    order.state = rate()['state']  # <-", "    order.save()")),
    Form("EXTERNAL_IN_TRANSACTION/lock-held-while-waiting", "arguments: it asks before the transaction", NOT_FLAGGED, opened(
        "state = rate()['state']  # <-", "with transaction.atomic():", OPEN_LOCK, "    order.state = state", "    order.save()")),
]
