"""Forms of the MOCK_RECURSION sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED). A slow side_effect called the
patched function through its module and the test hung."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("tests/test_orders.py", None)

FORMS = [
    Form("MOCK_RECURSION/side-effect-calls-target", "naming: module alias, function side_effect at module level", FLAGGED, '''
import time
from unittest.mock import patch

from library import loans as library_loans


def slow_reminder(loan):
    time.sleep(0.2)
    return library_loans.send_reminder(loan)  # <-


def test_race(loan):
    with patch('library.loans.send_reminder', side_effect=slow_reminder):
        loan.extend()
'''),
    Form("MOCK_RECURSION/side-effect-calls-target", "receiver: patch.object of an imported module, lambda", FLAGGED, '''
from unittest.mock import patch

from library import mail_service


def test_retry(event):
    with patch.object(mail_service, 'send', side_effect=lambda o: mail_service.send(o)):  # <-
        mail_service.handle(event)
'''),
    Form("MOCK_RECURSION/side-effect-calls-target", "wrapping: mocker.patch with a full module import", FLAGGED, '''
import library.loans


def counting(loan):
    return library.loans.send_reminder(loan)  # <-


def test_count(mocker, loan):
    mocker.patch('library.loans.send_reminder', side_effect=counting)
    loan.extend()
'''),
    Form("MOCK_RECURSION/side-effect-calls-target", "arguments: patch with autospec and new_callable before side_effect",
         FLAGGED, '''
from unittest.mock import patch

from library import loans as library_loans


def slow_reminder(loan):
    return library_loans.send_reminder(loan)  # <-


def test_race(loan):
    with patch('library.loans.send_reminder', autospec=True, side_effect=slow_reminder):
        loan.extend()
'''),
    Form("MOCK_RECURSION/side-effect-calls-target", "async: an async side_effect of an async function", FLAGGED, '''
from unittest.mock import AsyncMock, patch

from library import gateway


async def delayed_fetch(loan):
    return await gateway.fetch(loan)  # <-


async def test_fetch(loan):
    with patch('library.gateway.fetch', new_callable=AsyncMock, side_effect=delayed_fetch):
        await loan.extend()
'''),
    Form("MOCK_RECURSION/side-effect-calls-target", "naming: the real function kept before the patch", NOT_FLAGGED, '''
import time
from unittest.mock import patch

from library import loans as library_loans

REAL = library_loans.send_reminder


def slow_reminder(loan):
    time.sleep(0.2)
    return REAL(loan)  # <-


def test_race(loan):
    with patch('library.loans.send_reminder', side_effect=slow_reminder):
        loan.extend()
'''),
    Form("MOCK_RECURSION/side-effect-calls-target", "naming: a from-import is bound to the real function", NOT_FLAGGED, '''
from unittest.mock import patch

from library.loans import send_reminder


def slow_reminder(loan):
    return send_reminder(loan)  # <-


def test_race(loan):
    with patch('library.loans.send_reminder', side_effect=slow_reminder):
        loan.extend()
'''),
    Form("MOCK_RECURSION/side-effect-calls-target", "receiver: another function of the same module", NOT_FLAGGED, '''
from unittest.mock import patch

from library import loans as library_loans


def fail_after(loan):
    library_loans.recount(loan)  # <-
    raise RuntimeError('boom')


def test_rollback(loan):
    with patch('library.loans.send_reminder', side_effect=fail_after):
        loan.extend()
'''),
    Form("MOCK_RECURSION/side-effect-calls-target", "binding: a function of that name inside another test", NOT_FLAGGED, '''
from unittest.mock import patch

import shop.engine as engine


def validate(frames):
    return True


def test_first():
    with patch("shop.engine.validate", side_effect=validate):
        assert engine.run()


def test_second():
    def validate(frames):
        return engine.validate(frames)

    assert validate([])
''', "tests/test_engine_names.py"),
]

AXES = {
    "MOCK_RECURSION/side-effect-calls-target": {
        "iteration": "n/a: one patch call and one side_effect body, no loop decides the form",
        "binding": "n/a: a side_effect first bound to another name (se = f; patch(..., side_effect=se)) is not followed",
        "strings": "n/a: the target text of patch is compared as it is",
        "py2": "n/a: a Python 2 test file is not parsed",
        "js": "n/a: Python check (unittest.mock / pytest-mock)",
    },
}
