"""stand_ins.py - TEST_PROVES_NOTHING: every check of a test looks at what the test has put there itself.

- replaced-itself: the function the test calls is replaced by a mock, so the call reaches the mock;
- own-stand-in: the test calls its own mock and checks what the mock gives back or that it was called.

The test is followed line by line, with its decorators, fixtures, setUp and helpers: which values come from a stand-in,
and whether code of the project runs beside it. What the project gives counts as checked as soon as it goes where the walk
does not follow it: into a list, an attribute, the output. A statement of the test that is not known ends the walk without a
finding; in a fixture or setUp it only makes the names it sets unknown. Of what runs after the test only checks are looked for."""
import builtins
import functools
import re

from raccode.core import CHECK, is_silent_rule, is_test_file, sub_rule_of
from raccode.model import base
from raccode.model.api import ClassInfo
from raccode.rules.empty_tests import test_by_test
from raccode.rules.idle_tests import (ABOUT_MOCKS, AUTOUSE, METHODS_AROUND, MOCKS, OF_THE_MOCK_TOOL, RAISING, called, fixture_name, is_a_mock_of_the_project, is_run, known_checks,
                                                 places_of_fixtures, tests_opened)
from raccode.shared import project_model
from raccode.syntax import ast

PLAIN, REAL, OTHER = frozenset(), frozenset([("real",)]), frozenset([("other",)])
MAKES_A_MOCK = MOCKS | {"mock_open"}
RECORDS = {"call_count", "call_args", "call_args_list", "called", "mock_calls", "method_calls", "await_count", "await_args", "await_args_list", "awaited"}
SAME_MOCK = {"return_value", "__enter__", "__aenter__"}
SAME_ERROR = {"value", "exception"}   # of pytest.raises(...) as error, assertRaises(...) as error
ABOUT_SAFETY = re.compile(r"\b(?:real|cannot|can not|never|block(?:s|ed)?|guard\w*|isolat\w*|suite|offline|network|safe\w*)\b", re.IGNORECASE)   # the test is about what the fixture for every test keeps away
ABOUT_HELPERS = re.compile(r"(?:^|/)test_?(?:conftest|fixtures?|helpers?|factor(?:y|ies)|testing|utils_for_tests)\w*\.py$")
# library code that reaches the project or the world outside; the rest computes a value from its arguments
RUNS_MORE = re.compile(r"client|runner|requests|httpx|urllib|socket|subprocess|call_command|importlib|runpy|webdriver|selenium|playwright|\bsession|connect|engine|^os\.(?:system|popen|exec|spawn)|threading\.Thread|\bpool|executor|celery|^django\.(?!test\.RequestFactory|utils|http|conf)", re.IGNORECASE)
# the answer of these is as good as their arguments
COMPUTES = re.compile(r"^(?:json|decimal|datetime|uuid|collections|types|pathlib|copy|math|re|asyncio|contextlib|io|time|string|textwrap|itertools|operator|functools\.partial|dataclasses|enum|fractions|statistics|base64|hashlib"
                      r"|unittest\.mock|django\.utils\.timezone|pytest\.approx)(?:\.|$)")
AROUND_ONLY = {"subTest", "atomic", "suppress", "override_settings", "freeze_time", "settings", "catch_warnings"}   # of a library or of the TestCase
READS_AN_OBJECT = {"str", "repr", "len", "bool", "int", "float", "sorted", "sum", "min", "max", "list", "dict", "set", "tuple", "format", "iter", "next", "any", "all", "hash", "abs", "round"}
IS_ERROR = re.compile(r"(?:Error|Exception|Warning|Exit|Interrupt|Timeout|Iteration)$")
MARKS_OF_TESTS = re.compile(r"(?:^|\.)mark\.|(?:^|\.)patch(?:\.\w+)?$|^staticmethod$|^classmethod$")
REGISTERS = re.compile(r"^(?:subscribe|register|connect|listen|attach|bind|on|add)(?:_|$)|_(?:listener|handler|callback|observer|subscriber|hook)$")   # such a method mostly keeps the function for later
SETTINGS = {"dependency_overrides"}   # what is put there is only used when a request comes
FROM_PYTEST = {"tmp_path", "tmpdir", "tmp_path_factory", "capsys", "caplog", "capfd", "event_loop", "db", "anyio_backend", "monkeypatch", "mocker"}
FILLS = {"append", "extend", "add", "insert", "update", "setdefault"}
FIRST_ONLY = {"isinstance", "hasattr", "getattr", "callable", "issubclass", "assertIsInstance", "assertNotIsInstance"}


def check_stand_ins(file_path, changed_lines, findings):
    if not file_path.endswith(".py") or not is_test_file(file_path) or is_silent_rule("TEST_PROVES_NOTHING/own-stand-in", "TEST_PROVES_NOTHING/replaced-itself"):
        return
    for form, line, message, fix in stand_ins_only(project_model(), file_path, changed_lines):
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "TEST_PROVES_NOTHING", message, fix, sub_rule=sub_rule_of("TEST_PROVES_NOTHING", form))


def stand_ins_only(model, file_path, changed_lines=None):
    """changed_lines: a place always stands in its own test, so a test without such a line is not followed."""
    if OF_THE_MOCK_TOOL.search(file_path) or ABOUT_HELPERS.search(file_path) or not may_have_stand_ins(model, file_path):
        return
    yield from test_by_test(tests_opened(model, file_path), lambda test: places_in(model, file_path, test), changed_lines)


def places_in(model, file_path, test):
    if not is_run(model, file_path, test):
        return
    owner = model.enclosing_class(test, file_path)
    if ABOUT_MOCKS.search(test.name) or model.enclosing_function(test, file_path) is not None or fixture_name(test) is not None \
            or not known_decorators(model, file_path, test, owner) or owner is not None and not (owner.short_name.startswith("Test") or any("TestCase" in item.name for item in owner.mro)):
        return
    walk = Walk(model, file_path, test, owner)
    try:
        walk.run()
    except (NotKnown, RecursionError):
        return
    for line, stand_in in walk.found():
        if stand_in.around and ABOUT_SAFETY.search(test.name.replace("_", " ") + " " + (ast.get_docstring(test) or "")):
            continue
        if stand_in.of_the_project:
            yield ("replaced-itself", stand_in.line or line, "`{}` is replaced by a mock here: the call reaches the mock, not the function.".format(stand_in.name[:80]), "replace what the function calls, not the function")
        else:
            yield ("own-stand-in", line, "`{}` is a mock of this test: the test checks what it has given the mock itself, no code of the project is checked.".format(stand_in.name[:60]),
                   "call the code that uses it, or delete the test")


def known_decorators(model, file, function, owner=None):
    """No decorator of the project around the function: it may call it again, or not at all."""
    for mark in [*function.decorator_list, *(owner.node.decorator_list if owner is not None else [])]:
        name = base.dotted_text(mark.func if isinstance(mark, ast.Call) else mark)
        definition = model.resolve(name, file) if name else None
        if not name or not MARKS_OF_TESTS.search(name) and (definition is None or definition.file):
            return False
    return True


def may_have_stand_ins(model, file_path):
    return any(re.search(r"Mock|patch|create_autospec|mock_open", model.source(place)) for place in places_of_fixtures(file_path) if place in model.files) or "import" in model.source(file_path) and any(
        "Mock" in model.source(file) for file in files_of_helpers(model, file_path))


def files_of_helpers(model, file_path):
    """Files of the tests the file imports by name."""
    tree = model.tree(file_path)
    for statement in tree.body if tree is not None else ():
        for name in names_of_import(model, file_path, statement):
            definition = model.resolve(name, file_path)
            if definition is not None and definition.file and definition.file != file_path and base.is_test_path(definition.file):
                yield definition.file


def names_of_import(model, file, statement):
    """{name in the file: its full dotted name} of an import statement."""
    if isinstance(statement, ast.Import):
        return {alias.asname or alias.name.split(".")[0]: alias.name if alias.asname else alias.name.split(".")[0] for alias in statement.names}
    if not isinstance(statement, ast.ImportFrom):
        return {}
    start = statement.module or ""
    if statement.level:
        parts = (model.module_of(file) or "").split(".")
        above = parts[:len(parts) - statement.level + (1 if file.endswith("__init__.py") else 0)]
        start = ".".join([*above, *([start] if start else [])])
    return {alias.asname or alias.name: "{}.{}".format(start, alias.name) for alias in statement.names}


class Parts(frozenset):
    """The value of a tuple or list written out: the marks of all, and each item for whoever takes it apart."""
    items = ()


class NotKnown(Exception):
    """The test does something real, or something the walk does not follow."""


def is_of_the_code(mark):
    """Something the project gives, or an object of it that a mock hands out."""
    return mark[0] in ("real", "of") or mark[0] == "called" and bool(mark[1].gives)


def checks_afterwards(function):
    """A check of its own in a fixture, a context manager or a tearDown."""
    return any(isinstance(node, ast.Assert) or isinstance(node, ast.Call) and re.match(r"self\.(?:assert(?!_)|fail)|pytest\.(?:fail|raises)", called(node)) for node in ast.walk(function))


def uses_what_it_gets(function):
    """The function calls one of its parameters, or hands it to anything but a list, a set or a dictionary."""
    names = {item.arg for item in (*function.args.args, *function.args.kwonlyargs)} - {"self", "cls"}
    return any(isinstance(node, ast.Call) and (isinstance(node.func, ast.Name) and node.func.id in names or base.last_part(called(node)) not in FILLS and any(
        isinstance(item, ast.Name) and item.id in names for item in (*node.args, *(keyword.value for keyword in node.keywords)))) for node in ast.walk(function))


def in_order(value):
    """The marks one after another, the oldest stand-in first: a set has no order, and of two mocks always the same one is named."""
    return sorted(value, key=lambda mark: (mark[1].number, mark[0], mark[2]) if len(mark) > 2 else (mark[1] if mark[0] == "patcher" else 0, mark[0], str(mark[1:]))) if len(value) > 1 else list(value)


def what_either_gives(first, second):
    return {name: first[name] if first.get(name) == second.get(name) else first.get(name, PLAIN) | second.get(name, PLAIN) for name in {**first, **second}}


class StandIn:
    count = 0

    def __init__(self, name, of_the_project=False, around=False):
        StandIn.count += 1
        self.number = StandIn.count
        self.name, self.of_the_project, self.around = name, of_the_project, around   # around: made by a fixture nobody asked for
        self.raises = self.is_property = self.gives_real = self.runs = False   # runs: code behind it, a wrapped object or a function as side_effect
        self.gives = set()   # classes of the project whose objects it gives back
        self.holds, self.told, self.touched, self.used, self.has_code = {}, set(), False, False, False   # attributes the test has set, paths it has given an answer, an object of the project was made beside it, was made with it and calls it, it was called with something of the project
        self.line, self.parents = None, []


class Frame:
    """The names of one function while it is followed."""
    count = 0

    def __init__(self, file, node=None, names=None):
        Frame.count += 1
        self.number, self.file, self.node = Frame.count, file, node
        self.names, self.functions, self.imports, self.results = dict(names or {}), {}, {}, []
        self.under, self.written = PLAIN, {}   # what decides whether this line runs; the code of the names that were assigned
        self.has_yielded = False   # what the function holds open stays so until the test, or the `with`, is over

    @property
    def result(self):
        """What the function gives back on any of its ways."""
        return self.results[0] if len(self.results) == 1 else PLAIN.union(*self.results)


class Remembered:
    """What the walks of many tests work out again and again."""

    def __init__(self, model):
        self.model, self.imports, self.global_lines, self.autouse, self.of_project = model, {}, {}, {}, {}
        self.helpers, self.set_ups = {}, {}   # {(file, line, arguments ...): what the walk of a helper left behind}, {the methods that ran: what setUp has set}

    def imports_of(self, file):
        if file not in self.imports:
            tree = self.model.tree(file)
            self.imports[file] = {name: path for statement in (tree.body if tree is not None else ()) for name, path in names_of_import(self.model, file, statement).items()}
        return self.imports[file]

    def is_of_the_project(self, path):
        if path not in self.of_project:
            found = self.model.lookup(path)
            self.of_project[path] = found is not None and bool(found.file)
        return self.of_project[path]

    def is_global(self, file, name):
        """Some function of the file says `global name`."""
        if file not in self.global_lines:
            self.global_lines[file] = re.findall(r"^\s+global\b.*", self.model.source(file), re.MULTILINE)
        return any(re.search(r"\bglobal\b.*\b{}\b".format(name), line) for line in self.global_lines[file])

    def autouse_of(self, place):
        if place not in self.autouse:
            self.autouse[place] = [node for node in known_checks(self.model).nodes_of(place) if fixture_name(node) and any(AUTOUSE.search(ast.unparse(item)) for item in node.decorator_list)]
        return self.autouse[place]


@functools.lru_cache(maxsize=1)
def remembered(model):
    return Remembered(model)


class Walk:
    """A value is a set of marks: ("real",) for what the walk does not know or the project gives, ("mock", stand-in, path),
    ("called", stand-in, path) for the answer of a call, ("record", stand-in, path) for what the mock has noted,
    ("of", class) for an object of a class, ("other",) for an object of a library, ("patcher", number). A plain value has no marks."""

    def __init__(self, model, file, test, owner):
        self.model, self.file, self.test, self.owner = model, file, test, owner
        self.replaced, self.own, self.called, self.facts, self.blocks = {}, {}, set(), [], []   # facts: ("proof", line, stand-in), ("real", line, None), ("ran", line, None), ("sent", line, stand-in)
        self.stand_ins, self.patchers, self.globals, self.made = [], [], {}, 0
        self.depth, self.around, self.in_test, self.at, self.steps = 0, False, False, None, 0
        self.remembered, self.in_module, self.in_raising = remembered(model), 0, 0   # how many values of modules, how many `with raises` are being worked out
        self.given_up, self.of_self = 0, 0   # how often a statement of a fixture was not known, self.name was read or set
        self.asked, self.worked_out = set(), set()   # the names of modules that were asked for; those whose value is made by code, which runs only once in a walk, or that a name of a function hides

    def is_untouched(self):
        """No mock and no replacement yet: what a helper does depends on its code and its arguments only."""
        return not (self.stand_ins or self.patchers or self.replaced or self.called or self.in_module or self.in_raising)

    def line_of(self, node, frame):
        return node.lineno if self.in_test and frame.file == self.file and self.test.lineno <= node.lineno <= self.test.end_lineno else None

    def note(self, kind, node, stand_in=None):
        if self.in_test and (kind != "ran" or self.stand_ins):
            self.facts.append((kind, node.lineno if self.at is None else self.at, stand_in))   # what a helper does stands at its call

    def is_kept(self, name, call, given, frame):
        """bus.subscribe("paid", callback): by its name and its code it only keeps the mock."""
        holder = self.value(call.func.value, frame)
        mocks = [mark for mark in in_order(given) if mark[0] == "mock"]
        if not mocks or not REGISTERS.search(name) or any(is_of_the_code(mark) for mark in given):
            return False
        classes = [info for mark in holder if mark[0] == "of" for info in [self.model.class_info(mark[1])] if info is not None]
        found = [info.node for info in self.model.resolve_call(call, frame.file)] or [member.node for info in classes for member in [info.find(name)[1]] if isinstance(getattr(member, "node", None), base.FUNCTION_NODES)]
        if not found or any(uses_what_it_gets(node) for node in found):
            return False   # its code is not known, or calls the mock at once
        for mark in mocks:
            self.note("kept", call, mark[1])
        return True

    def leaves(self, node, value):
        """The value goes where the walk does not follow it: one of the project may be checked there."""
        if any(is_of_the_code(mark) for mark in value):
            self.note("real", node)

    def found(self):
        """The first proof of nothing: of the whole test, or of one `with patch(...)` in which nothing real runs or is checked."""
        kinds = {kind for kind, _line, _stand_in in self.facts}
        if any(kind == "kept" and not any(stand_in is fired for fired, _path in self.called) for kind, _line, stand_in in self.facts):
            return []
        if "proof" in kinds and not kinds & {"real", "ran"}:
            return [next((line, stand_in) for kind, line, stand_in in self.facts if kind == "proof")]
        for first, last, block, patched in self.blocks:
            inside = self.facts[first:last]
            if any(kind in ("real", "ran") for kind, _line, _stand_in in inside) or self.is_called_outside(block, patched):
                continue
            good = [(line, stand_in) for wanted in ("proof", "sent") for kind, line, stand_in in inside if kind == wanted and stand_in in patched and (wanted == "proof" or stand_in.of_the_project)]
            if good:
                return good[:1]
        return []

    def is_called_outside(self, block, patched):
        """The test also calls the function itself, before or after the patch: it is about the two together."""
        names = {base.last_part(stand_in.name) for stand_in in patched}
        return any(isinstance(node, ast.Call) and base.last_part(called(node)) in names and not block.lineno <= node.lineno <= block.end_lineno for node in ast.walk(self.test))

    # ---- the order of a run

    def run(self):
        frame = Frame(self.file, self.test)
        classes = [item for item in self.owner.mro if isinstance(item, ClassInfo)] if self.owner is not None else []
        arguments = [item.arg for item in (*self.test.args.args, *self.test.args.kwonlyargs) if item.arg not in ("self", "cls")]
        fixtures = {}
        self.around = True
        for place in reversed(places_of_fixtures(self.file)):
            for node in self.remembered.autouse_of(place):
                if self.reaches(node, place, classes):
                    self.fixture(fixture_name(node), place, fixtures, node)
        self.around = False
        for name in self.asked_by_a_mark(classes):
            self.fixture(name, self.file, fixtures)
        if any(name in item.own_methods and checks_afterwards(item.own_methods[name].node) for item in classes for name in METHODS_AROUND if name.lower().startswith(("teardown", "asyncteardown"))):
            raise NotKnown
        self.set_up([(item.file, item.own_methods[name].node) for name in ("setUpClass", "setup_class", "asyncSetUp", "setUp", "setup_method") for item in reversed(classes) if name in METHODS_AROUND and name in item.own_methods])
        given = []
        for holder in (self.test, *(item.node for item in classes)):
            for mark in reversed(holder.decorator_list):
                if isinstance(mark, ast.Call) and self.is_patch(mark):
                    if holder is not self.test and called(mark).endswith("multiple"):
                        raise NotKnown
                    value = self.start(self.patcher(mark, frame))
                    if called(mark).endswith("multiple"):
                        frame.names.update((keyword.arg, self.mark_of(value, keyword.arg)) for keyword in mark.keywords if keyword.arg in arguments)
                    elif not self.is_given(mark):
                        given.append(value)
        for name in [name for name in arguments if name not in frame.names]:
            frame.names[name] = given.pop(0) if given else self.argument(name, fixtures, frame)
        self.in_test = True
        self.statements(self.test.body, frame)

    def set_up(self, methods):
        key = tuple((file, node.lineno) for file, node in methods)
        is_first = not self.own and not self.facts and not self.steps and self.is_untouched()
        if is_first and key in self.remembered.set_ups and self.agrees(self.remembered.set_ups[key][3]):
            own, made, steps, names = self.remembered.set_ups[key]
            self.own, self.made, self.steps = dict(own), self.made + made, steps
            self.know(names)
            return
        made, asked, self.asked = self.made, self.asked, set()
        for file, node in methods:
            self.statements(node.body, Frame(file, node))
        if is_first and not self.facts and self.is_untouched() and not self.asked & self.worked_out:
            self.remembered.set_ups[key] = dict(self.own), self.made - made, self.steps, {name: self.globals[name] for name in self.asked}
        self.asked |= asked

    def agrees(self, names):
        """No name of a module means something else in this walk."""
        return all(self.globals.get(name, value) == value for name, value in names.items())

    def know(self, names):
        """The names of modules a remembered function has asked for."""
        self.asked.update(names)
        for name, value in names.items():
            self.globals.setdefault(name, value)

    def asked_by_a_mark(self, classes):
        """The names in @pytest.mark.usefixtures(...) of the test and its classes, and in pytestmark."""
        tree = self.model.tree(self.file)
        marks = [*self.test.decorator_list, *(mark for item in classes for mark in item.node.decorator_list),
                 *(item.value for item in (tree.body if tree is not None else ()) if isinstance(item, ast.Assign) and ast.unparse(item.targets[0]) == "pytestmark")]
        return [item.value for mark in marks for node in ast.walk(mark) if isinstance(node, ast.Call) and called(node).endswith("usefixtures") for item in node.args if isinstance(item, ast.Constant)]

    def reaches(self, node, place, classes):
        """An autouse fixture of a class runs around the tests of that class only."""
        owner = self.model.enclosing_class(node, place)
        return owner is None or owner in classes

    @staticmethod
    def is_given(mark):
        return len(mark.args) > (2 if called(mark).endswith("object") else 1) or any(keyword.arg == "new" for keyword in mark.keywords)

    def argument(self, name, fixtures, frame):
        for mark in [*self.test.decorator_list, *(self.owner.node.decorator_list if self.owner is not None else [])]:
            if isinstance(mark, ast.Call) and called(mark).endswith("parametrize") and len(mark.args) < 3 and not any(keyword.arg == "indirect" for keyword in mark.keywords):
                given = [*mark.args, *(keyword.value for keyword in mark.keywords if keyword.arg in ("argnames", "argvalues"))]
                if len(given) > 1 and re.search(r"\b{}\b".format(name), ast.unparse(given[0])):
                    return self.value(given[1], frame)
        return self.fixture(name, self.file, fixtures)

    def fixture(self, name, file, done, node=None, above=None):
        if name in done and above is None:
            return done[name]
        places = places_of_fixtures(file)
        for place in places[places.index(above) + 1:] if above in places else places:
            found = node or next((item for item in known_checks(self.model).nodes_of(place) if fixture_name(item) == name and self.reaches(item, place, self.owner.mro if self.owner is not None else [])), None)
            if found is not None:
                place = place if node is None else file
                frame = Frame(place, found)
                if above is None:
                    done[name] = REAL   # a circle of fixtures
                for item in (*found.args.args, *found.args.kwonlyargs):
                    if item.arg not in ("self", "cls"):
                        frame.names[item.arg] = self.fixture(item.arg, place, done, above=place if item.arg == name else None)
                self.statements(found.body, frame)
                if above is None:
                    done[name] = frame.result
                return frame.result
        return PLAIN if name in FROM_PYTEST else REAL

    # ---- statements

    def statements(self, body, frame):
        """False: the function has given its result."""
        for item in body:
            if isinstance(item, ast.Expr) and isinstance(item.value, (ast.Yield, ast.YieldFrom)):
                frame.results.append(self.value(item.value.value, frame) if isinstance(item.value, ast.Yield) else REAL)
                frame.has_yielded = True
                if frame.node is not None and checks_afterwards(frame.node):
                    self.facts.append(("real", item.lineno, None))
                return False   # what stands behind it runs after the test
            try:
                if self.statement(item, frame) is False:
                    return False
            except NotKnown:
                if self.in_test:
                    raise
                self.given_up += 1
                for target in item.targets if isinstance(item, ast.Assign) else ():   # a fixture may do anything; what it gives is not known
                    for node in ast.walk(target):
                        if isinstance(node, ast.Name):
                            frame.names[node.id] = REAL
        return True

    def statement(self, item, frame):
        self.steps += frame.node is not self.test
        if self.steps > 3000:
            raise RecursionError   # helpers that call each other many times
        if isinstance(item, ast.Expr):
            for mark in in_order(self.value(item.value, frame)):
                if mark[0] == "called" and frame.node is self.test:
                    self.note("sent", item, mark[1])
        elif isinstance(item, ast.Assert):
            self.check(item, self.value(item.test, frame))
        elif isinstance(item, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            if item.value is not None:
                value = self.value(item.value, frame)
                value = value | frame.under if frame.under else value
                if isinstance(item, ast.AugAssign) and any(is_of_the_code(mark) for mark in self.value(item.target, frame)):
                    self.note("ran", item)   # its __iadd__
                for target in item.targets if isinstance(item, ast.Assign) else [item.target]:
                    self.store(target, item.value, value | self.value(target, frame) if isinstance(item, ast.AugAssign) else value, frame)
        elif isinstance(item, (ast.With, ast.AsyncWith)):
            return self.block(item, frame)
        elif isinstance(item, (ast.For, ast.AsyncFor)):
            value = self.value(item.iter, frame)
            if any(mark[0] in ("real", "of") for mark in value):
                self.note("ran", item)
                value = REAL
            self.store(item.target, None, value, frame)
            return self.statements([*item.body, *item.orelse], frame)
        elif isinstance(item, (ast.If, ast.While)):
            under, frame.under = frame.under, frame.under | frozenset(mark for mark in self.decides(item, frame) if mark[0] in ("called", "record", "real", "of"))
            goes_on = self.ways([item.body, item.orelse], frame)
            if len(frame.results) == 0 or frame.node is self.test:
                frame.under = under   # after a branch that returned, the rest runs only because of the condition
            return goes_on
        elif isinstance(item, ast.Try):
            goes_on = self.ways([[*item.body, *item.orelse], *(handler.body for handler in item.handlers)], frame)
            return goes_on and self.statements(item.finalbody, frame) if frame.has_yielded else self.statements(item.finalbody, frame) and goes_on
        elif isinstance(item, base.FUNCTION_NODES):
            frame.functions[item.name] = item
        elif isinstance(item, (ast.Import, ast.ImportFrom)):
            for name, path in names_of_import(self.model, frame.file, item).items():
                frame.imports[name] = path
                if path in self.replaced:   # imported while it is replaced: the name holds the mock
                    frame.names[name] = self.mock(self.replaced[path])
        elif isinstance(item, ast.Return):
            frame.results.append(self.value(item.value, frame) | frame.under if frame.under else self.value(item.value, frame))
            return False
        elif isinstance(item, ast.Raise):
            self.note("real", item)
            return False
        elif isinstance(item, ast.Delete):
            for target in item.targets:
                self.deleted(target, frame)
        elif isinstance(item, (ast.Global, ast.Nonlocal)):
            self.note("ran", item)   # the names outside are not followed
        elif not isinstance(item, (ast.Pass, ast.Continue, ast.Break)):
            raise NotKnown
        return True

    def decides(self, item, frame):
        """The value of a condition. What stands under one that the project decides is a check of it."""
        value = self.value(item.test, frame)
        if any(is_of_the_code(mark) for mark in value):
            self.note("ran", item)
        return value

    def ways(self, bodies, frame):
        """Only one of them runs: afterwards a name may hold what any of them has given it."""
        before, names, own, after, goes_on = dict(self.replaced), dict(frame.names), dict(self.own), [], []
        for body in bodies:
            frame.names, self.own = dict(names), dict(own)
            goes_on.append(self.statements(body, frame))
            after.append((frame.names, self.own))
        frame.names, self.own = after[0]
        if len(bodies) == 1:
            return goes_on[0]
        for names, own in after[1:]:
            frame.names, self.own = what_either_gives(frame.names, names), what_either_gives(self.own, own)
        self.replaced = {path: stand_in for path, stand_in in self.replaced.items() if before.get(path) is stand_in}   # what is replaced under a condition may stay as it is
        if not all(goes_on) and not self.in_test:   # whether the rest of the fixture runs is not known
            frame.results.append(REAL)
            return False
        return any(goes_on)

    def deleted(self, target, frame):
        holder = target.value if isinstance(target, (ast.Attribute, ast.Subscript)) else None
        if isinstance(target, ast.Attribute):
            for path in self.paths(target, frame):
                self.replaced.pop(path, None)
        if holder is not None and any(is_of_the_code(mark) for mark in self.value(holder, frame)):
            self.note("ran", target)   # its __delitem__ or __delattr__

    def store(self, target, node, value, frame):
        if isinstance(target, ast.Name):
            self.forget("@{}:{}".format(frame.number, target.id))
            frame.names[target.id], frame.written[target.id] = value, node
        elif isinstance(target, (ast.Tuple, ast.List)):
            values = value.items if isinstance(value, Parts) and len(value.items) == len(target.elts) else [value] * len(target.elts)
            for item, part in zip(target.elts, values):
                self.store(item, None, part, frame)
        elif isinstance(target, ast.Starred):
            self.store(target.value, None, value, frame)
        elif isinstance(target, ast.Subscript):
            self.fill(target.value, value, frame)
        elif isinstance(target, ast.Attribute):
            holder = self.value(target.value, frame)
            mocks = [mark for mark in in_order(holder) if mark[0] in ("mock", "called")]
            if mocks:
                for mark in mocks:
                    self.configure(mark[1], mark[2], target.attr, node, value, frame)
                return
            self.leaves(target, value)
            if any(mark[0] == "of" and self.sets_by_code(mark[1], target.attr) for mark in holder) or isinstance(value, Parts) and value or holder == REAL and not value:
                self.note("ran", target)
                return
            text = base.dotted_text(target) or ""
            self.forget("@" + text)
            self.replace(target, value, frame)
            if text.startswith("self.") and text.count(".") == 1:
                self.own[text] = value
                self.of_self += 1

    def sets_by_code(self, name, attribute):
        """A property, or a class with __setattr__."""
        info = self.model.class_info(name)
        return any(isinstance(item, ClassInfo) and ("__setattr__" in item.own_methods or attribute in item.own_methods and item.own_methods[attribute].node.decorator_list) for item in (info.mro if info is not None else ()))

    def forget(self, name):
        """The name holds another object now: what was replaced on the old one says nothing about it."""
        self.replaced = {path: stand_in for path, stand_in in self.replaced.items() if not path.startswith(name + ".")}

    def fill(self, holder, value, frame):
        """A list or dictionary gets one more value."""
        if isinstance(holder, ast.Attribute) and holder.attr in SETTINGS:
            return
        self.leaves(holder, value)
        if any(mark[0] == "mock" for mark in value):
            value = REAL
        while isinstance(holder, ast.Subscript):
            holder = holder.value
        if value != PLAIN and any(mark[0] in ("real", "of") for mark in self.value(holder, frame)):
            self.note("ran", holder)   # __setitem__ of the project
        if isinstance(holder, ast.Name) and holder.id in frame.names and not any(mark[0] in ("mock", "called") for mark in frame.names[holder.id]):
            frame.names[holder.id] = frozenset(frame.names[holder.id] | value)

    def replace(self, target, value, frame):
        """`module.function = value` or an attribute of an object: from here on the name means the value."""
        mocks = [mark for mark in in_order(value) if mark[0] == "mock"]
        for path in self.paths(target, frame)[:1]:   # of an object only this one, not its class
            self.replaced.pop(path, None)
            if len(value) == 1 and mocks and not path.startswith("@self.") or mocks and path.count(".") > 1:
                stand_in = mocks[0][1]
                stand_in.name, stand_in.of_the_project = ast.unparse(target), stand_in.of_the_project or self.is_of_the_project(path)
                self.replaced[path] = stand_in

    def configure(self, stand_in, path, name, node, value, frame):
        """mock.x.return_value = value, mock.side_effect = value, mock.x = value."""
        if name in ("return_value", "side_effect"):
            stand_in.told.add(path)
        if name == "side_effect":
            self.side_effect(stand_in, node, frame)
        elif name == "return_value":
            self.give(stand_in, value)
        elif value:
            stand_in.holds[path + "." + name] = value
        else:
            stand_in.told.add(path + "." + name)

    @staticmethod
    def give(stand_in, value):
        stand_in.gives_real = stand_in.gives_real or ("real",) in value
        stand_in.gives.update(mark[1] for mark in value if mark[0] == "of")

    def block(self, item, frame):
        ends, first, raising = [], len(self.facts), None
        before = set(self.replaced)
        for part in item.items:
            node, value = part.context_expr, PLAIN
            if isinstance(node, ast.Call) and self.is_patch(node):
                number = self.patcher(node, frame)
                value = self.start(number)
                ends.append(number)
            elif isinstance(node, ast.Call) and RAISING.search(base.last_part(called(node))):
                raising = part
                continue
            elif not (isinstance(node, ast.Call) and base.last_part(called(node)) in ("app_context", "test_request_context")):
                value = self.value(node, frame)
                for mark in in_order(value):
                    if mark[0] == "patcher":
                        value = self.start(mark[1])
                        ends.append(mark[1])
                if any(mark[0] in ("real", "of") for mark in value):   # its __enter__ and __exit__ run
                    self.note("ran", item)
                    value = REAL
            if part.optional_vars is not None:
                self.store(part.optional_vars, None, value, frame)
        opened = set(self.replaced) - before   # by a context manager of the tests as well
        goes_on = self.statements(item.body, frame) if raising is None else self.raising(item, raising, frame, first)
        if frame.has_yielded and frame.node is not self.test:
            return goes_on
        for number in ends:
            self.stop(number)
        for path in opened:
            self.replaced.pop(path, None)
        if ends and self.in_test:
            self.blocks.append((first, len(self.facts), item, [stand_in for number in ends for _paths, stand_in in self.patchers[number] if stand_in is not None]))
        return goes_on

    def raising(self, item, part, frame, first):
        """with pytest.raises(...): the error must come from a stand-in that this test has told to raise it."""
        before, made = set(self.called), self.made
        self.called = set()
        self.in_raising += 1
        try:
            self.statements(item.body, frame)
        finally:
            self.in_raising -= 1
        inside = sorted((stand_in for stand_in, _path in self.called), key=lambda stand_in: stand_in.number)
        self.called |= before
        reads_the_text = any(keyword.arg == "match" for keyword in part.context_expr.keywords) and any(stand_in.gives for stand_in in inside)
        expected = {base.last_part(base.dotted_text(node) or "") for argument in part.context_expr.args[:1] for node in (argument.elts if isinstance(argument, ast.Tuple) else [argument])}
        by_its_base = any(base.last_part(name) not in expected for stand_in in inside if stand_in.raises for name in stand_in.gives)   # that the error is one of the expected class is the check
        if self.made != made or not inside or reads_the_text or by_its_base or not all(stand_in.raises and not stand_in.around for stand_in in inside) or any(kind == "ran" for kind, _line, _stand_in in self.facts[first:]):
            self.note("real", item)
        else:
            self.note("proof", item, inside[0])
        if part.optional_vars is not None:
            self.store(part.optional_vars, None, frozenset([("called", inside[0], "")]) if inside else REAL, frame)
        return True

    # ---- checks

    def check(self, node, value):
        """A check of anything real counts for the test; one of a stand-in proves nothing when the test itself has called it."""
        if any(mark[0] in ("real", "of", "other", "patcher") or mark[0] == "record" and not self.has_called(mark) or mark[0] in ("record", "called") and mark[1].used for mark in value):
            self.note("real", node)
            return
        for mark in in_order(value):
            if mark[0] in ("record", "called"):
                self.note("proof", node, mark[1])

    def has_called(self, mark):
        return any(stand_in is mark[1] and (path == mark[2] or mark[2] == "") for stand_in, path in self.called)

    def ask(self, node, value):
        """mock.assert_called_once_with(...)"""
        name = node.func.attr
        marks = [mark for mark in value if mark[0] in ("mock", "called")]
        if len(marks) < len(value):
            self.note("real", node)
            return
        if name in ("assert_not_called", "assert_not_awaited"):
            if any(self.has_called(mark) for mark in marks):
                self.note("real", node)
            return
        self.check(node, frozenset(("record", mark[1], mark[2]) for mark in marks))

    # ---- values

    def value(self, node, frame):
        if node is None or isinstance(node, ast.Constant):
            return PLAIN
        if isinstance(node, (ast.Name, ast.Attribute)):
            return self.named(node, frame)
        if isinstance(node, ast.Call):
            self.depth += 1
            try:
                if self.depth > 15:
                    raise NotKnown
                return self.call(node, frame)
            finally:
                self.depth -= 1
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            raise NotKnown
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp, ast.Lambda)):
            inner = Frame(frame.file, frame.node, frame.names)
            inner.functions, inner.imports, inner.number = frame.functions, frame.imports, frame.number
            if isinstance(node, ast.Lambda):
                inner.names.update((item.arg, PLAIN) for item in (*node.args.args, *node.args.kwonlyargs, *filter(None, (node.args.vararg, node.args.kwarg))))
                return self.value(node.body, inner)
            found = PLAIN
            for part in node.generators:
                value = self.worked_on(node, self.value(part.iter, inner))
                self.store(part.target, None, value, inner)
                found = found.union(value, *(self.value(condition, inner) for condition in part.ifs))
            return found.union(*(self.value(part, inner) for part in ([node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt])))
        if isinstance(node, ast.NamedExpr):
            value = self.value(node.value, frame)
            self.store(node.target, node.value, value, frame)
            return value
        values = [self.value(part, frame) for part in ast.iter_child_nodes(node) if isinstance(part, (ast.expr, ast.Slice))]
        if isinstance(node, (ast.Subscript, ast.Await)) and not isinstance(values[0], Parts):
            values[0] = self.worked_on(node, values[0])
        if isinstance(node, (ast.Tuple, ast.List)):
            found = Parts(PLAIN.union(*values))
            found.items = values
            return found
        if isinstance(node, ast.Subscript) and isinstance(values[0], Parts) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and node.slice.value < len(values[0].items):
            return values[0].items[node.slice.value]
        if isinstance(node, ast.Subscript):   # the key may be an object of a library
            return self.asked_as_a_value(values[0]).union(*(value - OTHER for value in values[1:]))
        return PLAIN.union(*values)

    def named(self, node, frame):
        stand_in = next((self.replaced[path] for path in self.paths(node, frame) if path in self.replaced and not self.is_older_name(node, path, frame)), None)
        if stand_in is not None:
            stand_in.line = stand_in.line or self.line_of(node, frame)
            return self.read(stand_in, "")
        if isinstance(node, ast.Name):
            return frame.names[node.id] if node.id in frame.names else self.of_the_module(node, frame)
        text = base.dotted_text(node) or ""
        if text.startswith("self.client.") and self.owner is not None:
            stand_in = next((found for path, found in self.replaced.items() if re.fullmatch(r"(?:django|rest_framework)\.test\.(?:client\.)?(?:Client|APIClient|AsyncClient)\.{}".format(node.attr), path)), None)
            if stand_in is not None:
                return self.read(stand_in, "")
        self.of_self += text.startswith("self.")
        if text in self.own:
            return self.own[text]
        if text.startswith("self.") and text.count(".") == 1:
            return REAL
        holder = self.value(node.value, frame)
        if holder == REAL and any(path.endswith("." + node.attr) for path in self.replaced):   # its class only matters when such a method is replaced
            known = self.model.type_of(node.value, frame.file)
            if known is not None and known.definition is not None and known.definition.kind == "class" and known.definition.file \
                    and not any(node.attr in item.own_methods for item in self.model.subclasses(self.model.class_info(known.definition))):   # the object may be of a class below, which runs its own code first
                holder = REAL | {("of", known.definition.name)}
        if any(mark[0] == "of" for mark in holder):
            stand_in = next((found for mark in in_order(holder) if mark[0] == "of" for found in [self.of_the_class(mark[1], node.attr)] if found is not None), None)
            if stand_in is not None:
                stand_in.line = stand_in.line or self.line_of(node, frame)
                return self.read(stand_in, "")
            return REAL
        if ("real",) in holder:
            return REAL
        found = set()
        for mark in in_order(holder):
            if mark[0] in ("mock", "called"):
                path = mark[2] if node.attr in SAME_MOCK or node.attr in SAME_ERROR and mark[1].raises else mark[2] + "." + node.attr
                if path in mark[1].holds:
                    return mark[1].holds[path]
                if mark[0] == "called" and path != mark[2] and not all(self.is_plain_field(name, node.attr) for name in mark[1].gives):
                    return REAL
                found.add(("record", mark[1], mark[2]) if node.attr in RECORDS else (mark[0], mark[1], path))
            elif mark[0] == "record" and mark[1].has_code and node.attr not in ("args", "kwargs"):
                return REAL   # session.add.call_args.args[0].total
            else:
                found.add(mark)
        return frozenset(found)

    def read(self, stand_in, path):
        if stand_in.is_property:
            self.called.add((stand_in, path))
            return self.answer(stand_in, path)
        return self.mock(stand_in, path)

    def worked_on(self, node, value):
        """A loop, an index or an await runs code of an object of the project."""
        if any(mark[0] == "of" for mark in value):
            self.note("ran", node)
            return REAL
        return value

    def asked_as_a_value(self, value):
        """len(mock), mock["name"]: the mock answers, as if it were called."""
        found = set()
        for mark in value:
            if mark[0] == "mock":
                self.called.add((mark[1], mark[2]))
                found |= self.answer(mark[1], mark[2])
            else:
                found.add(mark)
        return frozenset(found)

    def is_plain_field(self, name, attribute):
        """The attribute holds what the test has given the object: a field of a class without __init__, or `self.x = x` in it."""
        info = self.model.class_info(name)
        classes = [item for item in info.mro if isinstance(item, ClassInfo)] if info is not None else []
        if not classes or any(attribute in item.own_methods or "__post_init__" in item.own_methods for item in classes):
            return False
        made = next((item.own_methods["__init__"].node for item in classes if "__init__" in item.own_methods), None)
        if made is None:
            return any(attribute in item.own_attributes for item in classes)
        return any(isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "self." + attribute and isinstance(node.value, ast.Name) for node in ast.walk(made))

    @staticmethod
    def mock(stand_in, path=""):
        return frozenset([("mock", stand_in, path)])

    @staticmethod
    def answer(stand_in, path):
        told = any(path == other or path.startswith(other + ".") or other.startswith(path + ".") for other in stand_in.told)
        return frozenset([("called", stand_in, path)]) | (REAL if stand_in.gives_real or stand_in.touched and not told else PLAIN)

    @staticmethod
    def mark_of(value, name):
        return frozenset(mark for mark in value if mark[0] == "mock" and mark[1].name.endswith("." + name))

    def is_older_name(self, node, path, frame):
        """`from module import function` before the patch of module.function: the name still means the function."""
        return isinstance(node, ast.Name) and not path.startswith(("@", "builtins.")) and path != self.own_path(node.id, frame)

    def own_path(self, name, frame):
        return "{}.{}".format(self.model.module_of(frame.file), name)

    def imports_of(self, file):
        return self.remembered.imports_of(file)

    def paths(self, node, frame):
        """The full names under which a patch may have replaced this name or attribute."""
        text = base.dotted_text(node)
        if text is None:
            return []
        head, _dot, rest = text.partition(".")
        if head == "self":
            return ["@" + text]
        if head in frame.names:
            return ["@{}:{}".format(frame.number, text)]
        path = frame.imports.get(head) or self.imports_of(frame.file).get(head)
        if path is not None:
            return [path + "." + rest] if rest else [path, self.own_path(head, frame)]
        return [self.own_path(text, frame), *(["builtins." + text] if hasattr(builtins, text) else [])]

    def of_the_class(self, name, attribute):
        """The stand-in for a method of an object: the nearest class of its mro that has the method, or whose method is replaced."""
        info = self.model.class_info(name)
        for item in info.mro if info is not None else ():
            if not isinstance(item, ClassInfo):
                continue
            path = next((path for path in (name if item is info else None, item.name) if path and "{}.{}".format(path, attribute) in self.replaced), None)
            if path is not None:
                return self.replaced["{}.{}".format(path, attribute)]
            if attribute in item.own_methods or attribute in item.own_attributes:
                return None
        return None

    def of_the_module(self, node, frame):
        name = node.id
        key = (frame.file, name)
        self.asked.add(key)
        if name in frame.functions or name in frame.imports:
            self.worked_out.add(key)
        if key in self.globals:
            return self.globals[key]
        self.globals[key] = REAL   # a name that is made from itself
        tree = self.model.tree(frame.file)
        values = [item.value for item in (tree.body if tree is not None else ()) if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in item.targets)]
        if len(values) == 1 and not isinstance(values[0], ast.Constant):
            self.worked_out.add(key)
        if name in ("self", "cls") or name in frame.functions or self.remembered.is_global(frame.file, name):
            return REAL
        if len(values) == 1:
            stand_ins, self.stand_ins, replaced, self.replaced = self.stand_ins, [], self.replaced, {}   # code of the module ran before any patch and has nothing to do with the mocks of the test
            self.in_module += 1
            at, self.at = self.at, self.at or node.lineno   # what it proves stands where the test asks for it
            try:
                self.globals[key] = self.value(values[0], Frame(frame.file))
            except NotKnown:
                pass
            finally:
                self.in_module -= 1
                self.at = at
            self.stand_ins, self.replaced = stand_ins + self.stand_ins, replaced
        elif not values:
            path = frame.imports.get(name)
            definition = self.model.lookup(path) if path else self.model.resolve(name, frame.file)
            if definition is not None and not definition.file and definition.external or definition is None and hasattr(builtins, name):
                self.globals[key] = PLAIN
        return self.globals[key]

    # ---- calls

    def call(self, node, frame):
        name = base.last_part(called(node))
        if self.is_patch(node):
            number = self.patcher(node, frame)
            return self.start(number) if self.starts_at_once(node) else frozenset([("patcher", number)])
        root = (base.dotted_text(node.func) or "").partition(".")[0]
        if name == "setattr" and (root in ("setattr", "monkeypatch", "mp", "m") or "monkeypatch" in called(node)):
            return self.set_attribute(node, frame)
        if "monkeypatch" in called(node) or root == "mocker" and name not in MAKES_A_MOCK and name != "stub":
            if name in ("undo", "stopall"):
                self.replaced.clear()
            elif name in ("spy", "stop", "context", "delattr"):
                raise NotKnown
            return PLAIN
        if name in MAKES_A_MOCK and not is_a_mock_of_the_project(self.model.resolve(node.func, frame.file)) or root == "mocker" and name == "stub":
            return self.mock(self.new_stand_in(name if name != "create_autospec" else "Mock", node.keywords, frame, node.args[1:] if name != "create_autospec" else []))
        if isinstance(node.func, ast.Attribute) and (name.startswith("assert_") or name in ("reset_mock", "configure_mock", "attach_mock", "start", "stop")):
            holder = self.value(node.func.value, frame)
            marks = [mark for mark in in_order(holder) if mark[0] in ("mock", "called")]
            if name in ("start", "stop") and any(mark[0] == "patcher" for mark in holder):
                return PLAIN.union(*(self.start(mark[1]) if name == "start" else self.stop(mark[1]) for mark in in_order(holder) if mark[0] == "patcher"))
            if marks and name.startswith("assert_"):
                self.arguments(node, frame)
                self.ask(node, holder)
                return PLAIN
            if marks and name == "reset_mock":
                raise NotKnown
            if marks and name == "configure_mock":
                self.keywords(marks[0][1], node.keywords, frame)
                return PLAIN
            if marks and name == "attach_mock":
                for mark in in_order(self.value(node.args[0], frame)) if node.args else ():
                    if mark[0] == "mock":
                        mark[1].parents.append(marks[0][1])
                return PLAIN
        if name.lower().startswith("assert") or name == "fail" and called(node) in ("fail", "self.fail", "pytest.fail"):
            return self.asserting(node, name, frame)
        if name in AROUND_ONLY and self.is_of_a_library(node, frame) or called(node).endswith("patch.dict") or called(node) in ("pytest.skip", "self.skipTest", "super", "self.addCleanup", "self.addAsyncCleanup") or called(node).startswith("super."):
            self.arguments(node, frame)
            return PLAIN
        if called(node) == "print":
            for value in self.arguments(node, frame):
                self.leaves(node, value)
            return PLAIN
        if name == "stopall" and called(node).endswith("patch.stopall"):
            self.replaced = {}
            return PLAIN
        if name == "getfixturevalue":
            return REAL
        function = self.value(node.func, frame) if not isinstance(node.func, ast.Name) or node.func.id not in frame.functions else REAL
        marks = [mark for mark in function if mark[0] in ("mock", "called")]
        if marks and len(marks) == len(function):
            given = PLAIN.union(*self.arguments(node, frame))
            for mark in marks:
                mark[1].has_code = mark[1].has_code or any(is_of_the_code(part) for part in given)
            found = PLAIN
            if any(mark[1].runs or mark[0] == "called" and mark[1].gives for mark in marks):
                self.note("ran", node)
                return REAL
            for mark in marks:
                self.called.add((mark[1], mark[2]))
                self.called.update((parent, "") for parent in mark[1].parents)
                found |= self.answer(mark[1], mark[2])
            return found
        return self.other_call(node, name, function, frame)

    def is_of_a_library(self, node, frame):
        definition = self.model.resolve(node.func, frame.file)
        return called(node) == "self." + base.last_part(called(node)) and not self.model.resolve_call(node, frame.file) or definition is not None and not definition.file

    def other_call(self, node, name, function, frame):
        local = frame.functions.get(node.func.id) if isinstance(node.func, ast.Name) else None
        definition = self.model.resolve(node.func, frame.file) if local is None else None
        values = self.arguments(node, frame)
        given = PLAIN.union(*values)
        if local is None and isinstance(node.func, ast.Name) and hasattr(builtins, name) and (definition is None or not definition.file):
            if name in ("open", "exec", "eval", "input"):
                self.note("ran", node)
                return REAL
            given = self.asked_as_a_value(given) if name in READS_AN_OBJECT else given
            if name in READS_AN_OBJECT and any(mark[0] == "of" for mark in given):
                self.note("ran", node)
            if name in READS_AN_OBJECT and any(is_of_the_code(mark) for mark in given):
                return REAL   # __str__, __len__ and the like may be of the project
            return (values[0] if values else PLAIN) if name in FIRST_ONLY else given
        found = [(local, frame.file, frame)] if local is not None else [(info.node, info.file, None) for info in self.model.resolve_call(node, frame.file)]
        if definition is not None and definition.kind == "class" and definition.file:
            self.made += 1
            for stand_in in self.stand_ins:
                stand_in.touched = True
            for mark in given:
                if mark[0] in ("mock", "called") and self.uses_its_arguments(definition):
                    mark[1].used = True
            if self.reads_what_is_replaced(definition):
                self.note("ran", node)
            path = next(iter(self.paths(node.func, frame)), definition.name)
            return frozenset([("of", path), ("of", definition.name)])
        if len(found) == 1 and found[0][0] is not None and base.is_test_path(found[0][1]) and not self.is_under_test(found[0][1], frame) and (found[0][1] == frame.file or not any(mark[0] in ("mock", "called") for mark in given)):   # code of another file that gets the mock may be what is tested
            return self.inside(node, *found[0], values)
        if definition is not None and definition.external and not definition.file:
            if COMPUTES.search(definition.name) and not any(mark[0] in ("real", "of") for mark in given):
                return given
            if not RUNS_MORE.search(definition.name) and not any(mark[0] in ("real", "of", "mock") for mark in given):
                return OTHER
        elif definition is None and not function and isinstance(node.func, ast.Attribute) and (name in FILLS or not any(is_of_the_code(mark) or mark[0] == "mock" for mark in given)):
            if name in FILLS:
                self.fill(node.func.value, given, frame)
            return given   # a method of a plain value
        elif function == OTHER and not RUNS_MORE.search(called(node)):
            if not any(mark[0] in ("real", "of", "mock") for mark in given):
                return OTHER
            root = (base.dotted_text(node.func) or "").partition(".")[0]
            if root in frame.names:
                frame.names[root] = REAL   # from here on the object of the library holds something of the project
        if isinstance(node.func, ast.Attribute) and self.is_kept(name, node, given, frame) or self.only_sets_up(node, name, definition, given):
            return REAL
        self.note("ran", node)   # code of the project may run
        return REAL

    @staticmethod
    def only_sets_up(node, name, definition, given):
        """TestClient(app), app.dependency_overrides.clear(): nothing of the project runs before a request."""
        holder = node.func.value if isinstance(node.func, ast.Attribute) else None
        return isinstance(holder, ast.Attribute) and holder.attr in SETTINGS or definition is not None and definition.external and not definition.file and name.endswith("Client") and name[:1].isupper() and not any(mark[0] == "mock" for mark in given)

    def in_constructor(self, definition):
        info = self.model.class_info(definition)
        return [node for item in (info.mro if info is not None else ()) if isinstance(item, ClassInfo) for name in ("__init__", "__post_init__") if name in item.own_methods for node in ast.walk(item.own_methods[name].node)]

    def uses_its_arguments(self, definition):
        """The constructor does more with its arguments than to keep them."""
        return any(isinstance(node, ast.Call) and called(node) not in ("super", "") and not called(node).startswith("super.") for node in self.in_constructor(definition))

    def is_under_test(self, file, frame):
        """app/tasks/test_key_tasks.py: a name inside the module is replaced and another function of it is called, so it is the code that is tested, whatever its name."""
        module = self.model.module_of(file) if file != frame.file and file != self.file else None
        return bool(module) and any(path.startswith(module + ".") for path in self.replaced)

    def reads_what_is_replaced(self, definition):
        """The constructor wraps or calls the replaced method itself."""
        names = {base.last_part(path) for path in self.replaced if not path.startswith("@")}
        return bool(names) and any(isinstance(node, ast.Attribute) and node.attr in names and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls") for node in self.in_constructor(definition))

    def inside(self, call, node, file, outer, values):
        """Follows a helper of the tests."""
        if not known_decorators(self.model, file, node):
            self.note("ran", call)
            return REAL
        if self.depth > 6 or any(isinstance(item, ast.Starred) for item in call.args) or any(keyword.arg is None for keyword in call.keywords):
            raise NotKnown
        inner = Frame(file, node, outer.names if outer is not None else None)
        names = [item.arg for item in node.args.args]
        if names[:1] in (["self"], ["cls"]):
            names = names[1:]
        inner.names.update((item.arg, PLAIN) for item in (*node.args.args, *node.args.kwonlyargs, *filter(None, (node.args.vararg, node.args.kwarg))) if item.arg not in ("self", "cls"))
        inner.names.update(zip(names, values))
        inner.names.update((keyword.arg, value) for keyword, value in zip(call.keywords, values[len(call.args):]))
        at, self.at = self.at, self.at or call.lineno
        try:
            return self.of_a_helper(call, node, inner, values) if outer is None else self.followed(node, inner)
        finally:
            self.at = at

    def followed(self, node, inner):
        self.statements(node.body, inner)
        return inner.result

    def of_a_helper(self, call, node, inner, values):
        """As long as there is no mock, a helper with the same arguments does the same in every test."""
        if not self.is_untouched() or any(isinstance(value, Parts) for value in values):
            return self.followed(node, inner)
        key = inner.file, node.lineno, node.name, tuple(values), len(call.args), tuple(keyword.arg for keyword in call.keywords), self.in_test
        known = self.remembered.helpers.get(key)
        if known is not None and self.depth <= known[0] and self.steps + known[1] <= 3000 and self.agrees(known[4]):
            _depth, steps, made, kinds, names, result = known
            self.know(names)
            self.steps, self.made = self.steps + steps, self.made + made
            self.facts.extend((kind, self.at, None) for kind in kinds)
            return result
        steps, made, facts, of_self, given_up = self.steps, self.made, len(self.facts), self.of_self, self.given_up
        asked, self.asked = self.asked, set()
        try:
            result = self.followed(node, inner)
        finally:
            names, self.asked = self.asked, self.asked | asked
        new = self.facts[facts:]
        if self.is_untouched() and of_self == self.of_self and given_up == self.given_up and not names & self.worked_out and all(line == self.at and stand_in is None for _kind, line, stand_in in new):
            self.remembered.helpers[key] = self.depth, self.steps - steps, self.made - made, [kind for kind, _line, _stand_in in new], {name: self.globals[name] for name in names}, result
        return result

    def arguments(self, node, frame):
        return [self.value(item, frame) for item in (*node.args, *(keyword.value for keyword in node.keywords))]

    def asserting(self, node, name, frame):
        if name == "fail":
            self.note("real", node)
            return PLAIN
        if name.startswith(("assertRaises", "assertWarns", "assertLogs", "assertNumQueries")):
            self.note("real", node)
            return PLAIN
        definition = self.model.resolve(node.func, frame.file)
        if definition is not None and definition.file or isinstance(node.func, ast.Name) and node.func.id in frame.functions or self.model.resolve_call(node, frame.file):
            return self.other_call(node, name, REAL, frame)
        values = self.arguments(node, frame)
        self.check(node, values[0] if name in FIRST_ONLY and values else PLAIN.union(*values))
        return PLAIN

    # ---- stand-ins

    @staticmethod
    def is_patch(node):
        text = called(node)
        return re.search(r"(?:^|\.)patch(?:\.object|\.multiple)?$", text) is not None and not re.search(r"client|requests|session|api", text, re.IGNORECASE)

    @staticmethod
    def starts_at_once(node):
        return re.match(r"(?:self\.)?(?:\w+_)?mocker\.", called(node)) is not None

    def patcher(self, node, frame):
        """The number of the patch: [(paths, the stand-in)], not in force yet."""
        kind, entries = base.last_part(called(node)), []
        if kind == "multiple":
            place = node.args[0] if node.args else next((keyword.value for keyword in node.keywords if keyword.arg == "target"), None)
            if place is None:
                raise NotKnown
            owner = self.target(place, frame)
            for keyword in node.keywords:
                if keyword.arg == "target" and not node.args:
                    continue
                if keyword.arg is None:
                    raise NotKnown
                paths = [path + "." + keyword.arg for path in owner]
                stand_in = self.new_stand_in("MagicMock", [], frame) if ast.unparse(keyword.value).endswith("DEFAULT") else self.from_value(keyword.value, frame)
                entries.append((paths, self.name_it(stand_in, ast.unparse(place) + "." + keyword.arg, paths)))
        else:
            count = 2 if kind == "object" else 1
            paths = []
            if kind == "object" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                paths = ["{}.{}".format(path, node.args[1].value) for path in self.target(node.args[0], frame)]
            elif kind != "object" and node.args:
                paths = self.target(node.args[0], frame)
            text = ast.unparse(node.args[0]).strip("'\"") + (".{}".format(node.args[1].value) if kind == "object" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else "") if node.args else "patch"
            given = node.args[count] if len(node.args) > count else next((keyword.value for keyword in node.keywords if keyword.arg == "new"), None)
            made = next((keyword.value for keyword in node.keywords if keyword.arg == "new_callable"), None)
            if given is not None:
                stand_in = self.from_value(given, frame)
            elif made is not None and base.last_part(base.dotted_text(made) or "") not in MOCKS:
                raise NotKnown
            else:
                stand_in = self.new_stand_in(base.last_part(base.dotted_text(made)) if made is not None else "MagicMock", [keyword for keyword in node.keywords if keyword.arg not in ("new_callable", "autospec", "spec", "spec_set", "create")], frame)
            entries.append((paths, self.name_it(stand_in, text, paths)))
        self.patchers.append(entries)
        return len(self.patchers) - 1

    def target(self, node, frame):
        """The full names of what a patch is given: a text, or the module, class or object itself."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return [node.value]
        if isinstance(node, (ast.JoinedStr, ast.BinOp)):
            text = re.fullmatch(r"f?['\"]\{__name__\}([\w.]+)['\"]|__name__ \+ ['\"]([\w.]+)['\"]", ast.unparse(node))
            return [self.own_path((text[1] or text[2])[1:], frame)] if text else []
        paths = self.paths(node, frame)
        return paths[:1] if isinstance(node, ast.Name) and paths and not paths[0].startswith("@") else paths

    def name_it(self, stand_in, name, paths):
        if stand_in is not None:
            stand_in.name = name
            stand_in.of_the_project = any(self.is_of_the_project(path) for path in paths)
        return stand_in

    def is_of_the_project(self, path):
        return path.startswith("@") or self.remembered.is_of_the_project(path)

    def start(self, number):
        found = PLAIN
        for paths, stand_in in self.patchers[number]:
            for path in paths:
                self.replaced.pop(path, None)
                if stand_in is not None:
                    self.replaced[path] = stand_in
            found |= self.mock(stand_in) if stand_in is not None else PLAIN
        return found

    def stop(self, number):
        for paths, _stand_in in self.patchers[number]:
            for path in paths:
                self.replaced.pop(path, None)
        return PLAIN

    def set_attribute(self, node, frame):
        """monkeypatch.setattr(owner, "name", value), monkeypatch.setattr("module.name", value)"""
        if len(node.args) == 3 and isinstance(node.args[1], ast.Constant):
            paths = ["{}.{}".format(path, node.args[1].value) for path in self.target(node.args[0], frame)]
            name = "{}.{}".format(ast.unparse(node.args[0]), node.args[1].value)
        elif len(node.args) == 2 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            paths, name = [node.args[0].value], node.args[0].value
        else:
            raise NotKnown
        stand_in = self.name_it(self.from_value(node.args[-1], frame), name, paths)
        self.patchers.append([(paths, stand_in)])
        self.start(len(self.patchers) - 1)
        return PLAIN

    def from_value(self, node, frame):
        """The stand-in a given replacement is; None when it is data or something of the project."""
        if isinstance(node, ast.Lambda) or isinstance(node, ast.Name) and self.function_of_the_test(node, frame) is not None:
            function = node if isinstance(node, ast.Lambda) else self.function_of_the_test(node, frame)
            inside = list(ast.walk(function))
            stand_in = self.add(StandIn("a function", around=self.around))
            stand_in.told.add("")
            if any(isinstance(item, (ast.Raise, ast.Yield, ast.Nonlocal, ast.Global)) or isinstance(item, ast.Call) and not isinstance(item.func, ast.Name) for item in inside):
                stand_in.runs = True   # it does more than to give a value back
                return stand_in
            if isinstance(node, ast.Lambda):
                value = self.value(node, frame)
            else:
                inner = Frame(frame.file, function, {**frame.names, **{item.arg: PLAIN for item in ast.walk(function.args) if isinstance(item, ast.arg)}})
                inner.functions, inner.imports = frame.functions, frame.imports
                at, self.at = self.at, self.at or (None if self.line_of(function, frame) else node.lineno)   # a function outside of the test: the place stands where it is given
                try:
                    self.statements(function.body, inner)
                finally:
                    self.at = at
                value = inner.result
            self.give(stand_in, value)
            return stand_in
        value = self.value(node, frame)
        marks = [mark for mark in in_order(value) if mark[0] == "mock"]
        if marks:
            return marks[0][1]
        return None

    def function_of_the_test(self, node, frame):
        if node.id in frame.functions:
            return frame.functions[node.id]
        tree = self.model.tree(frame.file) if node.id not in frame.names else None
        return next((item for item in (tree.body if tree is not None else ()) if isinstance(item, base.FUNCTION_NODES) and item.name == node.id), None)

    def add(self, stand_in):
        self.stand_ins.append(stand_in)
        return stand_in

    def new_stand_in(self, kind, keywords, frame, rest=()):
        stand_in = self.add(StandIn(kind, around=self.around))
        stand_in.is_property = kind == "PropertyMock"
        if rest:
            self.side_effect(stand_in, rest[0], frame)
        self.keywords(stand_in, keywords, frame)
        return stand_in

    def keywords(self, stand_in, keywords, frame):
        for keyword in keywords:
            if keyword.arg not in ("spec", "spec_set", "name", "autospec"):
                stand_in.told.add("" if keyword.arg is None or "return" in keyword.arg or keyword.arg == "side_effect" else "." + keyword.arg)
            if keyword.arg == "wraps":
                stand_in.runs = True
            if keyword.arg == "side_effect":
                self.side_effect(stand_in, keyword.value, frame)
            elif keyword.arg is None and "side_effect" in ast.unparse(keyword.value):   # Mock(**{"get.side_effect": TimeoutError})
                if not isinstance(keyword.value, ast.Dict):
                    stand_in.runs = True
                    continue
                for key, value in zip(keyword.value.keys, keyword.value.values):
                    if isinstance(key, ast.Constant) and str(key.value).endswith("side_effect"):
                        self.side_effect(stand_in, value, frame)
                    elif key is None:
                        stand_in.runs = True
                    else:
                        self.give(stand_in, self.value(value, frame))
            elif keyword.arg not in ("spec", "spec_set", "name", "autospec"):
                self.give(stand_in, self.value(keyword.value, frame))

    def side_effect(self, stand_in, node, frame):
        """An error, or a list of answers. A function may run anything."""
        node = frame.written.get(node.id) or node if isinstance(node, ast.Name) else node
        for item in node.elts if isinstance(node, (ast.List, ast.Tuple)) else [node]:
            error = self.error_of(item, frame)
            if error is not None:
                stand_in.raises = True
                stand_in.gives.update(error)
            elif isinstance(item, ast.Lambda) or not isinstance(item, ast.Constant) and self.is_function(item, frame):
                known = len(self.stand_ins)
                function = self.from_value(item, frame) if isinstance(item, (ast.Lambda, ast.Name)) else None
                del self.stand_ins[known:]
                if function is None or function.runs or function.name != "a function":
                    stand_in.runs = True
                else:   # a function of the test that only gives a value back
                    stand_in.gives.update(function.gives)
                    stand_in.gives_real = stand_in.gives_real or function.gives_real
            else:
                self.give(stand_in, self.value(item, frame))

    def error_of(self, node, frame):
        """The classes of the project an error is of, an empty set for one of a library; None: this is no error."""
        node = node.func if isinstance(node, ast.Call) else node
        name = base.dotted_text(node) or ""
        path = frame.imports.get(name)
        definition = self.model.lookup(path) if path else self.model.resolve(node, frame.file) if name else None
        info = self.model.class_info(definition) if definition is not None and definition.file else None
        if info is not None:
            return {definition.name} if any(IS_ERROR.search(item.name) for item in info.mro) else None
        return set() if IS_ERROR.search(name) or definition is not None and definition.external and definition.kind != "function" and base.last_part(name)[:1].isupper() and not base.last_part(name).isupper() else None

    def is_function(self, node, frame):
        return isinstance(node, (ast.Name, ast.Attribute)) and (("real",) in self.value(node, frame) or isinstance(node, ast.Name) and self.function_of_the_test(node, frame) is not None)
