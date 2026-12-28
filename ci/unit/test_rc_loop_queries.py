"""Unit tests of rules/loop_queries.py: the queries of one loop are one finding that names every line."""
import os
import tempfile
import unittest

import load_modules  # noqa: F401

from raccode.core import BLOCKING, CHECK, FindingList
from raccode.rules.loop_queries import join_queries

CODE = """from shop.models import Line, Order


def run(prices):
    for order in Order.objects.all():
        print(order.shop.name)
        for line in order.lines.all():
            line.save()
            print(line.price)
        Line.objects.filter(order=order).update(price=prices[order.pk])
        rows = Line.objects.filter(order=order)

        def later():
            return Line.objects.count()
        print(rows, later)
    for order in Order.objects.all():
        print(order.parent.total)
    print(Line.objects.count())
"""


class LoopQueriesTestCase(unittest.TestCase):
    def joined(self, *places, code=CODE):
        with tempfile.TemporaryDirectory() as folder:
            before = os.getcwd()
            os.chdir(folder)
            with open("jobs.py", "w", encoding="utf-8") as file:
                file.write(code)
            findings = FindingList()
            for line, severity, name, sub_rule in places:
                findings.add(severity, "jobs.py", line, "SAVE_IN_LOOP" if name == "save()" else "N_PLUS_ONE", name + " inside the loop: one query per row.", "load " + name, sub_rule=sub_rule)
            findings.findings = [finding.replaced(severity=severity) for finding, (_, severity, _, _) in zip(findings.findings, places)]   # a rule of the project may let it block
            join_queries(findings)
            os.chdir(before)
        return [(finding[2], finding[4], finding[5]) for finding in findings.findings]

    def test_the_first_names_the_others(self):
        found = self.joined((6, CHECK, "order.shop", "relation-not-selected"), (7, BLOCKING, "order.lines", "relation-not-prefetched"), (11, CHECK, "save()", "save-per-row"))
        self.assertEqual(found, [(7, "order.lines inside the loop: one query per row. More queries of the loop of line 5: line 6 order.shop (N_PLUS_ONE/relation-not-selected), "
                                     "line 10 Line.objects.filter.update, line 11 save() (SAVE_IN_LOOP/save-per-row).", "load order.lines; load order.shop; load save()")])

    def test_a_loop_inside_the_loop_has_its_own_finding(self):
        found = self.joined((7, CHECK, "order.lines", ""), (8, CHECK, "save()", ""), (9, CHECK, "line.price", ""))
        self.assertEqual([(line, text.partition("More ")[2]) for line, text, _ in found], [(7, "queries of the loop of line 5: line 10 Line.objects.filter.update."),
                                                                                              (8, "queries of the loop of line 7: line 9 line.price (N_PLUS_ONE).")])

    def test_one_finding_names_the_queries_without_one(self):
        self.assertEqual([text.partition("More ")[2] for _, text, _ in self.joined((6, CHECK, "order.shop", ""))], ["queries of the loop of line 5: line 10 Line.objects.filter.update."])

    def test_a_query_a_comment_turns_off_is_not_named(self):
        for comment in ("# noqa: RVC096", "# review-check: allow QUERY_IN_LOOP/write-per-row ten rows at most"):
            code = CODE.replace("order.pk])", "order.pk])  " + comment)
            self.assertEqual([text for _, text, _ in self.joined((6, CHECK, "order.shop", ""), code=code)], ["order.shop inside the loop: one query per row."])
        code = CODE.replace("order.pk])", "order.pk])  # noqa: E501")
        self.assertIn("line 10 Line.objects.filter.update", self.joined((6, CHECK, "order.shop", ""), code=code)[0][1])

    def test_two_loops_stay_two(self):
        self.assertEqual([line for line, _, _ in self.joined((6, CHECK, "order.shop", ""), (16, CHECK, "order.parent", ""))], [6, 16])

    def test_a_loop_with_one_query_and_a_place_outside_a_loop_stay_as_they_are(self):
        for line in (16, 17, 14):
            text = "order.parent inside the loop: one query per row."
            self.assertEqual(self.joined((line, CHECK, "order.parent", ""))[0][1].startswith(text), True)
        self.assertEqual(self.joined((16, CHECK, "order.parent", ""))[0][1:], (text, "load order.parent"))

    def test_many_queries(self):
        code = "def run(rows):\n    for row in rows:\n" + "".join("        print(row.f{})\n".format(number) for number in range(12))
        ((line, text, fix),) = self.joined(*((number + 3, CHECK, "row.f{}".format(number), "") for number in range(12)), code=code)
        self.assertEqual((line, fix), (3, "load row.f0; load row.f1; load row.f2"))
        self.assertTrue(text.endswith("line 10 row.f7, line 11 row.f8, lines 12, 13, 14."), text)

    def test_a_file_that_is_not_python(self):
        self.assertEqual(len(self.joined((2, CHECK, "row.shop", ""), (3, CHECK, "row.parent", ""), code="for row in rows:\n    print row.shop\n    print row.parent\n")), 2)


if __name__ == "__main__":
    unittest.main()
