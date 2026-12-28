"""Forms of the EVENT_ORDER sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/tasks.py",)

FORMS = [
    Form("EVENT_ORDER/state-from-event", "binding: a task writes job.status from its argument", FLAGGED, '''
from celery import shared_task
from app.models import Job


@shared_task
def set_status(job_id, status):
    job = Job.objects.get(pk=job_id)
    job.status = status  # <-
    job.save()
'''),
    Form("EVENT_ORDER/state-from-event", "arguments: update(status=status) from the event", FLAGGED, '''
from celery import shared_task
from app.models import Job


@shared_task
def set_status(job_id, status):
    Job.objects.filter(pk=job_id).update(status=status)  # <-
'''),
    Form("EVENT_ORDER/state-from-event", "binding: the stored state is compared first", NOT_FLAGGED, '''
from celery import shared_task
from app.models import Job

ORDER = ["new", "running", "done"]


@shared_task
def set_status(job_id, status):
    job = Job.objects.select_for_update().get(pk=job_id)
    if ORDER.index(job.status) < ORDER.index(status):
        job.status = status  # <-
        job.save()
'''),
    Form("EVENT_ORDER/state-from-event", "strings: a constant state is not from the event", NOT_FLAGGED, '''
from celery import shared_task
from app.models import Job


@shared_task
def finish(job_id):
    job = Job.objects.get(pk=job_id)
    job.status = "done"  # <-
    job.save()
'''),
]

AXES = {
    "EVENT_ORDER/state-from-event": {
        "naming": "n/a: status, state and stage are one list of field names",
        "receiver": "n/a: the row is not resolved",
        "iteration": "n/a: a loop does not change the form",
        "wrapping": "n/a: the task decorator is the kind; webhooks and consumers are the same helper",
        "async": "n/a: async consumers are not followed",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}
