"""Forms of the DUPLICATE_TEST sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker. files= are the base."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("tests/test_new.py", None)

OLD_TEST = {"tests/test_old.py": '''
from shop.orders import total


def test_empty():
    rows = []
    assert total(rows) == 0
    assert total(None) == 0
'''}
OLD_HELPER = {"tests/test_old.py": '''
from shop.orders import make


def paid(user):
    order = make(user, 10, "x")
    order.pay(user.card, amount=order.total)
    order.refresh()
    order.check(user, order.total, order.card)
    return order


def test_paid(user):
    assert paid(user).total == 10
'''}
OLD_FIXTURE = {"tests/test_old.py": '''
import pytest

from shop.orders import make


@pytest.fixture
def paid(user):
    order = make(user, 10, "x")
    order.pay(user.card, amount=order.total)
    order.refresh()
    order.check(user, order.total, order.card)
    return order
'''}

SHORT = "\nfrom shop.orders import total\n\n\ndef test_{0}():\n    assert total(None) == 0\n    assert total([1]) == 1\n    assert total([1, 2]) == 3\n"
LONG = ("\nimport pytest\nfrom package import database\n\nfrom shop.orders import total\n\nengine = database()\n\n\n@pytest.fixture\ndef database_version():\n    return {1}\n\n\n"
        "def test_{0}(engine):\n    assert total(engine, None) == 0\n    assert total(engine, [1]) == 1\n    assert total(engine, [1, 2]) == 3\n    assert total(engine, [1, 4]) == 5\n")

FORMS = [
    Form("DUPLICATE_TEST/test-repeat", "naming: another name, a value without a name, the asserts in another order", FLAGGED, '''
from shop.orders import total


def test_no_rows():  # <-
    assert total(None) == 0
    assert total([]) == 0
''', files=OLD_TEST),
    Form("DUPLICATE_TEST/test-repeat", "wrapping: methods of two test cases with an equal setUp", FLAGGED, '''
from unittest import TestCase

from shop.orders import Shop


class NewTests(TestCase):
    def setUp(self):
        self.shop = Shop("a")

    def test_closed(self):  # <-
        self.shop.close()
        self.assertEqual(self.shop.state, "closed")
''', files={"tests/test_old.py": '''
from unittest import TestCase

from shop.orders import Shop


class OldTests(TestCase):
    def setUp(self):
        self.shop = Shop("a")

    def test_close(self):
        self.shop.close()
        self.assertEqual(self.shop.state, "closed")
'''}),
    Form("DUPLICATE_TEST/test-repeat", "arguments: one value differs", NOT_FLAGGED, '''
from shop.orders import total


def test_no_rows():
    assert total(None) == 0
    assert total([0]) == 0
''', files=OLD_TEST),
    Form("DUPLICATE_TEST/test-repeat", "definition: the same name is imported from another module", NOT_FLAGGED, '''
from shop.bills import total


def test_no_rows():
    assert total(None) == 0
    assert total([]) == 0
''', files=OLD_TEST),
    Form("DUPLICATE_TEST/test-repeat", "wrapping: a test of three statements that a test of another folder has too", NOT_FLAGGED, SHORT.format("prices"),
         files={"shop/tests/test_old.py": SHORT.format("total")}),
    Form("DUPLICATE_TEST/test-repeat", "wrapping: a test of three statements that another file of the folder has too", FLAGGED,
         SHORT.format("prices").replace("():", "():  # <-"), files={"tests/test_old.py": SHORT.format("total")}),
    Form("DUPLICATE_TEST/test-repeat", "arguments: two tests that only keep a place", NOT_FLAGGED, """
def test_rows():
    # cannot be tested yet
    assert True
""", files={"tests/test_old.py": """
def test_no_rows():
    assert True
"""}),
    Form("DUPLICATE_TEST/test-repeat", "definition: a fixture for the package differs, no test names it", NOT_FLAGGED,
         LONG.format("prices", 14), files={"tests/test_old.py": LONG.format("total", 13)}),
    Form("DUPLICATE_TEST/test-repeat", "definition: the fixture for the package is the same in both files", FLAGGED,
         LONG.format("prices", 13).replace("(engine):", "(engine):  # <-"), files={"tests/test_old.py": LONG.format("total", 13)}),
    Form("DUPLICATE_TEST/test-helper", "naming: a helper under another name with other variables", FLAGGED, '''
from shop.orders import make


def bought(user):  # <-
    placed = make(user, 10, "x")
    placed.pay(user.card, amount=placed.total)
    placed.refresh()
    placed.check(user, placed.total, placed.card)
    return placed


def test_bought(user):
    assert bought(user).card
''', files=OLD_HELPER),
    Form("DUPLICATE_TEST/test-helper", "wrapping: a fixture", FLAGGED, '''
import pytest

from shop.orders import make


@pytest.fixture
def paid(user):  # <-
    order = make(user, 10, "x")
    order.pay(user.card, amount=order.total)
    order.refresh()
    order.check(user, order.total, order.card)
    return order
''', files=OLD_FIXTURE),
    Form("DUPLICATE_TEST/test-helper", "wrapping: three lines under a head of two lines", NOT_FLAGGED, '''
from shop.orders import make


def bought(user, *,
           size=10):
    placed = make(user, size, "x", user.card, user.name, user.age)
    placed.pay(user.card, amount=placed.total, name=user.name)
    return placed.check(user, placed.total, placed.card, placed.name)


def test_bought(user):
    assert bought(user).card
''', files={"tests/test_old.py": '''
from shop.orders import make


def paid(user, *,
         size=10):
    order = make(user, size, "x", user.card, user.name, user.age)
    order.pay(user.card, amount=order.total, name=user.name)
    return order.check(user, order.total, order.card, order.name)


def test_paid(user):
    assert paid(user).card
'''}),
    Form("DUPLICATE_TEST/test-helper", "arguments: a value differs", NOT_FLAGGED, '''
from shop.orders import make


def bought(user):
    placed = make(user, 20, "x")
    placed.pay(user.card, amount=placed.total)
    placed.refresh()
    placed.check(user, placed.total, placed.card)
    return placed


def test_bought(user):
    assert bought(user).card
''', files=OLD_HELPER),
    Form("DUPLICATE_TEST/test-helper", "wrapping: a fixture that runs for every test", NOT_FLAGGED, '''
import pytest

from shop.orders import make


@pytest.fixture(autouse=True)
def paid(user):
    order = make(user, 10, "x")
    order.pay(user.card, amount=order.total)
    order.refresh()
    order.check(user, order.total, order.card)
    return order
''', files={"tests/test_old.py": OLD_FIXTURE["tests/test_old.py"].replace("@pytest.fixture", "@pytest.fixture(autouse=True)")}),
]

AXES = {
    "DUPLICATE_TEST/test-repeat": {
        "receiver": "n/a: both sides are compared as whole syntax trees, no receiver is looked for",
        "iteration": "n/a: a loop is one more node of the tree",
        "binding": "n/a: numbered local names are in the naming forms",
        "strings": "n/a: a string is a value like any other, see arguments",
        "async": "n/a: async def and def are two kinds of node, the rest is the same",
        "py2": "n/a: a file this Python cannot read has no tests to compare",
        "js": "n/a: Python only",
    },
    "DUPLICATE_TEST/test-helper": {
        "receiver": "n/a: both sides are compared as whole syntax trees, no receiver is looked for",
        "iteration": "n/a: a loop is one more node of the tree",
        "binding": "n/a: numbered local names are in the naming forms",
        "strings": "n/a: a string is a value like any other, see arguments",
        "async": "n/a: async def and def are two kinds of node, the rest is the same",
        "py2": "n/a: a file this Python cannot read has no tests to compare",
        "js": "n/a: Python only",
    },
}
