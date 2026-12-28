"""Unit tests of ci/rule_forms_check.py: every transformation keeps the meaning (the code runs before and after with
stand-ins for everything it imports, ci/rule_forms/trace.py), refuses code whose meaning it would change, and the trace
notices a change of meaning."""
import ast
import contextlib
import io
import json
import multiprocessing
import os
import subprocess
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

import load_modules  # noqa: F401  (puts ci/ on the path)
import rule_forms_cases
import rule_forms_check
from rule_forms import pairs, real, repairs, run, shell, trace
from rule_forms.case import Case
from rule_forms.same_meaning import TRANSFORMATIONS
from rule_forms.source import NotApplicable
from rule_forms_cases import HEAD, body

LOOP = HEAD + '''def report(user, limit):
    names = []
    for order in Order.objects.filter(user=user):
        names.append(order.customer.name)  # <-
    return names[:limit]
'''
LOOP_HEAD = LOOP.replace("  # <-", "").replace("(user=user):", "(user=user):  # <-")
VIEW = HEAD + '''class Detail(tasks.BaseView):
    kind = "detail"

    @tasks.checked
    def get(self, request, pk):
        order = Order.objects.get(pk=pk, user=request.user)  # <-
        if order.total > 5:
            return order.lines.count()
        return tasks.render(request, "order.html")
'''
LAST = HEAD + '''def last(user):
    row = Order.objects.filter(user=user).last()  # <-
    if row:
        return row.pk
    return None
'''


# name of the transformation: code with the marked line, a line that has to be in the new text
SAMPLES = {
    "rename-locals": (LOOP, "value_a = []"),
    "extract-value": (LOOP_HEAD, "found = Order.objects.filter(user=user)"),
    "extract-argument": (LOOP, "given = order.customer.name"),
    "split-chain": (LAST, "rows = Order.objects.filter(user=user)"),
    "alias-receiver": (VIEW, "holder = Order.objects"),
    "inline-variable": (body("rows = Order.objects.filter(user=order)  # <-", "return rows.last()"), "return Order.objects.filter(user=order).last()"),
    "helper-same-module": (LAST, "def _part(user):"),
    "helper-same-class": (VIEW, "def _part(self, pk, request):"),
    "helper-other-module": (LAST, "from shop.steps import part"),
    "move-body": (VIEW, "return self._get_steps(request, pk)"),
    "helper-loop-body": (LOOP, "def _one(names, order):"),
    "for-to-comprehension": (LOOP, "names = [order.customer.name for order in Order.objects.filter(user=user)]"),
    "comprehension-to-for": (body("return [row.pk for row in Order.objects.all() if row.total > 3]  # <-"), "items.append(row.pk)"),
    "for-to-while": (LOOP, "while left:"),
    "for-enumerate": (LOOP, "for number, order in enumerate(Order.objects.filter(user=user)):"),
    "guard-to-nesting": (body("if order.is_paid:", "    return", "order.delete()  # <-"), "if not order.is_paid:"),
    "nesting-to-guard": (body("for row in order:", "    if row.is_paid:", "        row.delete()  # <-"), "if not row.is_paid:"),
    "else-after-return": (body("if order.is_paid:", "    return None", "return order.delete()  # <-"), "else:"),
    "flip-compare": (body("return order.number == 5  # <-"), "return 5 == order.number"),
    "count-compare": (body("if order.lines.count() > 0:  # <-", "    return 1", "return 2"), "if order.lines.count() >= 1:"),
    "walrus": (LAST, "if (row := Order.objects.filter(user=user).last()):"),
    "if-to-match": (body("if order.status == \"new\":", "    return tasks.a(order)", "elif order.status == \"paid\":", "    return tasks.b(order)  # <-",
                         "else:", "    return tasks.c(order)"), "case \"paid\":"),
    "if-to-ternary": (body("if order.is_new:", "    return tasks.a(order)  # <-", "else:", "    return tasks.b(order)"),
                      "return tasks.a(order) if order.is_new else tasks.b(order)"),
    "ternary-to-if": (body("text = tasks.a(order) if order.is_new else tasks.b(order)  # <-", "return text"), "if order.is_new:"),
    "swap-independent": (body("limit = 5", "order.save()  # <-", "return limit"), "    order.save()\n    limit = 5"),
    "insert-between": (VIEW, "stage = 1"),
    "wrap-try": (VIEW, "except ValueError:"),
    "keyword-arguments": (body("return requests.get(order, timeout=5)  # <-"), "requests.get(url=order, timeout=5)"),
    "positional-arguments": (HEAD + "def save(order, note):\n    order.save(note)\n\n\ndef load(order):\n    return save(order=order, note=1)  # <-\n",
                             "return save(order, 1)"),
    "arguments-from-dict": (VIEW, "options = {\"pk\": pk, \"user\": request.user}"),
    "import-alias": (VIEW, "from shop.models import Order as BaseOrder"),
    "import-module": (VIEW, "from shop import models"),
    "import-inside": (VIEW, "        from shop.models import Order"),
    "import-relative": (VIEW, "from .models import Order"),
    "base-between": (VIEW, "class MiddleDetail(tasks.BaseView):"),
    "mixin": (VIEW, "class Detail(DetailMixin, tasks.BaseView):"),
    "mixin-other-module": (VIEW, "from shop.mixins import DetailMixin"),
    "function-to-staticmethod": (LOOP, "report = Service.report"),
    "decorator-to-call": (VIEW, "    get = tasks.checked(get)"),
    "class-view-to-function": ("from rest_framework.views import APIView\n\n\nclass Detail(APIView):\n    permission_classes = [1]\n\n"
                               "    def get(self, request, pk):\n        return request.user.get(pk)  # <-\n", "@api_view([\"GET\"])"),
    "function-view-to-class": ("from rest_framework.decorators import api_view\n\n\n@api_view([\"GET\"])\ndef detail(request, pk):\n"
                               "    return request.user.get(pk)  # <-\n", "class detail(APIView):"),
    "annotated-assignment": (VIEW, "order: Any = Order.objects.get(pk=pk, user=request.user)"),
    "annotated-signature": (VIEW, "def get(self, request: Any, pk: Any):"),
    "f-string-to-format": (body("return tasks.show(f\"order {order.pk} of {order.user}\")  # <-"), "\"order {} of {}\".format(order.pk, order.user)"),
    "format-to-f-string": (body("return tasks.show(\"order %s of %s\" % (order.pk, order.user))  # <-"), "f\"order {order.pk} of {order.user}\""),
    "literal-to-constant": (body("return requests.get(order, timeout=5)  # <-"), "GIVEN_VALUE = 5"),
    "lambda-to-def": (body("tasks.on_commit(lambda: tasks.send(order.pk))  # <-"), "def run_later():"),
    "lines-split": (VIEW, "            pk=pk,"),
    "unparse": (VIEW, "    kind = 'detail'"),
    "augmented-assignment": (body("order.number += 1  # <-", "order.save()"), "order.number = order.number + 1"),
}
# the transformation has to refuse: the new code would do something else
REFUSED = {
    "extract-argument": [body("return order and tasks.second(order.b())  # <-")],
    "split-chain": [body("return [tasks.first(row).last() for row in order]  # <-")],
    "inline-variable": [body("row = tasks.first()  # <-", "return tasks.x().second(row)"), body("row = tasks.first()  # <-", "return row.a + row.b")],
    "helper-loop-body": [body("last = None", "for row in order:", "    last = tasks.first(last, row)  # <-", "return last"),
                         body("for row in order:", "    if tasks.first(row):  # <-", "        break")],
    "for-to-comprehension": [body("names = []", "for row in order:", "    names.append(tasks.first(names, row))  # <-", "return names"),
                             body("for row in order:", "    tasks.first(row)  # <-", "return row")],
    "swap-independent": [body("limit = order", "limit += tasks.first()  # <-", "return limit")],
    "walrus": [body("row = tasks.first()  # <-", "if order.b and row:", "    return 1", "return 2")],
    "mixin": [HEAD + "class A(tasks.BaseView):\n    def get(self):\n        return super().get()  # <-\n"],
    "rename-locals": [body("row = tasks.first()  # <-", "return tasks.show(locals())")],
    "if-to-match": [body("if order == tasks.first():  # <-", "    return 1", "return 2")],
    "guard-to-nesting": [body("if order:", "    return", "tasks.show(\"\"\"x", "y\"\"\")  # <-")],
}
# changes of meaning that the trace has to notice
CHANGED = [
    (LOOP, LOOP.replace("order.customer.name", "order.customer.pk")),
    (LOOP, LOOP.replace("names[:limit]", "names")),
    (VIEW, VIEW.replace("order.total > 5", "order.total < 5")),
    (VIEW, VIEW.replace(", user=request.user", "")),
    (VIEW, VIEW.replace("    @tasks.checked\n", "")),
    (body("order.save()", "tasks.send(order)"), body("tasks.send(order)", "order.save()")),
    (body("with tasks.atomic():", "    order.save()", "    tasks.send(order)"), body("with tasks.atomic():", "    order.save()", "tasks.send(order)")),
    (body("try:", "    order.save()", "except ValueError:", "    tasks.send(order)"), body("order.save()")),
    (body("tasks.on_commit(lambda: tasks.send(order))"), body("tasks.on_commit(lambda: tasks.drop(order))")),
    (body("order.status = 1", "order.save()"), body("order.save()")),
    (HEAD + "async def step(a):\n    await tasks.send(a)\n", HEAD + "async def step(a):\n    tasks.send(a)\n"),
]
# sub-rule: [(code with the marked line, {repair: a line that has to be in the new text})]
REPAIRED = {
    "COUNT_FOR_EXISTS/count-compared": [
        (body("if order.lines.count() > 0:  # <-", "    return 1"), {
            "exists()": "if order.lines.exists():", "exists() in a name": "if has_rows:", "the number is used too": "if number > 0:"}),
        (body("return 0 == order.lines.count()  # <-"), {"exists()": "return not order.lines.exists()"})],
    "HTTP_WITHOUT_TIMEOUT/session-call": [
        (body("return tasks.SESSION.get(  # <-", "    order.url,", ")"), {"timeout=10": "timeout=10)"}),
        (body("return tasks.SESSION.get(order.url)  # <-"), {
            "timeout=10": ".get(order.url, timeout=10)", "timeout=(3, 30)": ".get(order.url, timeout=(3, 30))",
            "timeout from a constant": ".get(order.url, timeout=REQUEST_TIMEOUT)"})],
    "QUERY_IN_LOOP/get-per-row": [
        (body("for key in order:", "    tasks.use(Order.objects.get(pk=key))  # <-"), {
            "in_bulk before the loop": "tasks.use(rows_by_key[key])",
            "a dict of the rows before the loop": "rows_by_key = {row.pk: row for row in Order.objects.filter(pk__in=[key for key in order])}"})],
    "DEAD_CHECK/never": [
        (body("found = None", "if found:  # <-", "    return 1", "return 2"), {
            "the check is taken out": "print()", "the values are read again": "found = read_again(found)"})],
    "HTTP_WITHOUT_TIMEOUT/urlopen-call": [
        (body("return tasks.urlopen(order.url)  # <-"), {
            "timeout=10": ".urlopen(order.url, timeout=10)", "timeout from the settings": ".urlopen(order.url, timeout=OPEN_TIMEOUT)"})],
    "HTTP_WITHOUT_TIMEOUT/stdlib-client": [
        (body("with tasks.smtplib.SMTP(order.host, 25) as server:  # <-", "    server.quit()"), {"timeout=10": "SMTP(order.host, 25, timeout=10) as server:"})],
    "N_PLUS_ONE": [
        (body("rows = Order.objects.all()", "for row in rows:", "    tasks.use(row.owner)  # <-"), {
            "the advice of the finding is followed": "rows = Order.objects.all().select_related('owner')"},
         "row.owner inside the loop of line 8: ... Fix: add .select_related('owner') to the queryset of the loop."),
        (body("for row in Order.objects.all():", "    tasks.use(row.owner)  # <-"), {
            "the advice of the finding is followed": "for row in Order.objects.all().select_related('owner'):"},
         "row.owner inside the loop of line 7: ... Fix: add .select_related('owner') to the queryset of the loop.")],
    "DRF_N_PLUS_ONE": [
        (HEAD + "class View(tasks.ViewSet):\n    queryset = Order.objects.all()  # <-\n", {
            "the advice of the finding is followed": "queryset = Order.objects.all().select_related('org').prefetch_related('lines')"},
         "Fix: queryset = Order.objects.select_related('org').prefetch_related('lines').")],
    "LEN_OF_QUERYSET": [(body("if len(Order.objects.filter(pk=order)) > 3:  # <-", "    return 1"), {".count()": "if Order.objects.filter(pk=order).count() > 3:"})],
    "UNUSED_NEW_CODE": [
        (HEAD + "def step(order):  # <-\n    return order\n\n\nVALUE = 1\n", {"deleted": "VALUE = 1", "used in its own module": "HANDLERS = [step]"}),
        (HEAD + "class Steps:\n    def step(self):  # <-\n        return 1\n", {"deleted": "class Steps:\n    pass\n"})],
    "DUPLICATE_CONSTANT": [
        (HEAD + "LIMIT = 77  # <-\n\n\ndef step():\n    return LIMIT\n", {
            "the first one is imported": "from billing.a import MAXIMUM as LIMIT\n",
            "the first one is read through its module": "from billing import a\n\n\ndef step():\n    return a.MAXIMUM\n"},
         "new constant LIMIT = 77; the same value is already in MAXIMUM (billing/a.py:3). Fix: import it")],
}
PATH = "shop/views.py"
FILES = {"shop/__init__.py": "", "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    total = models.IntegerField()\n"}


def variants(name, code, others=()):
    line = next(number for number, text in enumerate(code.split("\n"), 1) if "# <-" in text)
    files = dict(FILES, **{PATH: code.replace("  # <-", "")})
    files.update(others)
    found = TRANSFORMATIONS[name](Case(files, PATH, line))
    return files, found if isinstance(found, list) else [found]


class TransformationTest(unittest.TestCase):
    def setUp(self):
        warnings.simplefilter("ignore")

    def test_every_transformation_has_a_sample(self):
        self.assertEqual(sorted(SAMPLES), sorted(TRANSFORMATIONS))

    def test_samples_keep_the_trace(self):
        for name, (code, expected) in SAMPLES.items():
            with self.subTest(transformation=name):
                files, found = variants(name, code)
                self.assertTrue(any(expected in text for item in found for text in item.files.values()),
                                "{!r} is not in\n{}".format(expected, "\n".join(found[0].files.values())))
                for item in found:
                    after = dict(files, **item.files)
                    self.assertNotEqual(files[PATH], after[PATH])
                    if name not in ("class-view-to-function", "function-view-to-class"):   # another kind of entry
                        self.assertEqual("", trace.difference(files, after, PATH), item.files[PATH])

    def test_marked_line_is_followed(self):
        """The place of the finding after the change holds the code of the finding."""
        words = {"guard-to-nesting": "order.delete()", "import-inside": "Order.objects.get", "mixin": "Order.objects.get",
                 "annotated-signature": "Order.objects.get", "unparse": "Order.objects.get", "function-to-staticmethod": "customer.name",
                 "import-relative": "Order.objects.get", "base-between": "Order.objects.get", "rename-locals": ".customer.name"}
        for name, word in words.items():
            with self.subTest(transformation=name):
                _, found = variants(name, SAMPLES[name][0])
                lines = found[0].files[PATH].split("\n")
                marked = [lines[number - 1] for number in found[0].places[PATH]]
                self.assertTrue(any(word in line for line in marked), marked)

    def test_refused_when_the_meaning_would_change(self):
        cases = [(name, code, {}) for name, codes in REFUSED.items() for code in codes] + rule_forms_cases.REFUSED
        for name, code, others in cases:
            with self.subTest(transformation=name, code=code):
                with self.assertRaises(NotApplicable):
                    variants(name, code, others)

    def test_hard_code_keeps_the_trace(self):
        for name, code, others in rule_forms_cases.KEPT:
            with self.subTest(transformation=name, code=code):
                files, found = variants(name, code, others)
                for item in found if name != "function-view-to-class" else []:
                    self.assertEqual("", trace.difference(files, dict(files, **item.files), PATH), item.files[PATH])

    def test_trace_notices_another_meaning(self):
        for before, after in CHANGED + rule_forms_cases.NOTICED:
            with self.subTest(before=before, after=after):
                files = dict(FILES, **{PATH: before.replace("  # <-", "")})
                self.assertNotEqual("", trace.difference(files, dict(files, **{PATH: after.replace("  # <-", "")}), PATH))


class RepairTest(unittest.TestCase):
    def test_repairs_change_the_marked_code(self):
        self.assertEqual(set(REPAIRED) | {"DUPLICATE_FUNCTION"}, set(repairs.REPAIRS))
        for rule, samples in REPAIRED.items():
            for code, wanted, *said in samples:
                line = next(number for number, text in enumerate(code.split("\n"), 1) if "# <-" in text)
                case = Case(dict(FILES, **{PATH: code.replace("  # <-", "")}), PATH, line)
                case.said, found = "".join(said), {}
                for change in repairs.REPAIRS[rule].values():
                    try:
                        variant = change(case)
                    except NotApplicable:
                        continue
                    found[variant.name] = variant.files[PATH]
                    ast.parse(found[variant.name])
                for name, part in wanted.items():
                    with self.subTest(rule=rule, repair=name):
                        self.assertIn(part, found.get(name, ""))


SCRIPT = '''#!/bin/bash
for _ in $(seq 1 60); do
  tok=$(curl -sf -H "A: $(id -u) x" -o /dev/null "${api}/tokens" 2>/dev/null | cut -c 3) && break
  sleep 2
done
'''
SHELL = {   # name: a part of the new text
    "sh-long-options": 'curl --silent --fail --header "A: $(id -u) x" --output /dev/null "${api}/tokens" 2>/dev/null | cut',
    "sh-short-options": 'curl -s -f -H "A: $(id -u) x"', "sh-joined-flags": "curl -sf --header",
    "sh-lines": 'curl -sf \\\n    -H "A: $(id -u) x" \\\n', "sh-address-first": 'curl "${api}/tokens" --silent',
    "sh-options-array": '(curl "${curl_options[@]}" "${api}/tokens" 2>/dev/null | cut', "sh-address-variable": '  address="${api}/tokens"\n',
    "sh-command": "$(command curl -sf", "sh-do-on-its-line": "for _ in $(seq 1 60)\ndo\n", "sh-counting-loop": "for ((number = 1; number <= 60; number++)); do",
    "max_time": "curl --max-time 30 -sf", "short": "curl -m 30 -sf", "glued": "curl -m30 -sf", "variable": '  limit=30\n  tok=$(curl --max-time "$limit" -sf',
    "timeout": "$(timeout 30 curl -sf", "array": "curl_options=(--max-time 30 --silent", "function": 'fetch() {\n  curl --max-time 30 "$@"\n}\n',
}


class ShellTest(unittest.TestCase):
    def test_calls_are_written_anew(self):
        changes = dict(shell.SAME, **shell.REPAIRS["SH_CURL_FLAGS/no-max-time"])
        for name, part in SHELL.items():
            with self.subTest(change=name):
                variant = changes[name](shell.ShellCase({"a.sh": SCRIPT}, "a.sh", 3))
                self.assertIn(part, variant.files["a.sh"])
                lines = variant.files["a.sh"].split("\n")
                self.assertTrue(any("$(" in lines[number - 1] for number in variant.places["a.sh"]))

    def test_no_curl_call(self):
        for text in ("apt-get install -y curl\n", 'echo "curl -s x"\n', "curl -s `cat url`\n", "curl -Z $x\n", "/usr/bin/curl -s x\n"):
            with self.subTest(text=text), self.assertRaises(NotApplicable):
                shell.ShellCase({"a.sh": text}, "a.sh", 1)

    def test_same_call(self):
        def words(text):
            return shell.words_of(text, 0)
        self.assertTrue(shell.same_call(words("curl -fsS -o a b"), words("curl --fail --silent --show-error --output a b")))
        for other in ("curl -fs -o a b", "curl -fsS -o b a", "curl -fsS -o a b > c"):
            self.assertFalse(shell.same_call(words("curl -fsS -o a b"), words(other)))


FIRST = "import html\n\nLIMIT = 2\n\n\ndef names(rows, size=1):\n    \"\"\"Names.\"\"\"\n    found = [html.escape(row) for row in rows]\n    return found[:LIMIT * size]\n"
METHOD = "import html\n\nLIMIT = 2\n\n\nclass {}:\n    def names(self, rows):\n        return [html.escape(row) for row in rows][:LIMIT]\n"


class CopyRepairTest(unittest.TestCase):
    def changed(self, files, path, line, said):
        case = Case(files, path, line)
        case.said, found = said, {}
        for name, change in repairs.REPAIRS["DUPLICATE_FUNCTION"].items():
            try:
                found[name] = dict(files, **change(case).files)
            except NotApplicable:
                pass
        return found

    def test_functions_of_two_modules(self):
        files = {"billing/a.py": FIRST, "shop/b.py": FIRST.replace("def names", "def labels") + "\n\nprint(labels([]))\n"}
        found = self.changed(files, "shop/b.py", 6, "the same as names at billing/a.py:6")
        self.assertEqual(set(found), {"first_is_called", "first_is_imported", "moved_to_a_module"})
        self.assertIn("    \"\"\"Names.\"\"\"\n    return names(rows, size)\n", found["first_is_called"]["shop/b.py"])
        self.assertIn("from billing.a import names as labels\n", found["first_is_imported"]["shop/b.py"])
        self.assertNotIn("def labels", found["first_is_imported"]["shop/b.py"])
        moved = found["moved_to_a_module"]
        self.assertIn("def shared_work(rows, size=1, *, LIMIT):\n", moved["shop/shared.py"])
        for path in files:
            self.assertIn("    return shared_work(rows, size, LIMIT=LIMIT)\n", moved[path])

    def test_methods_of_two_classes(self):
        files = {"billing/a.py": METHOD.format("First(Base)"), "shop/b.py": METHOD.format("Second")}
        found = self.changed(files, "shop/b.py", 7, "the same as First.names at billing/a.py:7")
        self.assertEqual(set(found), {"moved_to_a_module", "moved_to_a_mixin"})
        self.assertIn("class First(SharedPart, Base):\n    pass\n", found["moved_to_a_mixin"]["billing/a.py"])
        self.assertIn("class Second(SharedPart):\n    pass\n", found["moved_to_a_mixin"]["shop/b.py"])
        self.assertIn("class SharedPart:\n    def names(self, rows):\n", found["moved_to_a_mixin"]["shop/shared.py"])

    def test_nothing_without_the_other_place(self):
        self.assertEqual(self.changed({"shop/b.py": FIRST}, "shop/b.py", 6, "a copy"), {})


def attempt(kind, places, name=""):
    job = run.Job("CODE", (), (("a.py", kind + name),))
    return rule_forms_check.Try("CODE", kind, name, "form", job, places, {"a.py": "x = 1\n"}, {"a.py": "x = 1\n"}, "a.py", "CODE/one")


def finding(line, rule="CODE/one"):
    return run.Finding("a.py", line, "CODE", rule, "")


def start_a_child():
    child = multiprocessing.get_context("fork").Process(target=os._exit, args=(7,))
    child.start()
    child.join()
    return child.exitcode


class VerdictTest(unittest.TestCase):
    def test_pair_of_a_sub_rule(self):
        self.assertEqual(rule_forms_check.pairs_of("COUNT_FOR_EXISTS/count-compared"), [pairs.RULES["COUNT_FOR_EXISTS"]])
        self.assertEqual(rule_forms_check.pairs_of("NO_SUCH_RULE"), [])

    def test_judge(self):
        tries = [(attempt("start", {"a.py": {3}}), [finding(3), finding(9)], "ok"),
                 (attempt("same", {"a.py": {4}}, "moved"), [finding(4), finding(9)], "ok"),
                 (attempt("same", {"a.py": {4}}, "lost"), [finding(9)], "hole"),
                 (attempt("same", {"a.py": {4}}, "another"), [finding(4, "CODE/two")], "other CODE/two"),
                 (attempt("repaired", {"a.py": {4}}, "gone"), [finding(9)], "ok"),
                 (attempt("repaired", {"a.py": {4}}, "stays"), [finding(4)], "hole"),
                 (attempt("repaired", {"a.py": {4}}, "stands elsewhere"), [finding(7), finding(9)], "hole")]
        answers = {run.key_of(item.job): (findings, "") for item, findings, _ in tries}
        with mock.patch.object(run, "run_jobs", lambda jobs, workers: {run.key_of(job): answers[run.key_of(job)] for job in jobs}):
            judged = rule_forms_check.judge([item for item, _, _ in tries], answers)
        self.assertEqual({item.name: state for item, state in judged}, {item.name: state for item, _, state in tries})

    def test_true_finding_of_a_project(self):
        """The whole way: slice, start, two transformations, one repair and its transformations, in a small project."""
        text = "import requests\n\nSESSION = requests.Session()\n\n\ndef load(number):\n    answer = SESSION.get(\"https://erp/{}\".format(number))\n    return answer\n"
        few = {name: TRANSFORMATIONS[name] for name in ("rename-locals", "inline-variable")}
        repair = {"HTTP_WITHOUT_TIMEOUT/session-call": {"timeout_number": repairs.timeout_number}}
        with tempfile.TemporaryDirectory() as root:
            run.write_files(root, {"shop/__init__.py": "", "shop/load.py": text})
            for command in (["init", "-q"], ["add", "-A"]):
                subprocess.run(["git"] + command, cwd=root, check=True)
            rows = [{"project": root, "path": "shop/load.py", "line": 7}, {"project": root, "path": "shop/load.py", "line": 8}]
            file, answers = Path(root) / "rows.jsonl", Path(root) / "answers.json"
            file.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            command = ["x", "HTTP_WITHOUT_TIMEOUT/session-call", "--findings", str(file), "--json", str(answers), "--workers", "2"]
            printed = io.StringIO()
            with mock.patch.object(rule_forms_check, "TRANSFORMATIONS", few), mock.patch.object(repairs, "REPAIRS", repair), \
                    mock.patch.object(sys, "argv", command), contextlib.redirect_stdout(printed):
                code = rule_forms_check.main()
            judged = json.loads(answers.read_text(encoding="utf-8"))
        states = {(item["kind"], item["name"]): item["state"] for item in judged["judged"]}
        self.assertEqual(states, {("start", ""): "ok", ("same", "rename-locals"): "ok", ("same", "inline-variable"): "ok",
                                  ("repaired", "timeout=10"): "ok", ("repaired", "timeout=10, rename-locals"): "ok",
                                  ("repaired", "timeout=10, inline-variable"): "ok"}, printed.getvalue())
        self.assertEqual((code, len(judged["not_run"])), (0, 1), printed.getvalue())

    def test_slices_of_a_project(self):
        files = {"shop/__init__.py": "", "shop/views.py": "from shop.models import Order\nfrom .forms import Form\n", "shop/models.py": "import json\n",
                 "shop/forms.py": "from shop import texts\n", "shop/texts.py": "", "shop/urls.py": "from shop import views\n", "other/a.py": ""}
        with tempfile.TemporaryDirectory() as root:
            run.write_files(root, files)
            for command in (["init", "-q"], ["add", "-A"]):
                subprocess.run(["git"] + command, cwd=root, check=True)
            rows = Path(root) / "rows.jsonl"
            rows.write_text(json.dumps({"project": root, "path": "shop/views.py", "line": 1, "text": "see other/a.py"}) + "\n", encoding="utf-8")
            place = real.places_from(str(rows))[0]
            slices = [sorted(found) for found in real.Project(place.root).slices(place)]
        near = ["other/a.py", "shop/__init__.py", "shop/forms.py", "shop/models.py", "shop/views.py"]
        self.assertEqual(slices, [near, sorted(near + ["shop/texts.py"]), sorted(near + ["shop/texts.py", "shop/urls.py"])])


class FailedReviewTest(unittest.TestCase):
    def test_failed_reviews_are_told(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertTrue(rule_forms_check.tell_failed({"a": ([], "Error: no child"), "b": ([], "")}))
            self.assertFalse(rule_forms_check.tell_failed({"b": ([], "")}))
        self.assertEqual(out.getvalue(), "NOT CHECKED: the review failed on 1 of 2 sets of files, most often: Error: no child\n")

    @unittest.skipUnless(run.HAS_FORK, "without fork every review is a process of its own")
    def test_a_review_may_start_processes(self):
        with multiprocessing.get_context("fork").Pool(1, initializer=run.allow_children) as pool:
            self.assertEqual(pool.apply(start_a_child), 7)


class PairsTest(unittest.TestCase):
    def test_pairs_are_code(self):
        for code, pair in pairs.RULES.items():
            with self.subTest(rule=code):
                files, path, _ = pair.marked()
                self.assertIn(path, files)
                self.assertGreaterEqual(len([item for item in pair.changes if item[0] == "repaired"]), 5)
                for _, _, changed, _ in pair.changed():
                    for name, text in changed.items():
                        if name.endswith(".py"):
                            ast.parse(text)


if __name__ == "__main__":
    unittest.main()
