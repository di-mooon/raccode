"""Unit tests of ci/launch/project_rules.py: the rules of a project that a JSON file passes: reading, errors, glob, added/unless, the run for the author of the rules."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from load_modules import load, passed_file

project_rules = load("ci/launch/project_rules.py")
VARIABLE = "RACCODE_PROJECT_RULES"
RULE = {"files": "backend/warehouse/**/*.py", "added": "shelf_code\\s*=[^=].*box_code", "say": "keep  the code of the shelf", "note": "docs/warehouse.md"}


def loaded(value):
    with passed_file(VARIABLE, value):
        return project_rules.load()


class TestLoad(unittest.TestCase):
    def test_an_entry_is_a_check(self):
        checks, errors = loaded([RULE])
        self.assertEqual(errors, [])
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["note"], "docs/warehouse.md")
        self.assertEqual(checks[0]["say"], "keep the code of the shelf")

    def test_list_crlf_and_bom(self):
        checks, errors = loaded('\ufeff[{"files": ["a/*.py", "b/**"], "added": "x", "say": "s"},\r\n {"files": "c.py", "added": "y", "unless": "ok", "say": "t"}]\r\n')
        self.assertEqual((len(checks), errors), (2, []))
        self.assertIsNotNone(checks[1]["unless"])
        self.assertEqual(checks[1]["note"], "")

    def test_broken_entries_are_errors(self):
        checks, errors = loaded([{"files": "a", "added": "(", "say": "s"}, {"files": "a", "say": "s", "when": 1}, 1, dict(RULE, note=3)])
        self.assertEqual(checks, [])
        self.assertEqual(len(errors), 4)
        self.assertIn("entry 1: added is not a regular expression", errors[0])
        self.assertIn("unknown field when; no added", errors[1])
        self.assertIn("not a JSON object", errors[2])
        self.assertIn("say and note are texts", errors[3])

    def test_an_error_names_the_note_of_the_entry(self):
        errors = loaded([RULE, dict(RULE, added="("), {"files": "a", "say": "s", "note": " "}])[1]
        self.assertEqual([error.split(": ")[0] for error in errors], ["entry 2 (docs/warehouse.md)", "entry 3"])

    def test_a_missing_file_and_one_that_is_no_list_give_no_check(self):
        for value in ("{not json", {"files": "a"}):
            self.assertEqual(loaded(value), ([], []))
        with mock.patch.dict(os.environ, {VARIABLE: ""}):
            self.assertEqual(project_rules.load(), ([], []))


class TestViolations(unittest.TestCase):
    def setUp(self):
        self.checks = loaded([{"files": "backend/**/*.py", "added": "raw\\(", "unless": "reviewed", "say": "s"}, {"files": "*.cfg", "added": "debug", "say": "t"}])[0]

    def test_changed_lines_only(self):
        text = "a = raw(1)\nb = raw(2)\n"
        found = project_rules.violations(self.checks, "backend/app/x.py", text, {2})
        self.assertEqual([line for line, _ in found], [2])

    def test_glob_of_any_depth_and_of_the_root(self):
        self.assertTrue(project_rules.applies(self.checks[0], "backend/x.py"))
        self.assertTrue(project_rules.applies(self.checks[0], "backend/a/b/x.py"))
        self.assertFalse(project_rules.applies(self.checks[0], "front/backend/x.py"))
        self.assertTrue(project_rules.applies(self.checks[1], "setup.cfg"))
        self.assertFalse(project_rules.applies(self.checks[1], "conf/setup.cfg"))

    def test_unless_and_windows_path(self):
        self.assertEqual(project_rules.violations(self.checks, "backend\\x.py", "raw(1)\n# reviewed\n", {1}), [])
        self.assertEqual(len(project_rules.violations(self.checks, "./backend/x.py", "raw(1)\n", {1, 5})), 1)


class TestMain(unittest.TestCase):
    def run_for(self, path):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {VARIABLE: ""}):
            return project_rules.main([str(path)] if path else []), out.getvalue()

    def test_main_lists_checks_and_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "rules.json")
            path.write_text(json.dumps([RULE]), encoding="utf-8")
            code, text = self.run_for(path)
            self.assertEqual(code, 0)
            self.assertIn("docs/warehouse.md: backend/warehouse/**/*.py -> /", text)
            self.assertIn("1 rules, 0 errors", text)
            path.write_text(json.dumps([RULE, {}]), encoding="utf-8")
            self.assertEqual(self.run_for(path)[0], 1)
            self.assertEqual(self.run_for(Path(folder, "none.json"))[0], 1)
        self.assertEqual(self.run_for("")[0], 1)

    def test_the_review_tells_of_a_broken_entry(self):
        """Without it the author of the rule thinks that it holds."""
        self.assertIn("entry 1: no files, added, say", loaded([{}])[1])


if __name__ == "__main__":
    unittest.main()
