"""Unit tests of src/raccode/rules/tests_only.py: a commented out call and the words of the author about tests."""
import types
import unittest

from load_modules import load

load("ci/launch/review_checks.py")
from raccode.rules import tests_only  # noqa: E402
from raccode.syntax import ast  # noqa: E402

SERVICES = "def refund(order):\n    return order\n"


def definition(source, path="shop/services.py", owner=None):
    node = next(node for node in ast.walk(ast.parse(source)) if getattr(node, "name", "") == "refund")
    return types.SimpleNamespace(path=path, name="refund", owner=owner, node=node, kind="method" if owner else "function")


class TestsOnlyTests(unittest.TestCase):
    def call_in(self, text, path="shop/views.py", one=None):
        head = types.SimpleNamespace(text=lambda asked: text)
        return tests_only.commented_call(head, one or definition(SERVICES), {path: [number for number, line in enumerate(text.split("\n"), 1) if "refund" in line]})

    def test_a_call_that_is_switched_off(self):
        for text, line in (("def pay(order):\n    # refund(order)\n    return 1\n", 2), ("# await refund(order)\n", 1), ("#return refund(order)\n", 1), ("x = 1\n# done = services.refund(order)\n", 2),
                           ("# if refund(order):\n#     stop()\n", 1), ("# elif refund(order):\n", 1), ("# refund(\n#     order,\n#     day=1,\n# )\n", 1), ("# total = sum(\n#     refund(order),\n# )\n", 2),
                           ("# @refund(1)\n# def pay(order):\n", 1), ("# else: refund(order)\n", 1), ("# else:\n#     refund(order)\n", 2)):
            with self.subTest(text):
                self.assertEqual(self.call_in(text), ("shop/views.py", line))

    def test_what_is_no_such_call(self):
        for text in ("# see refund(order) for the rest\n", "# refund\n", "# def refund(order):\n", "pay(order)  # refund(order)\n", "# prerefund(order)\n", "# refund(order\nx = 1\n", "# total = sum(rows)\n# see refund(order) below\n", "# prices (see\n# refund(order), too)\n", "refund(order)\n", "# TODO: refund(order)\n", "# Example: refund(order)\n",
                     "# refund(order) is slow\n", "# refund(order) or cancel\n", "# client.refund(order)\n", "# self.refund(order)\n", "# Пример: refund(order)\n"):
            with self.subTest(text):
                self.assertIsNone(self.call_in(text))
        self.assertIsNone(self.call_in("# refund(order)\n", path="tests/test_refund.py"))
        self.assertIsNone(self.call_in("# refund(order)\n", one=definition("class Shop:\n    def refund(self):\n        pass\n", owner=types.SimpleNamespace(name="Shop"))))
        shop = definition("class Shop:\n    def refund(self):\n        pass\n", owner=types.SimpleNamespace(name="CornerShop"))
        self.assertIsNone(self.call_in("# client.refund(order)\n", one=shop))
        self.assertEqual(self.call_in("# shop.refund(order)\n", one=shop), ("shop/views.py", 1))
        self.assertIsNone(self.call_in("# How to use:\n#     refund(order)\n", path="shop/services.py"))
        self.assertEqual(self.call_in("x = '\x0c'\n# refund(order)\n"), ("shop/views.py", 2))
        self.assertIsNone(self.call_in("# refund(order)\n", path="docs/use.md"))
        source = "# refund(order)\n@cached\n" + SERVICES
        self.assertIsNone(self.call_in(source, path="shop/services.py", one=definition(source)))   # an example of its use

    def test_words_of_the_author(self):
        for comment, is_said in (("# for tests: put the originals back", True), ("# used by the unit tests", True), ("# test only", True), ("# test-only", True), ("# for testing purposes", True), ("# for testing the connection", False), ("# for test orders and real ones", False), ("# only in test mode", False),
                                 ("# for tests of strength", False), ("# для теста соединения с банком", False), ("# для тестирования", True), ("# для тестов: вернуть как было", True), ("# только в тестах", True),
                                 ("# test the order before the money goes back", False), ("# тестовый заказ", False), ("# the latest order", False)):
            with self.subTest(comment):
                source = comment + "\n@cached\n" + SERVICES
                self.assertEqual(is_said, tests_only.is_for_the_tests(types.SimpleNamespace(text=lambda path, source=source: source), definition(source), []))


if __name__ == "__main__":
    unittest.main()
