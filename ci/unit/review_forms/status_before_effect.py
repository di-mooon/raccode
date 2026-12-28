"""Forms of the STATUS_BEFORE_EFFECT sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/tasks.py",)

FORMS = [
    Form("STATUS_BEFORE_EFFECT/final-state-before-call", "binding: guard on status, final status saved, then the HTTP call", FLAGGED, '''
import requests


def ship(order):
    if order.status == "shipped":
        return
    order.status = "shipped"  # <-
    order.save()
    requests.post("https://carrier/ship", json={"id": order.pk}, timeout=10)
'''),
    Form("STATUS_BEFORE_EFFECT/final-state-before-call", "strings: an intermediate state (processing) before the call", NOT_FLAGGED, '''
import requests


def ship(order):
    if order.status == "shipped":
        return
    order.status = "processing"  # <-
    order.save()
    requests.post("https://carrier/ship", json={"id": order.pk}, timeout=10)
    order.status = "shipped"
    order.save()
'''),
    Form("STATUS_BEFORE_EFFECT/final-state-before-call", "naming: job.status = 'active' while the job runs", NOT_FLAGGED, '''
import requests


def start_import(job):
    if job.status == "active":
        return
    job.status = "active"  # <-
    job.save()
    requests.head(job.source_url, timeout=10)
'''),
]

AXES = {
    "STATUS_BEFORE_EFFECT/final-state-before-call": {
        "receiver": "n/a: the owner of the state is any name",
        "arguments": "n/a: update_fields with the state field is the same save",
        "iteration": "n/a: a loop does not change the order of the steps",
        "wrapping": "n/a: save and call inside one atomic block are skipped by the same range helper",
        "async": "n/a: the async ORM is not followed",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}
