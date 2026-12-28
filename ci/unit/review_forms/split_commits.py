"""Forms of the SPLIT_COMMITS sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)


BILLING = '''
from django.db import transaction
from app.models import Charge


def charge(order):
    with transaction.atomic():
        Charge.objects.create(order=order)
'''

FORMS = [
    Form("SPLIT_COMMITS/self-committing-call", "binding: a function of another module commits, then the caller saves", FLAGGED, {
        "app/billing.py": BILLING,
        "app/services.py": '''
from app.billing import charge


def place(order):
    charge(order)  # <-
    order.save()
'''}),
    Form("SPLIT_COMMITS/self-committing-call", "receiver: module.function() through an imported module", FLAGGED, {
        "app/billing.py": BILLING,
        "app/services.py": '''
from app import billing


def place(order):
    billing.charge(order)  # <-
    order.save()
'''}),
    Form("SPLIT_COMMITS/self-committing-call", "wrapping: both steps inside transaction.atomic", NOT_FLAGGED, {
        "app/billing.py": BILLING,
        "app/services.py": '''
from django.db import transaction
from app.billing import charge


def place(order):
    with transaction.atomic():
        charge(order)  # <-
        order.save()
'''}),
    Form("SPLIT_COMMITS/self-committing-call", "wrapping: every caller runs it inside transaction.atomic", NOT_FLAGGED, {
        "app/billing.py": BILLING,
        "app/services.py": '''
from django.db import transaction
from app.billing import charge


def _place(order):
    charge(order)  # <-
    order.save()


@transaction.atomic
def place(order):
    _place(order)
'''}),
    Form("SPLIT_COMMITS/self-committing-call", "wrapping: the atomic caller is four calls up (an importer's steps)",
         NOT_FLAGGED, {
        "app/billing.py": BILLING,
        "app/services.py": '''
from django.db import transaction
from app.billing import charge


class Importer:
    def _import_order(self, order):
        charge(order)  # <-
        order.save()

    def import_order(self, order):
        self._import_order(order)

    def _import_orders(self, orders):
        for order in orders:
            self.import_order(order)

    def import_all(self, orders):
        self._import_orders(orders)


@transaction.atomic
def import_all(orders):
    Importer().import_all(orders)
'''}),
    Form("SPLIT_COMMITS/self-committing-call", "wrapping: a caller chain with no atomic at its top", FLAGGED, {
        "app/billing.py": BILLING,
        "app/services.py": '''
from app.billing import charge


class Importer:
    def _import_order(self, order):
        charge(order)  # <-
        order.save()

    def import_order(self, order):
        self._import_order(order)

    def import_all(self, orders):
        for order in orders:
            self.import_order(order)
'''}),
]

AXES = {
    "SPLIT_COMMITS/self-committing-call": {
        "arguments": "n/a: the arguments of the steps do not change the form",
        "iteration": "n/a: a later step must be in the loop of the first one (one helper); not tested here",
        "strings": "n/a: no strings in the form",
        "async": "n/a: the async ORM is not followed",
        "naming": "n/a: the called function is found by its import, not its name",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}
