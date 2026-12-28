"""What the branch wrote: functions with changed lines, statements among them, tests that were not there before."""
import ast
import collections
import difflib
import re

from raccode.core import (
    AllLines, changed_line_numbers, is_excluded, is_python_code_file, is_test_file, list_changed_files, read_base_version, read_git, read_text,
)
from raccode.source import parse_source
from raccode.test_runs.same_code import TELLS, lines_that_do_other

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
SAME_TEST = 0.5   # so much of its lines: the test was renamed or moved, not written
LEAST_SAME_LINES = 2
HERE_ONLY = re.compile(r"(?<![\w.])(?:sys\.version_info|sys\.platform|os\.name|platform\.(?:system|machine|release|python_version(?:_tuple)?)\(|"
                       r"(?:django\.|DJANGO_)VERSION|(?:six\.)?PY[23])\b")
LOG_CALL = re.compile(TELLS.pattern + r"|warnings\.warn$|print$")


class Function:
    """A function of the code with the lines of it that changed."""

    def __init__(self, file, name, node, changed):
        self.file, self.name, self.node = file, name, node
        body = node.body[1:] if ast.get_docstring(node, clean=False) is not None else node.body
        self.body = body
        self.line, self.first, self.last = node.lineno, body[0].lineno if body else node.lineno, node.end_lineno
        self.changed = {line for line in changed if self.first <= line <= self.last}

    @property
    def place(self):
        return "{}:{} {}()".format(self.file, self.line, self.name)

    @property
    def does_something(self):
        """A caller could notice that the body is gone: not only a log line, `pass`, `return None` or `raise NotImplementedError`."""
        return not all(says_nothing(statement) for statement in self.body)


def says_nothing(statement):
    if isinstance(statement, ast.Pass) or isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
        return True
    if isinstance(statement, ast.Return):
        return statement.value is None or isinstance(statement.value, ast.Constant) and statement.value.value is None
    if isinstance(statement, ast.Raise):
        return statement.exc is not None and "NotImplementedError" in ast.unparse(statement.exc)
    return isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) and LOG_CALL.match(ast.unparse(statement.value.func)) is not None


def lines_outside_functions(tree, lines):
    """Changed lines of module and class level and defaults of arguments: no fault is put there. Imports, docstrings and plain def lines are left out."""
    found = set()

    def visit(body):
        for node in body:
            if isinstance(node, FUNCTIONS):
                for part in (*node.decorator_list, *node.args.defaults, *filter(None, node.args.kw_defaults)):
                    found.update(range(part.lineno, part.end_lineno + 1))
            elif isinstance(node, ast.ClassDef):
                visit(node.body)
            elif not isinstance(node, (ast.Import, ast.ImportFrom, ast.Pass)) and not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)):
                inner = [child for child in ast.walk(node) if isinstance(child, FUNCTIONS)]
                hidden = {line for child in inner for line in range(child.lineno, child.end_lineno + 1)}
                found.update(set(range(node.lineno, node.end_lineno + 1)) - hidden)
    visit(tree.body)
    return {line for line in lines if line in found}


def tree_of(text):
    try:
        return parse_source(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def named_functions(tree):
    """{Class.name: node}; of two with one name (a setter, an overload) neither is there."""
    found, twice = {}, set()
    for function in all_functions("", tree, ()):
        if function.name in found:
            twice.add(function.name)
        found[function.name] = function.node
    return {name: node for name, node in found.items() if name not in twice}


def leave_out_the_same(functions, base_tree):
    """Takes away the changed lines that do what they did in base_tree. Returns ({such lines}, the functions with others)."""
    before, same = named_functions(base_tree) if base_tree is not None else {}, set()
    for function in functions:
        if function.name in before:
            other = lines_that_do_other(function.node, before[function.name], function.changed)
            same |= function.changed - other
            function.changed = other
    return same, [function for function in functions if function.changed]


def functions_in(file, tree, changed):
    """The functions with a changed line in their body, a nested one with the function around it."""
    return [function for function in all_functions(file, tree, changed) if function.changed]


def all_functions(file, tree, changed):
    def visit(body, prefix):
        for node in body:
            if isinstance(node, ast.ClassDef):
                yield from visit(node.body, prefix + node.name + ".")
            elif isinstance(node, FUNCTIONS):
                yield Function(file, prefix + node.name, node, changed)
            else:   # if TYPE_CHECKING, try: import
                yield from visit([child for child in ast.iter_child_nodes(node) if isinstance(child, ast.stmt)], prefix)
    return list(visit(tree.body, ""))


def changed_code(base_commit, named=()):
    """{file: changed lines} of the Python code, {file: changed lines} of its tests. named: these files are taken whole."""
    code, tests = {}, {}
    for file in named or list_changed_files(base_commit):
        if not file.endswith(".py") or is_excluded(file):
            continue
        lines = AllLines(len(read_text(file).split("\n"))) if named else changed_line_numbers(base_commit, file, False)
        if lines and is_test_file(file):
            tests[file] = lines
        elif lines and is_python_code_file(file):
            code[file] = lines
    return code, tests


# ---- statements ----
def lines_of_other_systems(tree):
    """Lines under `if sys.version_info >= ...` or `if os.name == "nt"`: which half runs says the computer, not the tests."""
    return {line for node in ast.walk(tree) if isinstance(node, ast.If) and HERE_ONLY.search(ast.unparse(node.test))
            for line in range(node.lineno, node.end_lineno + 1)}


def statements_of(tree, source_lines):
    """[(first, last line)] of the statements of which coverage can say whether they ran: for a block only its head."""
    found = []

    def is_left_out(node):
        head = source_lines[node.lineno - 1] if node.lineno <= len(source_lines) else ""
        text = ast.unparse(node.test) if isinstance(node, ast.If) else ""
        return re.search(r"#\s*pragma:\s*no\s*cover", head) or "TYPE_CHECKING" in text or text.startswith("__name__ ==") or HERE_ONLY.search(text)

    def visit(body):
        for node in body:
            if is_left_out(node) or isinstance(node, (ast.Global, ast.Nonlocal, ast.Pass, ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) or isinstance(node, ast.AnnAssign) and node.value is None:
                continue
            blocks = [getattr(node, name) for name in ("body", "orelse", "finalbody") if getattr(node, name, None)]
            blocks += [part.body for name in ("handlers", "cases") for part in getattr(node, name, ())]
            if not blocks:
                if not says_nothing(node) or isinstance(node, (ast.Return, ast.Raise)):
                    found.append((node.lineno, node.end_lineno))
            elif not isinstance(node, (ast.Try, ast.ClassDef, *FUNCTIONS)) and not type(node).__name__ == "TryStar":
                found.append((node.lineno, max(node.lineno, blocks[0][0].lineno - 1)))
            for block in blocks:
                visit(block)
    visit(tree.body)
    return found


def lines_nobody_asks_about(tree):
    """Lines that only log or print, and the head of an `except` or a `case` with nothing under it: statements_of leaves them out."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and says_nothing(node):
            found.update(range(node.lineno, node.end_lineno + 1))
        for part in (*getattr(node, "handlers", ()), *getattr(node, "cases", ())):
            if all(map(says_nothing, part.body)):
                found.add(getattr(part, "lineno", None) or part.pattern.lineno)
    return found


# ---- tests ----
def named_tests(tree):
    """[(Class.name, node)] of the test functions."""
    def visit(body, prefix):
        for node in body:
            if isinstance(node, ast.ClassDef):
                yield from visit(node.body, prefix + node.name + ".")
            elif isinstance(node, FUNCTIONS) and node.name.startswith("test"):
                yield prefix + node.name, node
    return list(visit(tree.body, "")) if tree is not None else []


def shape_of(node):
    """The test without its name and self: a renamed or moved one has the same."""
    arguments = [argument.arg for argument in node.args.args if argument.arg != "self"]
    return repr(arguments) + "".join(ast.dump(statement) for statement in node.body)


def lines_of_body(node):
    return [line for statement in node.body for line in ast.unparse(statement).splitlines()]


def written_tests(base_commit, test_files):
    """(new, changed) ids of the tests. New: the branch wrote it; one that has another name or stands in another file now is not new."""
    if not base_commit:
        nodes = {"{}::{}".format(file, name.replace(".", "::")) for file in test_files for name, _node in named_tests(tree_of(read_text(file)))}
        return nodes, set()
    before = [path for path in read_git(["diff", "--no-ext-diff", "--name-only", "--no-renames", "-z", base_commit]).split("\0")
              if path.endswith(".py") and is_test_file(path)]
    old = {file: dict(named_tests(tree_of(read_base_version(base_commit, file) or ""))) for file in {*before, *test_files}}
    now = {file: dict(named_tests(tree_of(read_text(file)))) for file in {*before, *test_files}}
    gone = [node for file, tests in old.items() for name, node in tests.items() if name not in now[file]]
    gone_shapes, gone_names = {shape_of(node) for node in gone}, {node.name for node in gone}
    common = collections.Counter(line for tests in now.values() for node in tests.values() for line in set(lines_of_body(node)))
    gone_lines = [lines_of_body(node) for node in gone]
    new, changed = set(), set()
    for file in test_files:
        for name, node in now[file].items():
            test = "{}::{}".format(file, name.replace(".", "::"))
            if name in old[file]:
                if ast.dump(old[file][name]) != ast.dump(node):
                    changed.add(test)
            elif shape_of(node) not in gone_shapes:
                was_there = node.name in gone_names or any(is_same_test(lines, lines_of_body(node), common) for lines in gone_lines)
                (changed if was_there else new).add(test)
    return new, changed


def is_same_test(old, new, common):
    """common: how many tests of today have a line; `response = client.get(url)` says nothing."""
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    same = sum(common[line] <= 2 for block in matcher.get_matching_blocks() for line in old[block.a:block.a + block.size])
    return same >= LEAST_SAME_LINES and matcher.ratio() >= SAME_TEST
