"""empty_tests.py - TEST_PROVES_NOTHING: an assertion that passes whatever the program does.

- half-known: `assert a or b` after an assertion that has proved one half: the second line can not fail;
- any-status: the status of an answer may be a success or an error, and nothing after it tells the two apart;
- source-text: the test looks for a piece of code in a source file of the project instead of running it."""
import re

from raccode.core import CHECK, is_test_file, sub_rule_of
from raccode.model.base import all_nodes, constant_value as model_constant, dotted_text, last_part as end_of_dotted
from raccode.shared import project_model
from raccode.syntax import ast

STATUS_NAME = re.compile(r"HTTP_(\d{3})_")
PURE_CALLS = {"len", "isinstance", "str", "int", "float", "bool", "set", "list", "tuple", "dict", "sorted", "sum", "min", "max", "abs", "round", "type", "repr", "any", "all", "hasattr", "callable"}
METHODS_WITHOUT_EFFECT = {"get", "lower", "upper", "strip", "startswith", "endswith", "keys", "values", "items", "count", "index", "split", "json"}
READS_SOURCE = re.compile(r"\.(?:read_text|read)\(|\bgetsource\(")
CODE_TEXT = re.compile(r"\bdef \w|\bclass \w|\bimport \w|\w\(|\w = |\w=|[\"']\w+[\"']:|\breturn\b|\bawait\b|self\.|@\w")


def check_empty_tests(file_path, changed_lines, findings):
    if file_path.endswith(".py") and is_test_file(file_path):
        add_places((half_known, any_status, source_text), file_path, changed_lines, findings)


class TestsNotFollowed(Exception):
    """A finder broke on some tests; all others of the file were looked at."""

    def __init__(self, broken):
        ordered = sorted(broken, key=lambda one: is_too_deep(one[1]))
        broken = [one for place, one in enumerate(ordered) if all(one[0] is not other[0] for other in ordered[:place])]   # a test that broke two finders is one test
        self.broken, (test, error) = broken, broken[0]
        why = "an expression is nested too deep to walk" if isinstance(error, RecursionError) else "{}: {}".format(type(error).__name__, error)
        super().__init__("{} of the tests, the first is {} in line {}: {}".format(len(broken), test.name, test.lineno, why))


def test_by_test(tests, places, changed_lines=None):
    """places(test) of every test. One that breaks takes only itself away; what was not looked at is said at the end. changed_lines: a test without such a line is left out."""
    broken = []
    for test in tests:
        if changed_lines is not None and not has_a_line_of(test, changed_lines):
            continue
        try:
            found = list(places(test))
        except MemoryError:
            raise
        except Exception as error:
            broken.append((test, error))
            continue
        yield from found
    if broken:
        error = TestsNotFollowed(broken)
        raise error from error.broken[0][1]


def is_too_deep(error):
    return isinstance(error, RecursionError) or isinstance(error.__cause__, RecursionError)


def has_a_line_of(test, lines):
    return any(line in lines for line in range(test.lineno, test.end_lineno + 1))


def add_places(finders, file_path, changed_lines, findings):
    """A finder that breaks does not stop the next one: one error is raised when all are through, so the report says it once: a mistake
    of a finder before a test too deep for it."""
    broken, failed = [], []
    for find in finders:
        try:
            for form, line, message, fix in find(project_model(), file_path):
                if line in changed_lines:
                    findings.add(CHECK, file_path, line, "TEST_PROVES_NOTHING", message, fix, sub_rule=sub_rule_of("TEST_PROVES_NOTHING", form))
        except MemoryError:
            raise
        except TestsNotFollowed as error:
            broken += [(test, why) for test, why in error.broken if has_a_line_of(test, changed_lines)]
        except Exception as error:
            failed.append(error)
    if broken:
        error = TestsNotFollowed(broken)
        error.__cause__ = error.broken[0][1]
        failed.append(error)
    if failed:
        raise min(failed, key=is_too_deep)


def tests_of(model, file_path):
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            yield node


def blocks_of(node):
    """Every list of statements inside the function, nested functions left out."""
    for name in ("body", "orelse", "finalbody"):
        block = getattr(node, name, None)
        if isinstance(block, list) and block:
            yield block
    for handler in getattr(node, "handlers", ()):
        yield handler.body


# ---- half-known

def half_known(model, file_path):
    if " or " not in model.source(file_path):
        return
    yield from test_by_test(tests_of(model, file_path), lambda test: halves_known(model, file_path, test))


def halves_known(model, file_path, test):
    if any(isinstance(node, ast.Assert) and isinstance(node.test, ast.BoolOp) and isinstance(node.test.op, ast.Or) for block in blocks_of(test) for item in block for node in ast.walk(item)):
        yield from proved_halves(test, {})


def proved_halves(node, proved):
    """proved: {text of an expression that holds here: line of the assertion}."""
    for block in blocks_of(node):
        known = dict(proved)
        for item in block:
            if isinstance(item, ast.Assert):
                if isinstance(item.test, ast.BoolOp) and isinstance(item.test.op, ast.Or):
                    half = next((part for part in item.test.values if ast.unparse(part) in known), None)
                    if half is not None:
                        yield ("half-known", item.lineno, "line {} has asserted `{}` already: this `or` always holds and its other half is not tested.".format(known[ast.unparse(half)], ast.unparse(half)[:80]),
                               "assert the other half alone, or delete the line")
                if not is_pure(item.test):
                    known.clear()
                for part in item.test.values if isinstance(item.test, ast.BoolOp) and isinstance(item.test.op, ast.And) else [item.test]:
                    if is_pure(part):
                        known[ast.unparse(part)] = item.lineno
                continue
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                loops = isinstance(item, (ast.For, ast.While, ast.AsyncFor))
                changed = set() if is_harmless(item) else None
                inside = {} if loops or changed is None and not isinstance(item, (ast.If, ast.With, ast.AsyncWith)) else known
                if isinstance(item, (ast.With, ast.AsyncWith)) and any(not is_pure(part.context_expr) for part in item.items) or isinstance(item, ast.If) and not is_pure(item.test):
                    inside = {}
                yield from proved_halves(item, inside)
                if changed is None:
                    known.clear()
                else:
                    stored = {name.id for name in ast.walk(item) if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)}
                    known = {text: line for text, line in known.items() if not stored.intersection(re.findall(r"[^\W\d]\w*", text))}


def is_harmless(statement):
    """It runs nothing that could change an object: only pure expressions and new values for names."""
    if any(isinstance(item, (ast.Attribute, ast.Subscript)) and not isinstance(item.ctx, ast.Load) for item in ast.walk(statement)):
        return False
    return is_pure(statement)


def is_pure(node):
    for item in ast.walk(node):
        if isinstance(item, (ast.Await, ast.Yield, ast.YieldFrom, ast.NamedExpr)):
            return False
        if isinstance(item, ast.Call):
            name = item.func.id if isinstance(item.func, ast.Name) else None
            method = item.func.attr if isinstance(item.func, ast.Attribute) else None
            if name not in PURE_CALLS and method not in METHODS_WITHOUT_EFFECT:
                return False
    return True


# ---- any-status

def any_status(model, file_path):
    if "status" not in model.source(file_path):
        return
    yield from test_by_test(tests_of(model, file_path), lambda test: statuses_that_say_nothing(model, file_path, test))


def statuses_that_say_nothing(model, file_path, test):
    if is_one_of_many(test):
        return
    repeated = {id(node) for loop in ast.walk(test) if isinstance(loop, (ast.For, ast.AsyncFor)) for node in ast.walk(loop)}
    for node in ast.walk(test):
        if id(node) in repeated or not isinstance(node, ast.Assert) or not isinstance(node.test, ast.Compare) or len(node.test.ops) != 1 or not isinstance(node.test.ops[0], ast.In):
            continue
        left, right = ast.unparse(node.test.left), node.test.comparators[0]
        if not left.endswith(("status_code", ".status")) or not isinstance(right, (ast.List, ast.Tuple, ast.Set)):
            continue
        codes = [status_of(item) for item in right.elts]
        if None in codes or not any(code < 300 for code in codes) or not any(code >= 400 for code in codes) or is_meant(test, codes, model.source(file_path)):
            continue
        answer = left.rpartition(".")[0]
        if not any(tells_more(item, node, answer) for item in ast.walk(test)):
            yield ("any-status", node.lineno, "the test passes with a success ({}) and with an error ({}): it does not say what the endpoint must do.".format(
                ", ".join(str(code) for code in codes if code < 300), ", ".join(str(code) for code in codes if code >= 400)), "assert the one status this request must get")


def is_one_of_many(test):
    """One body for many requests: each of them may have another right answer."""
    return any(end_of_dotted(dotted_text(item.func) or "") == "parametrize" for item in test.decorator_list if isinstance(item, ast.Call))


def is_meant(test, codes, source):
    """Both answers are right here: a health check without its services, a second delete, a race, bad input that must only not crash, or a test only of who is let in."""
    text, name = ast.unparse(test), test.name.lower()
    if 503 in codes and re.search(r"health|ready|live|status", text) or 404 in codes and 204 in codes or 409 in codes or 429 in codes:
        return True
    written = "\n".join(source.split("\n")[test.lineno - 1 - len(test.decorator_list):test.end_lineno])   # with its comments
    if max(codes) < 500 and re.search(r"\b500\b|(?i:crash|reject|inject|malicious)", written):
        return True
    if max(codes) < 500 and re.search(r"inject|travers|malicious|evil|fuzz|malform|sanitiz|crash|graceful|concurren|race|special|unicode|unsafe|twice|idempot|rate_limit|throttl", name):
        return True
    return not {401, 403}.intersection(codes) and re.search(r"auth|permission|access|allowed|token|role|login|key|scope|not_block|csrf|cors|bypass", name) is not None


def tells_more(item, assertion, answer):
    """Another test of the same answer after the assertion."""
    if not isinstance(item, (ast.If, ast.Assert, ast.IfExp, ast.Match)):
        return False
    return item.lineno > assertion.lineno and answer in ast.unparse(item.subject if isinstance(item, ast.Match) else item.test)


def status_of(node):
    value = model_constant(node)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    named = STATUS_NAME.search(dotted_text(node) or "")
    return int(named.group(1)) if named else None


# ---- source-text

def source_text(model, file_path):
    if not READS_SOURCE.search(model.source(file_path)):
        return
    outside = texts_read(model, (model.tree(file_path) or ast.Module([], [])).body, set())
    yield from test_by_test(tests_of(model, file_path), lambda test: source_looked_through(model, file_path, test, outside))


def source_looked_through(model, file_path, test, outside):
    given = {argument.arg for argument in test.args.args if argument.arg not in ("self", "cls")}
    texts = {**outside, **texts_read(model, list(ast.walk(test)), given)}
    asserted = [node for node in ast.walk(test) if isinstance(node, ast.Assert)]
    about = names_from(test, set(texts))
    if not texts or not all(about.intersection(names_used(node.test)) for node in asserted) or runs_more(test, about):
        return
    for node in asserted:
        if isinstance(node.test, ast.Compare) and len(node.test.ops) == 1 and isinstance(node.test.ops[0], ast.In):
            wanted, place = model_constant(node.test.left), ast.unparse(node.test.comparators[0])
            if isinstance(wanted, str) and place in texts and CODE_TEXT.search(wanted):
                yield ("source-text", node.lineno, "the test only looks for `{}` in the text of {}: it passes when the code does not work and fails when it is only written differently.".format(
                    wanted.strip().split("\n")[0][:60], texts[place]), "call the code and assert what it does")
                break   # one line for one test


def names_used(node):
    return {name.id for name in ast.walk(node) if isinstance(name, ast.Name)}


def names_from(test, names):
    """The names whose value is made of these."""
    for node in sorted((node for node in ast.walk(test) if isinstance(node, (ast.Assign, ast.For, ast.comprehension))), key=lambda node: getattr(node, "lineno", 0)):
        value = node.value if isinstance(node, ast.Assign) else node.iter
        if names.intersection(names_used(value)):
            names = names.union(*(names_used(target) for target in (node.targets if isinstance(node, ast.Assign) else [node.target])))
    return names


def runs_more(test, about):
    """A statement for its effect: the test also runs something, or checks an exception."""
    return any(isinstance(node, (ast.With, ast.AsyncWith, ast.Await)) or isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and not about.intersection(names_used(node.value))
               for node in ast.walk(test))


def texts_read(model, nodes, given):
    """{name: what it is the text of} for the names that get the text of a Python file; given: the parameters, whose files the test may have made."""
    found, paths, made = {}, {}, set(given)
    for node in sorted((node for node in nodes if isinstance(node, ast.Assign)), key=lambda node: node.lineno):
        target = node.targets[0]
        if not isinstance(target, ast.Name):
            continue
        text = ast.unparse(node.value)
        if made.intersection(names_used(node.value)) or re.search(r"tmp|temp|generated", text):
            made.add(target.id)
            continue
        module = re.search(r"([\w./-]+\.py)[\"']", text)
        source = re.search(r"\bgetsource\(([\w.]+)\)", text)
        if source:
            found[target.id] = source.group(1)
        elif READS_SOURCE.search(text):
            named = module.group(1) if module else next((paths[name] for name in re.findall(r"\w+", text) if name in paths), None)
            if named and is_own_module(model, named):
                found[target.id] = named
        elif module:
            paths[target.id] = module.group(1)
    return found


def is_own_module(model, path):
    """One file of the project has this name; not one the test writes itself, nor setup.py, which nobody can call."""
    name = path.rpartition("/")[2]
    return name not in ("setup.py", "conf.py") and any(file.rpartition("/")[2] == name and not is_test_file(file) for file in model.files)
