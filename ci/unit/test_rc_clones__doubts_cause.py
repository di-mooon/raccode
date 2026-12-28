"""A part of test_rc_clones__doubts.py: one cause is named once, and what else is to decide."""
import unittest

from test_rc_clones import SAME_EXPORT
from raccode import core
from raccode.rules.unused import refer_to_copies
from test_rc_clones__doubts import OneCauseCase


class OneCause(OneCauseCase):
    def test_what_is_left_to_decide(self):
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        short = own.replace("    writer.write([rows.count()])\n", "")
        self.assertIn("little work", self.doubt_of(short, short.replace("awards", "fields")))
        self.assertIn("old code", self.doubt_of(own, other, "app/legacy/b.py"))
        self.assertIn("in common", self.doubt_of(own, other, "mail/b.py"))
        self.assertIn("two places", self.doubt_of(own, own, "kiosk/app/a.py"))

    def test_one_cause_is_told_once(self):
        self.assert_told_once("rules")

    def test_a_guess_takes_no_copy_away(self):
        findings = core.FindingList()
        findings.add(core.CHECK, "app/part.py", 1, "UNUSED_NEW_CODE", "text", "", sub_rule="unused-function-hint")
        findings.add(core.CHECK, "app/part.py", 8, "DUPLICATE_FUNCTION", "text", "", sub_rule="possible-copy", copied=(("app/day.py", "app/part.py"), 9, ("app/part.py", 1)))
        findings.remove_copies_of_unused()
        self.assertEqual(len(findings.findings), 2)

    def told(self, sub_rule, sides):
        findings = core.FindingList()
        findings.add(core.CHECK, "app/part.py", 40, "UNUSED_NEW_CODE", "new method last is not used.", "", sub_rule=sub_rule)
        findings.add(core.CHECK, "app/part.py", 8, "DUPLICATE_FUNCTION", "lines 8-14 are the same.", "", sub_rule="likely-copy", copied=(("app/part.py",), 9, None, sides, ("app/part.py",)))
        refer_to_copies(findings)
        return [finding[4] for finding in findings.findings]

    def test_the_copy_and_the_unused_side_name_each_other(self):
        sides = (("app/part.py", 1, "submit"), ("app/part.py", 40, "last"))
        self.assertEqual(self.told("unused-method", sides), [
            "new method last is not used. Its code stands at app/part.py:8 too.",
            "lines 8-14 are the same. Join nothing with a side nobody uses: last (app/part.py:40)."])
        self.assertIn("Answer first whether anybody uses last (app/part.py:40).", self.told("unused-method-hint", sides)[1])

    def test_another_unused_definition_is_not_named(self):
        self.assertEqual(self.told("unused-method", (("app/part.py", 1, "submit"), ("app/part.py", 60, "last"))), ["new method last is not used.", "lines 8-14 are the same."])


if __name__ == "__main__":
    unittest.main()
