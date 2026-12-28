"""A part of test_rc_test_copies.py: equal tests of two classes when the shared method calls on self what each class has of its own."""
import unittest

from test_rc_test_copies import IMPORTS, MORE, Branch

TEST = "        def test_{}(self):\n            assert self.page(1) == total(None, 5)\n" + MORE.replace("        assert", "            assert")
HEAD = "\n    import unittest\n\n    from outside import Pages\n" + IMPORTS.lstrip("\n")
MIXIN = "    class Common:\n        kind = 0\n\n        def page(self, day):\n            return {}\n\n\n"


class RepeatsOfTwoClasses(Branch):
    def repeats(self, one, two, bases="Common, unittest.TestCase", asks="self.make(day)", mixin=MIXIN, test=TEST):
        text = HEAD + mixin.format(asks) + "".join("    class Test{}({}):\n{}\n{}\n\n".format(name, bases, own, test.format(name.lower())) for name, own in (("One", one), ("Two", two)))
        return [kind for _file, kind in self.told({}, {"tests/test_rows.py": text})].count("test-repeat")

    def test_what_a_common_method_calls(self):
        one, two = ("        def {{}}(self, *rows):\n            return {}\n".format(value) for value in (1, 2))
        for name, first, second, options, told in (
                ("equal", one.format("make"), one.format("make"), {}, 1), ("each class its own", one.format("make"), two.format("make"), {}, 0), ("only in one", one.format("make"), "", {}, 0),
                ("one that nothing calls", one.format("other"), two.format("other"), {}, 1),
                ("super()", one.format("make"), two.format("make"), {"asks": "super().make(day)"}, 0),
                ("the class of self", one.format("make"), two.format("make"), {"asks": "type(self).make(self, day)"}, 0),
                ("getattr", one.format("make"), two.format("make"), {"asks": "getattr(self, 'make')(day)"}, 0),
                ("getattr of any name", one.format("other"), two.format("other"), {"asks": "getattr(self, day)()"}, 0),
                ("self is given to a function", one.format("other"), two.format("other"), {"asks": "total(self, day)"}, 0),
                ("a class in the class", "        class Row:\n            size = 1\n", "        class Row:\n            size = 2\n", {"asks": "self.Row(day)"}, 0),
                ("a base nobody knows", one.format("other"), two.format("other"), {"bases": "Common, Pages"}, 0),
                ("the same helpers on it", one.format("other"), one.format("other"), {"bases": "Common, Pages"}, 1)):
            with self.subTest(name):
                self.assertEqual(self.repeats(first, second, **options), told)

    def test_the_set_up_of_a_base(self):
        """setUp of the shared class calls make() of the subclass: the test does not name it."""
        mixin = MIXIN + "    class Prepared(Common):\n        def setUp(self):\n            self.rows = self.make(1)\n\n\n"
        one, two = ("        def make(self, day):\n            return {}\n".format(value) for value in (1, 2))
        for second, told in ((one, 1), (two, 0)):
            with self.subTest(told=told):
                self.assertEqual(self.repeats(one, second, bases="Prepared, unittest.TestCase", asks="self.rows", mixin=mixin), told)

    def test_a_fixture_of_a_base(self):
        mixin = MIXIN + "    import pytest\n\n\n    class Prepared(Common):\n        @pytest.fixture(autouse=True)\n        def prepare(self):\n            self.rows = self.make(1)\n\n\n"
        one, two = ("        def make(self, day):\n            return {}\n".format(value) for value in (1, 2))
        for second, told in ((one, 1), (two, 0)):
            with self.subTest(told=told):
                self.assertEqual(self.repeats(one, second, bases="Prepared", asks="self.rows", mixin=mixin), told)

    def test_a_value_the_heirs_give(self):
        """view_name = None in a mixin: nobody runs the class itself, every subclass has its own value."""
        text = HEAD + "".join("    class {0}Pages:\n        view_name = {1}\n\n{2}\n\n".format(name, "{0}", TEST.format("a").replace("self.page(1)", "total(self.view_name, 1)")) for name in ("One", "Two"))
        for value, bases, told in (("None", "", 0), ("'shop'", "", 1), ("None", "(unittest.TestCase)", 1)):
            with self.subTest(value + bases):
                source = text.format(value).replace("Pages:", "Pages{}:".format(bases))
                self.assertEqual([kind for _file, kind in self.told({}, {"tests/test_rows.py": source})].count("test-repeat"), told)

    def test_a_base_of_another_file(self):
        base = "import unittest\n\n\nclass Shared(unittest.TestCase):\n    def page(self, day):\n        return self.make(day)\n"
        text = HEAD + "    from tests.base import Shared\n\n\n" + "    class {0}(Shared):\n        def make(self, day):\n            return {1}\n\n" + TEST
        for value, told in ((1, 1), (2, 0)):
            with self.subTest(told=told):
                self.assertEqual([kind for _file, kind in self.told({"tests/base.py": base, "tests/__init__.py": "", "tests/test_one.py": text.replace("test_{}", "test_a").format("TestOne", 1)},
                                                                    {"tests/test_two.py": text.replace("test_{}", "test_b").format("TestTwo", value)})].count("test-repeat"), told)


if __name__ == "__main__":
    unittest.main()
