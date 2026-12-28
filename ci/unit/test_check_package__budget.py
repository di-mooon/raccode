"""Tests of ci/check_package.py: the field default_off of the catalogue of rules.

default_off is {"noise", "reason_en"} with texts that are not empty. A code of SECURITY_CODES never has it, neither the code nor a kind
of it, unless SECURITY_CODES_MAY_BE_OFF names it."""
import ast
import json
import unittest

from load_modules import REPO, load

check_package = load("ci/check_package.py")

SOURCE = 'SECURITY_CODES = {"XSS", "CSRF_EXEMPT"}\n'
GOOD = {"noise": "14 of 34 right", "reason_en": "one line"}


def item(code, default_off=None, sub_rules=None):
    entry = {"code": code}
    if default_off is not None:
        entry["default_off"] = default_off
    if sub_rules is not None:
        entry["sub_rules"] = sub_rules
    return entry


class TestDefaultOff(unittest.TestCase):
    def setUp(self):
        check_package.violations.clear()
        self.addCleanup(check_package.violations.clear)

    def check(self, *catalog):
        check_package.check_default_off("catalog.json", list(catalog), SOURCE)
        return list(check_package.violations)

    def test_valid_entries_pass(self):
        self.assertEqual(self.check(item("NOISY", GOOD), item("PLAIN"),
                                    item("FORMS", sub_rules=[{"id": "loud", "default_off": GOOD}, {"id": "calm"}])), [])

    def test_security_code_rejected(self):
        self.assertEqual(self.check(item("XSS", GOOD)), [
            "catalog.json: XSS: a code about security must not be off by default (noise is no reason to switch such a check off)"])

    def test_sub_rule_of_security_code_rejected(self):
        violations = self.check(item("CSRF_EXEMPT", sub_rules=[{"id": "view", "default_off": GOOD}]))
        self.assertEqual(len(violations), 1)
        self.assertIn("CSRF_EXEMPT/view: a code about security", violations[0])

    def test_security_code_named_by_a_person_passes(self):
        source = SOURCE + 'SECURITY_CODES_MAY_BE_OFF = {"XSS"}\n'
        check_package.check_default_off("catalog.json", [item("XSS", GOOD), item("CSRF_EXEMPT", GOOD)], source)
        self.assertEqual(len(check_package.violations), 1)
        self.assertIn("CSRF_EXEMPT: a code about security", list(check_package.violations)[0])

    def test_sub_rule_named_by_a_person_leaves_the_others_guarded(self):
        source = SOURCE + 'SECURITY_CODES_MAY_BE_OFF = {"XSS/calm"}\n'
        forms = [{"id": "calm", "default_off": GOOD}, {"id": "loud", "default_off": GOOD}]
        check_package.check_default_off("catalog.json", [item("XSS", sub_rules=forms)], source)
        self.assertEqual(len(check_package.violations), 1)
        self.assertIn("XSS/loud: a code about security", list(check_package.violations)[0])

    def test_malformed_entries_rejected(self):
        for value in ("41 %", {}, {"noise": "41 %"}, {"noise": "", "reason_en": "r"},
                      {"noise": "41 %", "reason_en": "r", "extra": "x"}, {"noise": 41, "reason_en": "r"}):
            with self.subTest(value=value):
                check_package.violations.clear()
                violations = self.check(item("NOISY", value))
                self.assertEqual(len(violations), 1)
                self.assertIn('NOISY: default_off is {"noise":', violations[0])

    def test_code_does_not_hide_measured_sub_rule(self):
        measured = {"id": "proven", "measured": "19 of 21 right"}
        violations = self.check(item("FORMS", GOOD, sub_rules=[measured, {"id": "calm"}]))
        self.assertEqual(len(violations), 1)
        self.assertIn("FORMS/proven: this kind has a measurement", violations[0])

    def test_measured_sub_rule_with_own_entry_or_visible_code_passes(self):
        measured = {"id": "proven", "measured": "19 of 21 right"}
        self.assertEqual(self.check(item("FORMS", GOOD, sub_rules=[{**measured, "default_off": GOOD}]),
                                    item("ROUTES", sub_rules=[measured, {"id": "loud", "default_off": GOOD}])), [])

    def test_no_code_of_the_catalog_hides_a_measured_sub_rule(self):
        catalog = json.loads((check_package.package_source.package_folder(REPO) / check_package.RULES_CATALOG).read_text(encoding="utf-8"))
        self.assertEqual(check_package.hidden_by_code(catalog), [])

    def test_real_catalog_and_script_pass(self):
        catalog = json.loads((check_package.package_source.package_folder(REPO) / check_package.RULES_CATALOG)
                             .read_text(encoding="utf-8"))
        source = check_package.review_checks_source(REPO)
        self.assertIn("SECRET_LITERAL", check_package.named_set_strings(ast.parse(source), "SECURITY_CODES"))
        check_package.check_default_off("catalog.json", catalog, source)
        self.assertEqual(list(check_package.violations), [])
        self.assertTrue(any("default_off" in entry for entry in catalog))


class TestLevels(unittest.TestCase):
    CHECKS = """CHECK_ONLY_CODES = {"ONE/low"}
findings.add(BLOCKING, path, 1, "ONE", "text", "fix", sub_rule="low")
findings.add(BLOCKING, path, 1, "ONE", "text", "fix", sub_rule="high")
findings.add(level, path, 1, "ONE", "text", "fix", sub_rule="open")
"""

    def wrong(self, **levels):
        check_package.violations.clear()
        self.addCleanup(check_package.violations.clear)
        kinds = [{"id": name, **({"severity": level} if level else {})} for name, level in levels.items()]
        check_package.check_levels("catalog.json", [{"code": "ONE", "severity": "CHECK", "sub_rules": kinds}], [self.CHECKS])
        return list(check_package.violations)

    def test_the_catalogue_has_the_level_the_check_prints(self):
        self.assertEqual(self.wrong(low="", high="BLOCKING", open=""), [])

    def test_another_level(self):
        self.assertEqual(self.wrong(low="", high=""), ["catalog.json: ONE/high: the check prints BLOCKING, the catalogue says CHECK: give this kind its own severity"])


if __name__ == "__main__":
    unittest.main()
