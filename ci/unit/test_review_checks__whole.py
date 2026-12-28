"""Unit tests of review_checks.py: a whole project (--all, the base is the empty tree). Its parts are in test_review_checks__whole_*.py."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from load_modules import TOOLS, load

review_checks = load("ci/launch/review_checks.py")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
FILES = {
    "shop/__init__.py": "",
    "shop/api.py": "import requests\n\nsession = requests.Session()\n\n\ndef load_rates(url):\n    return session.get(url)\n",
    "shop/views.py": "from rest_framework.generics import RetrieveAPIView\n\nfrom shop.models import Order\n\n\n"
                     "class OrderDetailView(RetrieveAPIView):\n    queryset = Order.objects.all()\n",
    "shop/tests/test_health.py": "def test_health():\n    assert 1\n",
    "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n"
                      "    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    note = models.TextField()\n",
    # the project keeps the orders to their owner: without it nobody is denied anything
    "shop/mine.py": "from shop.models import Order\n\n\ndef mine(request):\n    return [order.pk for order in Order.objects.filter(owner=request.user)]\n\n\n"
                    "def one(request, pk):\n    return Order.objects.get(pk=pk, owner=request.user).pk\n",
    "shop/urls.py": "from django.urls import path\n\nfrom shop.views import OrderDetailView\n\n"
                    "urlpatterns = [path('orders/<int:pk>/', OrderDetailView.as_view())]\n",
}


class WholeCase(unittest.TestCase):
    files = FILES

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))
        for name, text in self.files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-qm", "a"]):
            subprocess.run(["git", *command], cwd=self.root, check=True, capture_output=True)

    def run_checks(self, *arguments, folder=".", **settings):
        environment = {name: value for name, value in os.environ.items() if not name.startswith(("REVIEW_", "RACCODE_"))}
        return subprocess.run([sys.executable, str(TOOLS / "review_checks.py"), "--no-django", *arguments], cwd=self.root / folder,
                              env=dict(environment, **settings), capture_output=True, text=True, encoding="utf-8", timeout=120)

    def report(self, *arguments, **settings):
        return self.run_checks(*arguments, **settings).stdout


class TestWholeProject(WholeCase):
    def test_nothing_is_called_new(self):
        report = self.report("--all")
        self.assertRegex(report.splitlines()[0], r"^Review checks: 1 blocking, \d+ to check, in \d+ files \(whole project, not a branch: "
                                                 r"the code may be old\)\.$")
        self.assertIn("BLOCKING (a finding to check: old code may live with it for a reason, confirm each before a fix):", report)
        self.assertRegex(report, r"\] \d+ functions and methods of shop/ are not used \(git grep\), .*\bload_rates \(shop/api\.py:\d+\)")
        self.assertIn("] endpoints without a test that another user is denied: shop/views.py:6", report)
        self.assertNotRegex(report, r"\bnew (function|endpoint)|changed files|before push")

    def test_the_empty_tree_as_the_base_is_the_same_mode(self):
        self.assertEqual(self.report("--all"), self.report("--base", EMPTY_TREE))

    def test_a_branch_still_says_new(self):
        subprocess.run(["git", "checkout", "-q", "-b", "work"], cwd=self.root, check=True)
        (self.root / "shop/rates.py").write_text("def read_rates(text):\n    return text.split()\n", encoding="utf-8")
        report = self.report("--base", "HEAD")
        self.assertIn("in 1 changed files (base HEAD).", report)
        self.assertIn("] new function read_rates is not used", report)

    def test_not_with_a_base_or_one_file(self):
        for arguments in (["--base", "HEAD"], ["--file", "shop/api.py"], ["--find", "rates"]):
            result = self.run_checks("--all", *arguments)
            self.assertEqual((2, True), (result.returncode, "--all" in result.stderr), result.stderr)


class TestExceptionsOfAWholeProject(WholeCase):
    """The rules of the project and the exception comments are already in old code: in the check of a whole project they apply."""
    files = dict(FILES, **{
        "shop/api.py": "import requests\n\nsession = requests.Session()\n\n\ndef load_rates(url):\n"
                       "    # review-check: allow HTTP_WITHOUT_TIMEOUT the job itself is limited\n    return session.get(url)\n",
        "raccode.toml": 'ignore = ["UNUSED_NEW_CODE"]\n\n[reasons]\nUNUSED_NEW_CODE = "a library, others call it"\n'})

    def test_they_hold(self):
        report = self.report("--all")
        self.assertIn("Review checks: 0 blocking", report)
        self.assertNotIn("[UNUSED_NEW_CODE] function", report)
        self.assertNotRegex(report, "ALLOW_COMMENT|PROJECT_RULES_CHANGED|after the merge")
        self.assertIn("[HTTP_WITHOUT_TIMEOUT] allowed by a comment", report)


class TestLinters(unittest.TestCase):
    """A whole project: the findings of the project's own linters are one note for a linter, and our findings are not lost because of them."""

    @staticmethod
    def findings(*codes):
        findings = review_checks.FindingList()
        for line, code in codes:
            findings.add(review_checks.BLOCKING, "shop/api.py", line, code, "message", "fix")
        return findings

    def test_one_note_for_a_linter(self):
        findings = self.findings((1, "ruff UP045"), (2, "ruff UP045"), (2, "ruff C901"), (3, "SECRET_LITERAL"), (4, "eslint no-undef"),
                                 (5, "shellcheck SC2086"), (6, "ansible-lint fqcn[action]"), (7, "wemake WPS432"))
        self.assertEqual([
            "ruff: 3 findings by the project's own config, 2 UP045, 1 C901; to list them: ruff check",
            "wemake: 1 findings by the project's own config, 1 WPS432; to list them: flake8",
            "eslint: 1 findings by the project's own config, 1 no-undef; to list them: npx eslint .",
            "shellcheck: 1 findings, 1 SC2086; to list them: shellcheck <script>",
            "ansible-lint: 1 findings, 1 fqcn[action]; to list them: ansible-lint"], findings.take_linter_notes())
        self.assertEqual(["SECRET_LITERAL"], [finding[3] for finding in findings.findings])

    def test_only_the_most_frequent_rules_are_named(self):
        findings = self.findings(*((line, "ruff E{}".format(100 + line % 7)) for line in range(1, 16)))
        self.assertEqual(["ruff: 15 findings by the project's own config, 3 E101, 2 E100, 2 E102, 2 E103, 2 E104, ...; to list them: ruff check"],
                         findings.take_linter_notes())

    def test_our_finding_stays_where_the_linter_has_one_too(self):
        for is_told, codes in ((True, ["ruff S113"]), (False, ["HTTP_WITHOUT_TIMEOUT", "ruff S113"])):
            findings = self.findings((3, "HTTP_WITHOUT_TIMEOUT"), (3, "ruff S113"))
            findings.remove_superseded(are_linters_told=is_told)
            self.assertEqual(codes, [finding[3] for finding in findings.findings])


if __name__ == "__main__":
    unittest.main()
