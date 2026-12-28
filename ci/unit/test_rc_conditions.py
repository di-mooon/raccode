"""Unit tests of model/conditions.py: the conditions of a query and the side its rows are on; and the words about two comparisons of the same values."""
import ast
import unittest

import load_modules  # noqa: F401

from raccode.model.conditions import query_conditions
from raccode.rules.copies import how_signs_differ
from raccode.shapes import function_predicate_prints


def sides(text):
    """state+ : taken, state- : left out, ? : not every row of the query keeps to it"""
    return " ".join("{}{}{}".format(found.keyword.arg, "-" if found.is_left_out else "+", "" if found.is_alone else "?") for found in query_conditions(ast.parse(text).body[0].value))


def sign(text):
    function = ast.parse("def ask(row, limit):\n    return " + text).body[0]
    return function_predicate_prints(function)[0][1:]


class ConditionsTestCase(unittest.TestCase):
    def test_sides(self):
        for text, expected in (
                ("rows.filter(a=1, b=2)", "a+ b+"), ("rows.exclude(a=1)", "a-"), ("rows.exclude(a=1, b=2)", "a-? b-?"), ("rows.get(~Q(a=1), b=2)", "b+ a-"),
                ("rows.exclude(~Q(a=1))", "a+"), ("rows.filter(Q(a=1) | Q(b=2))", "a+? b+?"), ("rows.filter(~(Q(a=1) | models.Q(b=2)))", "a- b-"),
                ("rows.filter(~(Q(a=1) & Q(b=2)))", "a-? b-?"), ("rows.filter(~Q(a=1, b=2))", "a-? b-?"), ("rows.exclude(Q(a=1) | Q(b=2))", "a- b-"),
                ("rows.filter(~Exists(Line.objects.filter(a=1)))", "a-?"), ("rows.filter(Exists(Line.objects.filter(a=1).exclude(b=2)))", "a+? b-?"), ("rows.filter(**given)", "")):
            self.assertEqual(sides(text), expected, text)

    def test_signs_of_a_comparison(self):
        same = sign("row.start + row.length < now()")
        for text in ("now() > row.start + row.length", "row.length + row.start < now()", "not row.start + row.length >= now()", "now() - row.length > row.start"):
            self.assertEqual(sign(text), same, text)
        for text, words in (("row.start + row.length >= now()", "exactly where the other is false"), ("row.start + row.length <= now()", "only one of the comparisons is true for equal values"),
                            ("row.start + row.length > now()", "for equal values both are false"), ("now() > row.start + row.length", "decides the same fact")):
            print_of, other = sign(text)
            self.assertEqual(print_of, same[0])
            self.assertIn(words, how_signs_differ(same[1], other)[0], text)


if __name__ == "__main__":
    unittest.main()
