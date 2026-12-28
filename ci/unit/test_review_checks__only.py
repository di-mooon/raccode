"""Unit tests of review_checks.py --only: the table run.CODES_OF_CHECK is full, the output has the same lines as the full report."""
import ast
import contextlib
import functools
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import REPO, TOOLS, load, package_source, with_ops_areas

check_package = load("ci/check_package.py")
review_checks = load("ci/launch/review_checks.py")
from raccode import core    # noqa: E402
from raccode.rules import constants    # noqa: E402
from raccode.test_runs import CODES_OF_TEST_RUNS
PACKAGE = package_source.package_folder(REPO)
# the check notes a definition or a block, check_unused_new_code reports it
REPORTED_BY_A_LATER_CHECK = {"check_new_python_definitions": {"UNUSED_NEW_CODE"},
                             "check_script_exports": {"UNUSED_NEW_CODE"}}
# not checks of run.py: they are asked for in cli.py, or made of other findings
CODES_WITHOUT_A_CHECK = {"ENDPOINT_TESTS", "ALLOW_COMMENT", "MISSING_MIGRATION", "PROJECT_RULES_CHANGED"}
FILES = {
    "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    owner = models.ForeignKey('auth.User', "
                      "on_delete=models.CASCADE)\n    total = models.IntegerField(default=0)\n",
    "shop/services.py": "import logging\n\nfrom shop.models import Order\n\nAPI_KEY = 'sk_live_51HqJ8sKx9TfLmQ2wZ'\n\n\n"
                        "def owners(orders):\n    return [Order.objects.get(pk=order.pk).owner for order in orders]\n\n\n"
                        "def total():\n    try:\n        return len(Order.objects.all())\n    except Exception:\n        pass\n",
}
EARLY_TASK = """from django.db import transaction

from shop.models import Order
from shop.tasks import notify


def tell(order):
    notify.delay(order.pk)

def buy(total):
    with transaction.atomic():
        order = Order.objects.create(total=total)
        tell(order)
    return order
"""
LONG_LIST = """from django.contrib.auth.models import User
from django.db import models
from django.http import JsonResponse
from django.urls import path
from rest_framework import generics, serializers


class Report(models.Model):
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")
    created = models.DateTimeField(auto_now_add=True)


def write(request):
    Report.objects.create(author=request.user)
    return JsonResponse({})


class ReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = Report
        fields = ["id"]


class ReportList(generics.ListAPIView):
    queryset = Report.objects.all()
    serializer_class = ReportSerializer


urlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]
"""


def package_nodes():
    """Name -> its top-level definition in the modules below run.py and cli.py (a check calls nothing above it)."""
    nodes = {}
    for module in [*PACKAGE.glob("*.py"), *(PACKAGE / "rules").glob("*.py"), *(PACKAGE / "sides").glob("*.py")]:
        if module.name in ("run.py", "cli.py", "__main__.py"):
            continue
        for node in ast.parse(module.read_text(encoding="utf-8")).body:
            names = [node.name] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else [
                target.id for target in getattr(node, "targets", []) if isinstance(target, ast.Name)]
            nodes.update(dict.fromkeys(names, node))
    return nodes


class TableTests(unittest.TestCase):
    @with_ops_areas()
    def test_table_names_every_code_a_check_can_report(self):
        """A new code of a check that is not in the table: --only of this code would run nothing and say nothing."""
        nodes = package_nodes()
        catalog = set(review_checks.read_rules_catalog())
        used = {name: {child.id for child in ast.walk(node) if isinstance(child, ast.Name)} & nodes.keys()
                for name, node in nodes.items()}
        codes = {name: check_package.review_finding_codes(ast.unparse(node)) & catalog for name, node in nodes.items()}
        for check, listed in review_checks.CODES_OF_CHECK.items():
            name = check.__name__
            folder = {"check_logic": "logic", "check_project_files": "files"}.get(name)
            if folder:                      # the rules of these folders register themselves, no name leads from the check to them
                texts = [module.read_text(encoding="utf-8") for module in (PACKAGE / folder).glob("*.py")]
                self.assertEqual(sorted(set().union(*map(check_package.review_finding_codes, texts)) & catalog), sorted(listed), name)
                continue
            reached, waiting = set(), ["DjangoVisitor" if name == "check_django" else name]
            while waiting:
                current = waiting.pop()
                if current not in reached:
                    reached.add(current)
                    waiting += used[current]
            found = set().union(*(codes[item] for item in reached)) | REPORTED_BY_A_LATER_CHECK.get(name, set())
            self.assertEqual(sorted(found), sorted(listed), name)

    def test_a_sub_rule_that_was_removed_is_no_mistake_of_the_settings(self):
        """A project may still name it in ignore, enable or noqa."""
        for code, sub_rules in core.REMOVED_SUB_RULES.items():
            for sub_rule in sub_rules:
                self.assertNotIn(sub_rule, core.sub_rule_ids(code))
                self.assertEqual("", core.unknown_code_problem(code + "/" + sub_rule))
        self.assertIn("has no sub-rule", core.unknown_code_problem("USE_EXISTING_CONSTANT/same-plase"))

    @with_ops_areas()
    def test_every_code_of_the_catalog_has_a_check(self):
        listed = set().union(*review_checks.CODES_OF_CHECK.values()) | CODES_WITHOUT_A_CHECK | CODES_OF_TEST_RUNS   # raccode tests looks for them
        starts = review_checks.SCRIPT_STANDARD_CODE_STARTS
        self.assertEqual([code for code in review_checks.read_rules_catalog()
                          if code not in listed and not code.startswith(starts)], [])


class ReportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        for path, text in FILES.items():
            Path(self.folder, path).parent.mkdir(exist_ok=True)
            Path(self.folder, path).write_text(text, encoding="utf-8")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
        for arguments in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "base"], ["add", "-A"]):
            subprocess.run([*git, *arguments], cwd=self.folder, check=True)

    def review(self, *arguments, all_codes="on"):
        environment = dict(os.environ, REVIEW_ALL_CODES=all_codes, REVIEW_MAX_OUTPUT_LINES="1000")
        return subprocess.run([sys.executable, str(TOOLS / "review_checks.py"), "--base", "HEAD", *arguments],
                              cwd=self.folder, env=environment, capture_output=True, text=True, encoding="utf-8")

    def findings(self, *arguments, all_codes="on"):
        return [line for line in self.review(*arguments, all_codes=all_codes).stdout.splitlines() if line.startswith("  ") and "[" in line]

    def test_lines_are_those_of_the_full_report(self):
        full = self.findings()
        codes = sorted({line.split("[")[1].split("]")[0] for line in full})
        self.assertGreater(len(codes), 2, full)
        for code in codes:
            self.assertEqual(self.findings("--only", code), [line for line in full if "[{}]".format(code) in line], code)
        pair = codes[:2]
        self.assertEqual(self.findings("--only", ",".join(pair)),
                         [line for line in full if line.split("[")[1].split("]")[0] in pair])

    def test_form_that_is_on_is_told_by_its_code_alone(self):
        """A list view whose name of old is off by default and whose form of a long table is on: --only looks at the form too."""
        Path(self.folder, "shop/views.py").write_text(LONG_LIST, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.folder, check=True)
        full = [line for line in self.findings(all_codes="off") if "[UNPAGINATED_LIST]" in line]
        self.assertEqual([line.split("Rule: ")[1].strip(". ") for line in full], ["UNPAGINATED_LIST/whole-long-table"])
        self.assertEqual(self.findings("--only", "UNPAGINATED_LIST", all_codes="off"), full)

    def test_a_hidden_form_takes_no_other_finding_away(self):
        """Both codes name the call; the form of TASK_BEFORE_COMMIT is off by default: with --only of both its finding is hidden, the other one stays."""
        Path(self.folder, "shop/tasks.py").write_text("from celery import shared_task\n\n\n@shared_task\ndef notify(pk):\n    print(pk)\n", encoding="utf-8")
        Path(self.folder, "shop/orders.py").write_text(EARLY_TASK, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.folder, check=True)
        full = [line for line in self.findings(all_codes="off") if "shop/orders.py:13 [EXTERNAL_IN_TRANSACTION]" in line]
        self.assertEqual(len(full), 1)
        self.assertIn(full[0], self.findings("--only", "EXTERNAL_IN_TRANSACTION,TASK_BEFORE_COMMIT", all_codes="off"))
        told = self.findings("--only", "EXTERNAL_IN_TRANSACTION,TASK_BEFORE_COMMIT")   # both are on: the stronger one alone
        self.assertEqual([line.split("[")[1].split("]")[0] for line in told if "orders.py:13" in line], ["TASK_BEFORE_COMMIT"])

    def test_a_second_run_in_one_process_forgets_the_codes_of_the_first(self):
        program = ("import contextlib, io, sys; from raccode.cli import main\nfor extra in ([], ['--only', 'SECRET_LITERAL'], []):\n"
                   "    said = io.StringIO(); sys.argv = ['x', '--base', 'HEAD', '--no-django', *extra]\n"
                   "    with contextlib.redirect_stdout(said):\n        main()\n    print(sum('] ' in line for line in said.getvalue().split(chr(10)) if line.startswith('  ')))\n")
        result = subprocess.run([sys.executable, "-c", program], cwd=self.folder, capture_output=True, text=True, encoding="utf-8",
                                env=dict(os.environ, PYTHONPATH=str(PACKAGE.parent), REVIEW_MAX_OUTPUT_LINES="1000"))
        first, only, second = map(int, result.stdout.split())
        self.assertEqual((first, only), (second, 1), result.stderr)
        self.assertGreater(first, only)

    def test_wrong_calls(self):
        for arguments, said in ((["N_PLUS_ONE,NO_SUCH_CODE"], "no such code: NO_SUCH_CODE"), ([""], "names no code"),
                                ([" , "], "names no code"), (["XSS", "--file", "shop/services.py"], "not for --file"),
                                (["XSS", "--find", "order"], "not for --file"), (["XSS", "--list-rules"], "not for --file")):
            result = self.review("--only", *arguments)
            self.assertEqual((result.returncode, result.stdout), (2, ""), arguments)
            self.assertIn(said, result.stderr)

    def test_file_a_check_could_not_read(self):
        Path(self.folder, "shop/deep.py").write_text("def f(a):\n    return a" + "+a" * 900 + "\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.folder, check=True)
        skipped = [line for line in self.findings() if "[CHECKS_SKIPPED]" in line]
        self.assertTrue(skipped)
        self.assertEqual(self.findings("--only", "CHECKS_SKIPPED"), skipped)

    def test_crash_of_one_check_keeps_the_report_of_the_others(self):
        findings = review_checks.FindingList()

        def crash(*arguments, **keywords):
            raise AttributeError("no such attribute")

        def works(file_path, findings):
            findings.add(review_checks.CHECK, file_path, 1, "PROJECT_RULE", "said", "fix")

        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            review_checks.run_check(crash, __file__, findings)
            review_checks.run_check(works, __file__, findings)
            review_checks.run_check(crash, __file__, [], crash_to=findings)   # a check that only queues
            review_checks.run_deferred_checks([functools.partial(crash, __file__), functools.partial(works, __file__)], findings)
        self.assertEqual([(finding[3], finding[1]) for finding in findings.findings],   # one line per place
                         [("CHECKS_SKIPPED", __file__), ("PROJECT_RULE", __file__)])
        self.assertEqual(said.getvalue().count("AttributeError: no such attribute"), 3)
        with self.assertRaises(AttributeError):   # nobody could be told: not hidden
            review_checks.run_check(crash, __file__)

    def test_a_dear_search_for_a_code_nobody_asked_for_is_left_out(self):
        """After an edit the queries of a serializer and the texts of constants would read the whole project."""
        text = ("from rest_framework import serializers\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n"
                "    def get_owner(self, order):\n        return order.lines.count() if order.kind == 'paid-order' else 0\n")
        lines, index = set(range(1, 7)), review_checks.RepositoryIndex([], entries={})
        for codes, calls in (((), 1), (("QUERY_IN_LOOP", "DUPLICATE_CONSTANT"), 0), (("SERIALIZER_QUERY", "USE_EXISTING_CONSTANT"), 1)):
            with review_checks.only_checks_of(codes), \
                    mock.patch.object(review_checks.DjangoVisitor, "serializes_one_object", return_value=True) as views, \
                    mock.patch.object(constants, "constant_slots"), mock.patch.object(constants, "ConstantRules"), \
                    mock.patch.object(constants, "texts_written_by_name", return_value=[]) as literals:
                review_checks.DjangoVisitor("app/x.py", lines, index, review_checks.FindingList()).visit(ast.parse(text))
                constants.find_repeated_constants([], {}, index)
            self.assertEqual((views.call_count, literals.call_count), (calls, calls), codes)

    def test_linter_rules_that_a_code_replaces(self):
        self.addCleanup(review_checks.ask_for_codes, ())
        self.assertEqual(review_checks.ask_for_codes(["ruff"]), [])
        self.assertLessEqual({"SECRET_LITERAL", "USE_EXISTING_CONSTANT"}, review_checks.needed_codes)


if __name__ == "__main__":
    unittest.main()
