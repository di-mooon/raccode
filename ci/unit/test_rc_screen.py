"""Unit tests of printing the report: every group of findings has a share of the lines of the screen, the --output file is full and says so."""
import contextlib
import io
import re
import sys
import unittest

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode import cli  # noqa: E402
from raccode.core import BLOCKING, CHECK, FindingList  # noqa: E402


def findings(**counts):
    """{code: how many}; "BLOCKING" for the blocking ones."""
    found = FindingList()
    for code, count in counts.items():
        for number in range(count):
            found.add(BLOCKING if code == "BLOCKING" else CHECK, "shop/{}.py".format(number), 1, "TASK_BEFORE_COMMIT" if code == "BLOCKING" else code,
                      "text", "", sub_rule="possible-copy" if code == "DUPLICATE_FUNCTION" else "")
    return found


def report(found, most=80):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.print_review_report(found, [], [], [], "main", 3, most)
    return out.getvalue()


def shown(text):
    codes = [re.search(r"\[(\w+)\]", line).group(1) for line in text.splitlines() if line.startswith("  shop/")]
    return {code: codes.count(code) for code in codes}


class ScreenTests(unittest.TestCase):
    def test_the_copies_are_not_the_first_to_go(self):
        text = report(findings(HTTP_WITHOUT_TIMEOUT=200, DUPLICATE_FUNCTION=60, TEST_SKIPPED=70))
        self.assertEqual({"HTTP_WITHOUT_TIMEOUT": 25, "DUPLICATE_FUNCTION": 25, "TEST_SKIPPED": 25}, shown(text))
        self.assertIn("  ... logic and access: and 175 more: fix the ones above, then run again (every line: --output FILE).", text)
        self.assertIn("  ... similar code: and 35 more: ", text)
        self.assertLess(text.index("... logic and access"), text.index("[DUPLICATE_FUNCTION]"))
        self.assertEqual(75, sum(shown(text).values()))   # and the first line, two empty ones and two titles

    def test_a_share_nobody_needs_goes_to_the_others(self):
        self.assertEqual({"DUPLICATE_FUNCTION": 73, "TEST_SKIPPED": 2}, shown(report(findings(DUPLICATE_FUNCTION=300, TEST_SKIPPED=2))))
        found = shown(report(findings(BLOCKING=3, HTTP_WITHOUT_TIMEOUT=5, DUPLICATE_FUNCTION=300, LEFT_BEHIND=1)))
        self.assertEqual((3, 5, 1), (found["TASK_BEFORE_COMMIT"], found["HTTP_WITHOUT_TIMEOUT"], found["LEFT_BEHIND"]))
        self.assertGreater(found["DUPLICATE_FUNCTION"], 60)

    def test_copies_and_leftovers_have_one_part_together(self):
        self.assertEqual({"HTTP_WITHOUT_TIMEOUT": 39, "SIMILAR_QUERY": 19, "LEFT_BEHIND": 19}, shown(report(findings(HTTP_WITHOUT_TIMEOUT=90, SIMILAR_QUERY=90, LEFT_BEHIND=90))))

    def test_similar_code_gets_what_the_sure_copies_leave(self):
        found = shown(report(findings(HTTP_WITHOUT_TIMEOUT=90, SIMILAR_QUERY=10, LEFT_BEHIND=10, DUPLICATE_FUNCTION=90)))
        self.assertEqual({"HTTP_WITHOUT_TIMEOUT": 38, "SIMILAR_QUERY": 10, "LEFT_BEHIND": 10, "DUPLICATE_FUNCTION": 17}, found)
        text = report(findings(HTTP_WITHOUT_TIMEOUT=90, SIMILAR_QUERY=90, LEFT_BEHIND=90, DUPLICATE_FUNCTION=90))
        self.assertNotIn("DUPLICATE_FUNCTION", shown(text))
        self.assertIn("... similar code: and 90 more", text)

    def test_similar_code_stands_last_by_the_files_that_share_it(self):
        found = FindingList()
        for line, sub_rule, copied in ((1, "possible-copy", (("a.py", "b.py"), 90, None)), (2, "likely-copy", (("a.py", "c.py"), 20, None)), (3, "possible-copy", (("a.py",), 9, None)),
                                       (4, "possible-copy", (("a.py", "c.py"), 30, None)), (5, "likely-copy", (("a.py",), 1, None)), (6, "possible-copy", None)):
            found.add(CHECK, "a.py", line, "DUPLICATE_FUNCTION", "text", "", sub_rule=sub_rule, copied=copied)
        found.add(CHECK, "z.py", 7, "TEST_SKIPPED", "text", "")
        found.findings[3] = found.findings[3].replaced(message="other text")
        text = report(found)
        self.assertTrue(text.startswith("Review checks: 0 blocking, 7 to check (6 of them similar code), in 3 changed files"))
        self.assertEqual(["z.py:7", "2 places alike in a.py and c.py:", "a.py:2", "a.py:4", "2 places of a.py alike:", "a.py:3", "a.py:5", "Single places:", "a.py:1", "a.py:6"],
                         [line.strip().split(" [")[0] for line in text.splitlines() if line.startswith("  ")])
        self.assertLess(text.index("z.py:7"), text.index("SIMILAR CODE"))
        cut = report(found, 10)
        self.assertNotIn("places of a.py alike", cut)   # no title without a place of it
        self.assertIn("... similar code: and 4 more", cut)

    def test_nothing_is_cut_that_fits(self):
        text = report(findings(BLOCKING=20, HTTP_WITHOUT_TIMEOUT=20, DUPLICATE_FUNCTION=33))
        self.assertEqual(73, sum(shown(text).values()))
        self.assertNotIn(" more: fix", text)
        self.assertNotIn("The report is complete", text)

    def test_a_small_screen(self):
        for most in range(1, 12):
            text = report(findings(BLOCKING=9, HTTP_WITHOUT_TIMEOUT=9, DUPLICATE_FUNCTION=9, LEFT_BEHIND=9, TEST_SKIPPED=9), most)
            self.assertEqual(45, sum(shown(text).values()) + sum(map(int, re.findall(r"and (\d+) more", text))), most)

    def test_the_file_says_that_it_is_complete(self):
        text = report(findings(BLOCKING=90, DUPLICATE_FUNCTION=90), float("inf"))
        self.assertEqual(180, sum(shown(text).values()))
        self.assertEqual("The report is complete: 90 blocking and 90 to check, no line was cut.", text.splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
