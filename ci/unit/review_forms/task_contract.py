"""Forms of the TASK_CONTRACT sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker. A code dict
with "__base__" is committed first: the branch changes it to the other files."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)


OLD_TASKS = '''
from celery import shared_task


@shared_task
def notify(user_id, order_id):
    return user_id, order_id
'''
CALLER = '''
from app.tasks import notify


def place(order):
    notify.delay(order.user_id, order.order_id)
'''

FORMS = [
    Form("TASK_CONTRACT/parameters-reordered", "arguments: the task swaps its parameters, the caller passes them by position", FLAGGED, {
        "__base__": {"app/tasks.py": OLD_TASKS, "app/services.py": CALLER},
        "app/tasks.py": '''
from celery import shared_task


@shared_task
def notify(order_id, user_id):  # <-
    return user_id, order_id
''',
        "app/services.py": CALLER}),
    Form("TASK_CONTRACT/parameters-reordered", "arguments: the caller passes them by name", NOT_FLAGGED, {
        "__base__": {"app/tasks.py": OLD_TASKS, "app/services.py": '''
from app.tasks import notify


def place(order):
    notify.delay(user_id=order.user_id, order_id=order.order_id)
'''},
        "app/tasks.py": '''
from celery import shared_task


@shared_task
def notify(order_id, user_id):  # <-
    return user_id, order_id
''',
        "app/services.py": '''
from app.tasks import notify


def place(order):
    notify.delay(user_id=order.user_id, order_id=order.order_id)
'''}),
    Form("TASK_CONTRACT/payload-keys-missing", "strings: the dict sent to the task lacks a key the task reads", FLAGGED, {
        "app/tasks.py": '''
from celery import shared_task


@shared_task
def send_receipt(payload):
    return payload["id"], payload["email"]
''',
        "app/services.py": '''
from app.tasks import send_receipt


def place(order):
    send_receipt.delay({"id": order.id})  # <-
'''}),
    Form("TASK_CONTRACT/payload-keys-missing", "strings: every key the task reads is sent", NOT_FLAGGED, {
        "app/tasks.py": '''
from celery import shared_task


@shared_task
def send_receipt(payload):
    return payload["id"], payload["email"]
''',
        "app/services.py": '''
from app.tasks import send_receipt


def place(order):
    send_receipt.delay({"id": order.id, "email": order.email})  # <-
'''}),
    Form("TASK_CONTRACT/display-label-sent", "naming: get_status_display() sent to a task that compares it", FLAGGED, {
        "app/tasks.py": '''
from celery import shared_task


@shared_task
def sync_status(status):
    if status == "shipped":
        return True
    return False
''',
        "app/services.py": '''
from app.tasks import sync_status


def ship(order):
    sync_status.delay(order.get_status_display())  # <-
'''}),
    Form("TASK_CONTRACT/display-label-sent", "naming: the field code is sent", NOT_FLAGGED, {
        "app/tasks.py": '''
from celery import shared_task


@shared_task
def sync_status(status):
    if status == "shipped":
        return True
    return False
''',
        "app/services.py": '''
from app.tasks import sync_status


def ship(order):
    sync_status.delay(order.status)  # <-
'''}),
    Form("TASK_CONTRACT/text-key-lookup", "binding: in_bulk() dict read by an id from redis", FLAGGED, '''
from app.models import Order


def consume(redis_client):
    ids = redis_client.lrange("orders", 0, -1)
    orders = Order.objects.in_bulk(ids)
    for order_id in ids:
        orders.get(order_id)  # <-
'''),
    Form("TASK_CONTRACT/text-key-lookup", "binding: the id is converted with int() first", NOT_FLAGGED, '''
from app.models import Order


def consume(redis_client):
    ids = redis_client.lrange("orders", 0, -1)
    orders = Order.objects.in_bulk(ids)
    for order_id in ids:
        orders.get(int(order_id))  # <-
'''),
]

AXES = {
    "TASK_CONTRACT/parameters-reordered": {
        "naming": "n/a: the task is matched by its name",
        "receiver": "n/a: delay/apply_async/a call are one helper",
        "iteration": "n/a: no loop",
        "binding": "n/a: arguments by position are the form",
        "strings": "n/a: no strings",
        "wrapping": "n/a: the decorator does not change the parameters",
        "async": "n/a: Celery calls are sync",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "TASK_CONTRACT/payload-keys-missing": {
        "naming": "n/a: the task is matched by its name",
        "receiver": "n/a: delay/apply_async are one helper",
        "arguments": "n/a: the dict is the first argument",
        "iteration": "n/a: no loop",
        "binding": "n/a: a dict through a variable or a builder of the file is one helper",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: Celery calls are sync",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "TASK_CONTRACT/display-label-sent": {
        "receiver": "n/a: delay/apply_async/s/si are one helper",
        "arguments": "n/a: position or keyword",
        "iteration": "n/a: no loop",
        "binding": "n/a: a label in a variable is one helper",
        "strings": "n/a: the label is a call",
        "wrapping": "n/a: chain/group signatures are the same helper",
        "async": "n/a: Celery calls are sync",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "TASK_CONTRACT/text-key-lookup": {
        "naming": "n/a: redis read methods are a fixed list",
        "receiver": "n/a: any redis client",
        "arguments": "n/a: in_bulk by pk",
        "iteration": "n/a: the loop is the binding",
        "strings": "n/a: the key text is not read",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: Celery calls are sync",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}
