"""Unit tests of rules/unused_members.py: one place, one finding. What is found and what is not is checked by the forms (review_forms/unused_new_code.py)."""
import unittest

from test_rc_clones import rc_clones   # noqa: F401 it takes the package of this clone
from raccode.core import CHECK, FindingList
from raccode.rules.unused_members import join_hooks


class OneFindingForAPlace(unittest.TestCase):
    def found(self, *places):
        findings = FindingList()
        for path, line, code, sub_rule in places:
            findings.add(CHECK, path, line, code, "message", "fix", sub_rule=sub_rule)
        join_hooks(findings)
        return [(finding[1], finding[2], finding[3]) for finding in findings.findings]

    def test_both_rules_name_the_method(self):
        self.assertEqual(self.found(("a.py", 3, "UNKNOWN_MEMBER", "hook-name"), ("a.py", 3, "UNUSED_NEW_CODE", "unused-hook")), [("a.py", 3, "UNUSED_NEW_CODE")])

    def test_only_one_rule_names_it(self):
        for places in ((("a.py", 3, "UNKNOWN_MEMBER", "hook-name"), ("a.py", 9, "UNUSED_NEW_CODE", "unused-hook")),
                       (("a.py", 3, "UNKNOWN_MEMBER", "hook-name"), ("b.py", 3, "UNUSED_NEW_CODE", "unused-hook")),
                       (("a.py", 3, "UNKNOWN_MEMBER", "form-key"), ("a.py", 3, "UNUSED_NEW_CODE", "unused-hook"))):
            with self.subTest(places=places):
                self.assertEqual(len(self.found(*places)), 2)


if __name__ == "__main__":
    unittest.main()
