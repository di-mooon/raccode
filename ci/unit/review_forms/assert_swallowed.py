"""Forms of the ASSERT_SWALLOWED sub-rules (data for ci/unit/test_review_checks__forms.py): the except line marked
# <- is reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED)."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("tests/test_orders.py", None)

FORMS = [
    Form("ASSERT_SWALLOWED/assertion-error-caught", "naming: except AssertionError: pass around a plain assert", FLAGGED, '''
def test_total():
    try:
        assert 1 == 2
    except AssertionError:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "arguments: AssertionError in a tuple of errors", FLAGGED, '''
def test_total():
    try:
        assert 1 == 2
    except (ValueError, AssertionError):  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "receiver: self.assertEqual of unittest", FLAGGED, '''
from unittest import TestCase


class OrderTests(TestCase):
    def test_total(self):
        try:
            self.assertEqual(1, 2)
        except AssertionError:  # <-
            pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "wrapping: the handler only logs", FLAGGED, '''
import logging


def test_total():
    try:
        assert 1 == 2
    except AssertionError as error:  # <-
        logging.warning("failed: %s", error)
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "async: an async test", FLAGGED, '''
async def test_total():
    try:
        assert 1 == 2
    except AssertionError:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the handler keeps the error for the test", NOT_FLAGGED, '''
def test_total():
    errors = []
    try:
        assert 1 == 2
    except AssertionError as error:  # <-
        errors.append(error)
    assert not errors
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "iteration: the assert in a nested function runs later", NOT_FLAGGED, '''
def test_total():
    try:
        def check():
            assert 1 == 2
    except AssertionError:  # <-
        pass
    check()
'''),
    Form("ASSERT_SWALLOWED/broad-except", "naming: bare except: pass", FLAGGED, '''
def test_status(client):
    try:
        assert client.get("/").status_code == 200
    except:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/broad-except", "naming: except Exception: pass after assertTrue(False)", FLAGGED, '''
from unittest import TestCase


class PartTests(TestCase):
    def test_save_fails(self):
        try:
            self.part.save()
            self.assertTrue(False)
        except Exception:  # <-
            pass
'''),
    Form("ASSERT_SWALLOWED/broad-except", "receiver: pytest.fail is caught only by BaseException", FLAGGED, '''
import pytest


def test_total():
    try:
        pytest.fail("must not get here")
    except BaseException:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/broad-except", "receiver: pytest.fail is not an Exception", NOT_FLAGGED, '''
import pytest


def test_total():
    try:
        pytest.fail("must not get here")
    except Exception:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/broad-except", "arguments: a narrow error lets the AssertionError through", NOT_FLAGGED, '''
def test_total():
    try:
        assert int("3") == 3
    except ValueError:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/broad-except", "wrapping: the handler skips the test", FLAGGED, '''
import pytest


def test_total():
    try:
        assert 1 == 2
    except Exception:  # <-
        pytest.skip("no server")
'''),
    Form("ASSERT_SWALLOWED/broad-except", "wrapping: the handler returns a value: a fallback, not silence", NOT_FLAGGED, '''
def helper_check():
    try:
        assert 1 == 2
    except Exception:  # <-
        return False
'''),
    Form("ASSERT_SWALLOWED/broad-except", "async: an async test, except Exception", FLAGGED, '''
async def test_total():
    try:
        assert 1 == 2
    except Exception:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "wrapping: a helper asks by an assert whether there is something to delete", NOT_FLAGGED, '''
def drop_zones(client, names):
    for name in names:
        try:
            zone = client.zone(name)
            assert zone is not None, "no zone"
            client.delete(zone)
        except AssertionError:  # <-
            print("nothing to delete", name)
'''),
    Form("ASSERT_SWALLOWED/broad-except", "wrapping: a clean-up of a fixture guards the work by an assert", NOT_FLAGGED, '''
import pytest


@pytest.fixture
def zone(client):
    yield client.create("a")
    try:
        assert client.zone("a")
        client.delete("a")
    except Exception:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "wrapping: a helper that only checks", FLAGGED, '''
def check_status(response):
    try:
        assert response.status_code == 200
    except AssertionError:  # <-
        print("bad status")
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "wrapping: a helper that works and then checks", FLAGGED, '''
def pay_and_check(client, order):
    try:
        assert order.pk
        client.pay(order)
        assert order.is_paid
    except AssertionError:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "wrapping: a test works on after the assert", FLAGGED, '''
def test_drop(client):
    try:
        zone = client.zone("a")
        assert zone is not None
        client.delete(zone)
    except AssertionError:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "wrapping: a function inside of a test", FLAGGED, '''
def test_drop(client):
    def drop(name):
        try:
            assert client.zone(name)
            client.delete(name)
        except AssertionError:  # <-
            pass
    drop("a")
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: a flag set last in the try is what the test returns", NOT_FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    return {"passed": bool(valid and client.is_open)}
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: a flag set last in the try is asserted after it", NOT_FLAGGED, '''
def test_state(client):
    seen = {}
    try:
        assert client.state() == "paid"
        seen["paid"] = True
    except AssertionError:  # <-
        pass
    assert seen["paid"]
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the else of the try sets the flag", NOT_FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
    except AssertionError:  # <-
        pass
    else:
        valid = True
    if not valid:
        raise SystemExit(1)
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "iteration: the loop goes on until the flag is set", NOT_FLAGGED, '''
def test_state(client):
    done = False
    while not done:
        try:
            assert client.state() == "paid"
            done = True
        except AssertionError:  # <-
            pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: a nested function sets the flag of the test", NOT_FLAGGED, '''
def test_state(client):
    valid = False

    def ask():
        nonlocal valid
        try:
            assert client.state() == "paid"
            valid = True
        except AssertionError:  # <-
            pass
    client.run(ask)
    assert valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: nothing reads the flag after the try", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag had the value before the try", FLAGGED, '''
def test_state(client):
    valid = True
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    assert valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag only decides whether something is printed", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    if valid:
        print("ok")
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag had the value, two names in one line", FLAGGED, '''
def test_state(client):
    valid, count = True, 1
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    assert valid, count
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag had the value, with a type", FLAGGED, '''
def test_state(client):
    valid: bool = True
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    assert valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag had the value as a default", FLAGGED, '''
def test_state(client, valid=True):
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    assert valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the finally sets the flag again", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    finally:
        valid = True
    assert valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag is deleted", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    del valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: a parameter of another function has the name", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    client.run(lambda valid: valid + 1)
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the last line keeps an answer, no flag", FLAGGED, '''
def test_state(client):
    body = None
    try:
        assert client.state() == "paid"
        body = client.json()
    except AssertionError:  # <-
        pass
    client.close(body)
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the test only stops early without the flag", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    if not valid:
        return
    client.close()
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag becomes a printed word", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    word = "PASS" if valid else "FAIL"
    print(word)
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "iteration: one case that passes hides the others", FLAGGED, '''
def test_state(client):
    valid = False
    for case in client.cases:
        try:
            assert client.run(case)
            valid = True
        except AssertionError:  # <-
            pass
    assert valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "iteration: the flag of each case is asserted", NOT_FLAGGED, '''
def test_state(client):
    for case in client.cases:
        valid = False
        try:
            assert client.run(case)
            valid = True
        except AssertionError:  # <-
            pass
        assert valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag is only printed", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    print(valid)
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag gets another value before anybody reads it", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass
    valid = client.is_open
    assert valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: the flag is set before the assert", FLAGGED, '''
def test_state(client):
    valid = False
    try:
        valid = True
        assert client.state() == "paid"
    except AssertionError:  # <-
        pass
    assert valid
'''),
    Form("ASSERT_SWALLOWED/assertion-error-caught", "binding: another function has a name like the flag", FLAGGED, '''
def test_state(client):
    try:
        assert client.state() == "paid"
        valid = True
    except AssertionError:  # <-
        pass


def test_other(client):
    valid = client.is_open
    assert valid
'''),
]

AXES = {
    "ASSERT_SWALLOWED/assertion-error-caught": {
        "strings": "n/a: no strings decide the form",
        "py2": "n/a: a Python 2 test file is not parsed (the same except syntax on Python 3)",
        "js": "n/a: Python check; a JS try/catch around expect is not checked",
    },
    "ASSERT_SWALLOWED/broad-except": {
        "binding": "n/a: the same handler reading as assertion-error-caught",
        "iteration": "n/a: the same scope reading as assertion-error-caught",
        "strings": "n/a: no strings decide the form",
        "py2": "n/a: a Python 2 test file is not parsed",
        "js": "n/a: Python check",
    },
}
