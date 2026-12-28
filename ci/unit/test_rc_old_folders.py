"""One line for a folder of old code or of samples, with every place in it."""
import unittest

from test_review_checks__files import BranchCase
from raccode import core
from raccode.rules.old_folders import named_folder, OLD_NAMES, take_old_folders


def unused(path, line, name, kind="unused-function-hint", level=core.CHECK):
    return core.Finding((level, path, line, "UNUSED_NEW_CODE", "new function {} is not used anywhere in the repository (git grep).".format(name), "delete it"), kind)


def copy(path, line, other, kind="likely-copy"):
    copied = ((path, other), 5, None, ((path, line, "here"), (other, 7, "there")), (path, other))
    return core.Finding((core.CHECK, path, line, "DUPLICATE_FUNCTION", "here is the same code as there in {}:7.".format(other), "join them"), kind, copied=copied)


TOTAL = """def total(rows, rate):
    found = {}
    for row in rows:
        if row.price > rate and row.name not in found:
            found[row.name] = round(row.price * rate, 2)
    return sorted(found.items(), key=lambda pair: pair[1])
"""
NAMES = """def names(path, limit):
    with open(path, encoding="utf-8") as lines:
        words = [line.strip().partition(";")[0] for line in lines if line.strip()]
    if len(words) > limit:
        raise ValueError("too many names in " + path)
    return ", ".join(sorted(set(words)))
"""
MARKS = """def marks(text, table):
    result, last = [], None
    for sign in text.lower():
        mark = table.get(sign, "?")
        if mark != last:
            result.append(mark * 2)
        last = mark
    return "-".join(result) or table["empty"]
"""


class OldFolderInTheReportTest(BranchCase):
    def test_the_report_has_one_line_and_every_place(self):
        files = {"graveyard/a.py": TOTAL, "shop/a.py": TOTAL, "graveyard/b.py": NAMES, "shop/b.py": NAMES,
                 "graveyard/c.py": MARKS, "shop/c.py": MARKS, "shop/d.py": MARKS, "shop/run.py": "".join(
                     "from shop.{} import {name}\n".format(module, name=name) for module, name in (("a", "total"), ("b", "names"), ("c", "marks")))
                 + "from shop import d\n\nprint(total([], 1), names('x', 2), marks('a', {}), d.marks('b', {}))\n"}
        self.review(files, {}, "--all")
        joined = [line for line in self.output.splitlines() if "places in graveyard/, a folder of old code" in line]
        self.assertEqual(len(joined), 1, self.output)
        for place in ("a.py:1", "b.py:1"):
            self.assertIn("graveyard/" + place, joined[0])
            self.assertIn("shop/" + place, joined[0])
        self.assertIn("shop/d.py:1", self.output)   # the third place of marks() is no question of the folder
        self.review(files, {}, "--all", "--only", "UNUSED_NEW_CODE,DUPLICATE_FUNCTION")
        self.assertNotIn("places in graveyard/", self.output)


class OldFoldersTest(unittest.TestCase):
    def told(self, *findings):
        """(the lines of the folders, the places that stay)"""
        kept = core.FindingList()
        kept.findings = list(findings)
        return take_old_folders(kept, "review --only X"), [(one[1], one[2]) for one in kept.findings]

    def test_every_place_of_the_folder_is_in_one_line(self):
        found = [unused("shop/archive/a{}.py".format(number), number, "f{}".format(number)) for number in range(1, 15)]
        (line,), kept = self.told(*found, copy("shop/live.py", 3, "shop/archive/a1.py"))
        self.assertEqual(kept, [])
        self.assertIn("15 places in shop/archive/, a folder of old code", line[4])
        for finding in found:
            self.assertIn("({}:{})".format(finding[1], finding[2]), line[4])
        self.assertIn("here (shop/live.py:3) = there (shop/archive/a1.py:7)", line[4])
        self.assertIn("review --only X", line[5])

    def test_the_name_is_a_whole_folder(self):
        for path, folder in (("a/.deprecated/b/x.py", "a/.deprecated"), ("LEGACY/x.py", "LEGACY"), ("archive_tools/x.py", ""), ("a/legacy.py", ""),
                             ("a/backups/x.py", ""), ("old/archive/x.py", "old")):
            with self.subTest(path):
                self.assertEqual(named_folder(path, OLD_NAMES), folder)

    def test_one_place_and_a_place_outside_stay_as_they_are(self):
        self.assertEqual(self.told(unused("old/a.py", 1, "f"), unused("shop/a.py", 1, "g"), unused("shop/b.py", 1, "h")),
                         ([], [("old/a.py", 1), ("shop/a.py", 1), ("shop/b.py", 1)]))

    def test_a_copy_with_a_third_place_stays_a_line_of_its_own(self):
        pair = copy("shop/a.py", 1, "my old/old/a.py")
        for more, kept in (("; 1 more copy: here (shop/b.py:1).", [("shop/a.py", 1)]), (". Alike too, but not the same: here (shop/b.py:4).", [("shop/a.py", 1)]),
                           (". Answer first whether anybody uses there (my old/old/a.py:7).", [])):
            with self.subTest(more):
                self.assertEqual(self.told(pair.replaced(message=pair[4][:-1] + more), unused("my old/old/a.py", 1, "f"), unused("my old/old/b.py", 1, "g"))[1], kept)

    def test_two_files_with_several_copies_are_named_as_files(self):
        several = copy("shop/a.py", 1, "old/a.py").replaced(message="5 functions of this file repeat old/a.py: f = f, g = g ....")
        for text in (several[4], several[4].replace("repeat", "are similar to")):
            self.assertIn("5 functions (shop/a.py:1) = old/a.py", self.told(several.replaced(message=text), unused("old/a.py", 1, "f"))[0][0][4])

    def test_a_blocking_finding_and_another_rule_stay_lines_of_their_own(self):
        lines, kept = self.told(unused("old/a.py", 1, "f", level=core.BLOCKING), unused("old/a.py", 2, "g", kind="tests-only"), unused("old/a.py", 3, "h"), unused("old/a.py", 4, "i"))
        self.assertEqual((len(lines), kept), (1, [("old/a.py", 1), ("old/a.py", 2)]))

    def test_a_folder_of_samples_takes_what_nobody_uses_and_no_copies(self):
        lines, kept = self.told(unused("examples/a.py", 1, "f"), unused("examples/a.py", 9, "g", kind="unused-class-hint"), copy("examples/a.py", 20, "shop/x.py"))
        self.assertEqual(kept, [("examples/a.py", 20)])
        self.assertIn("2 places in examples/, a folder of samples", lines[0][4])


if __name__ == "__main__":
    unittest.main()
