"""Unit tests of ci/launch/review_checks.py: the noise budget (default_off in the catalog of rules).

A code with default_off is not printed and not counted until "enable" of the settings of the project (of its base branch) or of the passed decisions,
or the setting REVIEW_ALL_CODES=on switches it on; a security code is not switched off. The catalog is replaced, git is not needed (except in the end-to-end test at the end)."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import TOOLS, load, passed_file

review_checks = load("ci/launch/review_checks.py")

DECISIONS = "RACCODE_DECISIONS"
NOISE_LINE = "{} %".format(review_checks.NOISE_BUDGET_PERCENT)
NOISY = {"noise": "50 % on the corpus 2026-11-29", "reason_en": "test reason"}


def catalog_item(code, default_off=None, sub_rules=()):
    item = {"code": code, "area": "python", "severity": "CHECK", "analog": "", "linter_misses": "",
            "what_en": "what " + code, "what_ru": "что " + code, "why_en": "why", "fix_en": "fix", "example": "x = 1",
            "notes": ""}
    if default_off:
        item["default_off"] = default_off
    if sub_rules:
        item["sub_rules"] = [dict({"what_en": "form", "what_ru": "форма", "example": "y = 2", "fix_en": "fix"}, **rule)
                             for rule in sub_rules]
    return item


CATALOG = {item["code"]: item for item in [
    catalog_item("NOISY_CODE", NOISY, sub_rules=[{"id": "one-form"}, {"id": "two-form"}]),
    catalog_item("QUIET_CODE", sub_rules=[{"id": "loud-form", "default_off": NOISY}, {"id": "calm-form"}]),
    catalog_item("PLAIN_CODE"),
    catalog_item("XSS", NOISY),   # a security code: default_off is never applied
    catalog_item("ALLOW_ANY", NOISY),   # a security code a person allowed to be off
]}


class BudgetCase(unittest.TestCase):
    def setUp(self):
        review_checks.default_off_entries.cache_clear()
        patcher = mock.patch.object(review_checks, "read_rules_catalog", return_value=CATALOG)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(review_checks.default_off_entries.cache_clear)
        environment = mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": ""})
        environment.start()
        self.addCleanup(environment.stop)
        self.base_rules = None

    def findings(self, *rule_ids):
        findings = review_checks.FindingList()
        for line_number, rule_id in enumerate(rule_ids, start=1):
            code, sub_rule = review_checks.split_rule_id(rule_id)
            findings.add(review_checks.CHECK, "app/a.py", line_number, code, "message", "fix", sub_rule)
        return findings

    def hide(self, findings, notes=None):
        with contextlib.nullcontext() if self.base_rules is None else passed_file(DECISIONS, self.base_rules):
            return review_checks.hide_default_off(findings, "base", [] if notes is None else notes)

    @staticmethod
    def kept(findings):
        return [review_checks.finding_rule_id(finding) for finding in findings.findings]


class TestFilter(BudgetCase):
    def test_default_off_code_hidden_and_noted(self):
        findings = self.findings("NOISY_CODE/one-form", "NOISY_CODE/two-form", "PLAIN_CODE")
        note = self.hide(findings)
        self.assertEqual(self.kept(findings), ["PLAIN_CODE"])
        self.assertEqual(note, '2 findings of 1 codes are off by default (noise above ' + NOISE_LINE + ' on the corpus, or too few to prove): NOISY_CODE; '
                               'turn on: "enable" in [tool.raccode] of pyproject.toml or REVIEW_ALL_CODES=on')

    def test_nothing_hidden_no_note(self):
        findings = self.findings("PLAIN_CODE", "QUIET_CODE/calm-form")
        self.assertEqual(self.hide(findings), "")
        self.assertEqual(self.kept(findings), ["PLAIN_CODE", "QUIET_CODE/calm-form"])

    def test_sub_rule_default_off_hides_only_that_form(self):
        findings = self.findings("QUIET_CODE/loud-form", "QUIET_CODE/calm-form")
        self.assertIn("QUIET_CODE", self.hide(findings))
        self.assertEqual(self.kept(findings), ["QUIET_CODE/calm-form"])

    def test_note_names_the_hidden_form_of_a_code_that_stands_in_the_report(self):
        note = self.hide(self.findings("QUIET_CODE/loud-form", "QUIET_CODE/calm-form", "NOISY_CODE/one-form"))
        self.assertTrue(note.startswith("2 findings of 2 codes are off by default"), note)
        self.assertIn(": NOISY_CODE, QUIET_CODE/loud-form;", note)

    def test_security_code_never_hidden(self):
        findings = self.findings("XSS")
        self.assertEqual(self.hide(findings), "")
        self.assertEqual(self.kept(findings), ["XSS"])
        self.assertNotIn("XSS", review_checks.default_off_entries())

    def test_named_security_codes_hidden_and_turned_on_by_the_project(self):
        findings = self.findings("ALLOW_ANY", "XSS")
        self.assertIn("ALLOW_ANY", self.hide(findings))
        self.assertEqual(self.kept(findings), ["XSS"])
        self.base_rules = {"enable": ["ALLOW_ANY"]}
        findings = self.findings("ALLOW_ANY")
        self.assertEqual(self.hide(findings), "")
        self.assertEqual(self.kept(findings), ["ALLOW_ANY"])

    def test_only_the_decided_security_codes_may_be_off(self):
        self.assertEqual(review_checks.SECURITY_CODES_MAY_BE_OFF,
                         {"ALLOW_ANY", "ALLOW_ANY/no-default-permission", "QUERYSET_NOT_FILTERED", "CSRF_EXEMPT", "LOG_REQUEST_DATA/unknown-body"})
        self.assertLessEqual({name.split("/")[0] for name in review_checks.SECURITY_CODES_MAY_BE_OFF}, review_checks.SECURITY_CODES)

    def test_a_named_sub_rule_leaves_the_rest_of_its_code_on(self):
        self.assertTrue(review_checks.is_always_on("LOG_REQUEST_DATA/secret-value"))
        self.assertTrue(review_checks.is_always_on("LOG_REQUEST_DATA"))
        self.assertFalse(review_checks.is_always_on("LOG_REQUEST_DATA/unknown-body"))

    def test_note_counts_codes(self):
        note = self.hide(self.findings("NOISY_CODE", "QUIET_CODE/loud-form", "NOISY_CODE"))
        self.assertTrue(note.startswith("3 findings of 2 codes are off by default"), note)
        self.assertIn(": NOISY_CODE, QUIET_CODE;", note)


class TestSetting(BudgetCase):
    def test_check_setting_at_block_keeps_the_code(self):
        with mock.patch.dict(os.environ, {"QUIET_CODE_CHECK": "block"}):
            findings = self.findings("QUIET_CODE/loud-form", "NOISY_CODE")
            self.assertIn("NOISY_CODE", self.hide(findings))
            self.assertEqual(self.kept(findings), ["QUIET_CODE/loud-form"])
        for value in ("report", "off"):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"QUIET_CODE_CHECK": value}):
                findings = self.findings("QUIET_CODE/loud-form")
                self.hide(findings)
                self.assertEqual(self.kept(findings), [])

    def test_all_codes_on_shows_everything(self):
        for value in ("on", "ON", " on "):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": value}):
                findings = self.findings("NOISY_CODE", "QUIET_CODE/loud-form")
                self.assertEqual(self.hide(findings), "")
                self.assertEqual(self.kept(findings), ["NOISY_CODE", "QUIET_CODE/loud-form"])

    def test_all_codes_off_hides(self):
        with mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": "off"}):
            findings = self.findings("NOISY_CODE")
            self.assertNotEqual(self.hide(findings), "")
            self.assertEqual(self.kept(findings), [])

    def test_team_config_has_the_key_off(self):
        config = json.loads((TOOLS / "defaults.json").read_text(encoding="utf-8"))
        self.assertEqual(config.get("REVIEW_ALL_CODES"), "off")


class TestEnableList(BudgetCase):
    def test_enable_code_turns_on_every_form(self):
        self.base_rules = {"enable": ["NOISY_CODE"]}
        findings = self.findings("NOISY_CODE/one-form", "NOISY_CODE/two-form", "QUIET_CODE/loud-form")
        note = self.hide(findings)
        self.assertEqual(self.kept(findings), ["NOISY_CODE/one-form", "NOISY_CODE/two-form"])
        self.assertIn("1 findings of 1 codes", note)

    def test_enable_one_form_of_a_code_off(self):
        self.base_rules = {"enable": ["NOISY_CODE/one-form"]}
        findings = self.findings("NOISY_CODE/one-form", "NOISY_CODE/two-form")
        self.hide(findings)
        self.assertEqual(self.kept(findings), ["NOISY_CODE/one-form"])

    def test_enable_sub_rule_off_by_itself(self):
        self.base_rules = {"enable": ["QUIET_CODE/loud-form"]}
        findings = self.findings("QUIET_CODE/loud-form")
        self.assertEqual(self.hide(findings), "")
        self.assertEqual(self.kept(findings), ["QUIET_CODE/loud-form"])

    def test_unknown_code_noted_not_applied(self):
        self.base_rules = {"enable": ["NOISY_COD"]}
        notes = []
        findings = self.findings("NOISY_CODE")
        self.hide(findings, notes)
        self.assertEqual(self.kept(findings), [])
        self.assertEqual(len(notes), 1)
        self.assertIn('"enable": NOISY_COD is not a code of the report', notes[0])
        self.assertIn("did you mean NOISY_CODE?", notes[0])

    def test_enable_not_a_list_noted(self):
        for value in ("NOISY_CODE", ["NOISY_CODE", 3], {"NOISY_CODE": True}):
            with self.subTest(value=value):
                self.base_rules = {"enable": value}
                notes = []
                findings = self.findings("NOISY_CODE")
                self.hide(findings, notes)
                self.assertEqual(self.kept(findings), [])
                self.assertEqual(notes, [DECISIONS + ' "enable" not applied: it is a list of codes'])

    def test_broken_or_missing_file_hides_silently(self):
        """read_project_rules() tells of it."""
        for text in ("", "{not json", "[1, 2]", "﻿{}"):
            with self.subTest(text=text):
                notes = []
                findings = self.findings("NOISY_CODE")
                with passed_file(DECISIONS, text):
                    self.assertNotEqual(review_checks.hide_default_off(findings, "base", notes), "")
                self.assertEqual(notes, [])
                self.assertEqual(self.kept(findings), [])

    def test_enable_alone_is_a_known_key(self):
        notes = []
        with passed_file(DECISIONS, {"source": "own/decisions.json", "enable": ["NOISY_CODE"]}):
            self.assertEqual(review_checks.read_project_rules(notes, "base"), [])
        self.assertEqual(notes, [])


class TestExplainAndList(BudgetCase):
    def output(self, function, *arguments):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            function(*arguments)
        return stream.getvalue()

    def test_explain_code_off_by_default(self):
        text = self.output(review_checks.explain_rule, "NOISY_CODE")
        self.assertIn("Off by default: noise 50 % on the corpus 2026-11-29 (test reason). Turn on: "
                      'enable = ["NOISY_CODE"] in [tool.raccode] of pyproject.toml of the base branch, or the setting '
                      "REVIEW_ALL_CODES=on.", text)

    def test_explain_sub_rule_of_code_off(self):
        self.assertIn('enable = ["NOISY_CODE/one-form"]', self.output(review_checks.explain_rule, "NOISY_CODE/one-form"))
        self.assertIn("Off by default", self.output(review_checks.explain_rule, "QUIET_CODE/loud-form"))

    def test_explain_code_on_has_no_line(self):
        for code in ("PLAIN_CODE", "QUIET_CODE/calm-form", "QUIET_CODE", "XSS"):
            with self.subTest(code=code):
                self.assertNotIn("Off by default", self.output(review_checks.explain_rule, code))

    def test_list_rules_markdown_states(self):
        rows = {line.split("`")[1]: line.split(" | ")[1:] for line in self.output(review_checks.list_rules, True).splitlines() if line.startswith("| `")}
        states = {name: cells[3] if len(cells) > 4 else cells[1] for name, cells in rows.items()}
        self.assertEqual(states, {"NOISY_CODE": "off", "QUIET_CODE": "1 of 2 kinds", "PLAIN_CODE": "on", "XSS": "on", "ALLOW_ANY": "off",
                                  "NOISY_CODE/one-form": "off", "NOISY_CODE/two-form": "off", "QUIET_CODE/loud-form": "off", "QUIET_CODE/calm-form": "on"})

    def test_list_rules_plain_line(self):
        self.assertIn("Off by default (noise above " + NOISE_LINE + " on the corpus, or too few to prove): NOISY_CODE, QUIET_CODE/loud-form, ALLOW_ANY;",
                      self.output(review_checks.list_rules, False))

    def test_nothing_is_off_without_default_off(self):
        catalog = {"PLAIN_CODE": CATALOG["PLAIN_CODE"]}
        review_checks.default_off_entries.cache_clear()
        with mock.patch.object(review_checks, "read_rules_catalog", return_value=catalog):
            self.assertNotIn("Off by default", self.output(review_checks.list_rules, False))
            table = self.output(review_checks.list_rules, True)
        self.assertIn("| `PLAIN_CODE` |  | python | CHECK | on | yes |  | what PLAIN_CODE |", table)
        self.assertNotIn("## Kinds", table)


class TestRealCatalog(unittest.TestCase):
    def setUp(self):
        review_checks.default_off_entries.cache_clear()
        self.addCleanup(review_checks.default_off_entries.cache_clear)

    def test_similar_codes_off_and_only_the_named_security_codes(self):
        entries = review_checks.default_off_entries()
        self.assertIn("SIMILAR_FUNCTION", entries)
        self.assertIn("SIMILAR_QUERY", entries)
        self.assertEqual({rule_id for rule_id in entries if review_checks.is_security_code(rule_id)},
                         review_checks.SECURITY_CODES_MAY_BE_OFF)


FORM = ("from shop.models import Order\n\n\ndef paid_orders(customer):\n"
        "    return list(Order.objects.filter(customer=customer, total__gt=0, external_ref='x'))\n\n\n"
        "def big_orders(customer):\n"
        "    return list(Order.objects.filter(customer=customer, total__gt=0, external_ref='x'))\n")
MODELS = ("from django.db import models\n\n\nclass Order(models.Model):\n"
          "    customer = models.IntegerField()\n    total = models.IntegerField(default=0)\n"
          "    external_ref = models.CharField(max_length=40)\n")


class TestReportEndToEnd(unittest.TestCase):
    """review_checks.py as a process of its own: SIMILAR_QUERY is hidden with a note at the end, enable and REVIEW_ALL_CODES
    bring it back."""

    def run_report(self, enable=None, all_codes="", form=FORM):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment.update(REVIEW_ALL_CODES=all_codes, BASE_BRANCH="")

        def git(*arguments):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                            *arguments], cwd=str(root), env=environment, check=True, capture_output=True)
        git("init", "-q")
        (root / "shop").mkdir()
        (root / "shop" / "__init__.py").write_text("", encoding="utf-8")
        (root / "shop" / "models.py").write_text(MODELS, encoding="utf-8")
        if enable is not None:
            (root / "raccode.toml").write_text("enable = {}\n".format(json.dumps(enable)), encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", "base")
        (root / "shop" / "orders.py").write_text(form, encoding="utf-8")
        result = subprocess.run([sys.executable, str(TOOLS / "review_checks.py"), "--base", "HEAD", "--no-django"],
                                cwd=str(root), env=environment, capture_output=True, text=True, encoding="utf-8",
                                timeout=120)
        return result.stdout

    def test_hidden_by_default_with_last_note(self):
        output = self.run_report()
        self.assertNotIn("[SIMILAR_QUERY]", output)
        self.assertTrue(output.rstrip().splitlines()[-1].startswith(
            "Note: 3 findings of 2 codes are off by default (noise above " + NOISE_LINE +
            " on the corpus, or too few to prove): SIMILAR_QUERY, UNINDEXED_FILTER;"), output)

    def test_shown_with_setting_or_enable(self):
        output = self.run_report(all_codes="on")
        self.assertIn("[SIMILAR_QUERY]", output)
        self.assertNotIn("off by default", output)
        output = self.run_report(enable=["SIMILAR_QUERY", "UNINDEXED_FILTER"])
        self.assertIn("[SIMILAR_QUERY]", output)
        self.assertNotIn("findings of", output)   # nothing was hidden
        self.assertRegex(output, "Note: off by default and not looked for: .*STATE_NOT_SAVED")

    def test_check_of_an_enabled_code_runs(self):
        form = "def check_port(port):\n    return int(port)\n"
        for enable, is_shown in ((None, False), (["VALIDATOR_CHECKS_NOTHING"], True)):
            output = self.run_report(enable=enable, form=form)
            self.assertEqual(is_shown, "[VALIDATOR_CHECKS_NOTHING]" in output, output)
            self.assertNotIn(is_shown, [bool(re.search("not looked for: .*VALIDATOR_CHECKS_NOTHING", output))])


if __name__ == "__main__":
    unittest.main()
