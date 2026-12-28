"""Overrides: which are worth a line of their own, which are folded into one, which are not mentioned."""
import textwrap
import unittest
import unittest.mock

from test_rc_clones__doubts import UnusedCopiesCase
from test_review_checks__whole import WholeCase
from raccode import core
from raccode.rules import copies

BASE = '''class Listed:
    def rows(self, day):
        found = [row for row in self.source.rows(day) if row.is_open and not row.is_hidden]
        found.sort(key=lambda row: (row.owner, row.number))
        self.log.append((day, len(found)))
        return found
'''
OWN = BASE.replace("class Listed:", "from app.base import Listed\n\n\nclass Own(Listed):").replace("return found", "self.told += 1\n        return found[:50]")
USER = "from app.own import Own\n\n\ndef page(day):\n    return Own().rows(day)\n"
OF_BASE = "from app.base import Listed\n\n\ndef old_page(day):\n    return Listed().rows(day)\n"


class Overrides(UnusedCopiesCase):
    def told(self, **files):
        self.write({"app/__init__.py": "", "app/base.py": BASE, "app/own.py": OWN, "app/page.py": USER, "wsgi.py": "from app.page import page\n\napplication = get_wsgi_application()\npage(1)\n", "manage.py": "import wsgi\n",
                           **{"app/{}.py".format(name): text for name, text in files.items()}})
        self.forget_the_last_project()
        found = self.find()
        return [(finding.sub_rule, finding.message.partition("Little to join: ")[2]) for finding in found if finding.sub_rule.startswith("override")]

    def test_both_classes_are_used(self):
        self.assertEqual([("override", "")], self.told())

    def test_nobody_uses_the_overriding_class(self):
        self.assertEqual([("override-hint", "nobody uses Own, delete it instead.")], self.told(page="from app.own import SIZE\n" + OF_BASE.replace("old_page(day)", "page(day, size=SIZE)"), own=OWN + "\n\nSIZE = 5\n"))

    def test_the_advice_for_the_unused_side(self):
        self.told(page="from app.own import SIZE\n" + OF_BASE.replace("old_page(day)", "page(day, size=SIZE)"), own=OWN + "\n\nSIZE = 5\n")
        self.assertEqual(["delete Own, there is nothing to join"], [finding.fix for finding in self.find() if finding.sub_rule == "override-hint"])

    def test_a_class_that_stands_under_an_if(self):
        page = "from app.own import SIZE\n" + OF_BASE.replace("old_page(day)", "page(day, size=SIZE)")
        head, _, body = OWN.partition("\n\n\n")
        own = head + "\n\nSIZE = 5\nif SIZE:\n" + textwrap.indent(body, "    ")
        self.assertEqual([("override", "")], self.told(page=page, own=own))

    def test_a_class_of_the_branch_waits_for_its_user(self):
        page = "from app.own import SIZE\n" + OF_BASE.replace("old_page(day)", "page(day, size=SIZE)")
        self.commit({"app/__init__.py": "", "app/base.py": BASE, "app/own.py": "SIZE = 5\n", "app/page.py": page, "manage.py": "import wsgi\n",
                     "wsgi.py": "from app.page import page\n\napplication = get_wsgi_application()\npage(1)\n"})
        self.write({"app/own.py": OWN + "\n\nSIZE = 5\n"})
        self.forget_the_last_project()
        self.assertEqual(["override"], [finding.sub_rule for finding in self.find({}, "HEAD")])
        self.assertEqual(["override-hint"], [finding.sub_rule for finding in self.find()])


KEEPS = "    def __init__(self, name, number, owner, colour):\n" + "".join("        self.{0} = {0}\n".format(name) for name in ("name", "number", "owner", "colour"))


class TheReport(WholeCase):
    files = {"app/__init__.py": "", "app/cards.py": "class Base:\n" + KEEPS, "app/one.py": "from app.cards import Base\n\n\nclass One(Base):\n" + KEEPS,
             "app/two.py": "from app.cards import Base\n\n\nclass Two(Base):\n" + KEEPS,
             "app/pages.py": "from app import one, two\n\nCARDS = [one.One(1, 2, 3, 4), two.Two(1, 2, 3, 4)]\n"}

    def test_the_hints_are_one_line_until_the_rule_is_asked_by_name(self):
        whole, by_name = self.report("--all"), self.report("--all", "--only", "DUPLICATE_FUNCTION")
        self.assertIn("2 methods of app/ repeat lines of the method they override", whole)
        self.assertNotIn("2 methods of app/", by_name)
        self.assertEqual([1, 2], [text.count("Rule: DUPLICATE_FUNCTION/override-hint.") for text in (whole, by_name)], whole + by_name)


class SplitOff(unittest.TestCase):
    """Who allowed or switched off override also allowed the part that was separated from it; the opposite is not true."""
    def finding(self, sub_rule):
        return core.Finding((core.CHECK, "app/a.py", 3, "DUPLICATE_FUNCTION", "", ""), sub_rule)

    def test_a_comment(self):
        for sub_rule, token, expected in (("override-hint", "override", True), ("override-hint", "override-hint", True), ("override", "override-hint", False), ("whole-copy", "override", False)):
            with self.subTest(sub_rule=sub_rule, token=token):
                self.assertEqual(expected, bool(core.comment_allows(self.finding(sub_rule), {"DUPLICATE_FUNCTION/" + token})))

    def test_a_rule_of_the_project(self):
        rules = [{"code": "DUPLICATE_FUNCTION/override", "paths": ["*"], "as": "off"}]
        self.assertIs(rules[0], core.project_rule_for(rules, "DUPLICATE_FUNCTION", "app/a.py", "override-hint"))
        own = {"code": "DUPLICATE_FUNCTION/override-hint", "paths": ["*"], "as": "check"}
        self.assertIs(own, core.project_rule_for([*rules, own], "DUPLICATE_FUNCTION", "app/a.py", "override-hint"))
        self.assertIsNone(core.project_rule_for([own], "DUPLICATE_FUNCTION", "app/a.py", "override"))

    def test_it_never_blocks(self):
        with unittest.mock.patch.object(core, "duplicates_block", return_value=True):
            self.assertEqual([True, False], [core.is_blocked_copy("DUPLICATE_FUNCTION/" + name) for name in ("function-copy", "override-hint")])


class OneLine(unittest.TestCase):
    PLACES = (("app/b.py", 9, "B.run repeats A.run in app/a.py:3, which it overrides, without a difference. Little to join: one statement is equal."),
              ("app/a.py", 7, "lines 8-9 of C.__init__ repeat A.__init__ in app/a.py:1, which it overrides. Little to join: nobody uses C, delete it instead."),
              ("tools/c.py", 3, "D.go repeats A.go in app/a.py:5, which it overrides, without a difference. Little to join: one statement is equal."))

    def joined(self, is_whole):
        findings = core.FindingList()
        for path, line, text in self.PLACES:
            findings.add(core.CHECK, path, line, "DUPLICATE_FUNCTION", text, "call super()", sub_rule="override-hint")
        findings.add(core.CHECK, "app/a.py", 1, "DUPLICATE_FUNCTION", "X.save repeats", "call super()", sub_rule="override")
        copies.join_override_hints(findings, is_whole, "review --only DUPLICATE_FUNCTION")
        return [(one[1], one[2], one[4]) for one in findings.findings]

    def test_one_line_of_each_top_folder(self):
        self.assertEqual([("app/a.py", 7, "2 methods of app/ repeat lines of the method they override, with little to join in each: C.__init__ (app/a.py:7: nobody uses C, delete it instead), "
                                          "B.run (app/b.py:9: one statement is equal)."), self.PLACES[2], ("app/a.py", 1, "X.save repeats")], self.joined(True))

    def test_one_line_of_a_branch(self):
        text = self.joined(False)[0][2]
        self.assertTrue(text.startswith("3 methods repeat lines"), text)
        for path, line, _text in self.PLACES:
            self.assertIn("{}:{}".format(path, line), text)


if __name__ == "__main__":
    unittest.main()
