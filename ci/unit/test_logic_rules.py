"""Unit tests of src/raccode/logic/api.py: which lines of the branch show a finding.
The forms of the rules themselves are in ci/unit/review_forms/."""
import ast
import unittest
from unittest import mock

from load_modules import load

flow = load("src/raccode/flow/api.py")
logic = load("src/raccode/logic/api.py")
load("src/raccode/logic/conditions.py")

SOURCE = '''KINDS = [
    "a", "b"]


def handle(kind, row):
    if kind not in KINDS:
        raise ValueError(kind)
    other = row.total
    if kind == "c":
        return other
    return None
'''


class ChangedLines(unittest.TestCase):
    def test_a_finding_is_told_for_each_line_it_is_made_of(self):
        module = flow.Module(ast.parse(SOURCE), "app/x.py", SOURCE)
        told = [line for line in range(1, 12) if logic.check_module(module, changed_lines={line})]
        self.assertEqual(told, [1, 2, 6, 7, 9])     # the list, the refusal, the comparison

    def test_lines_of_a_branch_that_never_runs(self):
        source = '''import conf


def show(row, size, strict=False):
    title = ""
    row.title = (
        title
    )
    size = size + 1
    if row.title and size > 3 and conf.y:
        row.size = size
    if row.kind == "a":
        return 2
    if row.kind == "a":
        row.size = 3
'''
        module = flow.Module(ast.parse(source), "app/x.py", source)
        told = {line: [one.line for one in logic.check_module(module, changed_lines={line})] for line in range(1, 16)}
        self.assertEqual([line for line in told if 10 in told[line]], [5, 6, 7, 8, 10])
        self.assertEqual([line for line in told if 14 in told[line]], [12, 13, 14])

    def test_a_function_that_was_not_read_is_named(self):
        tree = ast.parse("def first(a):\n    return a\n\n\ndef second(a):\n    return a\n")
        for owner, name, value, reason in ((logic, "MAX_FILE_UNITS", -1, "the file has more than -1 steps to follow"),
                                           (flow, "MAX_UNITS", 1, "the function is too large")):
            for changed, told in (({2, 6}, "first (and 1 more functions here)"), ({6}, "second")):
                with self.subTest(reason=reason, changed=changed), mock.patch.object(owner, name, value):
                    findings = mock.Mock()
                    logic.check_logic("app/x.py", tree, changed, findings)
                    (_, _, line, code, message, _), _ = findings.add.call_args
                    self.assertEqual((findings.add.call_count, line, code), (1, 1 if 2 in changed else 5, "CHECKS_SKIPPED"))
                    self.assertEqual(message, "the logic rules did not read {}: {}.".format(told, reason))

    def test_nothing_is_said_when_every_function_was_read(self):
        findings = mock.Mock()
        logic.check_logic("app/x.py", ast.parse("def first(a):\n    return a\n"), {2}, findings)
        findings.add.assert_not_called()

    def test_only_the_asked_rules(self):
        module = flow.Module(ast.parse(SOURCE), "app/x.py", SOURCE)
        self.assertEqual(logic.check_module(module, codes={"OTHER"}), [])


if __name__ == "__main__":
    unittest.main()
