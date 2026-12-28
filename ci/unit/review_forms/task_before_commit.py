"""Forms of the TASK_BEFORE_COMMIT sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)

FORMS = [
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "wrapping: with transaction.atomic()", FLAGGED, '''
from django.db import transaction
from app.tasks import build_archive


def export(job):
    with transaction.atomic():
        job.save()
        build_archive.delay(job.id)  # <-
'''),
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "wrapping: @transaction.atomic decorator", FLAGGED, '''
from django.db import transaction
from app.tasks import delete_inventory


@transaction.atomic
def schedule_deletion(inventory):
    inventory.pending_deletion = True
    inventory.save()
    delete_inventory.delay(inventory.id)  # <-
'''),
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "naming: apply_async and from django.db.transaction import atomic", FLAGGED, '''
from django.db.transaction import atomic
from app.tasks import invalidate_cache


def update(item, form):
    with atomic():
        form.save()
        invalidate_cache.apply_async(kwargs={"item": item.pk})  # <-
'''),
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "binding: task in a nested function of the block, called there", FLAGGED, '''
from django.db import transaction
from app.tasks import notify


def place(order):
    with transaction.atomic():
        order.save()

        def queue():
            notify.delay(order.id)  # <-
        queue()
'''),
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "wrapping: transaction.on_commit(lambda: task.delay())", NOT_FLAGGED, '''
from django.db import transaction
from app.tasks import notify


def place(order):
    with transaction.atomic():
        order.save()
        transaction.on_commit(lambda: notify.delay(order.id))  # <-
'''),
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "binding: nested function passed to on_commit by name", NOT_FLAGGED, '''
from django.db import transaction
from app.tasks import notify


def place(order):
    with transaction.atomic():
        order.save()

        def queue():
            notify.delay(order.id)  # <-
        transaction.on_commit(queue, robust=True)
'''),
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "arguments: atomic(using=REPLICA) only reads a snapshot", NOT_FLAGGED, '''
from django.db import transaction
from app.tasks import deliver

REPLICA_DB = "replica"


def send(ids):
    with transaction.atomic(using=REPLICA_DB, savepoint=False):
        deliver.delay(ids)  # <-
'''),
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "receiver: the task queues itself again with countdown", NOT_FLAGGED, '''
from django.db import transaction
from app.celery import app


@app.task(bind=True)
def send_webhook(self, log_id, retry=0):
    with transaction.atomic():
        send_webhook.apply_async(args=(log_id, retry + 1), countdown=5)  # <-
'''),
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "iteration: claim of locked existing rows before any write", NOT_FLAGGED, '''
from django.db import transaction
from app.models import Export
from app.tasks import run_export


@transaction.atomic
def run_scheduled():
    qs = Export.objects.filter(due=True).select_for_update(skip_locked=True)
    for s in qs:
        run_export.apply_async(kwargs={"schedule": s.pk})  # <-
        s.save(update_fields=["next_run"])
'''),
    Form("TASK_BEFORE_COMMIT/task-in-atomic", "receiver: a task class that waits for the commit (TransactionAwareOrderTask)", NOT_FLAGGED, {
        "app/tasks.py": '''
from app.celery import app, TransactionAwareOrderTask


@app.task(base=TransactionAwareOrderTask)
def transmit(invoice_id):
    return invoice_id
''',
        "app/services.py": '''
from django.db import transaction
from app.tasks import transmit


def issue(invoice):
    with transaction.atomic():
        invoice.save()
        transmit.apply_async(args=(invoice.pk,))  # <-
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
    "TASK_BEFORE_COMMIT/new-row-not-committed": ROW_AXES,
    "TASK_BEFORE_COMMIT/changed-row-not-committed": ROW_AXES,
    "TASK_BEFORE_COMMIT/signal-inside-transaction": ROW_AXES,
    "TASK_BEFORE_COMMIT/task-in-atomic": {
        "iteration": "n/a: a task in a loop of the block is the same form (iteration negative: the claim of locked rows)",
        "strings": "n/a: no strings in the form",
        "async": "n/a: Celery calls are sync; async views use sync_to_async around the same call",
        "py2": "n/a: the visitor parses Python 3 only",
        "js": "n/a: Python check",
    },
}


# ---------- forms in a small Django project ----------
EARLY_SUPPORT_FILES = {
    "manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'proj.settings')\n", "proj/__init__.py": "", "shop/__init__.py": "",
    "proj/settings.py": "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\nDATABASES = {'default': {}}\n",
    "proj/urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('go/', views.go)]\n",
    "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.CharField(max_length=20)\n",
    "shop/views.py": "def go(request):\n    return None\n",
    "shop/tasks.py": '''from celery import shared_task

from shop.models import Order


@shared_task
def send_receipt(order_id):
    print(Order.objects.get(pk=order_id))


@shared_task
def label(order_id):
    print(Order.objects.get(pk=order_id).title)


@shared_task(bind=True)
def patient(self, order_id):
    try:
        print(Order.objects.get(pk=order_id))
    except Order.DoesNotExist as error:
        raise self.retry(exc=error)
''',
    "shop/sending.py": "from shop.tasks import send_receipt\n\n\ndef announce(order):\n    send_receipt.delay(order.pk)\n",
}
EARLY_HEAD = "from django.db import transaction\nfrom django.db.models.signals import post_save\nfrom django.dispatch import receiver\nfrom django.http import HttpResponse\n\n" \
       "from shop.models import Order\nfrom shop.sending import announce\nfrom shop.tasks import label, patient, send_receipt\n\n\n"
EARLY_ATOMIC = "PROJECT = 1\nROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nDATABASES = {'default': {'ATOMIC_REQUESTS': True}}\n"


def early(*lines, decorator="", more=""):
    return EARLY_HEAD + more + decorator + "def go(request):\n" + "".join("    " + line + "\n" for line in lines) + "    return HttpResponse()\n"


EARLY_MAKE = "order = Order.objects.create(title=request.POST['title'])"
EARLY_FORMS = [
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: with atomic", FLAGGED, early("with transaction.atomic():", "    " + EARLY_MAKE, "    send_receipt.delay(order.pk)  # <-")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: decorator, apply_async, text of the key", FLAGGED, early(EARLY_MAKE, "send_receipt.apply_async(args=[str(order.id)])  # <-", decorator="@transaction.atomic\n")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: a function sends it", FLAGGED, early("with transaction.atomic():", "    " + EARLY_MAKE, "    announce(order)  # <-")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: built and saved", FLAGGED, early("with transaction.atomic():", "    order = Order(title='x')", "    order.save()", "    send_receipt.delay(order.id)  # <-")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: transactions of requests", FLAGGED, {"shop/views.py": early(EARLY_MAKE, "send_receipt.delay(order.pk)  # <-"), "proj/settings.py": EARLY_ATOMIC}),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: a view that is left out of them", NOT_FLAGGED, {"shop/views.py": early(EARLY_MAKE, "send_receipt.delay(order.pk)  # <-", decorator="@transaction.non_atomic_requests\n"),
                                                              "proj/settings.py": EARLY_ATOMIC}),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: on_commit", NOT_FLAGGED, early("with transaction.atomic():", "    " + EARLY_MAKE, "    transaction.on_commit(lambda: send_receipt.delay(order.pk))  # <-")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: after the block", NOT_FLAGGED, early("with transaction.atomic():", "    " + EARLY_MAKE, "send_receipt.delay(order.pk)  # <-")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: no transaction", NOT_FLAGGED, early(EARLY_MAKE, "send_receipt.delay(order.pk)  # <-")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: the task comes again", NOT_FLAGGED, early("with transaction.atomic():", "    " + EARLY_MAKE, "    patient.delay(order.pk)  # <-")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: it starts later", NOT_FLAGGED, early("with transaction.atomic():", "    " + EARLY_MAKE, "    send_receipt.apply_async(args=[order.pk], countdown=5)  # <-")),
    Form("TASK_BEFORE_COMMIT/changed-row-not-committed", "arguments: the task reads the changed field", FLAGGED, early("with transaction.atomic():", "    order = Order.objects.get(pk=1)", "    order.title = 'x'", "    order.save()", "    label.delay(order.pk)  # <-")),
    Form("TASK_BEFORE_COMMIT/changed-row-not-committed", "arguments: the task does not read it", NOT_FLAGGED, early("with transaction.atomic():", "    order = Order.objects.get(pk=1)", "    order.title = 'x'", "    order.save()", "    send_receipt.delay(order.pk)  # <-")),
    Form("TASK_BEFORE_COMMIT/changed-row-not-committed", "arguments: nothing is saved before", NOT_FLAGGED, early("with transaction.atomic():", "    order = Order.objects.get(pk=1)", "    label.delay(order.pk)  # <-", "    order.title = 'x'", "    order.save()")),
    Form("TASK_BEFORE_COMMIT/signal-inside-transaction", "arguments: rows are made in a transaction", FLAGGED, early(
        "with transaction.atomic():", "    " + EARLY_MAKE, more="@receiver(post_save, sender=Order)\ndef saved(sender, instance, **kwargs):\n    send_receipt.delay(instance.pk)  # <-\n\n\n")),
    Form("TASK_BEFORE_COMMIT/signal-inside-transaction", "arguments: rows are made outside of one", NOT_FLAGGED, early(
        EARLY_MAKE, more="@receiver(post_save, sender=Order)\ndef saved(sender, instance, **kwargs):\n    send_receipt.delay(instance.pk)  # <-\n\n\n")),
    Form("TASK_BEFORE_COMMIT/signal-inside-transaction", "arguments: on_commit", NOT_FLAGGED, early(
        "with transaction.atomic():", "    " + EARLY_MAKE,
        more="@receiver(post_save, sender=Order)\ndef saved(sender, instance, **kwargs):\n    transaction.on_commit(lambda: send_receipt.delay(instance.pk))  # <-\n\n\n")),
]
EARLY_FORMS += [
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: made in one branch, read in the other", FLAGGED, early(
        "with transaction.atomic():", "    if request.POST:", "        " + EARLY_MAKE, "    else:", "        order = Order.objects.get(pk=1)", "    send_receipt.delay(order.pk)  # <-")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: made in one branch, sent in the other", NOT_FLAGGED, early(
        "with transaction.atomic():", "    if request.POST:", "        " + EARLY_MAKE, "    else:", "        order = request.user.order", "        send_receipt.delay(order.pk)  # <-")),
    Form("TASK_BEFORE_COMMIT/changed-row-not-committed", "arguments: saved in one branch, sent in the other", NOT_FLAGGED, early(
        "with transaction.atomic():", "    order = Order.objects.get(pk=1)", "    if request.POST:", "        order.title = 'b'", "        order.save()", "    else:", "        label.delay(order.pk)  # <-")),
    Form("TASK_BEFORE_COMMIT/new-row-not-committed", "arguments: the task class of the project waits for the commit", NOT_FLAGGED, {
        "shop/views.py": early("with transaction.atomic():", "    " + EARLY_MAKE, "    send_receipt.delay(order.pk)  # <-"),
        "proj/celery.py": "from celery import Celery, Task\nfrom django.db import transaction\n\n\nclass Later(Task):\n    def delay(self, *args):\n"
                          "        transaction.on_commit(lambda: self.apply_async(args))\n\n\napp = Celery('proj', task_cls=Later)\n"}),
]
FORMS += [form._replace(code={**EARLY_SUPPORT_FILES, **(form.code if isinstance(form.code, dict) else {"shop/views.py": form.code})}) for form in EARLY_FORMS]
