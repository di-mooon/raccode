"""Unit tests of test_people.py (whose row a test asks for) and of the words about a limit the code already has, in the finding ENDPOINT_TESTS."""
import ast
import unittest

import load_modules  # noqa: F401

from raccode.core import CHECK, KEPT_TO_USERS, FindingList
from raccode.test_people import asks_for_row_of_another

PEOPLE = [("anna", "User.objects.create_user('anna')"), ("bert", "UserFactory(name='bert')"), ("order", "Order.objects.create(owner=self.anna)"),
          ("line", "Line.objects.create(order=self.order)"), ("own", "OrderFactory(owner=self.bert)")]


def asks(body, shared=PEOPLE):
    return asks_for_row_of_another(ast.parse("def test_it(self):\n    " + "\n    ".join(body)).body[0], [], shared)


PAGE = "reverse('page', args=[self.order.pk])"
BERT = "self.client.force_login(self.bert)"
IS_404 = "self.assertEqual({}.status_code, 404)"


class PeopleTestCase(unittest.TestCase):
    def test_a_row_of_the_other_person(self):
        for address in (PAGE, "f'/orders/{self.order.pk}/'", "'/orders/%s/' % self.order.pk", "reverse('line', args=[self.line.pk])"):
            self.assertTrue(asks([BERT, IS_404.format("self.client.get(" + address + ")")]), address)

    def test_where_the_refusal_stands(self):
        for name, body, expected in (
                ("the answer has a name", ["answer = self.client.get({})".format(PAGE), "assert answer.status_code == 404"], True),
                ("the address has a name", ["url = " + PAGE, "answer = self.client.post(url, {})", "assert answer.status_code in (403, status.HTTP_404_NOT_FOUND)"], True),
                ("raises", ["with self.assertRaises(Order.DoesNotExist):\n        self.client.get({})".format(PAGE)], True),
                ("the page has no template", ["with self.assertRaises(TemplateDoesNotExist):\n        self.client.get({})".format(PAGE)], False),
                ("no status is asked", ["self.client.get({})".format(PAGE)], False),
                ("the page is shown", ["assert self.client.get({}).status_code == 200".format(PAGE)], False),
                ("deleted, then gone", ["assert self.client.delete({}).status_code == 204".format(PAGE), IS_404.format("self.client.get({})".format(PAGE))], False),
                ("deleted without a question, then gone", ["answer = self.client.delete({})".format(PAGE), "answer = self.client.get({})".format(PAGE), "assert answer.status_code == 404"], False),
                ("404 of another address", ["self.client.get({})".format(PAGE), IS_404.format("self.client.get('/orders/999/')")], False),
                ("404 of an id that is not there", ["print(self.order)", IS_404.format("self.client.get('/orders/999/')")], False),
                ("the test closes the row first", ["self.order.state = 'closed'", "self.order.save()", IS_404.format("self.client.get({})".format(PAGE))], False),
                ("the row is not in the table", ["with self.assertRaises(Order.DoesNotExist):\n        Order.objects.get(pk=self.order.pk)"], False)):
            with self.subTest(name):
                self.assertEqual(asks([BERT, *body]), expected)

    def test_a_row_of_the_same_person(self):
        for body in (["self.client.force_login(self.anna)", IS_404.format("self.client.get({})".format(PAGE))],
                     [BERT, IS_404.format("self.client.get(reverse('order', args=[self.own.pk]))")], [IS_404.format("self.client.get({})".format(PAGE))]):
            self.assertFalse(asks(body), body)

    def test_one_person_only(self):
        self.assertFalse(asks(["self.client.force_login(self.anna)", IS_404.format("self.client.get('/%s/' % self.order.pk)")], PEOPLE[:1] + PEOPLE[2:3]))


class LimitInTextTestCase(unittest.TestCase):
    def test_the_limit_of_the_code_is_named(self):
        findings = FindingList()
        for line, place in ((5, "Shop (a/views.py:7, narrowed by get())"), (9, "Shop (a/rules.py:3, IsOwner)"), (20, "Shop (a/other.py:4)"), (30, "a row of who asks (a/views.py:31, found among the rows of the user)")):
            findings.add(CHECK, "a/views.py", line, "NO_DENIAL_TEST", "new endpoints (lines 5)" + KEPT_TO_USERS + place + "; no test calls them", "add a test")
        findings.collapse_endpoint_tests()
        text = findings.findings[0][4]
        self.assertIn("a/views.py:5 (limit: line 7, narrowed by get()), a/views.py:9 (limit: a/rules.py:3, IsOwner), a/views.py:20, a/views.py:30 (limit: line 31, found among the rows of the user).", text)
        self.assertIn("A limit is where the code refuses a stranger, as far as the review sees: no test proves it.", text)

    def test_no_words_about_a_limit_without_one(self):
        findings = FindingList()
        findings.add(CHECK, "a/views.py", 5, "NO_DENIAL_TEST", "new endpoints (lines 5)" + KEPT_TO_USERS + "Shop (a/other.py:4); no test calls them", "add a test")
        findings.collapse_endpoint_tests()
        self.assertNotIn("limit", findings.findings[0][4])


if __name__ == "__main__":
    unittest.main()
