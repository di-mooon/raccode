"""skips.py - TEST_SKIPPED/skipped-for-good: a test nobody runs any more. The skip has no condition, and its reason is missing or says that the test
or the code is broken. A skip under if or except, skipif, a skip that names a ticket or a machine, and xfail (the test still runs) are other things."""
import re

from raccode.syntax import ast, build_parent_map, called_name, keyword_value

TEST_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
TICKET_PATTERN = re.compile(r"#\d+|\b[A-Z]{1,6}-?\d{2,}\b|https?://|issues?/\d|\bissue\b|\bupstream\b|\bGH\b")
ADMITS_PATTERN = re.compile(
    r"(?i)\b(?:fail(?:s|ed|ing|ure)?|broken?|breaks|flak(?:y|es)|fix(?:me|ed|es)?|re-?write|refactor|rework|incorrect|wrong|outdated|obsolete|stale"
    r"|chang(?:ed|es)|disabled?|deprecated|to-?do|sort out|needs? (?:to be )?(?:updat|fix|re)\w*|not? longer|doesn'?t work|not working|hangs?|temporar\w+"
    r"|for now|later|unstable|intermittent\w*|revisit\w*|superseded|removed|investigate)\b")
MACHINE_PATTERN = re.compile(
    r"(?i)\b(?:servers?|host|network|internet|services?|docker|gpu|cuda|credentials?|tokens?|api key|windows|linux|macos|platform|manual(?:ly)?|slow|benchmarks?"
    r"|locally|ci only|bot|database|redis|ipv6|hardware|root|sudo|capabilit\w+|setup\w*)\b")


# the tests of a test runner or of a plugin: the skip is what they check (tests/test_skip.py, corpus/marks/...)
ABOUT_SKIPS_PATTERN = re.compile(r"(?i)(?:^|[/_-])(?:skip(?:s|ped|ping|if)?|marks?|markers?|xfail)(?:[/_.-]|$)")


def is_of_another_runner(syntax_tree):
    """from runner import mark, or import runner as pytest: not the markers of pytest and unittest."""
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.ImportFrom) and any((alias.asname or alias.name) in ("mark", "skip") for alias in node.names) \
                and (node.module or "").split(".")[0] not in ("pytest", "unittest", "unittest2", "_pytest"):
            return True
        if isinstance(node, ast.Import) and any(alias.asname == "pytest" and alias.name != "pytest" for alias in node.names):
            return True
    return False


def is_skip(node):
    """@pytest.mark.skip, @pytest.mark.skip(reason=...), @unittest.skip("..."); not skipif, not pytest.skip() in a body."""
    target = node.func if isinstance(node, ast.Call) else node
    return isinstance(target, ast.Attribute) and target.attr == "skip" and (
        isinstance(target.value, ast.Attribute) and target.value.attr == "mark" or isinstance(target.value, ast.Name) and target.value.id in ("mark", "unittest")) \
        or isinstance(target, ast.Name) and target.id == "skip"


def reason_of(node):
    if not isinstance(node, ast.Call):
        return ""
    reason = keyword_value(node, "reason") or (node.args[0] if node.args else None)
    return "" if reason is None else str(reason.value) if isinstance(reason, ast.Constant) else ast.unparse(reason)


def says_nothing_or_broken(reason):
    if not reason.strip():
        return True
    return bool(ADMITS_PATTERN.search(reason)) and not TICKET_PATTERN.search(reason) and not MACHINE_PATTERN.search(reason)


def is_test_definition(definition, parents):
    """A test_ function or a Test class: the marker of a helper does nothing."""
    if isinstance(definition, ast.ClassDef):
        return "test" in definition.name.lower() or any(isinstance(item, TEST_FUNCTIONS) and item.name.startswith("test") for item in definition.body)
    return definition.name.startswith("test") and not isinstance(parents.get(definition), TEST_FUNCTIONS)


def lines_skipped_for_good(syntax_tree, file_path=""):
    """Lines of such markers: on a test, in pytestmark of a module with tests, in the marks of one case."""
    parents, lines = build_parent_map(syntax_tree), set()
    if ABOUT_SKIPS_PATTERN.search(file_path) or is_of_another_runner(syntax_tree):
        return lines
    called = {node.func.id for node in ast.walk(syntax_tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    # skip = pytest.mark.skipif(...); marks=skip: a name of the file, not the skip of unittest
    is_own_name = any(isinstance(node, ast.Name) and node.id == "skip" and isinstance(node.ctx, ast.Store) for node in ast.walk(syntax_tree))
    has_tests = any(isinstance(node, TEST_FUNCTIONS) and node.name.startswith("test") for node in ast.walk(syntax_tree))
    for node in ast.walk(syntax_tree):
        found = []
        if isinstance(node, (*TEST_FUNCTIONS, ast.ClassDef)) and is_test_definition(node, parents):
            found = node.decorator_list
        elif isinstance(node, ast.Assign) and has_tests and any(isinstance(target, ast.Name) and target.id == "pytestmark" for target in node.targets) \
                and not isinstance(parents.get(node), (ast.If, ast.ExceptHandler)):
            found = node.value.elts if isinstance(node.value, (ast.List, ast.Tuple)) else [node.value]
        elif isinstance(node, ast.Call) and called_name(node) == "param" and not isinstance(parents.get(node), (ast.If, ast.IfExp, ast.BoolOp)):
            marks = keyword_value(node, "marks")
            found = marks.elts if isinstance(marks, (ast.List, ast.Tuple)) else [marks] if marks is not None else []
        if isinstance(node, TEST_FUNCTIONS) and node.name in called:
            continue   # another test calls it by its name: the marker does not stop that call
        lines.update(line for item in found if is_skip(item) and not (is_own_name and isinstance(getattr(item, "func", item), ast.Name)) and says_nothing_or_broken(reason_of(item)) for line in range(item.lineno, item.end_lineno + 1))
    return lines
