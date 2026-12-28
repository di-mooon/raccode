"""A part of test_review_checks__files.py: what is not checked, noise and the edit of a file."""
import contextlib
import io
import json
import os
import re
import unittest
from unittest import mock

from load_modules import with_ops_areas
from test_review_checks__files import BranchCase, FLOW, in_folder
from raccode import cli, core, step
from raccode.files import api as files_api
from raccode.files import review as files_review
from raccode.standards import script_standard


BROKEN = "services:\n  web:\n    image: a\n   ports: [\n"


class NoiseBudget(BranchCase):
    CHANGE = {"compose.yml": "services:\n  web:\n    image: a\n    healthcheck:\n      test: curl http://localhost/\n"}
    FOUND = {("COMPOSE/probe-without-fail", "compose.yml", 5)}

    def test_off_enabled_and_all_codes(self):
        self.assertEqual(set(), self.review({"a.txt": ""}, self.CHANGE))
        self.assertIn("1 findings of 1 codes are off by default", self.output)
        self.assertEqual(self.FOUND, self.review({"a.txt": ""}, self.CHANGE, REVIEW_ALL_CODES="on"))
        enabled = {"raccode.toml": 'enable = ["COMPOSE/probe-without-fail"]\n'}
        self.assertEqual(self.FOUND, self.review(enabled, self.CHANGE))

    @with_ops_areas()
    def test_every_rule_that_is_off_says_why(self):
        catalog = core.read_rules_catalog()
        for code in files_review.FILE_RULE_CODES:
            for sub_rule in catalog[code]["sub_rules"]:
                off = sub_rule.get("default_off")
                self.assertTrue(off is None or re.search(r"\d+ (?:projects|of \d+)|not measured", off["noise"]) and off["reason_en"], sub_rule["id"])


class NothingIsSilent(BranchCase):
    def test_unread_file(self):
        self.review({"a.txt": ""}, {"compose.yml": BROKEN})
        self.assertRegex(self.output, r"Note: not checked: compose\.yml: \S+")
        for name, text in {"requirements.txt": "# слой\na==1\n".encode("cp1251"), "Dockerfile": "FROM b\n".encode("utf-16"),
                           "run.sh": "echo 'a\n", FLOW: "on: push\njobs:\n  a:\n    steps:\n      - run: echo 'a\n"}.items():
            self.review({"a.txt": ""}, {name: text})
            self.assertRegex(self.output, "Note: not checked: {}: (?:not UTF-8 text|.*not closed)".format(re.escape(name)))
        self.review({"compose.yml": BROKEN}, {"Dockerfile": "FROM b\n"})
        self.assertIn("Note: not checked: 1 files this branch does not change cannot be read", self.output)

    def test_yaml_templates_are_one_line(self):
        filled = {"a.yml": 'x: "{{ root }}"/etc\n', "b.yml": "{% for h in hosts %}\n{{ h }}: 1\n{% endfor %}\n", "c.yml": "x:\n  {{ name }}:\n    y: 1\n"}
        for end, settings in ((".yml", {"RACCODE_OPS": "on"}), (".compose.yml", {})):
            with self.subTest(end):
                files = {name.replace(".yml", end): text for name, text in {**filled, "wrong.yml": "a: 1\n b: 2\n"}.items()}
                self.review({"a.txt": ""}, files, **settings)
                self.assertIn("not checked: 3 YAML templates, they are YAML only after they are filled in: a{0}, b{0}, c{0}".format(end), self.output)
                self.assertRegex(self.output, r"not checked: wrong{}: \S.* \(line 2\)".format(re.escape(end)))
                self.assertNotIn("not checked: a" + end, self.output)

    def notes_of(self, **patched):
        self.repository({"a.txt": ""}, {"Dockerfile": "FROM b\nCOPY x /\n"})
        findings, notes = core.FindingList(), []
        with in_folder(self.root), mock.patch.object(files_api, "check", **patched):
            files_review.check_project_files({"Dockerfile": {1, 2}}, "HEAD", findings, notes, False)
        return [finding[3] for finding in findings.findings], notes

    def test_rule_that_failed(self):
        found, notes = self.notes_of(return_value=files_api.Result([], [], [("check_copied_paths", "KeyError('a')")]))
        self.assertEqual(([], ["tool error: the file rule check_copied_paths stopped, its findings are missing: KeyError('a')"]), (found, notes))

    def test_rule_that_raises(self):
        """An error inside a rule: the other rules go on; in the base commit the report says that the comparison was not made."""
        def broken(facts):
            raise KeyError(facts.project.root)

        self.repository({"Dockerfile": "FROM b\nCOPY x /\n"}, {"Dockerfile": "FROM b\nCOPY x /\nCOPY y /\n"})
        rules = [*files_api.files_rules_docker.rules(), broken]
        notes = []
        with in_folder(self.root), mock.patch.object(files_api.files_rules_docker, "rules", return_value=rules):
            found = files_review.findings_of_branch(str(self.root), {"Dockerfile": {3}}, "HEAD", False, notes)
        self.assertEqual([3], [finding.line for finding in found])
        self.assertRegex(notes[0], r"\Atool error: the file rule broken stopped")
        self.assertRegex(notes[1], r"\Atool error: the file rules did not read the base commit")

    def test_no_memory(self):
        found, notes = self.notes_of(side_effect=MemoryError())
        self.assertEqual([], found)
        self.assertRegex(notes[0], r"\Atool error: the file rules did not run \(MemoryError")


class HookAfterAnEdit(BranchCase):
    BASE = {"a.txt": "", "Dockerfile": "FROM b\nRUN x\n", "ci/a.sh": "echo 1\n"}
    CHANGE = {"Dockerfile": "FROM b\nCOPY requirements.txt /\n", "ci/a.sh": "source \"$(dirname \"$0\")/lib.sh\"\n"}

    def hook(self, path):
        text = io.StringIO()
        with in_folder(self.root), contextlib.redirect_stdout(text), mock.patch.dict(os.environ, {"REVIEW_ON_EDIT": "on"}), \
                mock.patch.object(script_standard, "run_shellcheck"):   # a computer that has it would add its own findings
            code = cli.run_hook(str(self.root / path))
        return code, text.getvalue()

    def test_no_blocking_rule_no_work(self):
        self.repository(self.BASE, self.CHANGE)
        with mock.patch.object(files_api, "check") as check:
            self.assertEqual((0, ""), self.hook("Dockerfile"))
            self.assertEqual((0, ""), self.hook("ci/a.sh"))
        check.assert_not_called()

    @with_ops_areas()
    def test_blocking_rule(self):
        """The rule became BLOCKING: the hook shows it for the edited file and does not show findings of other files."""
        self.repository(self.BASE, self.CHANGE)
        catalog = json.loads(json.dumps(core.read_rules_catalog()))
        for code in files_review.FILE_RULE_CODES:
            catalog[code]["severity"] = core.BLOCKING
        with mock.patch.object(core, "read_rules_catalog", return_value=catalog), \
                mock.patch.object(step, "read_rules_catalog", return_value=catalog), \
                mock.patch.object(files_review, "read_rules_catalog", return_value=catalog):
            for path, place in (("Dockerfile", "Dockerfile:2 [DOCKERFILE]"), ("ci/a.sh", "ci/a.sh:1 [SHELL]")):
                code, text = self.hook(path)
                self.assertEqual(cli.HOOK_EXIT_CODE_WITH_FINDINGS, code, text)
                self.assertIn(place, text)
                self.assertEqual(1, text.count(" Rule: "), text)
            self.write({"compose.yml": BROKEN})
            self.assertRegex(self.hook("compose.yml")[1], r"Note: not checked: compose\.yml: \S+")


if __name__ == "__main__":
    unittest.main()
