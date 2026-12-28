"""Forms of SIMILAR_FUNCTION sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged). Form(rule_id, "axis: variant", FLAGGED or NOT_FLAGGED, code of the new file, its path, existing): existing =
((path, text), ...) committed at the base."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path existing", defaults=("app/permissions.py", ()))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

INVOICE = ("app/control/orders.py", '''def can_regenerate(invoice):
    return invoice.date > now().date() - timedelta(days=1)
''')

FORMS = [
    Form("SIMILAR_FUNCTION/same-predicate", "naming: the same comparison under another name", FLAGGED, '''def regenerate_allowed(invoice):
    if invoice is None:
        return False
    return invoice.date > now().date() - timedelta(days=1)  # <-
''', path="app/api/invoices.py", existing=(INVOICE,)),
    Form("SIMILAR_FUNCTION/same-predicate", "arguments: the comparison the other way round", FLAGGED, '''def too_old_to_regenerate(invoice):
    return now().date() - timedelta(days=1) >= invoice.date  # <-
''', path="app/api/invoices.py", existing=(INVOICE,)),
    Form("SIMILAR_FUNCTION/same-predicate", "iteration: in a test", NOT_FLAGGED, '''def test_regenerate(invoice):
    assert invoice.date > now().date() - timedelta(days=1)
''', path="tests/test_invoices.py", existing=(INVOICE,)),
]

AXES = {
    "SIMILAR_FUNCTION/same-predicate": {
        "receiver": "n/a: the print of a comparison is built from its terms, the receiver is a term",
        "binding": "n/a: the print is built from the comparison as written in the function",
        "strings": "n/a: texts are not compared sums",
        "wrapping": "n/a: decorators do not change the comparison",
        "async": "n/a: an await is a term like a call",
        "py2": "n/a: a file this Python cannot parse has no prints in the index",
        "js": "n/a: prints are built for Python functions only",
    },
}
