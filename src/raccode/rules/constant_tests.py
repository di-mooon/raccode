"""constant_tests.py - TEST_PROVES_NOTHING/constants-only: a new test of a branch that runs no code of the project.

Every assertion reads constants, attributes or signatures of imported names: it repeats what the source says and fails only when somebody
changes that line on purpose. In old code many such tests guard a decision somebody has made (two tables with the same keys, an order the program
relies on), so a review of the whole project does not name them."""
import functools

from raccode.core import is_silent_rule, is_test_file, is_whole_project, read_base_version, run_git
from raccode.rules.empty_tests import add_places, test_by_test
from raccode.syntax import ast, parse_python

RULE = "TEST_PROVES_NOTHING/constants-only"
BUILT_IN_CALLS = set("""len set list dict tuple sorted str int float bool isinstance issubclass hasattr getattr type any all sum min max range enumerate zip repr iter next
    print abs round vars dir callable id bytes frozenset reversed map filter super""".split())
LIBRARY_CALLS = {"signature", "import_module", "getdoc", "fields", "get_type_hints", "find_spec"}   # inspect, importlib, dataclasses, typing
METHODS_THAT_ONLY_READ = {"keys", "values", "items", "lower", "strip", "split"}
UNITTEST_CHECKS = set("""assertEqual assertEquals assertNotEqual assertTrue assertFalse assertIs assertIsNot assertIsNone assertIsNotNone assertIn assertNotIn assertIsInstance
    assertNotIsInstance assertIsSubclass assertGreater assertGreaterEqual assertLess assertLessEqual assertAlmostEqual assertCountEqual assertDictEqual assertListEqual
    assertTupleEqual assertSetEqual assertSequenceEqual assertMultiLineEqual assertHasAttr assertNotAlmostEqual""".split())
READS_ALL_OF_SOMETHING = {"startswith", "endswith", "assertRegex", "_registry", "__dataclass_fields__"}   # a convention for every member, not one value


def check_constant_tests(file_path, changed_lines, findings, base_commit=None):
    if file_path.endswith(".py") and is_test_file(file_path) and base_commit and not is_whole_project(base_commit) and not is_silent_rule(RULE):
        add_places([functools.partial(constants_only, base_commit, changed_lines)], file_path, changed_lines, findings)


def constants_only(base_commit, changed_lines, model, file_path):
    tree = model.tree(file_path)
    if tree is None or any(isinstance(node, ast.keyword) and node.arg == "autouse" for node in ast.walk(tree)):
        return
    imported = {(name.asname or name.name).split(".")[0] for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for name in node.names}
    if imported:
        prepared = {id(test) for owner in ast.walk(tree) if isinstance(owner, ast.ClassDef) and any(is_preparation(item) for item in owner.decorator_list) for test in tests_in(owner.body)}
        results = {name.id for item in tree.body if isinstance(item, (ast.Assign, ast.AnnAssign)) and item.value is not None and not only_reads(item.value, imported)
                   for name in ast.walk(item) if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)}
        yield from test_by_test((test for test in tests_in(tree.body) if id(test) not in prepared), lambda test: reads_only(test, imported, results, base_commit), changed_lines)


def reads_only(test, imported, results, base_commit):
    """results: names of the module that keep what a call gave."""
    if runs_nothing(test, imported) and not any(isinstance(node, ast.Name) and node.id in results for node in ast.walk(test)) and test.name not in tests_before(base_commit):
        yield ("constants-only", test.lineno, "{} runs no code of the project: it compares constants and attributes with what their source says.".format(test.name),
               "delete it, or test what the program does with the value")


def is_preparation(decorator):
    text = ast.unparse(decorator)
    return "patch" in text or "usefixtures" in text or "override_settings" in text


def tests_in(body):
    for node in body:
        if isinstance(node, ast.ClassDef):
            yield from tests_in(node.body)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            yield node


def runs_nothing(test, imported):
    """Only checks and calls that read; a value from a fixture, setUp, a loop, a context or a patch may be anything."""
    given = test.args
    if any(item.arg not in ("self", "cls") for item in (*given.posonlyargs, *given.args, *given.kwonlyargs)) or any(is_preparation(item) for item in test.decorator_list):
        return False
    if any(isinstance(node, ast.Attribute) and (node.attr in READS_ALL_OF_SOMETHING or isinstance(node.value, ast.Name) and node.value.id == "self" and not node.attr.startswith("assert"))
           for node in ast.walk(test)):
        return False
    is_checked = any(isinstance(node, ast.Assert) or isinstance(node, ast.Call) and name_at_the_end(node) in UNITTEST_CHECKS for node in ast.walk(test))
    return is_checked and all(only_reads(item, imported) for item in test.body) and any(isinstance(node, ast.Name) and node.id in imported for node in ast.walk(test))


def only_reads(tree, imported):
    for node in ast.walk(tree):
        if isinstance(node, (ast.With, ast.AsyncWith, ast.Await, ast.For, ast.AsyncFor, ast.While, ast.comprehension)):
            return False
        if isinstance(node, ast.Call) and not is_reading(node, imported):
            return False
    return True


def name_at_the_end(call):
    return ast.unparse(call.func).split(".")[-1]


def is_reading(call, imported):
    """`split(10)` and `shop.split(10)` of the project are no reading, `NAMES.split()` is."""
    name = name_at_the_end(call)
    if name in UNITTEST_CHECKS or name in LIBRARY_CALLS:
        return True
    if isinstance(call.func, ast.Name):
        return name in BUILT_IN_CALLS and name not in imported
    owner = call.func.value if isinstance(call.func, ast.Attribute) else None
    return name in METHODS_THAT_ONLY_READ and not (isinstance(owner, ast.Name) and owner.id in imported and owner.id.islower())


@functools.lru_cache(maxsize=4)
def tests_before(base_commit):
    """Names of the tests the changed and deleted test files had: a test that was only moved is not new."""
    paths = (run_git(["diff", "--name-only", "--no-renames", "--diff-filter=MD", "-z", base_commit, "--", "*.py"]) or "").split("\0")
    texts = (read_base_version(base_commit, path) or "" for path in paths if path)   # a deleted file can not be asked whether it holds tests
    trees = (parse_python(text) for text in texts if "def test" in text)
    return frozenset(node.name for tree in trees if tree is not None for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))
