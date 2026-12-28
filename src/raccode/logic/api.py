"""Rules about the logic of the code itself, on the data flow of flow/api.py.

A module of this folder holds the rules of one subject: @rule("CODE") def check(context) calls context.add(node, "CODE",
message, fix, sub_rule="...", lines=...). lines: what the finding is made of, the review tells it when the branch changed
one of them. A new module: import it in run.py, add its codes to CODES_OF_CHECK of run.py.
Every rule proves its finding from the text it reads: which value reaches the place, which condition holds there. Not
proven: no finding. No rule here repeats a linter or a type checker."""
import ast
import collections

from raccode.core import CHECK, MIGRATION_FILE_PATTERN, is_test_file, read_text
from raccode.flow import api as flow_module

LogicFinding = collections.namedtuple("LogicFinding", "path line code sub_rule message fix lines")
LOGIC_RULES = []
MAX_FILE_UNITS = 60_000     # steps of the functions of one file, not seconds: the same on every machine; what was not read then is named in the report


def rule(code, tests=False):
    """Registers check(context). tests: test files are read too."""
    def register(function):
        LOGIC_RULES.append((code, tests, function))
        return function
    return register


class Context:
    """One file for the rules."""

    def __init__(self, module, changed_lines=None):
        self.module, self.changed_lines = module, changed_lines
        self.is_test = is_test_file(module.path)
        self.found = []
        self.skipped = {}       # {line of a function no rule could read: (its name, reason)}
        self.units, self.read = {}, set()   # by the kind of flow: a function is left out of both or of none

    def add(self, node, code, message, fix, sub_rule="", lines=()):
        line = node if isinstance(node, int) else node.lineno
        finding = LogicFinding(self.module.path, line, code, sub_rule, message, fix, frozenset(lines) | {line})
        if self.changed_lines is None or finding.lines & self.changed_lines:
            self.found.append(finding)

    def functions(self):
        """The functions the branch changed; all of them when it changed a line outside of the functions: a constant many
        of them read."""
        if self.changed_lines is None:
            return self.module.functions
        lines = {id(one): set(range(one.lineno, one.end_lineno + 1)) & self.changed_lines for one in self.module.functions}
        if self.changed_lines - set().union(*lines.values()):
            return self.module.functions
        return [one for one in self.module.functions if lines[id(one)]]

    def flows(self, hidden=True):
        for function in self.functions():
            is_new = (function.lineno, hidden) not in self.read
            if is_new and self.units.setdefault(hidden, 0) > MAX_FILE_UNITS:
                self.skipped[function.lineno] = function.name, "the file has more than {} steps to follow".format(MAX_FILE_UNITS)
                continue
            self.read.add((function.lineno, hidden))
            try:
                flow = self.module.flow(function, hidden=hidden)
            except flow_module.FlowTooLarge:
                self.skipped[function.lineno] = function.name, "the function is too large"
                self.units[hidden] += flow_module.MAX_UNITS if is_new else 0
                continue
            self.units[hidden] += len(flow.units) if is_new else 0
            yield function, flow


def text(node, limit=60):
    """The expression as written, cut for a message."""
    line = " ".join(ast.unparse(node).split())
    return line if len(line) <= limit else line[:limit - 3] + "..."


def is_text(node, value=None):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and (value is None or node.value == value)


def check_module(module, codes=None, changed_lines=None, skipped=None):
    """[LogicFinding] of one file. codes: only these rules; changed_lines: only what the branch changed; skipped: a dict that gets the
    functions no rule could read."""
    if MIGRATION_FILE_PATTERN.search(module.path):
        return []
    context = Context(module, changed_lines)
    for code, tests, check in LOGIC_RULES:
        if (not codes or code in codes) and (tests or not context.is_test):
            check(context)
    if skipped is not None:
        skipped.update(context.skipped)
    return sorted({(one.line, one.code, one.message): one for one in context.found}.values(), key=lambda one: (
        one.line, one.code))


def check_logic(file_path, syntax_tree, changed_lines, findings, codes=None):
    """The call of the review."""
    module, skipped = flow_module.Module(syntax_tree, file_path, read_text(file_path)), {}
    for one in check_module(module, codes, changed_lines, skipped):
        findings.add(CHECK, file_path, one.line, one.code, one.message + ".", one.fix, one.sub_rule)
    if skipped:
        line, (name, reason) = min(skipped.items())
        findings.add(CHECK, file_path, line, "CHECKS_SKIPPED",
                     "the logic rules did not read {}{}: {}.".format(
                         name, " (and {} more functions here)".format(len(skipped) - 1) if len(skipped) > 1 else "", reason),
                     "look by yourself for conditions that are always false there")


