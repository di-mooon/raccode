"""Unit tests of ci/noise_bank.py: reading the output of review_checks.py, noise of a form on its lines, the place
FILE:LINES, the group of files of a folder, --add and the total "noise X of N" without the real review_checks.py."""
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import load

bank = load("ci/noise_bank.py")

OUTPUT = """Review checks: 1 blocking, 2 to check, in 2 changed files (base abc).
Blocking:
  kpi/views/a.py:33 [NO_QUERY_COUNT_TEST] CurrentUserViewSet is a new list endpoint
Check:
  kpi/views/a.py:70 [DRF_N_PLUS_ONE] uses Serializer
  kpi/views/b.py:9 [ruff S113] requests without timeout
"""


class ParseCase(unittest.TestCase):
    def test_findings_of_the_output(self):
        self.assertEqual(bank.parse_findings(OUTPUT), [("kpi/views/a.py", 33, "NO_QUERY_COUNT_TEST"),
                                                       ("kpi/views/a.py", 70, "DRF_N_PLUS_ONE"),
                                                       ("kpi/views/b.py", 9, "ruff S113")])

    def test_noise_only_with_code_and_line(self):
        case = {"codes": ["DRF_N_PLUS_ONE"], "places": [{"file": "kpi/views/a.py", "lines": [70, 80]}]}
        findings = bank.parse_findings(OUTPUT)
        self.assertEqual(bank.noise_hits(case, findings), [("kpi/views/a.py", 70, "DRF_N_PLUS_ONE")])
        case["places"][0]["lines"] = [33]
        self.assertEqual(bank.noise_hits(case, findings), [])
        case["codes"] = ["NO_QUERY_COUNT_TEST"]
        case["places"][0]["file"] = "kpi/views/b.py"
        self.assertEqual(bank.noise_hits(case, findings), [])

    def test_place(self):
        self.assertEqual(bank.parse_place("a/b.py:5,9"), {"file": "a/b.py", "lines": [5, 9]})
        for text in ("a/b.py", "a/b.py:", "a/b.py:x", "a/b.py:5,"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                bank.parse_place(text)

    def test_natural_order(self):
        self.assertEqual(sorted(["F10", "F2", "F1"], key=bank.natural_key), ["F1", "F2", "F10"])


class CorpusCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.project = self.top / "oss" / "demo"
        for name in ("app/views/a.py", "app/views/b.py", "app/views/test_a.py", "app/views/sub/c.py",
                     "app/migrations/0001.py", "app/models.py"):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x = 1\n", encoding="utf-8")
        bank.git(self.project, "init", "-q")
        bank.git(self.project, "add", "-A")
        bank.git(self.project, "commit", "-q", "-m", "base")
        for name, value in (("CORPUS", self.top / "oss"), ("BANK", self.top / "bank")):
            patcher = mock.patch.object(bank, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_group_is_the_folder_without_tests_and_subfolders(self):
        self.assertEqual(bank.group_files(self.project, "app/views/a.py"), ["app/views/a.py", "app/views/b.py"])

    def test_add_copies_the_group_and_writes_case(self):
        self.assertEqual(bank.add_case("F1", "A_CODE,B_CODE", "demo", ["app/views/a.py:1"], True), "")
        case = json.loads((self.top / "bank" / "F1" / "case.json").read_text(encoding="utf-8"))
        self.assertEqual(case["codes"], ["A_CODE", "B_CODE"])
        self.assertEqual(case["files"], ["app/views/a.py", "app/views/b.py"])
        self.assertTrue(case["open"])
        self.assertEqual(len(case["commit"]), 40)
        self.assertTrue((self.top / "bank" / "F1" / "files" / "app" / "views" / "b.py").is_file())

    def test_add_errors(self):
        self.assertIn("no corpus project", bank.add_case("F1", "X", "other", ["a.py:1"], False))
        self.assertIn("no file", bank.add_case("F1", "X", "demo", ["app/none.py:1"], False))
        self.assertIn("is needed", bank.add_case("F1", "X", "demo", ["app/views/a.py"], False))
        self.assertEqual(bank.add_case("F1", "X", "demo", ["app/views/a.py:1"], False), "")
        self.assertIn("already exists", bank.add_case("F1", "X", "demo", ["app/views/a.py:1"], False))

    def run_check(self, findings):
        out = io.StringIO()
        with mock.patch.object(bank, "run_group", return_value=findings), contextlib.redirect_stdout(out):
            code = bank.check([], False)
        return code, out.getvalue()

    def test_check_counts_closed_and_open_forms(self):
        bank.add_case("F1", "A_CODE", "demo", ["app/views/a.py:1"], False)
        bank.add_case("F2", "B_CODE", "demo", ["app/views/a.py:1"], True)
        code, text = self.run_check(([("app/views/a.py", 1, "B_CODE")], ""))
        self.assertEqual(code, 0)
        self.assertIn("noise 0 of 1; open forms 1, noise on 1", text)
        code, text = self.run_check(([("app/views/a.py", 1, "A_CODE")], ""))
        self.assertEqual(code, 1)
        self.assertIn("noise 1 of 1: F1", text)

    def test_check_broken_project_fails(self):
        bank.add_case("F1", "A_CODE", "demo", ["app/views/a.py:1"], False)
        code, text = self.run_check((None, "cannot clone"))
        self.assertEqual(code, 1)
        self.assertIn("not checked: F1", text)

    def test_check_without_forms(self):
        (self.top / "bank").mkdir()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(bank.check(["F9"], False), 2)

    def test_run_group_makes_the_files_new(self):
        bank.add_case("F1", "A_CODE", "demo", ["app/views/a.py:1"], False)
        seen = {}

        def fake_checks(clone, base):
            seen["untracked"] = subprocess.run(["git", "ls-files", "--others"], cwd=str(clone), capture_output=True,
                                               text=True).stdout.split()
            seen["base_files"] = subprocess.run(["git", "ls-tree", "-r", "--name-only", base], cwd=str(clone),
                                                capture_output=True, text=True).stdout.split()
            return "  app/views/a.py:1 [A_CODE] x\n"

        case = json.loads((self.top / "bank" / "F1" / "case.json").read_text(encoding="utf-8"))
        with mock.patch.object(bank, "run_checks", side_effect=fake_checks):
            findings, _ = bank.run_group("demo", case["commit"], case["files"], self.top / "bank" / "F1")
        self.assertEqual(findings, [("app/views/a.py", 1, "A_CODE")])
        self.assertEqual(sorted(seen["untracked"]), ["app/views/a.py", "app/views/b.py"])
        self.assertIn("app/models.py", seen["base_files"])
        self.assertNotIn("app/views/a.py", seen["base_files"])

    def test_run_group_timeout_and_traceback(self):
        bank.add_case("F1", "A_CODE", "demo", ["app/views/a.py:1"], False)
        case = json.loads((self.top / "bank" / "F1" / "case.json").read_text(encoding="utf-8"))
        for output, text in ((None, "took longer"), ("Traceback\nValueError: boom", "ValueError: boom")):
            with self.subTest(text=text), mock.patch.object(bank, "run_checks", return_value=output):
                findings, message = bank.run_group("demo", case["commit"], case["files"], self.top / "bank" / "F1")
            self.assertIsNone(findings)
            self.assertIn(text, message)


if __name__ == "__main__":
    unittest.main()
