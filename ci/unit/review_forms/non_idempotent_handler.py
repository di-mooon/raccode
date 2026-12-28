"""Forms of the NON_IDEMPOTENT_HANDLER sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/tasks.py",)

FORMS = [
    Form("NON_IDEMPOTENT_HANDLER/repeated-effect", "wrapping: a task with acks_late sends a mail per entry", FLAGGED, '''
from celery import shared_task
from django.core.mail import send_mail


@shared_task(acks_late=True)
def notify_waiting(entries):
    for entry in entries:
        send_mail("free", "a seat", None, [entry.email])  # <-
'''),
    Form("NON_IDEMPOTENT_HANDLER/repeated-effect", "receiver: a model's own send_mail per entry of an acks_late task", FLAGGED, '''
from celery import shared_task


@shared_task(acks_late=True)
def mail_waiting_list(entries, subject):
    for entry in entries:
        entry.send_mail(subject)  # <-
'''),
    Form("NON_IDEMPOTENT_HANDLER/repeated-effect", "receiver: a webhook view creates a row per delivery", FLAGGED, '''
from django.views.decorators.csrf import csrf_exempt
from app.models import Payment


@csrf_exempt
def stripe_webhook(request):
    Payment.objects.create(reference=request.POST["id"])  # <-
    return None
'''),
    Form("NON_IDEMPOTENT_HANDLER/repeated-effect", "binding: get_or_create guards the row", NOT_FLAGGED, '''
from django.views.decorators.csrf import csrf_exempt
from app.models import Payment


@csrf_exempt
def stripe_webhook(request):
    Payment.objects.get_or_create(reference=request.POST["id"])
    Payment.objects.create(reference="log")  # <-
    return None
'''),
    Form("NON_IDEMPOTENT_HANDLER/repeated-effect", "iteration: the one e-mail is the last statement of a retried task", NOT_FLAGGED, '''
from celery import shared_task


@shared_task(autoretry_for=(Exception,), retry_kwargs={"max_retries": 5})
def send_email_task(payload, build):
    message = build(payload)
    message.send()  # <-
'''),
    Form("NON_IDEMPOTENT_HANDLER/key-saved-after-work", "arguments: cache.get(key) then work then cache.set(key)", FLAGGED, '''
from django.core.cache import cache


def create_order(request, make):
    idempotency_key = request.headers["Idempotency-Key"]
    if cache.get(idempotency_key):
        return None
    order = make(request.data)
    cache.set(idempotency_key, order.pk)  # <-
    return order
'''),
    Form("NON_IDEMPOTENT_HANDLER/key-saved-after-work", "arguments: cache.add claims the key before the work", NOT_FLAGGED, '''
from django.core.cache import cache


def create_order(request, make):
    idempotency_key = request.headers["Idempotency-Key"]
    if not cache.add(idempotency_key, "in progress", 60):
        return None
    order = make(request.data)
    cache.set(idempotency_key, order.pk)  # <-
    return order
'''),
]

ROW_AXES = {
    "naming": "n/a: the types and the calls decide, not names",
    "receiver": "n/a: the receiver is known by its type",
    "iteration": "n/a: a loop is one of the forms",
    "binding": "n/a: a call that is kept in a name is read by the older check",
    "strings": "n/a: no text decides the form",
    "wrapping": "n/a: a call around it does not change the work",
    "async": "n/a: the same calls",
    "py2": "n/a: the project model reads Python 3 only",
    "js": "n/a: Python only",
}
AXES = {
    "NON_IDEMPOTENT_HANDLER/repeated-by-retry": ROW_AXES,
    "NON_IDEMPOTENT_HANDLER/repeated-effect": {
        "naming": "n/a: create/bulk_create, F() updates and e-mails are one helper (repeated_effect)",
        "arguments": "n/a: the arguments of the effect do not change the form",
        "strings": "n/a: no strings in the form",
        "async": "n/a: async consumers are not followed",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "NON_IDEMPOTENT_HANDLER/key-saved-after-work": {
        "naming": "n/a: the key is found by the word idempotency in its name or value",
        "receiver": "n/a: only cache.<method> is read",
        "iteration": "n/a: no loop in the form",
        "binding": "n/a: names derived from the key are followed one step",
        "strings": "n/a: the key text is not read",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: async views use the same cache calls",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}

RETRY_HEAD = "import requests\nfrom celery import shared_task\nfrom django.core.mail import send_mail\n\n\n"
FORMS += [
    Form("NON_IDEMPOTENT_HANDLER/repeated-by-retry", "arguments: a mail for one after another", FLAGGED, RETRY_HEAD
         + "@shared_task(autoretry_for=(Exception,))\ndef remind(emails):\n    for email in emails:\n        send_mail('a', 'b', None, [email])  # <-\n"),
    Form("NON_IDEMPOTENT_HANDLER/repeated-by-retry", "arguments: a mail, then a call that may fail", FLAGGED, RETRY_HEAD
         + "@shared_task(bind=True)\ndef remind(self, email):\n    try:\n        send_mail('a', 'b', None, [email])  # <-\n        requests.post('https://example.org', json={}, timeout=5)\n"
           "    except Exception as error:\n        raise self.retry(exc=error)\n"),
    Form("NON_IDEMPOTENT_HANDLER/repeated-by-retry", "arguments: one mail alone", NOT_FLAGGED, RETRY_HEAD
         + "@shared_task(autoretry_for=(Exception,))\ndef remind(email):\n    send_mail('a', 'b', None, [email])  # <-\n"),
    Form("NON_IDEMPOTENT_HANDLER/repeated-by-retry", "arguments: an item without an address is left out", FLAGGED, RETRY_HEAD
         + "@shared_task(autoretry_for=(Exception,))\ndef remind(emails):\n    for email in emails:\n        if not email:\n            continue\n        send_mail('a', 'b', None, [email])  # <-\n"),
    Form("NON_IDEMPOTENT_HANDLER/repeated-by-retry", "arguments: an error of the mail does not start it again", NOT_FLAGGED, RETRY_HEAD
         + "@shared_task(autoretry_for=(requests.RequestException,))\ndef remind(emails):\n    for email in emails:\n        send_mail('a', 'b', None, [email])  # <-\n"),
    Form("NON_IDEMPOTENT_HANDLER/repeated-by-retry", "iteration: attempts, not items", NOT_FLAGGED, RETRY_HEAD
         + "@shared_task(autoretry_for=(Exception,))\ndef remind(url):\n    for attempt in range(3):\n        answer = requests.post(url, timeout=5)  # <-\n        if answer.ok:\n            break\n"),
    Form("NON_IDEMPOTENT_HANDLER/repeated-by-retry", "arguments: no retry is allowed", NOT_FLAGGED, RETRY_HEAD
         + "@shared_task(autoretry_for=(Exception,), max_retries=0)\ndef remind(emails):\n    for email in emails:\n        send_mail('a', 'b', None, [email])  # <-\n"),
    Form("NON_IDEMPOTENT_HANDLER/repeated-by-retry", "arguments: a try around each item", NOT_FLAGGED, RETRY_HEAD
         + "@shared_task(autoretry_for=(Exception,))\ndef remind(emails):\n    for email in emails:\n        try:\n            send_mail('a', 'b', None, [email])  # <-\n        except Exception as error:\n            print(error)\n"),
    Form("NON_IDEMPOTENT_HANDLER/repeated-by-retry", "arguments: the loop writes down who has it", NOT_FLAGGED, RETRY_HEAD
         + "@shared_task(autoretry_for=(Exception,))\ndef remind(rows):\n    for row in rows:\n        send_mail('a', 'b', None, [row.email])  # <-\n        row.sent = True\n        row.save()\n"),
]
