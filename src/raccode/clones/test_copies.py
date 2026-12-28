"""Tests that repeat a test the project already has: the same calls and the same asserts with the same values.

Each test function, test helper and fixture gets a normal form: names of local variables are numbered, a value that has a
name only to be used once stands where it is used, the asserts are kept apart from the calls. Two of one form do the same
work when the names they take from outside (imports, helpers, fixtures, self) stand for the same things. Tests that differ
in a value are not told: nearly always they check two rules, and their names say which.
"""
import ast
import collections
import copy
import functools
import posixpath
import re
import warnings

from raccode.clones.own_folder import added_to_the_path, places_in
from raccode.clones.test_classes import LIBRARIES, LIBRARY_BASES, TEST_CLASS_FRAME, run_on_one_class
from raccode.source import parse_source

HOLE = "\0"   # a value in the form
LEAST_HELPER_NODES = 30   # a smaller helper is not worth a place of its own ...
LEAST_HELPER_LINES = 4   # ... nor one of three lines under its head and its docstring


class Unit:
    """A test, a helper or a fixture of a test file."""

    def __init__(self, module, node, owner):
        self.module, self.node, self.owner = module, node, owner
        self.file, self.line, self.end_line, self.name = module.path, node.lineno, node.end_lineno, node.name
        self.first_line = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])
        self.is_fixture = is_fixture(node)
        self.is_test = not self.is_fixture and bool(re.match(r"test", node.name))

    @functools.cached_property
    def form(self):
        return Form(self.node)

    @functools.cached_property
    def key(self):
        form = self.form
        return (self.is_test and form.frame, self.is_fixture, form.key, form.work_values, frozenset(form.checks),
                tuple(parameters_of(self.node)) if form.rows else ())

    @functools.cached_property
    def words(self):
        """The words of its text: a cheap look before the form is made."""
        return set(re.findall(r"\w+", "\n".join(self.module.lines[self.first_line - 1:self.end_line])))

    @property
    def full_name(self):
        return "{}.{}".format(self.owner.name, self.name) if self.owner else self.name


def is_parametrize(decorator):
    """@pytest.mark.parametrize(...)"""
    return isinstance(decorator, ast.Call) and ast.unparse(decorator.func).endswith("mark.parametrize")


def is_check(statement):
    """assert ..., self.assertEqual(...), mock.assert_called_once()"""
    if isinstance(statement, ast.Expr) and isinstance(statement.value, (ast.Call, ast.Await)):
        call = statement.value.value if isinstance(statement.value, ast.Await) else statement.value
        return isinstance(call, ast.Call) and (getattr(call.func, "attr", None) or getattr(call.func, "id", None) or "").startswith("assert")
    return isinstance(statement, ast.Assert)


class PutIn(ast.NodeTransformer):
    """The value in place of its name."""

    def __init__(self, name, value):
        self.name, self.value = name, value

    def visit_Name(self, node):
        return self.value if node.id == self.name else node


def without_names_used_once(node):
    """The statements of a function without its docstring; a value that has a name only to be used once stands where it is used."""
    body = node.body
    if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body = body[1:]
    names = collections.Counter(name.id for statement in body for name in ast.walk(statement) if isinstance(name, ast.Name))
    if not any(count == 2 for count in names.values()):
        return body
    body = list(body)
    for position in range(len(body) - 2, -1, -1):
        statement = body[position]
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name) \
                and names[statement.targets[0].id] == 2 and isinstance(body[position + 1], (ast.Assign, ast.Expr, ast.Assert, ast.Return)):
            name, following = statement.targets[0].id, body[position + 1]
            uses = [use for use in ast.walk(following) if isinstance(use, ast.Name) and use.id == name and isinstance(use.ctx, ast.Load)]
            if len(uses) == 1 and not any(isinstance(part, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
                                          for part in ast.walk(following)):
                body[position:position + 2] = [PutIn(name, statement.value).visit(copy.deepcopy(following))]
    return body


def given_name(node):
    """client of @pytest.fixture(name="client") def client_fixture(): the name tests ask for."""
    names = [word.value.value for decorator in node.decorator_list if isinstance(decorator, ast.Call) for word in decorator.keywords
             if word.arg == "name" and isinstance(word.value, ast.Constant)]
    return names[0] if names else node.name


def is_fixture(node):
    """@pytest.fixture, @pytest_asyncio.fixture(...); usefixtures is a mark of a test."""
    return any(re.match(r"(\w+\.)*fixture\b", ast.unparse(decorator)) for decorator in node.decorator_list)


def parametrized(node):
    """Names of the arguments that parametrize fills."""
    names = set()
    for decorator in node.decorator_list:
        if is_parametrize(decorator) and decorator.args:
            first = decorator.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                names.update(re.findall(r"\w+", first.value))
            elif isinstance(first, (ast.Tuple, ast.List)):
                names.update(item.value for item in first.elts if isinstance(item, ast.Constant))
    return names


class Form:
    """The normal form of a function: key, the values in its holes, the names it takes from outside."""

    def __init__(self, node):
        self.values, self.members, self.words, self.nodes, self.asserts = [], set(), set(), 0, 0
        self.rows = parametrized(node)
        arguments = node.args
        self.fixtures = {argument.arg for argument in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)} - self.rows
        stored, given = set(), set()
        for part in ast.walk(node):
            if isinstance(part, ast.Name):
                if isinstance(part.ctx, ast.Store):
                    stored.add(part.id)
            elif isinstance(part, ast.arg):
                given.add(part.arg)
            elif isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)) and part is not node and part.name:
                stored.add(part.name)
        stored |= given - self.fixtures - self.rows
        self.local, self.numbers, self.outside = stored, {}, set()
        self.frame, self.nodes = self.frame_of_call(node), 0   # how it is called
        decorators = [self.of(decorator) for decorator in node.decorator_list if not is_parametrize(decorator)]
        steps, checks = [], []
        for statement in without_names_used_once(node):
            if is_check(statement):
                checks.append((len(steps), statement))
            else:
                steps.append(self.of(statement))
        self.key = repr((type(node).__name__, tuple(sorted(self.fixtures)), tuple(decorators), tuple(steps)))
        self.work_values, self.checks, numbers = tuple(map(repr, self.values)), set(), self.numbers
        for position, statement in checks:   # each check by itself: their order and number are no part of the work
            self.numbers, start = dict(numbers), len(self.values)
            form = self.of(statement)
            self.checks.add((position, repr(form), tuple(map(repr, self.values[start:]))))

    def frame_of_call(self, node):
        """The parameters. pytest gives a test and a fixture theirs by name, a helper is called: there the order counts too."""
        arguments, defaults = node.args, node.args.defaults
        positional = [argument.arg for argument in (*arguments.posonlyargs, *arguments.args)]
        given = dict(zip(positional[len(positional) - len(defaults):], defaults))
        given.update((argument.arg, value) for argument, value in zip(arguments.kwonlyargs, arguments.kw_defaults) if value is not None)
        values = tuple((name, ast.unparse(value)) for name, value in sorted(given.items()))
        if node.name.startswith("test") or is_fixture(node):
            return tuple(sorted(self.fixtures)), values
        return tuple(positional), len(arguments.posonlyargs), tuple(sorted(argument.arg for argument in arguments.kwonlyargs)), \
            bool(arguments.vararg), bool(arguments.kwarg), values

    def of(self, node):
        if isinstance(node, list):
            return tuple(self.of(item) for item in node)
        if not isinstance(node, ast.AST):
            return node
        self.nodes += 1
        if isinstance(node, ast.Constant):
            self.values.append(node.value)
            return HOLE
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
            self.values.append(ast.unparse(node))
            return HOLE
        if isinstance(node, ast.Name):
            if node.id in self.rows:
                self.values.append(Row(node.id))
                return HOLE
            if node.id in self.local:
                return "local", self.numbers.setdefault(node.id, len(self.numbers))
            if node.id not in self.fixtures:
                self.outside.add(node.id)
            return "name", node.id
        if isinstance(node, ast.arg):
            return "argument", self.numbers.setdefault(node.arg, len(self.numbers)) if node.arg in self.local else node.arg
        if isinstance(node, ast.Assert):
            self.asserts += 1
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            self.asserts += bool(re.match(r"assert|raises$|warns$|fail$", name))
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
            self.members.add(node.attr)
        if isinstance(node, ast.Attribute) and not node.attr.startswith("__"):
            self.words.add(node.attr)
        fields = []
        for name, value in ast.iter_fields(node):
            if name in ("ctx", "type_comment", "kind"):
                continue
            if name == "name" and value in self.local:
                value = self.numbers.setdefault(value, len(self.numbers))
            fields.append((name, self.of(value)))
        return (type(node).__name__, *fields)


class Row(str):
    """An argument parametrize fills: any value fits."""


class Module:
    """A test file: its functions, imports and own names."""

    def __init__(self, path, text):
        self.path, self.tree, self.lines = path, parse_source(text), text.split("\n")
        self.own, self.units = {}, []
        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.own[node.name] = node
                self.units.append(Unit(self, node, None))
            elif isinstance(node, ast.ClassDef):
                self.own[node.name] = node
                self.units.extend(Unit(self, item, node) for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    for name in ast.walk(target):
                        if isinstance(name, ast.Name):
                            self.own[name.id] = node
        self.has_tests = any(unit.is_test or unit.is_fixture for unit in self.units)
        self.called_at_load = {node.id for part in self.tree.body if not isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                               for node in ast.walk(part) if isinstance(node, ast.Name)}

    @functools.cached_property
    def folders_of_imports(self):
        return added_to_the_path(self.tree, self.path, self.own)

    @functools.cached_property
    def unnamed_fixtures(self):
        """Fixtures of the file that nothing in it asks for by name -> they run by themselves (else a fixture of a package may ask for them)."""
        named = {argument.arg for node in ast.walk(self.tree) if isinstance(node, ast.arguments) for argument in (*node.posonlyargs, *node.args, *node.kwonlyargs)}
        named |= {node.value for mark in ast.walk(self.tree) if not (isinstance(mark, ast.keyword) and mark.arg == "name") for node in ast.iter_child_nodes(mark)
                  if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        return {name: any("autouse=True" in ast.unparse(decorator) for decorator in node.decorator_list) for name, node in self.own.items()
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and is_fixture(node) and given_name(node) not in named}

    @functools.cached_property
    def imports(self):
        """Name -> what it is imported from, imports inside functions too."""
        imports = {}
        package = self.path[:-3].split("/")
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for name in node.names:
                    imports[name.asname or name.name.split(".")[0]] = name.name if name.asname else name.name.split(".")[0]
            elif isinstance(node, ast.ImportFrom):
                start = ".".join(package[:len(package) - node.level]) if node.level else ""
                for name in node.names:
                    imports[name.asname or name.name] = ".".join(part for part in (start, node.module, name.name) if part)
        return imports


def module_of(path, text):
    """The Module of a text; None for no text and one this Python cannot read."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")   # an old escape in a string of the project
            return None if text is None else Module(path, text)
    except (SyntaxError, ValueError, RecursionError):
        return None


FIXTURES_OF_PYTEST = {"cache", "capfd", "capfdbinary", "caplog", "capsys", "capsysbinary", "capteesys", "doctest_namespace", "monkeypatch", "pytestconfig", "pytester", "record_property",
                      "record_testsuite_property", "record_xml_attribute", "recwarn", "request", "subtests", "testdir", "tmp_path", "tmp_path_factory", "tmpdir", "tmpdir_factory"}
PLAIN_FIXTURES = FIXTURES_OF_PYTEST | {"mocker", "faker", "freezer", "benchmark", "requests_mock", "httpx_mock", "live_server", "async_client", "async_rf", "db", "transactional_db", "client", "admin_client", "admin_user", "rf", "settings",
                                       "mailoutbox", "django_user_model", "django_assert_num_queries", "django_capture_on_commit_callbacks"}   # they ask for no fixture of a project but django_...


class Project:
    """The test files of a project: what a name of one of them stands for."""

    def __init__(self, read, root_of, beside=lambda path: set(), data_in=lambda folder: None):
        """read(path): the text of a file of the project, None when there is none. root_of(path): the folder of its program.
        beside(path): the names of the Python files in the folder of a file. data_in(folder): what the files of a folder of data hold, None: it is no such folder."""
        self.beside, self.data_in = beside, functools.lru_cache(maxsize=None)(data_in)
        self.read, self.root_of, self.modules, self.room, self.left_out = read, root_of, {}, MAXIMUM_TEXT, []

    def module(self, path):
        """The Module of a file; None for a missing one and one that cannot be read."""
        if path not in self.modules:
            text = self.read(path)
            if text and len(text) > self.room:
                self.left_out.append(path)
                text = None
            self.room -= len(text or "")
            self.modules[path] = module_of(path, text)
        return self.modules[path]

    def found(self, module, name):
        """(module, node) of the definition, or (None, dotted name) of what is imported or built in."""
        if name in module.own:
            return module, module.own[name]
        if name in module.imports:
            return None, module.imports[name]
        folder = module.path
        while folder:   # a fixture: the nearest conftest that has it
            folder = folder.rpartition("/")[0]
            conftest = self.module(folder + "/conftest.py" if folder else "conftest.py")
            if conftest is not None and name in conftest.own:
                return conftest, conftest.own[name]
        return None, name

    def is_same_name(self, own, other, name, seen, tests):
        """The name stands for the same thing in both modules: one import, or definitions that are equal to the last name.
        tests: the two modules of the tests; pytest looks for the fixtures a fixture asks for from there."""
        (own_module, here), (other_module, there) = self.found(own, name), self.found(other, name)
        if own_module is None or other_module is None:
            return own_module is other_module and here == there and not self.is_beside_each(own, other, here)
        if (id(here), id(there)) in seen:
            return True
        seen.add((id(here), id(there)))
        compared = self.names_of_one_place(own_module, other_module, here, there) if type(here) is type(there) else None
        if compared is None:
            return False
        fixtures = set()
        if isinstance(here, (ast.FunctionDef, ast.AsyncFunctionDef)):
            form, twin = Form(here), Form(there)
            if (form.key, form.frame, form.work_values, form.checks, parameters_of(here)) != (twin.key, twin.frame, twin.work_values, twin.checks, parameters_of(there)):
                return False
            names = form.outside
            fixtures = form.fixtures if is_fixture(here) else set()
        else:
            if ast.dump(here) != ast.dump(there):
                return False
            names = names_in([here])
        return (here is there or all(self.is_same_name(own_module, other_module, further, seen, tests) for further in names - {name} - compared)) \
            and all(self.is_same_name(*tests, further, seen, tests) for further in fixtures - {name})

    def is_beside_each(self, own, other, dotted):
        """import scope after sys.path.insert(0, the scripts beside the test): each file has a scope.py of its own."""
        name = dotted.partition(".")[0]
        homes = [next((folder for folder in module.folders_of_imports if any(
            self.read(posixpath.join(folder, file)) is not None for file in (name + ".py", name + "/__init__.py"))), None) for module in (own, other)]
        return None not in homes and homes[0] != homes[1]

    def names_of_one_place(self, own, other, here, there):
        """None: by way of __file__ they find two folders, or two files that are not equal. Else the names that say where: HERE of
        HERE.parent / "data" may be another folder, the data is the same."""
        (places, names), (twins, _names) = places_in(here, own.path, own.own), places_in(there, other.path, other.own)
        if set(places) == set(twins):
            return names
        found = [{self.what_is_at(place, module.path) for place in each} for each, module in ((places, own), (twins, other))]
        return names if found[0] == found[1] else None

    def what_is_at(self, place, path):
        """The text of a file, the files of a folder of data; the place itself when nothing is there, and for a folder above the test."""
        text = self.read(place)
        held = self.data_in(place) if text is None and place and not path.startswith(place + "/") else text
        return (place, None) if held is None else (None, held)

    def asks_a_package(self, module, names, plain):
        """One of the fixtures, or of those they ask for, is made by a package and not one of the plain ones: it may look for a
        fixture or a file of this test."""
        seen, pending = {"self", "cls"}, list(names)
        while pending:
            name = pending.pop()
            if name in seen or name in plain:
                continue
            seen.add(name)
            node = self.found(module, name)[1]
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return True
            pending.extend(Form(node).fixtures)
        return False

    def run_on_the_same(self, own, other):
        """Nothing the tests do not name differs: a fixture that no test of its file asks for (pytest itself does, or a fixture of a
        package this test asks for), and the sample beside the test, when each test has a folder of its own."""
        here, there = own.module, other.module
        if here is there:
            return True
        tests = (here, there)
        unnamed = {name for module in tests for name, runs in module.unnamed_fixtures.items() if runs or name.startswith("django_")}   # those pytest-django asks for
        if any(not runs for module in tests for runs in module.unnamed_fixtures.values()) and self.asks_a_package(here, own.form.fixtures, PLAIN_FIXTURES):
            unnamed = {*here.unnamed_fixtures, *there.unnamed_fixtures}
        if not all(self.is_same_name(*tests, name, set(), tests) for name in sorted(unnamed)):
            return False
        (folder, _, name), (twin, _, twin_name) = here.path.rpartition("/"), there.path.rpartition("/")
        if name != twin_name or not all(re.match(r"tests?_|.*_tests?$", one.rpartition("/")[2].lower()) for one in (folder, twin)):
            return True
        if "__file__" not in own.words and not self.asks_a_package(here, own.form.fixtures, PLAIN_FIXTURES - {"request"}):
            return True   # nothing looks for a file beside the test
        samples = self.beside(here.path) & self.beside(there.path) - {name, "conftest.py", "__init__.py"}
        return all(self.read(folder + "/" + sample) == self.read(twin + "/" + sample) for sample in sorted(samples)
                   if not TEST_FILE.match(sample) and not self.is_imported_in(folder, sample[:-3]))

    def is_imported_in(self, folder, name):
        """A file of the folder imports it: helpers, not the sample a test runs on."""
        written = re.compile(r"(?m)^\s*(?:from|import)\b(?:[^\n(]*\([^)]*|.*)\b{}\b".format(re.escape(name)))
        return any(written.search(self.read(folder + "/" + file) or "") for file in self.beside(folder + "/" + name + ".py"))

    def stand_for_the_same(self, own, other):
        """The names both functions take from outside mean the same thing there."""
        if own.module is not other.module:
            if self.root_of(own.file) != self.root_of(other.file):
                return False   # two programs: their imports load other code
            names = own.form.outside | {argument.arg for argument in own.node.args.args} - {"self", "cls"} - own.form.rows
            names |= names_in(decorator for decorator in own.node.decorator_list if is_parametrize(decorator)) | {"pytestmark"}
            marks = own.node.decorator_list + (own.owner.decorator_list if own.owner else [])
            names |= {name.value for mark in marks if ast.unparse(mark).startswith("pytest.mark.usefixtures(") for name in mark.args
                      if isinstance(name, ast.Constant)}
            names |= names_in(owner_frame(own.owner, own.form.members)) if own.owner else set()
            tests, seen, compared = (own.module, other.module), set(), self.names_of_one_place(own.module, other.module, own.node, other.node)
            if compared is None or not all(self.is_same_name(*tests, name, seen, tests) for name in sorted(names - compared)):
                return False
        if own.owner is other.owner:
            return True
        if own.owner is None or other.owner is None:
            return not own.form.members and not other.form.members
        if own.is_test and not run_on_one_class(self, own, other):
            return False
        return [ast.dump(part) for part in owner_frame(own.owner, own.form.members)] == [
            ast.dump(part) for part in owner_frame(other.owner, other.form.members)]


def parameters_of(node):
    """The rows of parametrize, as code."""
    return [ast.unparse(decorator) for decorator in node.decorator_list if ast.unparse(decorator).startswith("pytest.mark.parametrize")]


def names_in(nodes):
    return {node.id for part in nodes for node in ast.walk(part) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}


def owner_frame(owner, members):
    """What the tests of a class get from it: bases, decorators, set up, and the members a test uses."""
    return [*owner.bases, *owner.keywords, *owner.decorator_list, *(
        item for item in owner.body if isinstance(item, (ast.Assign, ast.AnnAssign)) or isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            item.name in TEST_CLASS_FRAME or item.name in members or is_fixture(item)))]


# ---- findings ----
SHOWN_OTHERS = 3   # so many further tests a message names
MAXIMUM_TEXT = 12_000_000   # so many characters of test files are parsed: their trees take about a gigabyte
LEAST_JOINED = 3   # so many repeats between the same two places are one finding
SHOWN_JOINED = 6
SHORT_TEST = 3   # so many statements ...
SHORT_LINES = 12   # ... in so many lines, those of parametrize too
SHORT_METHOD = 7   # lines of work: less than the base class that would hold it
SHORT_CUSTOM = 4
LEAST_CUSTOM = 20   # so many files with a definition of the name are the way the project writes its tests


class Finding:
    """A test, or a helper or fixture of tests, that the branch wrote and that repeats what the project has."""

    def __init__(self, own, other, message, fix, more=()):
        self.is_test, self.own, self.other, self.message, self.fix, self.more = own.is_test, own, other, message, fix, more


def place(unit, own):
    return "{} ({}:{})".format(unit.full_name if unit.owner is not own.owner else unit.name, unit.file, unit.line)


def further(own, more):
    names = [place(unit, own) for unit in more]
    return "; also like it: {}{}".format(", ".join(names[:SHOWN_OTHERS]), " and {} more".format(len(names) - SHOWN_OTHERS)
                                         if len(names) > SHOWN_OTHERS else "") if names else ""


def test_finding(own, other, more):
    return Finding(own, other, "{} repeats the test {}: the same calls and asserts with the same values{}.".format(
        own.full_name, place(other, own), further(own, more)), "delete {}; when its name promises another case, make it test that case".format(own.name), more)


BOTH_NEED = "; give it the parameters both need"


def are_called_alike(own, other, more):
    return all(unit.form.frame == own.form.frame for unit in (other, *more))


def helper_finding(own, other, more, is_name_taken=False):
    if own.owner is not None and own.owner is not other.owner and own.form.members:
        fix = "move it to a base class or mixin of both classes and delete the copies"
    elif own.file == other.file:
        fix = "keep one of them and use it in both places"
    elif own.is_fixture:
        fix = "move it to a conftest.py above both files and delete the copies" if not is_name_taken \
            else "move its body to a function of a module of test helpers and call that in both fixtures; the fixtures stay, a conftest.py above has another one of this name"
    else:
        fix = "move it to a module of test helpers and import it in both files"
    is_called_alike = are_called_alike(own, other, more)
    return Finding(own, other, "the test {} {} is the same code as {}{}{}.".format(
        "fixture" if own.is_fixture else "helper", own.full_name, place(other, own), "" if is_called_alike else ", the parameters differ",
        further(own, more)), fix if is_called_alike else fix + BOTH_NEED, more)


def joined(findings, is_allowed):
    """One finding for the tests of one place that repeat the tests of another one: a copied class or file. One for the helpers
    of one file that another file has too: they move together. One a comment allows stays alone: the comment is not for the others."""
    by_place, kept = collections.defaultdict(list), []
    for finding in findings:
        if is_allowed(finding):
            kept.append(finding)
            continue
        places = (id(finding.own.owner), id(finding.other.owner)) if finding.is_test or "base class" in finding.fix else (finding.fix.removesuffix(BOTH_NEED),)
        by_place[finding.is_test, finding.own.file, finding.other.file, places].append(finding)
    for (is_test, *_), group in by_place.items():
        if not is_test and len(group) > 1 and group[0].own.file != group[0].other.file:
            kept.append(joined_helpers(sorted(group, key=lambda finding: finding.own.line)))
            continue
        if not is_test or len(group) < LEAST_JOINED:
            kept.extend(group)
            continue
        group.sort(key=lambda finding: finding.own.line)
        own, names = group[0].own, ["{} = {}:{}".format(finding.own.name, finding.other.name, finding.other.line) for finding in group]
        kept.append(Finding(own, group[0].other, "{} tests{} repeat tests of {}: the same calls and asserts with the same values: {}{}.".format(
            len(group), " of {}".format(own.owner.name) if own.owner else "", group[0].other.file, ", ".join(names[:SHOWN_JOINED]),
            " and {} more".format(len(names) - SHOWN_JOINED) if len(names) > SHOWN_JOINED else ""),
            "delete them; when a name promises another case, make that test check it"))
    return sorted(kept, key=lambda finding: (finding.own.file, finding.own.line))


def joined_helpers(group):
    names = ["{}:{} = {}:{}{}{}".format(finding.own.full_name, finding.own.line, finding.other.full_name, finding.other.line, "".join(
        " = {} ({}:{})".format(unit.full_name, unit.file, unit.line) for unit in finding.more),
        "" if are_called_alike(finding.own, finding.other, finding.more) else " (the parameters differ)") for finding in group]
    fix = max((finding.fix for finding in group), key=len)   # the one that also speaks of the parameters
    return Finding(group[0].own, group[0].other, "{} test helpers and fixtures are the same code as in {}: {}.".format(
        len(group), group[0].other.file, ", ".join(names)), fix.replace("move it ", "move them ").replace("move its body", "move each body").replace("import it ", "import them ").replace("give it ", "give each "))


TEST_FILE = re.compile(r"tests?\.py$|test_.*|.*_tests?\.py$")
ASKS_A_VALUE = ("assertTrue", "assertFalse", "assertEqual", "assertIsNone", "assertIsNotNone")   # a helper of the project does work


def proves_nothing(node):
    """assert True, self.assertTrue(True), pass: a place kept free with a note, not a test."""
    for statement in node.body:
        value = statement.test if isinstance(statement, ast.Assert) else statement.value if isinstance(statement, ast.Expr) else None
        if isinstance(value, ast.Call) and is_check(statement):
            if isinstance(value.func, ast.Attribute) and value.func.attr in ASKS_A_VALUE and value.args and all(isinstance(argument, ast.Constant) for argument in value.args):
                continue
        elif isinstance(value, ast.Constant) or isinstance(statement, ast.Pass):
            continue
        return False
    return True


def statements_of(node):
    """The number of statements of a function, those in blocks too, without its docstring."""
    return sum(isinstance(part, ast.stmt) for part in ast.walk(node)) - 1 - (ast.get_docstring(node, clean=False) is not None)


def is_short_test(unit):
    return statements_of(unit.node) <= SHORT_TEST and unit.end_line - unit.first_line + 1 <= SHORT_LINES


def without_short_ones(findings):
    """A test of a few statements that a test of another folder has too: each folder keeps its own tests, and one short test less
    is not worth a change. So is a short method of two classes that have no base in common. When more tests of the two files or
    more methods of the two classes repeat, or all tests of the file do, it was copied, and that is told."""
    def places(finding):
        return finding.is_test, (finding.own.file, finding.other.file) if finding.is_test else (id(finding.own.owner), id(finding.other.owner))
    together, in_file = collections.Counter(map(places, findings)), collections.Counter(finding.own.file for finding in findings if finding.is_test)

    def is_short(finding):
        own, count = finding.own, together[places(finding)]
        if count >= LEAST_JOINED:
            return False
        if not own.is_test:
            return is_short_method(own, (finding.other, *finding.more))
        return all(own.file.rpartition("/")[0] != unit.file.rpartition("/")[0] for unit in (finding.other, *finding.more)) \
            and is_short_test(own) and is_short_test(finding.other) and not 1 < in_file[own.file] == sum(unit.is_test and is_worth_comparing(unit) for unit in own.module.units)
    return [finding for finding in findings if not is_short(finding)]


def is_worth_comparing(unit):
    """A test that asserts something. A helper or fixture that other files could load from one place; not: a small one,
    what a class runs before each test (it belongs to the class), a fixture nobody names, a helper the file calls while it
    is loaded (it may be what makes the imports work), a script that only lies in a folder of tests."""
    if unit.is_test:
        return unit.form.asserts > 0 and not proves_nothing(unit.node)
    return lines_of_work(unit) >= LEAST_HELPER_LINES and unit.form.nodes >= LEAST_HELPER_NODES and unit.name not in TEST_CLASS_FRAME and unit.module.has_tests \
        and unit.name not in unit.module.called_at_load \
        and not any("autouse=True" in ast.unparse(decorator) for decorator in unit.node.decorator_list)


def are_two_objects(own, other):
    """Two fixtures of one file: a test that needs two users asks for both."""
    return own.is_fixture and own.file == other.file


def named_calls(unit):
    """The functions a test calls and has in its name."""
    called = {node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
              for node in ast.walk(unit.node) if isinstance(node, ast.Call)}
    return {name for name in called if len(name) > 3 and name.lower().strip("_") in unit.name.lower()}


def are_about_two_functions(own, other):
    """test_tmp_file() and test_file_exists() both make a file and ask whether it is there: each is the test of another function."""
    here, there = named_calls(own), named_calls(other)
    return own.is_test and not here <= there and not there <= here


def lines_of_work(unit):
    """Without its head and its docstring."""
    body = unit.node.body
    has_docstring = len(body) > 1 and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
    return unit.end_line - body[1 if has_docstring else 0].lineno + 1


def methods_of_both(owner, other):
    """How many methods two classes have in common word by word, those too small for a finding too."""
    def methods(one):
        """{name: its code without the docstring}"""
        return {node.name: [ast.dump(node.args), *map(ast.dump, node.body[ast.get_docstring(node, clean=False) is not None:])]
                for node in one.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    here, there = methods(owner), methods(other)
    return sum(there.get(name) == code for name, code in here.items())


def is_short_method(own, others):
    """A few lines of two classes: to share them would need a base class for both. A class with more of the same methods was copied."""
    if len(others) > 1 or own.owner is None or others[0].owner in (None, own.owner) or lines_of_work(own) > SHORT_METHOD:
        return False
    uses_object = any(isinstance(node, ast.Name) and node.id in ("self", "cls") for node in ast.walk(own.node))
    return uses_object and methods_of_both(own.owner, others[0].owner) < LEAST_JOINED and not have_a_base(own, others[0])


def is_better_apart(own, others, project, test_files):
    """A helper of a few lines that each file of the project writes for itself."""
    if own.is_test or own.owner is not None or len(others) > 1 or lines_of_work(own) > SHORT_CUSTOM:
        return False
    defined = re.compile(r"(?m)^[ \t]*(?:async )?def {}\(".format(re.escape(own.name)))
    return sum(defined.search(project.read(path) or "") is not None for path in test_files({own.name})) >= LEAST_CUSTOM


def have_a_base(own, other):
    """The classes of both extend one class that is not the TestCase of a library: there is a place for the method."""
    def names(unit):
        found = {(base.partition(".")[0], base.rpartition(".")[2]) for base in map(ast.unparse, unit.owner.bases)}
        return {name for first, name in found if name not in LIBRARY_BASES or unit.module.imports.get(first, "unittest").partition(".")[0] not in LIBRARIES}
    return other.owner is not None and bool(names(own) & names(other))


def has_a_namesake_above(units, project):
    """A conftest.py above one of the files has another fixture of this name: a common one there would change what the tests get."""
    name, files = given_name(units[0].node), {unit.file for unit in units}
    folders = {folder for file in files for folder in folders_above(file)}
    return any(unit.is_fixture and given_name(unit.node) == name for folder in folders
               for path in [folder + "/conftest.py" if folder else "conftest.py"] if path not in files for unit in units_of(project.module(path)))


def folders_above(path):
    """a/b/test_c.py: a/b, a and the root."""
    parts = path.split("/")[:-1]
    return ["/".join(parts[:end]) for end in range(len(parts), -1, -1)]


def is_redefined(own, other):
    """A linter tells it: the second definition hides the first."""
    return own.file == other.file and own.owner is other.owner and own.name == other.name


def units_of(module):
    return module.units if module else []


def is_added(key, words, changed_units, old_modules):
    """The branch has more units of this form than its files had before: a test that was moved or renamed is no new one."""
    before = sum(words <= unit.words and unit.key == key for module in old_modules() for unit in units_of(module))
    return sum(words <= unit.words and unit.key == key for unit in changed_units) > before


def find_test_copies(project, changed, old_texts, test_files, is_allowed=lambda finding: False):
    """[Finding]. changed: test file -> the lines the branch wrote; old_texts(): the files the branch changed or deleted, path ->
    text as they were; test_files(words): the test files that have all these words; is_allowed(finding): a comment turns it off. Two old tests are never told."""
    changed_units = [unit for path in changed for unit in units_of(project.module(path))]
    new = [unit for unit in changed_units if not changed[unit.file].isdisjoint(range(unit.first_line, unit.end_line + 1)) and is_worth_comparing(unit)]
    is_new, by_key, findings, told = {id(unit) for unit in new}, collections.defaultdict(list), [], set()
    old_modules = functools.lru_cache(maxsize=None)(lambda: [module_of(path, text) for path, text in old_texts().items()])
    for unit in new:
        by_key[unit.key].append(unit)
    for key, group in by_key.items():
        words = group[0].form.words | group[0].form.outside
        alike = [unit for path in test_files(words) for unit in units_of(project.module(path))
                 if words <= unit.words and unit.key == key and is_worth_comparing(unit)]
        if len(alike) < 2 or not is_added(key, words, changed_units, old_modules):
            continue
        for own in sorted(group, key=lambda unit: (unit.file, unit.line), reverse=True):
            others = [unit for unit in alike if unit is not own and id(unit) not in told and not is_redefined(own, unit)
                      and not are_two_objects(own, unit) and not are_about_two_functions(own, unit) and project.stand_for_the_same(own, unit)
                      and (not own.is_test or project.run_on_the_same(own, unit))]
            if id(own) in told or not others or is_better_apart(own, others, project, test_files):
                continue
            other = min(others, key=lambda unit: (id(unit) in is_new, unit.file != own.file, unit.file, abs(unit.line - own.line)))
            more = [unit for unit in others if unit is not other]
            findings.append(test_finding(own, other, more) if own.is_test else helper_finding(own, other, more, own.is_fixture and has_a_namesake_above([own, other, *more], project)))
            told.update(id(unit) for unit in (own, *more) if id(unit) in is_new)
    return joined(without_short_ones(findings), is_allowed)
