"""Forms of TEST_PROVES_NOTHING sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
TEST = "tests/test_shop.py"


def test(body, name="test_order", given="client"):
    return "import inspect\nfrom pathlib import Path\n\nfrom shop import pay\n\n\ndef {}({}):\n".format(name, given) + body


def beside(body, given=""):
    """The test and the module of the project whose text it reads."""
    return {"shop/__init__.py": "", "shop/pay.py": "def pay(order):\n    return order\n", "tests/__init__.py": "", TEST: test(body, given=given)}


GET = "    answer = client.get('/orders/')\n"
READ = "    text = (Path(__file__).parent.parent / 'shop' / 'pay.py').read_text()\n"

SHOP = 'class Order:\n    def __init__(self, item):\n        self.item = item\n\n    @property\n    def total(self):\n        return self.item.price * 2\n\n\nTABLE = []\n\n\ndef pay(order):\n    return order\n'


def project(body):
    """The test and a module of the project with a class, a table and a function."""
    return {"shop/__init__.py": "", "shop/pay.py": SHOP, "tests/__init__.py": "", TEST: body}


BUSY = SHOP.replace("\n\nTABLE", "\n    def send(self):\n        return 1\n\n\nTABLE") + '''

def retry(times):
    def around(function):
        def again():
            for _ in range(times):
                try:
                    return function()
                except ValueError:
                    continue
        return again
    return around


class swallow:
    def __enter__(self):
        return self

    def __exit__(self, *error):
        return True


ignore_errors = swallow


class Attempts:
    def __init__(self, times):
        self.times = times

    def __iter__(self):
        return iter(range(self.times))


class Gateway:
    def fetch(self):
        return 2

    def pay(self):
        return self.send()


class Service:
    def __init__(self, api):
        self.api = api

    def quote(self, rate):
        return rate * 2

    def run(self):
        return self.api.find()


def service(api):
    return Service(api)


class Client:
    def __init__(self, found):
        self.found = found

    def get(self, path):
        if path not in self.found:
            raise ValueError(path)
        return self.found[path]


class Bus:
    def subscribe(self, seen):
        seen("last")


class QuietBus:
    def __init__(self):
        self.seen = []

    def subscribe(self, seen):
        self.seen.append(seen)


class Stream:
    def __init__(self, step):
        self.step = step

    def __next__(self):
        return self.step(1)


class FileClient:
    def put(self, path, target):
        self.sent = target


class PayError(Exception):
    pass


class TooLateError(PayError):
    pass


class Status:
    listeners = ()

    @property
    def value(self):
        return self.found

    @value.setter
    def value(self, value):
        self.found = value
        for seen in self.listeners:
            seen(value)


class Memo:
    def __init__(self):
        slow = self.fetch
        self.fetch = lambda: slow() + 1

    def fetch(self):
        return 1
'''


def busy(body):
    """As project(), with code that calls back, swallows errors and hands out objects."""
    return {**project(body), "shop/pay.py": BUSY}


FORMS = [
    Form("TEST_PROVES_NOTHING/half-known", "naming: the same half", FLAGGED, test(GET + "    assert answer.status_code == 200\n    assert b'list' in answer.content or answer.status_code == 200  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/half-known", "wrapping: a part of an `and`", FLAGGED, test(GET + "    assert answer.ok and answer.status_code == 200\n    assert answer.status_code == 200 or b'list' in answer.content  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/half-known", "receiver: a call between them", NOT_FLAGGED, test(GET + "    assert answer.ok\n    client.post('/orders/')\n    assert answer.ok or answer.content\n"), TEST),
    Form("TEST_PROVES_NOTHING/half-known", "binding: a new value between them", NOT_FLAGGED, test(GET + "    assert answer.ok\n    answer = client.get('/')\n    assert answer.ok or answer.content\n"), TEST),
    Form("TEST_PROVES_NOTHING/half-known", "iteration: asserted in another branch", NOT_FLAGGED, test(GET + "    if client:\n        assert answer.ok\n    assert answer.ok or answer.content\n"), TEST),
    Form("TEST_PROVES_NOTHING/half-known", "arguments: another half", NOT_FLAGGED, test(GET + "    assert answer.status_code == 200\n    assert answer.status_code == 201 or answer.content\n"), TEST),
    Form("TEST_PROVES_NOTHING/any-status", "arguments: numbers", FLAGGED, test(GET + "    assert answer.status_code in (200, 400, 500)  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/any-status", "naming: names of the framework", FLAGGED, test(GET + "    assert answer.status_code in [status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST]  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/any-status", "arguments: only successes", NOT_FLAGGED, test(GET + "    assert answer.status_code in (200, 201)\n"), TEST),
    Form("TEST_PROVES_NOTHING/any-status", "arguments: only errors", NOT_FLAGGED, test(GET + "    assert answer.status_code in (400, 422)\n"), TEST),
    Form("TEST_PROVES_NOTHING/any-status", "binding: the test goes on by the status", NOT_FLAGGED, test(GET + "    assert answer.status_code in (200, 400)\n    if answer.status_code == 200:\n        assert answer.json()\n"), TEST),
    Form("TEST_PROVES_NOTHING/any-status", "arguments: a second delete", NOT_FLAGGED, test("    assert client.delete('/orders/1/').status_code in (204, 404)\n"), TEST),
    Form("TEST_PROVES_NOTHING/any-status", "naming: a test of who is let in", NOT_FLAGGED, test(GET + "    assert answer.status_code in (200, 404)\n", "test_staff_is_allowed"), TEST),
    Form("TEST_PROVES_NOTHING/any-status", "strings: a health check without its services", NOT_FLAGGED, test("    assert client.get('/health/').status_code in (200, 503)\n"), TEST),
    Form("TEST_PROVES_NOTHING/any-status", "wrapping: one body for many requests", NOT_FLAGGED,
         "import pytest\n\n\n@pytest.mark.parametrize('url', ['/a/', '/b/'])\ndef test_page(client, url):\n    answer = client.get(url)\n    assert answer.status_code in (200, 403)\n", TEST),
    Form("TEST_PROVES_NOTHING/any-status", "iteration: a loop over many requests", NOT_FLAGGED,
         test("    for url in ('/a/', '/b/'):\n        answer = client.get(url)\n        assert answer.status_code in (200, 403)\n"), TEST),
    Form("TEST_PROVES_NOTHING/source-text", "receiver: the file is read", FLAGGED, beside(READ + "    assert 'def pay(' in text  # <-\n")),
    Form("TEST_PROVES_NOTHING/source-text", "receiver: getsource()", FLAGGED, beside("    text = inspect.getsource(pay.pay)\n    assert 'return order' in text  # <-\n    assert 'print(' not in text\n")),
    Form("TEST_PROVES_NOTHING/source-text", "wrapping: the test runs the code too", NOT_FLAGGED, beside(READ + "    assert 'def pay(' in text\n    assert pay.pay(1) == 1\n")),
    Form("TEST_PROVES_NOTHING/source-text", "binding: a file the test has made", NOT_FLAGGED, beside("    text = (tmp_path / 'pay.py').read_text()\n    assert 'def pay(' in text\n", "tmp_path")),
    Form("TEST_PROVES_NOTHING/source-text", "strings: a word, no code", NOT_FLAGGED, beside(READ + "    assert 'Copyright' in text\n")),
    Form("TEST_PROVES_NOTHING/source-text", "strings: a word that must not be there", NOT_FLAGGED, beside(READ + "    assert 'import os' not in text\n")),
    Form("TEST_PROVES_NOTHING/message-for-value", "arguments: a number", FLAGGED, "from django.test import TestCase\n\nfrom shop import pay\n\n\nclass OrderTest(TestCase):\n    def test_order(self):\n        answer = self.client.get('/')\n        self.assertTrue(answer.status_code, 400)  # <-\n", TEST),
    Form("TEST_PROVES_NOTHING/message-for-value", "naming: a status by its name", FLAGGED, "from django.test import TestCase\n\nfrom shop import pay\n\n\nclass OrderTest(TestCase):\n    def test_order(self):\n        answer = self.client.get('/')\n        self.assertTrue(answer.status_code, status.HTTP_403_FORBIDDEN)  # <-\n", TEST),
    Form("TEST_PROVES_NOTHING/message-for-value", "strings: a real message", NOT_FLAGGED, "from django.test import TestCase\n\nfrom shop import pay\n\n\nclass OrderTest(TestCase):\n    def test_order(self):\n        self.assertTrue(pay.pay(1), 'not paid')\n", TEST),
    Form("TEST_PROVES_NOTHING/message-for-value", "wrapping: a comparison with a number after it", NOT_FLAGGED, 'from django.test import TestCase\n\nfrom shop import pay\n\n\nclass OrderTest(TestCase):\n    def test_order(self):\n        self.assertTrue(pay.pay(1) == 1, 1)\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "arguments: a length from zero", FLAGGED, test("    answer = client.get('/orders/')\n    assert len(answer.json()) >= 0  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "receiver: assertGreaterEqual", FLAGGED, 'from django.test import TestCase\n\nfrom shop import pay\n\n\nclass OrderTest(TestCase):\n    def test_order(self):\n        self.assertGreaterEqual(len(pay.pay(1)), 0)  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "wrapping: a condition or its opposite", FLAGGED, test("    answer = client.get('/orders/')\n    assert answer is None or answer is not None  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "arguments: a length from one", NOT_FLAGGED, test("    answer = client.get('/orders/')\n    assert len(answer.json()) >= 1\n"), TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "binding: two different values", NOT_FLAGGED, test("    answer = client.get('/orders/')\n    assert answer is None or client is not None\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: the answer of the mock", FLAGGED, 'from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    api = Mock()\n    api.find.return_value = 1\n    found = api.find(5)\n    assert found == 1  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: the call the test has made", FLAGGED, 'from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    api = Mock()\n    api.find(5)\n    api.find.assert_called_once()  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "async: an awaited mock", FLAGGED, 'from unittest.mock import AsyncMock\n\n\nasync def test_order():\n    api = AsyncMock()\n    api.find.return_value = 1\n    found = await api.find(5)\n    assert found == 1  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: the project gets the mock", NOT_FLAGGED, 'from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    api = Mock()\n    api.find.return_value = 1\n    assert pay.pay(api) == 1\n    api.find.assert_called_once()\n', TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "receiver: patch.object", FLAGGED, project("from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    with patch.object(pay, 'pay', return_value=1):\n        assert pay.pay(5) == 1  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "strings: patch with a path", FLAGGED, project("from unittest.mock import patch\n\nimport shop.pay\n\n\n@patch('shop.pay.pay')\ndef test_order(replaced):\n    replaced.return_value = 1\n    assert shop.pay.pay(5) == 1  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "binding: another function is replaced", NOT_FLAGGED, "from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    with patch.object(pay, 'send', return_value=1):\n        assert pay.pay(5) == 1\n", TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "arguments: the real function behind the mock", NOT_FLAGGED, "from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    with patch.object(pay, 'pay', wraps=pay.pay):\n        assert pay.pay(5) == 1\n", TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "binding: a condition on the result", FLAGGED, test("    answer = client.get('/orders/')\n    if answer.status_code == 200:  # <-\n        assert answer.json() == [1]\n"), TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "iteration: a loop under the condition", FLAGGED, test('    rows = pay.pay(1)\n    if rows:  # <-\n        for row in rows:\n            assert row.paid\n'), TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "wrapping: an else that checks", NOT_FLAGGED, test("    answer = client.get('/orders/')\n    if answer.status_code == 200:\n        assert answer.json() == [1]\n    else:\n        assert answer.json() == []\n"), TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "receiver: the condition fails the test itself", NOT_FLAGGED, test("    answer = client.get('/orders/')\n    if answer.status_code != 200:\n        raise ValueError(answer)\n"), TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "naming: a condition on the system", NOT_FLAGGED, test('    rows = pay.pay(1)\n    # windows gives no rows\n    if rows:\n        assert rows[0].paid\n'), TEST),
    Form("TEST_PROVES_NOTHING/prints-verdict", "receiver: print", FLAGGED, 'from shop import pay\n\n\ndef test_order():  # <-\n    print(pay.pay(1))\n', TEST),
    Form("TEST_PROVES_NOTHING/prints-verdict", "binding: the verdict is returned", FLAGGED, 'from shop import pay\n\n\ndef test_order():  # <-\n    return pay.pay(1) == 1\n', TEST),
    Form("TEST_PROVES_NOTHING/prints-verdict", "wrapping: the file is run as a script", NOT_FLAGGED, "from shop import pay\n\n\ndef test_order():\n    print(pay.pay(1))\n\n\nif __name__ == '__main__':\n    test_order()\n", TEST),
    Form("TEST_PROVES_NOTHING/prints-verdict", "wrapping: a helper checks", NOT_FLAGGED, "from shop import pay\n\n\ndef look(value):\n    assert value == 1\n\n\ndef test_order():\n    print('paying')\n    look(pay.pay(1))\n", TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: a request at the end", FLAGGED, "def test_order_list(client):  # <-\n    client.get('/orders/')\n", TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "binding: the answer is stored", FLAGGED, "def test_order_list(client):  # <-\n    answer = client.get('/orders/')\n", TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "naming: the name says nothing is raised", NOT_FLAGGED, "def test_order_does_not_crash(client):\n    client.get('/orders/')\n", TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a fixture checks", NOT_FLAGGED, "import pytest\n\n\n@pytest.fixture\ndef paid():\n    yield 1\n    assert 1\n\n\ndef test_order_list(client, paid):\n    client.get('/orders/')\n", TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "arguments: pass", FLAGGED, 'def test_order():  # <-\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "strings: only a docstring", FLAGGED, "def test_order():  # <-\n    '''A paid order is closed.'''\n", TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "async: an async test", FLAGGED, 'async def test_order():  # <-\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "wrapping: a skipped test", NOT_FLAGGED, "import pytest\n\n\n@pytest.mark.skip(reason='later')\ndef test_order():\n    pass\n", TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "binding: a fixture", NOT_FLAGGED, 'import pytest\n\n\n@pytest.fixture\ndef test_order():\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "wrapping: a subclass has the test", NOT_FLAGGED, 'class Base:\n    def test_order(self):\n        pass\n\n\nclass TestPaid(Base):\n    def test_order(self):\n        assert 1 + 1 == 2\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "wrapping: the test overrides one", NOT_FLAGGED, 'class TestAll:\n    def test_order(self):\n        assert 1 + 1 == 2\n\n\nclass TestPaid(TestAll):\n    def test_order(self):\n        pass\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "receiver: an abstract test", NOT_FLAGGED, 'import abc\n\n\nclass TestAll(abc.ABC):\n    @abc.abstractmethod\n    def test_order(self):\n        pass\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "strings: the whole file is skipped", NOT_FLAGGED, "import pytest\n\npytestmark = pytest.mark.skip(reason='later')\n\n\ndef test_order():\n    pass\n", TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "iteration: a subclass has the test of a test class", NOT_FLAGGED, 'class TestAll:\n    def test_order(self):\n        pass\n\n\nclass TestPaid(TestAll):\n    def test_order(self):\n        assert 1 + 1 == 2\n', TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "naming: a test about the mock itself", NOT_FLAGGED, "from unittest.mock import patch\n\nfrom shop import pay\n\n\ndef test_patched_pay():\n    with patch.object(pay, 'pay', return_value=1):\n        assert pay.pay(5) == 1\n", TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "wrapping: other code of the project under the same patch", NOT_FLAGGED, "from unittest.mock import patch\n\nfrom shop import pay\n\n\ndef test_order():\n    with patch.object(pay, 'pay', return_value=1):\n        order = pay.Order()\n        order.close()\n        assert pay.pay(5) == 1\n", TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "strings: something that must not be there", NOT_FLAGGED, "from shop import pay\n\n\ndef test_order():\n    text = pay.pay(1)\n    if text:\n        assert 'secret' not in text\n", TEST),
    Form("TEST_PROVES_NOTHING/prints-verdict", "naming: the name tells of a failure of the past", NOT_FLAGGED, 'from shop import pay\n\n\ndef test_issue_512():\n    print(pay.pay(1))\n', TEST),
    Form("TEST_PROVES_NOTHING/prints-verdict", "strings: the docstring says that nothing may be raised", NOT_FLAGGED, "from shop import pay\n\n\ndef test_order():\n    '''Paying twice does not raise.'''\n    print(pay.pay(1))\n", TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "arguments: the client checks the status itself", NOT_FLAGGED, "def test_order_list(client):\n    client.get('/orders/', expected_status_code=200)\n", TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "strings: a comment says that nothing may be raised", NOT_FLAGGED, "def test_order_list(client):\n    # must not fail without orders\n    client.get('/orders/')\n", TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "naming: the function is the input of another test", NOT_FLAGGED, 'from shop import pay\n\n\ndef test_job():\n    pass\n\n\ndef test_order():\n    assert pay.pay(test_job)\n', TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "receiver: a field that may be empty", NOT_FLAGGED, "from shop import pay\n\n\ndef test_order(client):\n    answer = pay.pay(1)\n    if answer['policy'] is not None:\n        assert answer['policy'] in ('a', 'b')\n", TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "arguments: a refusal for another reason", NOT_FLAGGED, "from shop import pay\n\n\ndef test_order(client):\n    answer = client.get('/orders/')\n    if answer.status_code == 403:\n        assert answer.json()['code'] != 'quota'\n", TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "arguments: a success and something that must not be there", FLAGGED, "from shop import pay\n\n\ndef test_order(client):\n    answer = client.get('/orders/')\n    if answer.status_code == 200:  # <-\n        assert 'password' not in answer.json()\n", TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "strings: a condition on the form of a text", NOT_FLAGGED, "from shop import pay\n\n\ndef test_order(client):\n    text = str(pay.pay(1))\n    if '.' in text:\n        assert len(text.split('.')[1]) <= 3\n", TEST),
    Form("TEST_PROVES_NOTHING/check-under-condition", "naming: a comment beside the condition", NOT_FLAGGED, 'from shop import pay\n\n\ndef test_order():\n    rows = pay.pay(1)\n    if rows:  # none on a day without orders\n        assert rows[0].paid\n', TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: a class of the project takes the mock", NOT_FLAGGED, project('from unittest.mock import Mock, patch\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    item = api.make()\n    order = Order(item)\n    assert order.item is item\n')),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: the mock calls the project", NOT_FLAGGED, project('from unittest.mock import Mock, patch\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    api.find.side_effect = pay.pay\n    assert api.find(1) == 1\n')),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: a value of the project in the check", NOT_FLAGGED, project('from unittest.mock import Mock, patch\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    row = api.find(1)\n    assert row not in pay.TABLE\n')),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: the project keeps the mock, the test calls it", FLAGGED, project('from unittest.mock import Mock, patch\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    pay.api = api\n    api.find()\n    api.find.assert_called_once()  # <-\n')),
    Form("TEST_PROVES_NOTHING/own-stand-in", "iteration: the name gets another value in a loop", NOT_FLAGGED, project('from unittest.mock import Mock, patch\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    for api in pay.TABLE:\n        assert api.find() == 1\n')),
    Form("TEST_PROVES_NOTHING/replaced-itself", "wrapping: a class of the project around the call", NOT_FLAGGED, project("from unittest.mock import Mock, patch\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    with patch.object(pay, 'pay', return_value=1):\n        order = Order(pay.pay(3))\n        assert order.total == 2\n")),
    Form("TEST_PROVES_NOTHING/check-under-condition", "wrapping: a helper checks before", NOT_FLAGGED, project('from shop import pay\n\n\ndef look(value):\n    assert value is not None\n\n\ndef test_order():\n    rows = pay.pay(1)\n    look(rows)\n    if rows:\n        assert rows[0].paid\n')),
    Form("TEST_PROVES_NOTHING/check-under-condition", "wrapping: a fixture checks", NOT_FLAGGED, project('import pytest\n\nfrom shop import pay\n\n\n@pytest.fixture\ndef checked():\n    yield 1\n    assert pay.TABLE == []\n\n\ndef test_order(checked):\n    rows = pay.pay(1)\n    if rows:\n        assert rows[0].paid\n')),
    Form("TEST_PROVES_NOTHING/check-under-condition", "binding: the test skips itself", NOT_FLAGGED, project("import pytest\n\nfrom shop import pay\n\n\ndef test_order():\n    rows = pay.pay(1)\n    if not rows:\n        pytest.skip('no rows')\n    if rows:\n        assert rows[0].paid\n")),
    Form("TEST_PROVES_NOTHING/empty-test", "receiver: the class is skipped by its mark", NOT_FLAGGED, project("import pytest\n\n\nclass TestOrder:\n    pytestmark = pytest.mark.skip(reason='later')\n\n    def test_order(self):\n        pass\n")),
    Form("TEST_PROVES_NOTHING/empty-test", "iteration: a list of marks over several lines", NOT_FLAGGED, project("import pytest\n\npytestmark = [\n    pytest.mark.django_db,\n    pytest.mark.skip(reason='later'),\n]\n\n\ndef test_order():\n    pass\n")),
    Form("TEST_PROVES_NOTHING/empty-test", "receiver: the base class is skipped", NOT_FLAGGED, project("import unittest\n\n\n@unittest.skip('later')\nclass TestAll(unittest.TestCase):\n    pass\n\n\nclass TestOrder(TestAll):\n    def test_order(self):\n        pass\n")),
    Form("TEST_PROVES_NOTHING/empty-test", "receiver: setUp skips", NOT_FLAGGED, project("import unittest\n\n\nclass TestOrder(unittest.TestCase):\n    def setUp(self):\n        self.skipTest('later')\n\n    def test_order(self):\n        pass\n")),
    Form("TEST_PROVES_NOTHING/empty-test", "receiver: the class is no test class", NOT_FLAGGED, project('class TestOrder:\n    __test__ = False\n\n    def test_order(self):\n        pass\n')),
    Form("TEST_PROVES_NOTHING/empty-test", "wrapping: a fixture checks", NOT_FLAGGED, project("import pytest\n\n\n@pytest.fixture\ndef checked():\n    yield 1\n    assert 1 + 1 == 2\n\n\n@pytest.mark.usefixtures('checked')\ndef test_order():\n    pass\n")),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a fixture for every test checks", NOT_FLAGGED, project("import pytest\n\n\n@pytest.fixture(autouse=True)\ndef checked():\n    yield 1\n    assert 1 + 1 == 2\n\n\ndef test_order_list(client):\n    client.get('/orders/')\n")),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: helpers that call each other", NOT_FLAGGED, project("def first(client):\n    second(client)\n    final(client)\n\n\ndef second(client):\n    first(client)\n\n\ndef final(client):\n    assert client\n\n\ndef test_order_list(client):\n    first(client)\n    client.get('/orders/')\n\n\ndef test_order_page(client):\n    second(client)\n    client.get('/orders/1/')\n")),
    Form("TEST_PROVES_NOTHING/always-holds", "wrapping: two calls may differ", NOT_FLAGGED, project('def test_order(rows):\n    assert next(rows) is None or next(rows) is not None\n')),
    Form("TEST_PROVES_NOTHING/always-holds", "arguments: zero on the left", FLAGGED, project('from shop import pay\n\n\ndef test_order():\n    assert 0 <= len(pay.pay([]))  # <-\n')),
    Form("TEST_PROVES_NOTHING/message-for-value", "receiver: an assertTrue of the class itself", NOT_FLAGGED, project('class TestOrder:\n    def assertTrue(self, first, second):\n        assert first == second\n\n    def test_order(self):\n        self.assertTrue(1 + 1, 2)\n')),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: a function of the project in the mock", NOT_FLAGGED, project('from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    api = Mock()\n    api.find = pay.pay\n    assert api.find(1) == 1\n')),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: a function of the project in the call of Mock", NOT_FLAGGED, project('from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    api = Mock(find=pay.pay)\n    assert api.find(1) == 1\n')),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: side_effect in a dictionary", NOT_FLAGGED, project("from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    api = Mock(**{'find.side_effect': pay.pay})\n    assert api.find(1) == 1\n")),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: a value of the project under a local name", NOT_FLAGGED, project('from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    api = Mock()\n    table = pay.TABLE\n    row = api.find(1)\n    assert row not in table\n')),
    Form("TEST_PROVES_NOTHING/replaced-itself", "iteration: the replaced function is called twice", FLAGGED, project("from unittest.mock import Mock, patch\n\nfrom shop import pay\n\n\ndef test_order():\n    with patch.object(pay, 'pay', return_value=1):\n        assert pay.pay(5) == 1  # <-\n        assert pay.pay(6) == 1\n")),
    Form("TEST_PROVES_NOTHING/check-under-condition", "binding: a nested function gives the value", NOT_FLAGGED, project('from shop import pay\n\n\ndef test_order():\n    rows = pay.pay(1)\n\n    def grow(value):\n        nonlocal rows\n        rows = value\n\n    grow([2])\n    if rows:\n        assert rows[0] == 2\n')),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a fixture named in pytestmark checks", NOT_FLAGGED, project("import pytest\n\npytestmark = [pytest.mark.usefixtures('checked')]\n\n\n@pytest.fixture\ndef checked():\n    yield 1\n    assert 1 + 1 == 2\n\n\ndef test_order_list(client):\n    client.get('/orders/')\n")),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a fixture for every test only waits", FLAGGED, project("import pytest\n\nfrom shop import pay\n\n\n@pytest.fixture(autouse=True)\ndef ready():\n    pay.wait_for_orders()\n\n\ndef test_order_list(client):  # <-\n    client.get('/orders/')\n")),
    Form("TEST_PROVES_NOTHING/empty-test", "receiver: setUp skips under a condition", FLAGGED, project("import unittest\n\nfrom shop import pay\n\n\nclass TestOrder(unittest.TestCase):\n    def setUp(self):\n        if not pay.TABLE:\n            self.skipTest('later')\n\n    def test_order(self):  # <-\n        pass\n")),
    Form("TEST_PROVES_NOTHING/empty-test", "receiver: a test class below one that is none", FLAGGED, project('class All:\n    __test__ = False\n\n\nclass TestOrder(All):\n    __test__ = True\n\n    def test_order(self):  # <-\n        pass\n')),
    Form("TEST_PROVES_NOTHING/replaced-itself", "arguments: the real function gives the value of the mock", NOT_FLAGGED, project("import time\nfrom unittest.mock import patch\n\nfrom shop import pay\n\n\ndef test_order():\n    with patch('time.time', return_value=time.time() + 4000):\n        assert pay.pay(5) == 5\n")),
    Form("TEST_PROVES_NOTHING/always-holds", "naming: the comment says that the call alone is the test", NOT_FLAGGED, 'from shop import pay\n\n\ndef test_order():\n    found = pay.pay([1])\n    # an empty answer is fine, it must not crash\n    assert len(found) >= 0\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "binding: another line compares the same list", NOT_FLAGGED, 'from shop import pay\n\n\ndef test_order():\n    found = pay.pay([1])\n    assert len(found) >= 0\n    assert 2 not in found\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "binding: another line only names its type", FLAGGED, 'from shop import pay\n\n\ndef test_order():\n    found = pay.pay([1])\n    assert isinstance(found, list)\n    assert len(found) >= 0  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/message-for-value", "naming: the runner does not open the file", NOT_FLAGGED, 'import unittest\n\nfrom shop import pay\n\n\nclass TestOrder(unittest.TestCase):\n    def test_order(self):\n        self.assertTrue(pay.pay(1), 1)\n', 'tests/_test_shop.py'),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: a skipped test", NOT_FLAGGED, "from unittest.mock import Mock\n\nimport pytest\n\n\n@pytest.mark.skip(reason='later')\ndef test_order():\n    pay = Mock(return_value=5)\n    assert pay(1) == 5\n", TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "naming: the comment names the test that covers it", NOT_FLAGGED, 'def test_refund():\n    """Refund of an order."""\n    # Already tested in test_order\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "naming: a stub of a generator", NOT_FLAGGED, '"""\n    Shop API\n\n    Generated by: https://openapi-generator.tech\n"""\n\n\ndef test_refund():\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "arguments: named after its fixture", NOT_FLAGGED, 'def test_order(order):\n    """The fixture exists."""\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "naming: that the module loads is the test", NOT_FLAGGED, 'from shop import pay\n\n\ndef test_imports():\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "binding: the call only gives the answer of the mock", NOT_FLAGGED, project("from unittest.mock import patch\n\nfrom shop import pay\n\n\ndef test_order():\n    order = pay.Order(None)\n    with patch('shop.pay.pay') as paid:\n        paid.return_value = pay.pay(1)\n        assert order.item is None\n")),
    Form("TEST_PROVES_NOTHING/message-for-value", "path: a file the package of the tests imports", FLAGGED, {"tests/__init__.py": "from .orders import *\n", "tests/orders.py": 'import unittest\n\n\nclass TestOrder(unittest.TestCase):\n    def test_order(self):\n        self.assertTrue(len([1]), 1)  # <-\n'}, "tests/orders.py"),
    Form("TEST_PROVES_NOTHING/empty-test", "path: the application is named support", FLAGGED, 'def test_ticket():  # <-\n    pass\n', 'support/tests/test_ticket.py'),
    Form("TEST_PROVES_NOTHING/always-holds", "arguments: a row of the test is named skip", FLAGGED, "import pytest\n\nfrom shop import pay\n\n\n@pytest.mark.parametrize('skip, limit', [(0, 10), (5, 10)])\ndef test_page(skip, limit):\n    found = pay.pay([skip])\n    assert len(found) >= 0  # <-\n", TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "binding: the name got another list since", FLAGGED, 'from shop import pay\n\n\ndef test_order():\n    found = pay.pay([1])\n    assert found == [1]\n    found = pay.pay([2])\n    assert len(found) >= 0  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "iteration: twice nothing", FLAGGED, 'from shop import pay\n\n\ndef test_order():\n    found = pay.pay([1])\n    assert 0 <= len(found)  # <-\n    assert len(found) >= 0  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "naming: an error of the business", FLAGGED, 'from shop import pay\n\n\ndef test_order():\n    # orders that did not fail are left out\n    found = pay.pay([1])\n    assert len(found) >= 0  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "binding: the comment belongs to the test before", FLAGGED, 'from shop import pay\n\n\ndef test_one():\n    # must not crash\n    pay.pay(None)\n\n\ndef test_order():\n    found = pay.pay([1])\n    assert len(found) >= 0  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "wrapping: the body is skipped", NOT_FLAGGED, "import pytest\n\nfrom shop import pay\n\n\ndef test_order():\n    pytest.skip('later')\n    found = pay.pay([1])\n    assert len(found) >= 0\n", TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "naming: the name says that nothing is raised", NOT_FLAGGED, 'from shop import pay\n\n\ndef test_order_does_not_raise():\n    found = pay.pay([1])\n    assert len(found) >= 0\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "naming: covered and import as words of the business", FLAGGED, 'def test_total_covered_by_insurance():  # <-\n    pass\n\n\ndef test_import_orders_from_csv():  # <-\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "naming: generated as a word of the business", FLAGGED, '"""Tests of the invoice generated by the shop."""\n\n\ndef test_total():  # <-\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/message-for-value", "path: named in python_files", FLAGGED, {"pytest.ini": "[pytest]\npython_files = check_*.py *_tests.py\n", "tests/order_tests.py": 'import unittest\n\nfrom shop import pay\n\n\nclass OrderTests(unittest.TestCase):\n    def test_order(self):\n        self.assertTrue(pay.pay(1), 1)  # <-\n'}, "tests/order_tests.py"),
    Form("TEST_PROVES_NOTHING/message-for-value", "path: a test file of another folder imports it", FLAGGED, {"tests/unit/test_order.py": "from tests.base import (\n    OrderTests,\n)\n", "tests/base.py": 'import unittest\n\nfrom shop import pay\n\n\nclass OrderTests(unittest.TestCase):\n    def test_order(self):\n        self.assertTrue(pay.pay(1), 1)  # <-\n'}, "tests/base.py"),
    Form("TEST_PROVES_NOTHING/message-for-value", "path: only a module of the project has that name", NOT_FLAGGED, {"tests/test_a.py": "from shop import orders\n", "tests/orders.py": 'import unittest\n\nfrom shop import pay\n\n\nclass OrderTests(unittest.TestCase):\n    def test_order(self):\n        self.assertTrue(pay.pay(1), 1)\n'}, "tests/orders.py"),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: a class Mock of the project", NOT_FLAGGED, {"shop/__init__.py": "", "shop/test_tools.py": "class Mock:\n    def __init__(self, return_value=None):\n        self.return_value = return_value\n\n    def __call__(self, *args):\n        return self.return_value\n", TEST: "from shop.test_tools import Mock\n\n\ndef test_order():\n    pay = Mock(return_value=5)\n    assert pay(1) == 5\n"}),
    Form("TEST_PROVES_NOTHING/always-holds", "receiver: the list is changed between the lines", FLAGGED, 'from shop import pay\n\n\ndef test_order():\n    found = pay.pay([1])\n    assert found == [1]\n    found.clear()\n    assert len(found) >= 0  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "naming: failed orders in the comment", FLAGGED, 'from shop import pay\n\n\ndef test_order():\n    # must not return failed orders\n    found = pay.pay([1])\n    assert len(found) >= 0  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "naming: covers and checked in as words of the business", FLAGGED, 'def test_guest():  # <-\n    """A guest that has already checked in is refused."""\n\n\ndef test_refund():  # <-\n    """This test covers the refund, verified with the latest code."""\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "helpers: nine that call each other and check nothing", FLAGGED, 'import pytest\n\nfrom shop import state\n\n\ndef step_1():\n    step_2()\n\n\ndef step_2():\n    step_3()\n\n\ndef step_3():\n    step_4()\n\n\ndef step_4():\n    step_5()\n\n\ndef step_5():\n    step_6()\n\n\ndef step_6():\n    step_7()\n\n\ndef step_7():\n    step_8()\n\n\ndef step_8():\n    step_9()\n\n\ndef step_9():\n    state()\n\n\n@pytest.fixture\ndef around():\n    yield\n    step_1()\n\n\ndef test_middle():\n    step_5()\n\n\ndef test_total(around):  # <-\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "helpers: the ninth that is called one after the other checks", NOT_FLAGGED, 'import pytest\n\nfrom shop import state\n\n\ndef step_1():\n    step_2()\n\n\ndef step_2():\n    step_3()\n\n\ndef step_3():\n    step_4()\n\n\ndef step_4():\n    step_5()\n\n\ndef step_5():\n    step_6()\n\n\ndef step_6():\n    step_7()\n\n\ndef step_7():\n    step_8()\n\n\ndef step_8():\n    step_9()\n\n\ndef step_9():\n    assert state()\n\n\n@pytest.fixture\ndef around():\n    yield\n    step_1()\n\n\ndef test_middle():\n    step_5()\n\n\ndef test_total(around):\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "fixture: replaces the one of the folder above, which checks", NOT_FLAGGED, {'tests/conftest.py': 'import pytest\n\nfrom shop import state\n\n\n@pytest.fixture\ndef order():\n    assert state()\n', 'tests/api/conftest.py': 'import pytest\n\nfrom shop import state\n\n\n@pytest.fixture\ndef order(order):\n    pass\n', 'tests/api/test_order.py': 'def test_total(order):\n    pass\n'}),
    Form("TEST_PROVES_NOTHING/empty-test", "fixture: replaces the one of the folder above, neither checks", FLAGGED, {'tests/conftest.py': 'import pytest\n\nfrom shop import state\n\n\n@pytest.fixture\ndef order():\n    state()\n', 'tests/api/conftest.py': 'import pytest\n\nfrom shop import state\n\n\n@pytest.fixture\ndef order(order):\n    pass\n', 'tests/api/test_order.py': 'def test_total(order):  # <-\n    pass\n'}),
    Form("TEST_PROVES_NOTHING/empty-test", "mark: a number too long to be written in decimal", FLAGGED, 'import pytest\n\n\n@pytest.mark.timeout(0x' + 'f' * 4400 + ')\ndef test_long():\n    assert 1 + 1 == 2\n\n\ndef test_total():  # <-\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/always-holds", "mark: a number too long to be written in decimal", FLAGGED, 'import pytest\n\nfrom shop import rows\n\n\n@pytest.mark.timeout(0b' + '1' * 14400 + ')\ndef test_long():\n    assert rows()\n\n\ndef test_total():\n    assert len(rows()) >= 0  # <-\n', TEST),
    Form("TEST_PROVES_NOTHING/empty-test", "fixture: calls the one of a plugin that it replaces", NOT_FLAGGED, 'import pytest\n\n\n@pytest.fixture\ndef live_server(live_server):\n    live_server()\n\n\ndef test_total(live_server):\n    pass\n', TEST),
    Form("TEST_PROVES_NOTHING/message-for-value", "path: imported over a second module", FLAGGED, {"tests/test_order.py": "from tests.common import OrderTests\n", "tests/common.py": "from base import OrderTests\n", "tests/base.py": 'import unittest\n\nfrom shop import pay\n\n\nclass OrderTests(unittest.TestCase):\n    def test_order(self):\n        self.assertTrue(pay.pay(1), 1)  # <-\n'}, "tests/base.py"),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: a decorator of the project around a nested function", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock(side_effect=[ValueError, 1])\n\n    @pay.retry(times=2)\n    def fetch():\n        return api()\n    assert fetch() == 1\n    assert api.call_count == 2\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: an object of the project as context manager", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    step = Mock(side_effect=ValueError)\n    with pay.swallow():\n        step()\n    step.assert_called_once()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: a second manager beside pytest.raises", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    step = Mock(side_effect=KeyError)\n    with pytest.raises(KeyError), pay.ignore_errors():\n        step()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: the fixture gives a real object or a mock", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture(params=['real', 'fake'])\ndef gateway(request):\n    if request.param == 'real':\n        found = pay.Gateway()\n    else:\n        found = Mock()\n        found.fetch.return_value = 2\n    return found\n\n\ndef test_order(gateway):\n    assert gateway.fetch() == 2\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: the mock hands out an object whose field the project computes", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    repo = Mock()\n    repo.get.return_value = Order(Mock(price=2))\n    assert repo.get(1).total == 4\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: side_effect is a class of the project", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    make = Mock(side_effect=Order)\n    assert make(5).item == 5\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "iteration: a loop over an object of the project", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    for _ in pay.Attempts(3):\n        api()\n    assert api.call_count == 3\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: a value of the project in a list", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    api.rows.return_value = [1]\n    totals = []\n    for row in api.rows():\n        totals.append(pay.pay(row))\n    assert totals == [1]\n    api.rows.assert_called_once()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: parametrize fills a fixture", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture\ndef service(request):\n    return pay.service(request.param)\n\n\n@pytest.mark.parametrize('service', ['eu', 'us'], indirect=True)\ndef test_order(service):\n    api = Mock()\n    api.rate.return_value = 3\n    assert service.quote(api.rate()) == 6\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: a real method hangs on the mock", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture\ndef core():\n    found = Mock()\n    found.pay = pay.Gateway.pay.__get__(found)\n    return found\n\n\ndef test_order(core):\n    core.send.side_effect = ValueError\n    with pytest.raises(ValueError):\n        core.pay()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: a helper gives the mock beside a real object", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef made():\n    api = Mock()\n    return pay.service(api), api\n\n\ndef test_order():\n    service, api = made()\n    service.run()\n    api.find.assert_called_once()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "naming: a fixture makes the mock", FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture\ndef api():\n    found = Mock()\n    found.find.return_value = 1\n    return found\n\n\ndef test_order(api):\n    found = api.find(5)\n    assert found == 1  # <-\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: pytest.raises around the call of the mock", FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    api.find.side_effect = ValueError\n    with pytest.raises(ValueError):  # <-\n        api.find()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: setUp makes the mock, the class takes it", FLAGGED, busy('import unittest\nfrom unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\nclass OrderTest(unittest.TestCase):\n    def setUp(self):\n        self.api = Mock()\n        self.api.find.return_value = 1\n\n    def test_order(self):\n        self.assertEqual(self.api.find(5), 1)  # <-\n'), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "receiver: a method of an object, replaced on the class", FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    order = Order(5)\n    with patch.object(Order, 'send', return_value=1):\n        assert order.send() == 1  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "receiver: another object of the class", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    first, second = Order(1), Order(2)\n    first.send = Mock(return_value=0)\n    assert second.send() == 1\n'), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "binding: monkeypatch with a lambda", FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order(monkeypatch):\n    monkeypatch.setattr(pay, 'pay', lambda order: 1)\n    assert pay.pay(5) == 1  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "binding: monkeypatch is undone before the call", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order(monkeypatch):\n    monkeypatch.setattr(pay, 'pay', lambda order: 1)\n    monkeypatch.undo()\n    assert pay.pay(5) == 5\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "binding: the module kept the function before the patch", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\nREAL = pay.pay\n\n\n@pytest.fixture(autouse=True)\ndef no_pay(monkeypatch):\n    monkeypatch.setattr(pay, 'pay', lambda order: None)\n\n\ndef test_order():\n    assert REAL(5) == 5\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "wrapping: the fixture for every test leaves this one out", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture(autouse=True)\ndef no_pay(monkeypatch, request):\n    if request.node.name == 'test_order':\n        return\n    monkeypatch.setattr(pay, 'pay', lambda order: None)\n\n\ndef test_order():\n    assert pay.pay(5) == 5\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "naming: the test asks whether the real function is kept away", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture(autouse=True)\ndef no_pay(monkeypatch):\n    monkeypatch.setattr(pay, 'pay', lambda order: None)\n\n\ndef test_the_suite_cannot_pay():\n    assert pay.pay(5) is None\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "wrapping: the function is called without the patch too", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    with patch.object(pay, 'pay', return_value=1):\n        assert pay.pay(5) == 1\n    assert pay.pay(5) == 5\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "iteration: requests in a loop", FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order_list(client):  # <-\n    for number in (1, 2):\n        client.get('/orders/', number)\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a helper sends the request", FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef asked(client):\n    return client.get('/orders/')\n\n\ndef test_order_list(client):  # <-\n    asked(client)\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: a client of WebTest fails by itself", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\nfrom webtest import TestApp\n\n\ndef test_order_list():\n    client = TestApp(pay)\n    client.get('/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "arguments: only a print reads the answer", FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order_list(client):  # <-\n    answer = client.get('/orders/')\n    print(answer.status_code)\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: a value of the project goes into a list of the class", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\nclass TestOrder:\n    def setup_method(self):\n        self.totals = []\n\n    def test_order(self):\n        api = Mock()\n        api.rate.return_value = 3\n        self.totals.append(pay.service(None).quote(api.rate()))\n        assert self.totals == [6]\n        api.rate.assert_called_once()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "binding: a nested function fills the list", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    totals = []\n\n    def add(price):\n        totals.append(pay.pay(price))\n    add(api.price())\n    assert totals\n    api.price.assert_called_once()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: the output shows what the project gives", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order(capsys):\n    api = Mock()\n    print(pay.pay(api.price()))\n    assert capsys.readouterr().out\n    api.price.assert_called_once()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: the rows of a fixture are objects of the project", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture(params=[pay.service(1), pay.service(2)])\ndef service(request):\n    return request.param\n\n\ndef test_order(service):\n    api = Mock()\n    api.rate.return_value = 3\n    assert service.quote(api.rate()) == 6\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: indirect as the third argument of parametrize", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture\ndef service(request):\n    return pay.service(request.param)\n\n\n@pytest.mark.parametrize('service', ['eu', 'us'], True)\ndef test_order(service):\n    api = Mock()\n    api.rate.return_value = 3\n    assert service.quote(api.rate()) == 6\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: a mock only when the real object cannot be made", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture\ndef gateway():\n    try:\n        found = pay.Gateway()\n    except OSError:\n        found = Mock()\n        found.fetch.return_value = 2\n    return found\n\n\ndef test_order(gateway):\n    assert gateway.fetch() == 2\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: tearDown checks", NOT_FLAGGED, busy('import unittest\nfrom unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\nclass OrderTest(unittest.TestCase):\n    def tearDown(self):\n        self.assertEqual(self.order.total, 6)\n\n    def test_order(self):\n        self.order = Order(Mock(price=3))\n        api = Mock()\n        api.find()\n        api.find.assert_called_once()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: the error is caught by its base class", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock(side_effect=pay.TooLateError)\n    with pytest.raises(pay.PayError):\n        api()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: a property of the project calls the mock", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    seen = Mock()\n    status = pay.Status()\n    status.listeners = [seen]\n    seen('first')\n    status.value = 'paid'\n    assert seen.call_count == 2\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "wrapping: the mock is deleted before the call", NOT_FLAGGED, busy('from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    order = Order(1)\n    order.send = Mock(return_value=5)\n    del order.send\n    assert order.send() == 1\n'), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "receiver: the constructor wraps the method that is replaced", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    with patch.object(pay.Memo, 'fetch', return_value=5):\n        memo = pay.Memo()\n        assert memo.fetch() == 6\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "wrapping: a fixture holds the patch open", FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture\ndef fixed():\n    with patch('shop.pay.pay', return_value=1) as found:\n        yield found\n\n\ndef test_order(fixed):\n    assert pay.pay(5) == 1  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "naming: usefixtures asks for the patch", FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture\ndef fixed(monkeypatch):\n    monkeypatch.setattr(pay, 'pay', lambda order: 1)\n\n\n@pytest.mark.usefixtures('fixed')\ndef test_order():\n    assert pay.pay(5) == 1  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: the function that answers checks the request", NOT_FLAGGED, busy("import httpx\nfrom unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef answer(request):\n    assert request.url.path == '/orders/'\n    return httpx.Response(200)\n\n\nclient = httpx.Client(transport=httpx.MockTransport(answer))\n\n\ndef test_order_list():\n    client.get('/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "naming: a fixture asks for one that checks the requests", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\n@pytest.fixture\ndef upstream(httpx_mock):\n    httpx_mock.add_response(url='/orders/')\n\n\ndef test_order_list(client, upstream):\n    client.get('/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "arguments: the function that must not run raises", NOT_FLAGGED, busy("from unittest.mock import AsyncMock, Mock, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order_list(client, monkeypatch):\n    monkeypatch.setattr(pay, 'pay', Mock(side_effect=AssertionError))\n    client.get('/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: put of a class of the project is no request", NOT_FLAGGED, busy("from shop import pay\n\n\ndef test_order_put():\n    client = pay.FileClient()\n    client.put('/tmp/order', '/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/replaced-itself", "receiver: another class called Client is patched, not the one of the test case", NOT_FLAGGED, busy("from django.test import TestCase\nfrom unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\nclass OrderTest(TestCase):\n    @patch('shop.pay.Client.get', return_value=[1])\n    def test_order(self, found):\n        answer = self.client.get('/orders/')\n        self.assertEqual(answer.json(), [2])\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: a flag set when the project says so", NOT_FLAGGED, busy('from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    api = Mock()\n    api.price.return_value = 3\n    found = False\n    for price in api.prices():\n        if pay.pay(price) == 3:\n            found = True\n    assert found\n    api.prices.assert_called_once()\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "wrapping: a helper decides by the value of the project", NOT_FLAGGED, busy("from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef label(basket):\n    if basket:\n        return 'big'\n    return 'small'\n\n\ndef test_order():\n    api = Mock()\n    api.price.return_value = 3\n    assert label(Order(api.price())) == 'big'\n    api.price.assert_called_once()\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: subscribe calls the function at once", NOT_FLAGGED, busy("from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    seen = Mock()\n    seen('first')\n    pay.Bus().subscribe(seen)\n    assert seen.call_count == 2\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: the project only keeps the function, the test calls it", FLAGGED, busy("from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    seen = Mock()\n    pay.QuietBus().subscribe(seen)\n    seen('paid')\n    seen.assert_called_once_with('paid')  # <-\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "iteration: next() runs the object of the project", NOT_FLAGGED, busy("from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    step = Mock()\n    step('warm')\n    stream = pay.Stream(step)\n    next(stream)\n    assert step.call_count == 2\n"), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: the mock shows what the project has put into the object", NOT_FLAGGED, busy('from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    session = Mock()\n    session.add(Order(Mock(price=2)))\n    assert session.add.call_args.args[0].total == 4\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "receiver: len() of the mock", FLAGGED, busy('from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    from unittest.mock import MagicMock\n    books = MagicMock()\n    books.__len__.return_value = 2\n    assert len(books) == 2  # <-\n'), TEST),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: the answers of the mock stand in a list with a name", FLAGGED, busy('from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order():\n    answers = [ValueError(), 4]\n    api = Mock(side_effect=answers)\n    with pytest.raises(ValueError):  # <-\n        api()\n    assert api() == 4\n'), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: a client made in the same line", FLAGGED, busy("from fastapi.testclient import TestClient\nfrom unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order_list():  # <-\n    TestClient(pay.app).get('/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: a client of the project looks at the answer itself", NOT_FLAGGED, busy("from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order_list():\n    pay.Client(pay.app).get('/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "binding: the answer is only taken apart", FLAGGED, busy("from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order_list(client):  # <-\n    answer = client.get('/orders/')\n    body = answer.json()\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "binding: the answer stays on the test object, another method reads it", NOT_FLAGGED, busy("import unittest\nfrom unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\nclass OrderTest(unittest.TestCase):\n    def tearDown(self):\n        print(self.answer.status_code)\n\n    def test_order_list(self):\n        self.answer = self.client.get('/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "iteration: a helper that only sends", FLAGGED, busy("from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef ask_twice(client):\n    for _ in range(2):\n        client.get('/orders/')\n\n\ndef test_order_list(client):  # <-\n    ask_twice(client)\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a block of the project may fail at its end", NOT_FLAGGED, busy("from unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef test_order_list(client):\n    with pay.swallow():\n        client.get('/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "arguments: the handler raises when the request is wrong", NOT_FLAGGED, busy("import httpx\nfrom unittest.mock import Mock, call, patch\n\nimport pytest\n\nfrom shop import pay\nfrom shop.pay import Order\n\n\ndef answer(request):\n    if 'token' not in request.headers:\n        raise ValueError('no token')\n    return httpx.Response(200)\n\n\n@pytest.fixture\ndef client():\n    return httpx.Client(transport=httpx.MockTransport(answer))\n\n\ndef test_order_list(client):\n    client.get('/orders/')\n"), TEST),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a neighbour has a fixture that checks", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/conftest.py': 'import pytest\n\n\n@pytest.fixture\ndef get_ok(client):\n    def get(path):\n        assert client.get(path).ok\n    return get\n', 'tests/test_shop.py': "def test_order_list(client):  # <-\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a method beside it checks, the test does not call it", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from django.test import TestCase\n\n\nclass OrderTests(TestCase):\n    def ok(self, answer):\n        self.assertEqual(answer.status_code, 200)\n\n    def test_order_list(self):  # <-\n        self.client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a function beside it checks an attribute of its name", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "def ok(answer):\n    assert answer.ok\n    return answer\n\n\ndef test_order(client):\n    ok(client.get('/orders/1/'))\n\n\ndef test_order_list(client):  # <-\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a fixture nobody asked for raises at its end", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/conftest.py': 'import pytest\n\n\n@pytest.fixture\ndef log(app):\n    yield app.errors\n    if app.errors:\n        raise RuntimeError(app.errors)\n', 'tests/test_shop.py': "def test_order_list(client):  # <-\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a fixture around every test raises at its end", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/conftest.py': 'import pytest\n\n\n@pytest.fixture(autouse=True)\ndef log(app):\n    yield app.errors\n    if app.errors:\n        raise RuntimeError(app.errors)\n', 'tests/test_shop.py': "def test_order_list(client):\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: the class uses a fixture that raises at its end", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/conftest.py': 'import pytest\n\n\n@pytest.fixture\ndef log(app):\n    yield app.errors\n    if app.errors:\n        raise RuntimeError(app.errors)\n', 'tests/test_shop.py': "import pytest\n\n\n@pytest.mark.usefixtures('log')\nclass TestOrders:\n    def test_order_list(self, client):\n        client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "arguments: a view of the test file at the application of the fixture", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/conftest.py': 'import pytest\n\nfrom shop import app\n\n\n@pytest.fixture\ndef client():\n    return app.test_client()\n', 'tests/test_shop.py': "from flask import g\n\nfrom shop import app\n\n\n@app.route('/orders/')\ndef orders():\n    assert g.user\n    return ''\n\n\ndef test_order_list(client):\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "arguments: a view of the test file that is registered by a call", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from flask import g\n\nfrom shop import app\n\n\ndef orders():\n    assert g.user\n    return ''\n\n\napp.add_url_rule('/orders/', view_func=orders)\n\n\ndef test_order_list():\n    app.test_client().get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: the class names a strict client of the tests", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from django.test import Client, TestCase\n\n\nclass Strict(Client):\n    def request(self, **more):\n        answer = super().request(**more)\n        assert answer.status_code < 400\n        return answer\n\n\nclass OrderTests(TestCase):\n    client_class = Strict\n\n    def test_order_list(self):\n        self.client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "call: the verb is an argument of a helper", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from django.test import TestCase\n\n\nclass OrderTests(TestCase):\n    def send(self, verb, path):\n        return getattr(self.client, verb)('/api/' + path)\n\n    def test_order_list(self):  # <-\n        self.send('get', 'orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "call: requests.request", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "import requests\n\n\ndef test_order_list():  # <-\n    requests.request('GET', 'http://localhost:8000/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: a page object from a fixture", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/conftest.py': "import pytest\n\n\nclass Web:\n    def __init__(self, client):\n        self.client = client\n\n    def open(self, name):\n        return self.client.get('/' + name)\n\n\n@pytest.fixture\ndef web(client):\n    return Web(client)\n", 'tests/test_shop.py': "def test_order_list(web):  # <-\n    web.open('orders/')\n"}),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: the error is given in a dictionary", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from unittest.mock import Mock\n\nimport pytest\n\n\ndef test_down():\n    api = Mock(**{'get.side_effect': TimeoutError})\n    with pytest.raises(TimeoutError):  # <-\n        api.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: side_effect is a lambda that only gives a value", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from unittest.mock import Mock\n\n\ndef test_name():\n    find = Mock(side_effect=lambda name: name + '!')\n    assert find('a') == 'a!'  # <-\n"}),
    Form("TEST_PROVES_NOTHING/own-stand-in", "arguments: side_effect is a lambda that calls the project", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from unittest.mock import Mock\n\nfrom shop import pay\n\n\ndef test_name():\n    find = Mock(side_effect=lambda name: pay.pay(name))\n    assert find('a') == 'a'\n"}),
    Form("TEST_PROVES_NOTHING/replaced-itself", "path: a module of the project is called test_key", NOT_FLAGGED, {'shop/__init__.py': '', 'shop/queue.py': 'def push(item):\n    return item\n', 'shop/test_key.py': "from shop.queue import push\n\n\ndef send(item):\n    push.apply_async([item], queue='mail')\n", 'tests/__init__.py': '', 'tests/test_shop.py': "from unittest.mock import patch\n\nfrom shop.test_key import send\n\n\ndef test_send():\n    with patch('shop.test_key.push') as push:\n        send('a')\n    push.apply_async.assert_called_once_with(['a'], queue='mail')\n"}),
    Form("TEST_PROVES_NOTHING/replaced-itself", "receiver: the object is of a class below that overrides the method", NOT_FLAGGED, {'shop/__init__.py': '', 'shop/pay.py': 'class Model:\n    def invoke(self, text):\n        return text\n\n\nclass Limited(Model):\n    def invoke(self, text):\n        self.hold = text\n        return super().invoke(text)\n\n\ndef get_model(limited) -> Model:\n    return Limited() if limited else Model()\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from unittest.mock import patch\n\nimport pytest\n\nfrom shop.pay import Model, get_model\n\n\ndef test_down():\n    model = get_model(True)\n    with patch.object(Model, 'invoke', side_effect=RuntimeError('down')), pytest.raises(RuntimeError):\n        model.invoke('a')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: teardown_module looks at what was sent", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\nengine = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from shop import app\n\nseen = []\n\n\ndef teardown_module():\n    assert seen\n\n\ndef test_order_list():\n    app.test_client().get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "arguments: the address table is a module of the tests", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\nengine = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/urls.py': "from django.http import HttpResponse\nfrom django.urls import path\n\n\ndef orders(request):\n    assert request.user\n    return HttpResponse()\n\n\nurlpatterns = [path('orders/', orders)]\n", 'tests/test_shop.py': "from django.test import TestCase, override_settings\n\n\n@override_settings(ROOT_URLCONF='tests.urls')\nclass OrderTests(TestCase):\n    def test_order_list(self):\n        self.client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "arguments: the address table is the test file itself", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\nengine = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from django.http import HttpResponse\nfrom django.urls import path\n\n\ndef orders(request):\n    assert request.user\n    return HttpResponse()\n\n\nurlpatterns = [path('orders/', orders)]\n\n\nfrom django.test import TestCase, override_settings\n\n\n@override_settings(ROOT_URLCONF=__name__)\nclass OrderTests(TestCase):\n    def test_order_list(self):\n        self.client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a fixture of a plugin of the tests", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\nengine = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/conftest.py': "pytest_plugins = ['tests.web']\n", 'tests/web.py': 'import pytest\n\nfrom shop import app\n\n\n@pytest.fixture\ndef client():\n    yield app.test_client()\n    if app.errors:\n        raise RuntimeError(app.errors)\n', 'tests/test_shop.py': "def test_order_list(client):\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a hook of the runner", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\nengine = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/conftest.py': 'import pytest\n\nfrom shop import app\n\n\n@pytest.hookimpl(hookwrapper=True)\ndef pytest_runtest_call(item):\n    yield\n    if app.errors:\n        raise RuntimeError(app.errors)\n', 'tests/test_shop.py': "def test_order_list(client):\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a listener that is registered when conftest is read", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\nengine = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/conftest.py': "from sqlalchemy import event\n\nfrom shop import engine\n\n\n@event.listens_for(engine, 'before_cursor_execute')\ndef count(connection, cursor, statement, *rest):\n    assert 'DELETE' not in statement\n", 'tests/test_shop.py': "def test_order_list(client):\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: a block of the test file that raises at its end", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\nengine = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "import contextlib\n\nfrom django.test import TestCase\n\n\n@contextlib.contextmanager\ndef few(most):\n    seen = []\n    yield seen\n    if len(seen) > most:\n        raise RuntimeError(seen)\n\n\nclass OrderTests(TestCase):\n    def setUp(self):\n        self.enterContext(few(2))\n\n    def test_order_list(self):\n        self.client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "wrapping: the base class runs every test in a block that checks", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\nengine = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/base.py': 'from django.test import TestCase\n\n\nclass Counted(TestCase):\n    def run(self, result=None):\n        with self.assertNumQueries(3):\n            return super().run(result)\n', 'tests/test_shop.py': "from tests.base import Counted\n\n\nclass OrderTests(Counted):\n    def test_order_list(self):\n        self.client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "arguments: the name of the fixture is made up at run time", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\nengine = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "import pytest\n\n\n@pytest.mark.parametrize('kind', ['web', 'api'])\ndef test_order_list(request, kind):\n    client = request.getfixturevalue(kind + '_client')\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: made in one expression, a block of conftest checks for others", FLAGGED, {'shop/__init__.py': '', 'tests/__init__.py': '', 'tests/conftest.py': 'import contextlib\n\n\n@contextlib.contextmanager\ndef ok(client):\n    yield client\n    assert client.errors == []\n', 'tests/test_shop.py': "from flask import Flask\n\n\ndef test_order_list():  # <-\n    client = Flask('shop').test_client()\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "naming: the client is called test_client", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from fastapi.testclient import TestClient\n\nfrom shop import app\n\ntest_client = TestClient(app)\n\n\ndef test_order_list():  # <-\n    test_client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "naming: a function test_order that the test calls may check", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from fastapi.testclient import TestClient\n\nfrom shop import app\n\n\ndef test_order(client):\n    assert client.get('/orders/1/').status_code == 200\n\n\ndef test_order_list():\n    client = TestClient(app)\n    test_order(client)\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "call: a helper keeps the answer and gives it back", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from fastapi.testclient import TestClient\n\nfrom shop import app\n\nclient = TestClient(app)\n\n\ndef fetch(path):\n    response = client.get(path)\n    return response\n\n\ndef test_order_list():  # <-\n    fetch('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "call: a helper that looks at the answer it gives back", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from fastapi.testclient import TestClient\n\nfrom shop import app\n\nclient = TestClient(app)\n\n\ndef fetch(path):\n    response = client.get(path)\n    assert response.status_code == 200\n    return response\n\n\ndef test_order_list():\n    fetch('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "call: the answer is unpacked and dropped", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from shop import app\n\n\ndef test_order_list():  # <-\n    request, response = app.test_client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "call: the answer is unpacked and one part is compared", NOT_FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from shop import app\n\n\ndef test_order_list():\n    request, response = app.test_client.get('/orders/')\n    assert response.status == 200\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: the client of a module called testing", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from falcon import testing\n\nfrom shop import app\n\n\ndef test_order_list():  # <-\n    client = testing.TestClient(app)\n    client.get('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: fetch of a tornado test case", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from tornado.testing import AsyncHTTPTestCase\n\nfrom shop import app\n\n\nclass OrderTests(AsyncHTTPTestCase):\n    def get_app(self):\n        return app\n\n    def test_order_list(self):  # <-\n        self.fetch('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "receiver: a helper of the class that is called fetch", FLAGGED, {'shop/__init__.py': '', 'tests/__init__.py': '', 'tests/test_shop.py': "from django.test import SimpleTestCase\n\n\nclass OrderTests(SimpleTestCase):\n    def fetch(self, path):\n        return self.client.get(path)\n\n    def test_order_list(self):  # <-\n        self.fetch('/orders/')\n"}),
    Form("TEST_PROVES_NOTHING/answer-not-read", "call: the text of the answer is taken and dropped", FLAGGED, {'shop/__init__.py': 'app = make()\n', 'shop/pay.py': 'def pay(order):\n    return order\n', 'tests/__init__.py': '', 'tests/test_shop.py': "from fastapi.testclient import TestClient\n\nfrom shop import app\n\nclient = TestClient(app)\n\n\ndef test_order_list():  # <-\n    client.get('/orders/').json()\n"}),
    Form("TEST_PROVES_NOTHING/constants-only", "receiver: a constant of the project", FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\ndef test_order():  # <-\n    assert RETRIES == 3\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "receiver: an attribute of an imported class", FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\ndef test_order():  # <-\n    assert Order.kind == "paid"\n    assert not hasattr(Order, "price")\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "arguments: the signature of a function", FLAGGED, 'import inspect\nfrom shop import pay\nfrom shop.pay import RETRIES, Order\n\n\ndef test_order():  # <-\n    assert "order" in inspect.signature(pay.pay).parameters\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "async: an async test that awaits nothing", FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\nasync def test_order():  # <-\n    assert RETRIES == 3\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "wrapping: a method of a TestCase", FLAGGED, 'import unittest\nfrom shop.pay import RETRIES\n\n\nclass ShopTest(unittest.TestCase):\n    def test_order(self):  # <-\n        self.assertEqual(RETRIES, 3)\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "receiver: the project is called", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\ndef test_order():\n    assert pay.pay(1) == RETRIES\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "binding: the call is stored first", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\ndef test_order():\n    paid = pay.pay(1)\n    assert paid == RETRIES\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "async: the test awaits", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\nasync def test_order():\n    assert await pay.pay == RETRIES\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "iteration: every member keeps a convention", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\ndef test_order():\n    for name in Order.names:\n        assert name in RETRIES\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "strings: a convention of names", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\ndef test_order():\n    assert Order.kind.startswith("shop")\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "arguments: a value from a fixture", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\ndef test_order(paid):\n    assert paid == RETRIES\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "receiver: nothing of another module is read", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, Order\n\n\ndef test_order():\n    assert 1 + 1 == 2\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "arguments: assertRaises calls the function", NOT_FLAGGED, 'import unittest\nfrom shop import pay\n\n\nclass ShopTest(unittest.TestCase):\n    def test_order(self):\n        self.assertRaises(ValueError, pay.pay, 0)\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "wrapping: a check of the project runs code", NOT_FLAGGED, 'from shop import pay\nfrom tests.base import Base\n\n\nclass ShopTest(Base):\n    def test_order(self):\n        self.assert_paid(pay.ORDER)\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "binding: the base has the test already", NOT_FLAGGED, {"__base__": {TEST: 'from shop.pay import RETRIES\n\n\ndef test_order():\n    assert RETRIES == 2\n'}, TEST: 'from shop.pay import RETRIES\n\n\ndef test_order():\n    assert RETRIES == 3\n'}, TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "naming: a function of the project named like one that only reads", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\ndef test_order():\n    assert split(10, 2) == RETRIES\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "naming: the same through its module", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\ndef test_order():\n    assert pay.split(10, 2) == RETRIES\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "receiver: a query of the project", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\ndef test_order():\n    assert pay.Order.objects.filter(a=1) == RETRIES\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "receiver: a constant is split", FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\ndef test_order():  # <-\n    assert RETRIES.split() == ["a", "b"]\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "wrapping: a fixture of the class", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\nimport pytest\n\n\n@pytest.mark.usefixtures("paid")\nclass TestShop:\n    def test_order(self):\n        assert RETRIES == 3\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "wrapping: a patch of the class", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\nfrom unittest import mock\n\n\n@mock.patch.object(pay, "RETRIES", 5)\nclass TestShop:\n    def test_order(self):\n        assert pay.RETRIES == 5\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "wrapping: an autouse fixture of the file", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\nimport pytest\n\n\n@pytest.fixture(autouse=True)\ndef paid():\n    pay.pay(1)\n\n\ndef test_order():\n    assert RETRIES == 3\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "arguments: a fixture by keyword only", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\ndef test_order(*, paid):\n    assert paid == RETRIES\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "iteration: a while loop", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\ndef test_order():\n    left = RETRIES\n    while left:\n        left = left - 1\n    assert left == 0\n', TEST),
    Form("TEST_PROVES_NOTHING/constants-only", "binding: the module keeps the result of a call", NOT_FLAGGED, 'from shop import pay\nfrom shop.pay import RETRIES, split\n\n\nPAID = pay.pay(3)\n\n\ndef test_order():\n    assert PAID == RETRIES\n', TEST),
]

AXES = {
    "TEST_PROVES_NOTHING/half-known": {
        "strings": "n/a: no text decides",
        "async": "n/a: an async test is read like any other",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/any-status": {
        "receiver": "n/a: the answer of any client",
        "async": "n/a: an async test is read like any other",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/source-text": {
        "naming": "n/a: any name of a variable",
        "arguments": "n/a: no argument decides",
        "iteration": "n/a: a loop changes nothing",
        "async": "n/a: an async test is read like any other",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/message-for-value": {
        "receiver": "n/a: assertTrue and assertFalse of any class",
        "iteration": "n/a: a loop changes nothing",
        "binding": "n/a: the argument itself is read",
        "async": "n/a: an async test is read like any other",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/always-holds": {
        "naming": "n/a: any name of a variable",
        "iteration": "n/a: a loop changes nothing",
        "strings": "n/a: no text decides",
        "async": "n/a: an async test is read like any other",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/own-stand-in": {
        "naming": "n/a: any name of the mock",
        "iteration": "n/a: a loop changes nothing",
        "strings": "n/a: no text decides",
        "wrapping": "n/a: any other call that may run the project ends the search",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/replaced-itself": {
        "iteration": "n/a: a loop changes nothing",
        "async": "n/a: an async test is read like any other",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/check-under-condition": {
        "arguments": "n/a: no argument decides",
        "async": "n/a: an async test is read like any other",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/prints-verdict": {
        "arguments": "n/a: no argument decides",
        "iteration": "n/a: a loop changes nothing",
        "async": "n/a: an async test is read like any other",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/answer-not-read": {
        "iteration": "n/a: a loop changes nothing",
        "async": "n/a: an async test is read like any other",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/constants-only": {
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "TEST_PROVES_NOTHING/empty-test": {
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
}
