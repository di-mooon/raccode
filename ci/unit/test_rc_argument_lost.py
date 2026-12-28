"""Unit tests of rules/argument_lost.py: where the finding is when the branch touches the function or only the call, and how many lines a function gets."""
import ast
import sys
import unittest
from unittest import mock

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode import core  # noqa: E402
from raccode.model.api import ProjectModel  # noqa: E402
from raccode.rules import argument_lost  # noqa: E402

from test_rc_left_behind import Repository  # noqa: E402

WORK = "def upload(path, data, kind=None, limit=5):\n    print(path, data)\n"
RUN = "from app.work import upload\n\n\ndef run(path, body):\n    upload(path, body, kind=\"png\", limit=9)\n    upload(path, body, kind=\"gif\")\n"


class LostArgumentTest(unittest.TestCase):
    def found(self, lines, base_commit="HEAD", files=None):
        with Repository({"app/__init__.py": "", **(files or {"app/work.py": WORK, "app/run.py": RUN})}, {}), mock.patch.object(core, "silent_codes", set()):
            findings = core.FindingList()
            with mock.patch.object(argument_lost, "project_model", return_value=ProjectModel(".", cache_dir=False)), \
                    mock.patch.object(argument_lost, "files_with", return_value=[]):
                argument_lost.check_lost_arguments(lines, base_commit, findings)
        return [(one[1], one[2], one[4]) for one in findings.findings]

    def test_one_line_for_a_function_with_all_its_parameters(self):
        (path, line, text), = self.found({"app/work.py": {1, 2}, "app/run.py": {4, 5, 6}})
        self.assertEqual(("app/work.py", 1), (path, line))
        self.assertIn("kind, limit of upload", text)
        self.assertIn("`app/run.py:5` ('png')", text)

    def test_two_calls_in_one_line(self):
        """store(fetch(path, colour="red"), level=9): the call is one line, but the value is lost in two functions."""
        work = "def fetch(path, colour='blue'):\n    return open(path)\n\n\ndef store(rows, level=1):\n    print(rows)\n"
        run = "from app.work import fetch, store\n\n\ndef run(path):\n    store(fetch(path, colour='red'), level=9)\n"
        found = self.found({"app/run.py": {5}}, files={"app/work.py": work, "app/run.py": run})
        self.assertEqual({"colour of fetch", "level of store"}, {text.partition(" (")[0] for _path, _line, text in found})

    def test_a_line_taken_by_a_function_with_both_kinds(self):
        work = "def multi(path, lead=None, size=3):\n    print(path)\n\n\ndef other(path, tint=4):\n    print(path)\n"
        run = "from app.work import multi, other\n\n\ndef run(p):\n    multi(p, lead=1)\n    other(multi(p, size=9), tint=8)\n"
        found = self.found({"app/run.py": {5, 6}}, files={"app/work.py": work, "app/run.py": run})
        self.assertEqual({"lead, size of multi", "tint of other"}, {text.partition(" (")[0] for _path, _line, text in found})

    def joined(self, is_whole, *places):
        findings = core.FindingList()
        for path, line, defined, name, sub_rule in places:
            findings.add(core.CHECK, path, line, "ARGUMENT_LOST", "{} of pay (`{}`) is never read, the value a caller passes is lost: {} at `app/run.py:5` ('a: b').".format(name, defined, name), "use it", sub_rule=sub_rule)
        argument_lost.join_lost_values(findings, is_whole, "review --only ARGUMENT_LOST")
        return [(one[1], one[2], one[4]) for one in findings.findings]

    PLACES = (("tools/c.py", 3, "tools/c.py:3", "note", "forgotten-hint"), ("app/b.py", 9, "app/b.py:9", "kind, name", "forgotten-hint"), ("app/a.py", 7, "tools/c.py:8", "size", "forgotten-hint"),
              ("app/a.py", 1, "app/a.py:1", "limit", "forgotten"))

    def test_doubts_of_a_whole_project_are_one_line_of_each_top_folder(self):
        self.assertEqual(["2 functions called or defined in app/ never read a parameter their callers give a value; not proven: the value may be left out on purpose: "
                          "size of pay (`tools/c.py:8`), kind, name of pay (`app/b.py:9`)."], [text for path, line, text in self.joined(True, *self.PLACES) if (path, line) == ("app/a.py", 7)])
        self.assertEqual([("tools/c.py", 3), ("app/a.py", 7), ("app/a.py", 1)], [one[:2] for one in self.joined(True, *self.PLACES)])

    def test_doubts_of_a_branch_are_one_line_and_every_place_is_named(self):
        many = [("app/f{}.py".format(number), 1, "app/f{}.py:1".format(number), "kind", "forgotten-hint") for number in range(30)]
        (_path, _line, text), = self.joined(False, *many)
        self.assertEqual(30, text.count("kind of pay"))
        self.assertEqual(1, len(self.joined(False, self.PLACES[0], self.PLACES[2])))

    def test_proven_ones_have_a_line_of_their_own_beside_the_doubts(self):
        more = ("app/c.py", 4, "app/c.py:4", "size", "forgotten"), ("tools/d.py", 2, "tools/d.py:2", "tint", "forgotten")
        found = {(path, line): text for path, line, text in self.joined(True, *self.PLACES, *more)}
        self.assertEqual({("tools/c.py", 3), ("app/a.py", 7), ("app/a.py", 1), ("tools/d.py", 2)}, set(found))
        self.assertEqual("2 functions called or defined in app/ never read a parameter their callers give a value: limit of pay (`app/a.py:1`), size of pay (`app/c.py:4`).", found["app/a.py", 1])
        self.assertIn("tint of pay (`tools/d.py:2`) is never read", found["tools/d.py", 2])

    def test_what_a_default_says(self):
        for text, told in (("False", True), ("True", True), ("0", True), ("'upload'", True), ("Kind.PNG", True), ("(1, 2)", True), ("None", False), ("''", False), ("()", False), ("[]", False), ("{}", False), ("object()", False), ("dict()", False), ("Kind(1)", True)):
            with self.subTest(text):
                self.assertEqual(told, argument_lost.has_a_meaning(ast.parse(text, mode="eval").body))
        self.assertFalse(argument_lost.has_a_meaning(None))

    def test_a_branch_with_the_call_alone_is_told_at_the_call(self):
        (path, line, text), = self.found({"app/run.py": {6}})
        self.assertEqual(("app/run.py", 6), (path, line))
        self.assertTrue(text.startswith("kind of upload"), text)

    def test_other_lines_of_the_two_files_say_nothing(self):
        self.assertEqual([], self.found({"app/run.py": {1}, "app/work.py": {2}}))


if __name__ == "__main__":
    unittest.main()
