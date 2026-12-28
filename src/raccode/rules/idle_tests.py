"""idle_tests.py - TEST_PROVES_NOTHING: a test that passes although the code it is named after is broken.

- message-for-value: assertTrue(answer.status_code, 200): the second argument is only the message;
- always-holds: len(...) >= 0, `x is None or x is not None`;
- check-under-condition: every check stands under an `if` on the result, so another result passes;
- prints-verdict: the test prints or returns what it found, which no runner reads;
- answer-not-read: the test sends a request or reads the output, never looks at it and checks nothing;
- empty-test: the test has no code."""
import fnmatch
import functools
import re

from raccode.core import is_silent_rule, is_test_file, read_text
from raccode.model.api import ClassInfo
from raccode.model import base
from raccode.rules.empty_tests import add_places, test_by_test, tests_of
from raccode.syntax import ast, own_nodes

MOCKS = {"Mock", "MagicMock", "AsyncMock", "NonCallableMock", "NonCallableMagicMock", "PropertyMock", "create_autospec"}
# a call with such a name may check something itself: what is not known is taken for a check
MAY_CHECK = re.compile(r"assert|expect|verif|check|valid|should|fail|raise|warn|ensure|compar|match|must|require|equal|same|diff|abort|exit|wait|doctest|testmod|benchmark|snapshot|regression|approv|testing"
                       r"|conform|audit|lint|invariant|prove|exercise|\bok_|\beq_|full_clean|^test_|_test\b|test_?case|scenario|harness", re.IGNORECASE)
# the name or the comments say that the test is about nothing being raised
ONLY_NO_ERROR = re.compile(r"\b(?:no|not|non|dont|doesnt|without|never|nothing|none|cannot|wont)\b|n't\b|smoke|sanity|noop|idempot|graceful|tolera|surviv|silent|ignor|import|compil|succe|handl|can be|\bcan\b|works?\b|\bruns?\b|\bok\b|accept|allow"
                           r"|\bvalid|crash|error|raise|safe|regression|deadlock|coverage|just |make sure|simply|only ", re.IGNORECASE)
ABOUT_MOCKS = re.compile(r"mock|patch|stub|fake|guard|spy", re.IGNORECASE)
OF_THE_MOCK_TOOL = re.compile(r"(?:^|/)(?:testmock|(?:unittest_)?mock)/|(?:^|/)test_?(?:mock|patch|async_?mock)(?:ing)?\.py$", re.IGNORECASE)
STORY = re.compile(r"issue|bug|\d{3}|ticket|malformed|invalid|handling|hang|timeout|comes from", re.IGNORECASE)   # the test repeats a failure of the past
NAMED_LIKE_A_CHECK = re.compile(r"\btesting\.(?=\w*Client\b)|\btest_(?=(?:\w+_)?client\b|request_context\b|cli_runner\b)")   # test_client.get(...) checks nothing
CLIENT = re.compile(r"(?:^|[._])(?:client|requests|browser|api|session)$", re.IGNORECASE)
MAKES_A_CLIENT = re.compile(r"(?:Client|test_client|aiohttp_client)\(")
FAILS_BY_ITSELF = re.compile(r"\bTestApp\b|\bWebTest|\bdjango_app|raise_for_status|event_hooks")   # an answer with an error status ends the test
CLEANS_UP = {"clear", "close", "pop", "stop", "shutdown", "delete", "remove", "print", "aclose", "logout", "reset", "sleep"}
LOOKS = {"text", "json", "read", "decode", "get_data", "get_json", "refresh_from_db", "time", "perf_counter", "monotonic"}   # what a test does with an answer without checking it
LOGGING_WORDS = re.compile(r"(?:self\.)?_?(?:log|logger|logging)\.\w+$", re.IGNORECASE)
CHECKING_FIXTURES = {"httpx_mock", "respx_mock"}   # fail at the end when an answer was not asked for
CHECKING_CONTEXTS = re.compile(r"RequestsMock\(|respx\.mock\b|AssertionError|side_effect\s*=\s*[\w.]*(?:Error|Exception)\b")   # what must not run raises, or the block fails at its end
FACTORIES = {"aiohttp_client", "aiohttp_server", "live_server"}   # fixtures of plugins that are called and check nothing
SAYS_ONLY_NO_ERROR = re.compile(r"\b(?:no|not|non|dont|doesnt|without|never|nothing|none|cannot|wont)\b|n't\b|smoke|sanity|noop|idempot|graceful|tolera|surviv|silent|ignor|works?\b|\bruns?\b|crash|error|raise|regression|deadlock|coverage"
                                r"|\bjust |make sure|simply|\bonly ", re.IGNORECASE)
REQUEST_NAMES = {"get", "post", "put", "patch", "delete", "options", "head", "request"}
RAISING = re.compile(r"raises|warns|deprecated|assert", re.IGNORECASE)
ENVIRONMENT = re.compile(r"\b(?:os|sys|shutil|platform|environ|getenv|settings|connection)\b|exists|is_file|is_dir|which|available|installed|support|has_|feature|version", re.IGNORECASE)
SUCCESS = re.compile(r"status\w*\s*(?:==|in|<)\s*\(?\[?(?:2\d\d|300|400|[\w.]*(?:HTTP_2|OK|CREATED))|\.ok\b|is_success")
RANDOM = re.compile(r"\brandom\b|\brandn?\b|\brandint\b|\bfaker?\b|\bGenerator\b", re.IGNORECASE)
PLATFORM = re.compile(r"\bmac ?os|linux|windows|darwin|platform|root\b|\bCI\b|sqlite|postgres|mysql|depends on|version|available|installed", re.IGNORECASE)
SAYS_CHECK = re.compile(r"assert|check|verif|expect", re.IGNORECASE)
AUTOUSE = re.compile(r"autouse\s*=\s*True")
METHODS_AROUND = ("setUp", "tearDown", "asyncSetUp", "asyncTearDown", "setUpClass", "tearDownClass", "setup_method", "teardown_method", "setup_class", "teardown_class")
# the comment says that the call alone is the test
ONLY_THE_CALL = re.compile(r"(?:(?<!did )(?<!that do )(?<!that does )\bnot|n't|\bnever)\b(?: \w+)? (?:(?:crash|error|fail)\b|(?:raise|throw)\b(?! (?:the|a|an|its)\b(?! \w*(?:error|exception))))"
                           r"|\bwithout (?:\w+ )?(?:crash|raising|exception|errors?\b|throwing|fail)|\bno (?:errors?|exceptions?|crash(?:es)?)\b(?! (?:rows?|lines?|messages?|codes?|records?|of|for|in)\b)"
                           r"|\bsmoke\b|\b(?:just|only) (?:needs?|requires?) (?:that|(?:it|the \w+) to)\b", re.IGNORECASE)
CHECKED_ELSEWHERE = re.compile(r"\balready (?:tested|covered)\b|\b(?:tested|covered|checked|verified) (?:\w+ )?(?:above|below|elsewhere|(?:in|by|with|as part of)\b[^.\n]{0,40}\btests?(?:_|\b))|\btest_\w+(?:\.py)? covers?\b|\b(?:see|same as) test_", re.IGNORECASE)
MADE_BY_A_GENERATOR = re.compile(r"openapi-generator|swagger-codegen|unit test stubs|^\W*(?:this (?:file|code|module) (?:is|was) )?(?:auto(?:matically)?[- ]?)?generated by\b", re.IGNORECASE | re.MULTILINE)
SKIPS = ("skip", "skipTest", "xfail", "SkipTest")
SKIPPED = re.compile(r"(?:^\W*|, )(?:pytest\.)?mark\.skip\b|^(?:unittest\.)?skip\b")   # skipif still runs somewhere
ROWS = re.compile(r"^(?:pytest\.)?mark\.parametrize\(")
OTHER_RUNS = re.compile(r"parametrize|given|skip|xfail|expectedFailure|benchmark|hypothesis")


def check_idle_tests(file_path, changed_lines, findings):
    if file_path.endswith(".py") and is_test_file(file_path):
        add_places([find for find in FINDERS if not is_silent_rule(*("TEST_PROVES_NOTHING/" + form for form in FORMS_OF[find]))], file_path, changed_lines, findings)


# ---- what a test is made of

def called(call):
    return base.dotted_text(call.func) or (call.func.attr if isinstance(call.func, ast.Attribute) else "")


def is_check(node):
    if isinstance(node, ast.Assert):
        return True
    if isinstance(node, ast.Call):
        name = base.last_part(called(node))
        return name.lower().startswith("assert") or name == "fail"
    return isinstance(node, (ast.With, ast.AsyncWith)) and any(
        isinstance(item.context_expr, ast.Call) and RAISING.search(base.last_part(called(item.context_expr))) for item in node.items)


def statements_without_docstring(test):
    return [item for item in test.body if not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant))]


def once_stored(nodes):
    """{name: its value} for the names that get a value once, by a plain assignment."""
    counts, values = {}, {}
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            counts[node.id] = counts.get(node.id, 0) + 1
        elif isinstance(node, base.FUNCTION_NODES):
            counts.update((name, 2) for item in ast.walk(node) if isinstance(item, ast.Nonlocal) for name in item.names)
        elif isinstance(node, ast.Assign):
            values.update((target.id, node.value) for target in node.targets if isinstance(target, ast.Name))
    return {name: value for name, value in values.items() if counts.get(name) == 1}


def without_await(node):
    return node.value if isinstance(node, ast.Await) else node


def said_about(model, file_path, test):
    """The name of the test, its docstring and its comments, in words."""
    every = model.source(file_path).split("\n")
    end = test.end_lineno
    while end < len(every) and re.match(r"\s{%d,}#" % (test.col_offset + 1), every[end]):
        end += 1   # comments after the last statement belong to the test too
    lines = every[test.lineno - 1:end]
    comments = [line.partition("#")[2] for line in lines if "#" in line]
    return " ".join([test.name.replace("_", " "), said_in_words(test), *comments])


def said_in_words(test):
    return " ".join((ast.get_docstring(test) or "").split())


def comments_near(model, file_path, line, first, count=8):
    """The comments of the line and of the few lines before it, not above the line `first`."""
    lines = model.source(file_path).split("\n")[max(line - 1 - count, first - 1):line]
    return " ".join(text.partition("#")[2].strip() for text in lines if "#" in text)


def is_opened(model, file_path):
    """The runner opens test_*.py, *_test.py and what python_files of the project names; any other file only when a test file imports it."""
    if TEST_FILE.search(file_path):
        return True
    patterns, imported = opened_files(model)
    path, name = file_path.removesuffix(".py"), file_path.rpartition("/")[2]
    parts = path.split("/")
    return any(file_path.startswith(folder) and fnmatch.fnmatch(name, pattern) for folder, pattern in patterns) \
        or path in imported or any("/".join(parts[at:]) in imported for at in range(1, len(parts) - 1))


@functools.lru_cache(maxsize=1)
def opened_files(model):
    """([(the folder, a pattern of its python_files)], the modules the files of the tests import, as paths without .py). Read from the text: to parse every test for one file costs too much."""
    patterns, imported, folders = [], set(), {""}
    for file in model.files:
        parts = file.split("/")[:-1]
        folders.update("/".join(parts[:end]) + "/" for end in range(1, len(parts) + 1))
        if base.is_test_path(file):
            imported.update(modules_imported(model.source(file), parts))
    for folder in folders:
        for config in ("pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml"):
            text = read_text(folder + config)
            said = re.search(r"^\s*python_files\s*=\s*(\[[^\]]*\]|.*(?:\n[ \t]+\S.*)*)", text, re.MULTILINE) if "python_files" in text else None
            patterns += [(folder, pattern) for pattern in re.findall(r"[\w*?.\-]+\.py|[\w?\-]*\*[\w*?\-]*", said[1])] if said else []
    return patterns, imported


def modules_imported(text, folder):
    for dots, module, names in re.findall(r"^[ \t]*from[ \t]+(\.*)([\w.]*)[ \t]+import[ \t]+(\([^)]*\)|.*)", text, re.MULTILINE):
        start = [*(folder[:len(folder) - len(dots) + 1] if dots else []), *(part for part in module.split(".") if part)]
        yield "/".join(start)
        yield from ("/".join([*start, name]) for name in re.findall(r"\w+", names))
        if not dots and len(start) == 1:   # beside the file or in a folder above it that is on the path
            yield from ("/".join([*folder[:end], *start]) for end in range(1, len(folder) + 1))
    for names in re.findall(r"^[ \t]*import[ \t]+(.*)", text, re.MULTILINE):
        for name in re.findall(r"[\w.]+", names):
            yield name.replace(".", "/")
            yield from ("/".join([*folder[:end], name]) for end in range(1, len(folder) + 1) if "." not in name)


def tests_opened(model, file_path):
    """The tests of a file the runner opens; is_run says it of each."""
    tree = model.tree(file_path)
    return () if tree is None or is_skipped_file(tree, SKIPPED) or not is_opened(model, file_path) else tests_of(model, file_path)


def is_run(model, file_path, test):
    """As is_run_as_it_is, with the tests that get many rows."""
    owner = model.enclosing_class(test, file_path)
    classes = [item for item in owner.mro if isinstance(item, ClassInfo)] if owner is not None else []
    marks = [*test.decorator_list, *(mark for item in classes for mark in item.node.decorator_list)]
    return not any(SKIPPED.search(ast.unparse(item)) for item in marks) and not any(is_skipped_class(item, SKIPPED) for item in classes) and not says_no_tests(classes) and not always_leaves(test.body)


# ---- does anything of the test check

FIXTURE = "a fixture"


class KnownChecks:
    """Which fixtures, helpers and base classes of the tests check something. Holds answers, no trees."""

    def __init__(self, model):
        self.model, self.fixtures, self.answers, self.always, self.beside = model, {}, {}, {}, (None, [])

    def in_function(self, node, file):
        """A check is reached from this function, or a call that is not known well enough to say no."""
        return self.reaches(self.next_from(node, file))

    def checks(self, call, function, file):
        return self.reaches(self.next_of(call, function, file))

    def next_from(self, node, file):
        """True: the function checks something itself; else what it calls or asks for, (key, function, file) each: helpers of the tests and fixtures."""
        given, found = {item.arg for item in (*node.args.args, *node.args.kwonlyargs)}, []
        for item in ast.walk(node):
            if isinstance(item, ast.Raise) or is_check(item):
                return True
            if isinstance(item, ast.Call):
                more = self.next_of(item, node, file, given)
                if more is True:
                    return True
                found += more
        return True if fixture_name(node) is not None and self.hands_out_a_check(node, file) else found

    def hands_out_a_check(self, node, file):
        """The fixture names a class of the tests whose methods check: a client that fails by itself on an error."""
        for name in {item.id for item in ast.walk(node) if isinstance(item, ast.Name) and item.id[:1].isupper()}:
            definition = self.model.resolve(name, file)
            if definition is not None and definition.kind == "class" and definition.file and base.is_test_path(definition.file) and any(is_check(item) or isinstance(item, ast.Raise) for item in ast.walk(definition.node)):
                return True
        return False

    def next_of(self, call, function, file, given=()):
        text = called(call)
        if MAY_CHECK.search(NAMED_LIKE_A_CHECK.sub("", text)) or any(keyword.arg and keyword.arg != "TESTING" and MAY_CHECK.search(keyword.arg) for keyword in call.keywords):
            return True
        if isinstance(call.func, ast.Name) and call.func.id in given:
            replaces_it = call.func.id == fixture_name(function)   # what the fixture of the same name does further up is not known
            fixture = self.fixture_named(call.func.id, file, file if replaces_it else None)
            return [fixture] if fixture else replaces_it or call.func.id not in FACTORIES or []
        found = self.model.resolve_call(call, file)
        if not found and text.startswith(("self.", "cls.")) and text.count(".") == 1:
            owner = self.model.enclosing_class(function, file)
            return owner is None or bool(owner.unknown_base) and owner.find(base.last_part(text)) is None or []
        return [(info.key, info.node, info.file) for info in found if base.is_test_path(info.file)]

    def reaches(self, first):
        """One of the functions, or one they lead to, checks something. The answer kept for a function is the same whichever test asked first."""
        if first is True:
            return True
        came_from, waiting = {item[0]: None for item in first}, list(first)
        while waiting:
            key, node, file = waiting.pop()
            more = self.answers.get(key)
            if more is None:
                more = self.next_from(node, file)
                if more is not True and key[0] is FIXTURE:
                    names = [item.arg for item in (*node.args.args, *node.args.kwonlyargs)]
                    asked = (self.fixture_named(name, file, file if name == key[2] else None) for name in names)
                    more = not CHECKING_FIXTURES.isdisjoint(names) or [*more, *filter(None, asked)]
            if more is True:
                while key is not None:   # all that led here reach the check too
                    self.answers[key], key = True, came_from[key]
                return True
            for item in more or ():
                if item[0] not in came_from:
                    came_from[item[0]] = key
                    waiting.append(item)
        self.answers.update(dict.fromkeys(came_from, False))
        return False

    def fixture_named(self, name, file, above=None):
        """(key, function, file) of the fixture of the project that has this name here, or None. above: the file whose fixture of the same name
        asks for the one it replaces."""
        places = places_of_fixtures(file)
        for place in places[places.index(above) + 1:] if above in places else places:
            if place not in self.fixtures:
                self.fixtures[place] = {fixture_name(node) for node in self.nodes_of(place)}
            if name in self.fixtures[place]:
                return (FIXTURE, place, name), next(node for node in self.nodes_of(place) if fixture_name(node) == name), place
        return None

    def in_fixture(self, name, file):
        fixture = self.fixture_named(name, file)
        return fixture is not None and self.reaches([fixture])

    def always_used(self, file):
        """A fixture that runs around every test of the file checks something for sure."""
        if file not in self.always:
            self.always[file] = any(self.surely(node, place) for place in places_of_fixtures(file) for node in self.nodes_of(place)
                                    if fixture_name(node) and any(AUTOUSE.search(ast.unparse(item)) for item in node.decorator_list))
        return self.always[file]

    def surely(self, node, file):
        """The function or a helper it calls has a check; a name that only sounds like waiting or preparing is none: it would silence every test around it."""
        return any(is_check(item) or isinstance(item, ast.Call) and (SAYS_CHECK.search(base.last_part(called(item))) or any(
            is_check(part) for info in self.model.resolve_call(item, file) if base.is_test_path(info.file) for part in ast.walk(info.node))) for item in ast.walk(node))

    def nodes_of(self, file):
        tree = self.model.tree(file) if file in self.model.files else None
        for item in tree.body if tree is not None else ():
            yield from (part for part in (item.body if isinstance(item, ast.ClassDef) else [item]) if isinstance(part, base.FUNCTION_NODES))

    def none_in(self, test, file):
        """Nothing the test runs checks anything: its body, its fixtures, the methods that run around it."""
        return not self.in_function(test, file) and not self.around(test, file)

    def checks_when_asked(self, test, file):
        """The request itself runs a check: in a view or a handler, in a client or a transport of the tests, or behind the yield of a fixture.
        Only what this test reaches counts, not what its neighbours use."""
        owner = self.model.enclosing_class(test, file)
        classes = [item for item in owner.mro if isinstance(item, ClassInfo) and base.is_test_path(item.file)] if owner is not None else []
        methods = {}
        for info in reversed(classes):
            methods.update((name, (method.node, info.file)) for name, method in info.own_methods.items())
        if any(name in methods and may_fail(methods[name][0]) for name in METHODS_THAT_RUN_A_TEST):
            return True
        waiting = [(test, file), *(methods[name] for name in (*METHODS_AROUND, *METHODS_THAT_RUN_A_TEST) if name in methods)]
        for info in classes:
            waiting += [(item, info.file) for item in (*info.node.decorator_list, *info.node.body) if not isinstance(item, (*base.FUNCTION_NODES, ast.ClassDef))]
            waiting += [(method.node, info.file) for method in info.own_methods.values() if fixture_name(method.node) and is_autouse(method.node)]
        pool = self.pieces_beside(file)
        waiting += [(node, place) for names, node, place in pool if ALWAYS in names]
        reached, names, handed = {}, set(), set()
        while waiting:
            node, place = waiting.pop()
            if id(node) in reached:
                continue
            if len(reached) > 300:
                return True   # not known
            reached[id(node)] = node
            used, given = names_it_uses(node)
            handed |= given
            if UNKNOWN_FIXTURE in used or any(self.is_checked_in_module(name, place) for name in modules_named(node)):
                return True
            for item in ast.walk(node):   # helpers.must_be_ok
                if isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Load) and not is_of_the_object(item):
                    definition = self.model.resolve(item, place)
                    if definition is not None and definition.file and base.is_test_path(definition.file):
                        handed.add(item.attr)
                        waiting.append((definition.node, definition.file))
            for name in used - names:
                names.add(name)
                if name[1:] in methods:
                    waiting.append(methods[name[1:]])
                beside = [(piece, where) for triggers, piece, where in pool if name in triggers]
                definition = self.model.resolve(name.strip("@"), place) if not beside and name.strip("@").isidentifier() else None
                if definition is not None and definition.file and base.is_test_path(definition.file):
                    beside.append((definition.node, definition.file))
                waiting += beside
        return any(self.checks_a_request(part, handed) for node in reached.values() for part in ast.walk(node) if part is not test)

    def is_checked_in_module(self, name, file):
        """ROOT_URLCONF="tests.urls", MIDDLEWARE=["tests.middleware.Strict"], ROOT_URLCONF=__name__: the framework reads the module of the tests by its name."""
        path = name.replace(".", "/")
        for place in [file] if name == "__name__" else [end for start in (path, path.rpartition("/")[0]) if start for end in (start + ".py", start + "/__init__.py")]:
            if place in self.model.files and base.is_test_path(place):
                tree = self.model.tree(place)
                return any(isinstance(item, (*base.FUNCTION_NODES, ast.ClassDef)) and names_that_lead_to(item, place) and fixture_name(item) is None and may_fail(item) for item in (tree.body if tree is not None else ()))
        return False

    def pieces_beside(self, file):
        """[(names that lead to it, code, its file)] of the file and every conftest.py above it, kept for the last file only."""
        if self.beside[0] != file:
            pieces, places = [], places_of_fixtures(file)
            for place in places:
                tree = self.model.tree(place) if place in self.model.files else None
                for item in tree.body if tree is not None else ():
                    pieces.append((names_that_lead_to(item, place), item, place))
                    if isinstance(item, ast.Assign) and ast.unparse(item.targets[0]) == "pytest_plugins":
                        named = [part.value.replace(".", "/") for part in ast.walk(item.value) if isinstance(part, ast.Constant) and isinstance(part.value, str)]
                        places += [end for start in named for end in (start + ".py", start + "/__init__.py") if end not in places]
            self.beside = file, [piece for piece in pieces if piece[0]]
        return self.beside[1]

    @staticmethod
    def checks_a_request(node, handed):
        if isinstance(node, ast.ClassDef):
            return may_fail(node)
        if not isinstance(node, base.FUNCTION_NODES) or node.name.startswith("test"):
            return False
        ends = [item.lineno for item in ast.walk(node) if isinstance(item, (ast.Yield, ast.YieldFrom))]
        if ends and any(isinstance(item, ast.Raise) and item.lineno > ends[0] for item in ast.walk(node)):
            return True
        if fixture_name(node) is not None:
            return False
        if CALLED_BY_THE_RUNNER.match(node.name):
            return may_fail(node)
        return node.name in handed and may_fail(node) or bool(node.decorator_list) and may_fail(node, raises=False) and not all(KNOWN_MARK.search(ast.unparse(mark)) for mark in node.decorator_list)

    def around(self, test, file):
        """A fixture of the test or a method that runs before or after it checks something."""
        owner = self.model.enclosing_class(test, file)
        classes = [item for item in owner.mro if isinstance(item, ClassInfo)] if owner is not None else []
        tree = self.model.tree(file)
        holders = [*test.decorator_list, *(mark for item in classes for mark in item.node.decorator_list),
                   *(item for body in (tree.body if tree is not None else (), *(item.node.body for item in classes)) for item in body if sets_the_marks(item))]
        named = [item.value for holder in holders for mark in ast.walk(holder) if isinstance(mark, ast.Call) and called(mark).endswith("usefixtures") for item in mark.args if isinstance(item, ast.Constant)]
        return self.always_used(file) or any(name in CHECKING_FIXTURES or self.in_fixture(name, file) for name in [*(item.arg for item in (*test.args.args, *test.args.kwonlyargs)), *named]) or any(
            name in item.own_methods and self.surely(item.own_methods[name].node, item.file) for item in classes for name in METHODS_AROUND)


ALWAYS, UNKNOWN_FIXTURE = "always", "not known"   # runs around every test; a fixture whose name is made up at run time
CALLED_BY_THE_RUNNER = re.compile(r"(?:setup|teardown)_(?:module|function)$|(?:setUp|tearDown)Module$|pytest_")
METHODS_THAT_RUN_A_TEST = ("run", "__call__", "debug", "_callTestMethod", "_pre_setup", "_post_teardown", "_fixture_setup", "_fixture_teardown")
LISTENS = re.compile(r"listen|receiver|connect|signal|hook", re.IGNORECASE)
ONLY_WRAPS = re.compile(r"(?:^|\.)(?:(?:async)?contextmanager|wraps|(?:lru_)?cache|cached_property|property|staticmethod|classmethod|dataclass|total_ordering|overload)\b")
DOTTED_NAME = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")


def is_autouse(node):
    return any(AUTOUSE.search(ast.unparse(item)) for item in node.decorator_list)


def modules_named(node):
    """Dotted names in strings of settings, and __name__ given as the table of addresses."""
    for item in ast.walk(node):
        if isinstance(item, ast.Constant) and isinstance(item.value, str) and len(item.value) < 200 and DOTTED_NAME.fullmatch(item.value):
            yield item.value
        elif isinstance(item, ast.keyword) and "URLCONF" in (item.arg or "") and isinstance(item.value, ast.Name) and item.value.id == "__name__":
            yield "__name__"


def names_that_lead_to(item, file):
    """The names by which a test reaches a statement of the module: its own, for a fixture "@" and its name, and the object it registers something at."""
    if isinstance(item, base.FUNCTION_NODES):
        name = fixture_name(item)
        if name is not None:
            return {"@" + name, *([ALWAYS] if is_autouse(item) else [])}
        if item.name.startswith("test"):
            return set()
        marks = [text for text in map(ast.unparse, item.decorator_list) if not KNOWN_MARK.search(text) and not ONLY_WRAPS.search(text)]
        if CALLED_BY_THE_RUNNER.match(item.name) or any(LISTENS.search(text) for text in marks) or marks and file.endswith("conftest.py"):
            return {item.name, ALWAYS}   # it works from the moment the module is read
        return {item.name, *(part.id for mark in item.decorator_list if not KNOWN_MARK.search(ast.unparse(mark)) for part in ast.walk(mark) if isinstance(part, ast.Name))}
    if isinstance(item, ast.ClassDef):
        return set() if item.name.startswith("Test") or any("Test" in ast.unparse(part) for part in item.bases) else {item.name}
    if isinstance(item, (ast.Import, ast.ImportFrom)):
        return set()
    if isinstance(item, (ast.Assign, ast.AnnAssign)):
        names = {part.id for target in (item.targets if isinstance(item, ast.Assign) else [item.target]) for part in ast.walk(target) if isinstance(part, ast.Name)}
        return {ALWAYS} if "pytestmark" in names else names
    if isinstance(item, ast.Expr) and isinstance(item.value, ast.Call) and (file.endswith("conftest.py") or LISTENS.search(called(item.value))):
        return {ALWAYS}
    return {part.id for part in ast.walk(item) if isinstance(part, ast.Name)}


def is_of_the_object(node):
    return isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")


def names_it_uses(node):
    """(names the code uses, names it hands on without a call): "@web" for a fixture it asks for, ".send" for an attribute of the object."""
    nodes = list(ast.walk(node))
    calls = {id(item.func) for item in nodes if isinstance(item, ast.Call)}
    used, handed = set(), set()
    for item in nodes:
        if isinstance(item, ast.arg):
            used.add("@" + item.arg)
        elif isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load) or isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Load) and is_of_the_object(item):
            used.add(item.id if isinstance(item, ast.Name) else "." + item.attr)
            if id(item) not in calls:
                handed.add(item.id if isinstance(item, ast.Name) else item.attr)
        elif isinstance(item, ast.Call) and base.last_part(called(item)) in ("usefixtures", "getfixturevalue"):
            used.update("@" + part.value if isinstance(part, ast.Constant) and isinstance(part.value, str) else UNKNOWN_FIXTURE for part in item.args)
    return used, handed


def may_fail(node, raises=True):
    """A check, an AssertionError, or with raises any error of its own."""
    return any(is_check(item) or isinstance(item, ast.Name) and item.id == "AssertionError" or raises and isinstance(item, ast.Raise) for item in ast.walk(node))


@functools.lru_cache(maxsize=1)
def known_checks(model):
    return KnownChecks(model)


def places_of_fixtures(file):
    """The file and every conftest.py above it, the nearest first."""
    places, folder = [file], file
    while folder:
        folder = folder.rpartition("/")[0]
        places.append(folder + "/conftest.py" if folder else "conftest.py")
    return list(dict.fromkeys(places))   # a conftest.py is not above itself


def fixture_name(node):
    """The name pytest gives the fixture, None for a plain function."""
    for item in node.decorator_list:
        if base.last_part(base.dotted_text(item.func if isinstance(item, ast.Call) else item) or "") == "fixture":
            named = [keyword.value.value for keyword in getattr(item, "keywords", ()) if keyword.arg == "name" and isinstance(keyword.value, ast.Constant)]
            return named[0] if named else node.name
    return None


def tests_of_running_file(model, file_path):
    return () if is_skipped_file(model.tree(file_path)) else tests_of(model, file_path)


def is_run_as_it_is(model, file_path, test, rows=False):
    """A runner calls the test once: no fixture, no nested function, no skipped one, no body for many rows unless rows is given."""
    owner = model.enclosing_class(test, file_path)
    classes = [item for item in owner.mro if isinstance(item, ClassInfo)] if owner is not None else []
    marks = [*test.decorator_list, *(mark for item in classes for mark in item.node.decorator_list)]
    return fixture_name(test) is None and model.enclosing_function(test, file_path) is None and not any(OTHER_RUNS.search(ast.unparse(item)) and not (rows and ROWS.search(ast.unparse(item))) for item in marks) \
        and not says_no_tests(classes) and not any(is_skipped_class(item) for item in classes)


def sets_the_marks(node):
    """pytestmark = ..., in a module or a class."""
    return isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None and any(
        isinstance(target, ast.Name) and target.id == "pytestmark" for target in (node.targets if isinstance(node, ast.Assign) else [node.target]))


def always_leaves(body):
    """pytest.skip(...), self.skipTest(...) or raise SkipTest as a statement of its own: under a condition the tests do run."""
    return any(isinstance(item, ast.Expr) and isinstance(item.value, ast.Call) and called(item.value) in ("skip", "pytest.skip", "self.skipTest", "unittest.skip")
               or isinstance(item, ast.Raise) and item.exc is not None and "SkipTest" in ast.unparse(item.exc) for item in body)


def is_skipped_file(tree, marks=OTHER_RUNS):
    return tree is not None and (always_leaves(tree.body) or any(sets_the_marks(item) and marks.search(ast.unparse(item.value)) for item in tree.body))


def is_skipped_class(info, marks=OTHER_RUNS):
    return any(sets_the_marks(item) and marks.search(ast.unparse(item.value)) for item in info.node.body) \
        or any(name in info.own_methods and always_leaves(info.own_methods[name].node.body) for name in METHODS_AROUND)


def says_no_tests(classes):
    """The nearest __test__ of the class and its bases is False."""
    said = [ast.unparse(item.value) for info in classes for item in info.node.body if isinstance(item, ast.Assign) and ast.unparse(item.targets[0]) == "__test__"]
    return bool(said) and said[0] == "False"


# ---- message-for-value, always-holds

def message_for_value(model, file_path):
    if "assertTrue(" not in model.source(file_path) and "assertFalse(" not in model.source(file_path):
        return
    yield from test_by_test(tests_opened(model, file_path), lambda test: messages_for_values(model, file_path, test))


def messages_for_values(model, file_path, test):
    if not is_run(model, file_path, test):
        return
    owner = model.enclosing_class(test, file_path)
    if owner is not None and any(isinstance(item, ClassInfo) and ("assertTrue" in item.own_methods or "assertFalse" in item.own_methods) for item in owner.mro):
        return
    for node in own_nodes(test):
        if isinstance(node, ast.Call) and base.last_part(called(node)) in ("assertTrue", "assertFalse") and len(node.args) == 2:
            value, second = node.args
            if is_plain_value(second) and not isinstance(value, (ast.Compare, ast.BoolOp, ast.UnaryOp)):
                yield ("message-for-value", node.lineno, "the second argument of {} is only the message of a failure: `{}` is never compared with {}.".format(
                    base.last_part(called(node)), ast.unparse(value)[:60], ast.unparse(second)[:40]), "compare them, assertEqual({}, {}), or with the value the code must give".format(ast.unparse(value)[:60], ast.unparse(second)[:40]))


def is_plain_value(node):
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (int, float, bytes)) and not isinstance(node.value, bool)
    return re.search(r"(?:^|\.)HTTP_\d{3}_", base.dotted_text(node) or "") is not None


SAYS_LITTLE = re.compile(r"isinstance|is not None|!= None|assertIsNotNone|assertIsInstance|hasattr|\btype\(")
OPPOSITE_OPERATORS = ({ast.Is, ast.IsNot}, {ast.Eq, ast.NotEq}, {ast.In, ast.NotIn})


def always_holds(model, file_path):
    source = model.source(file_path)
    if ">= 0" not in source and "0 <=" not in source and "assertGreaterEqual" not in source and " or " not in source:
        return
    yield from test_by_test(tests_opened(model, file_path), lambda test: conditions_that_hold(model, file_path, test))


def conditions_that_hold(model, file_path, test):
    if not is_run(model, file_path, test):
        return
    for node in own_nodes(test):
        condition = condition_of(node)
        if condition is None:
            continue
        measured = length_from_zero(condition)
        if (measured is not None or are_opposite(condition)) and (ONLY_THE_CALL.search(" ".join([test.name.replace("_", " "), said_in_words(test), comments_near(model, file_path, node.end_lineno, test.lineno)])) or measured is not None and is_checked_too(test, node, measured)):
            continue
        if are_opposite(condition):
            yield ("always-holds", node.lineno, "`{}` holds for every value.".format(ast.unparse(condition)[:80]), "assert the one result the code must give here")
        if measured is not None:
            yield ("always-holds", node.lineno, "a length is never below 0: the line passes with an empty {} too.".format(ast.unparse(measured.args[0])[:60] if measured.args else "result"),
                   "assert the number the code must give here")


def condition_of(node):
    """What the line asserts, None for anything but an assertion of one condition."""
    if isinstance(node, ast.Assert):
        return node.test
    name = base.last_part(called(node)) if isinstance(node, ast.Call) else ""
    if name == "assertTrue" and node.args:
        return node.args[0]
    if name == "assertGreaterEqual" and len(node.args) >= 2:
        return ast.Compare(left=node.args[0], ops=[ast.GtE()], comparators=[node.args[1]])
    return None


def is_checked_too(test, line, measured):
    """Another line of the test compares the same thing, so this one is only in excess."""
    name = ast.unparse(measured.args[0]) if measured.args else ""
    root = re.match(r"\w*", name)[0]
    nodes = list(own_nodes(test))
    if not root:
        return False
    stored = [node.lineno for node in nodes if isinstance(getattr(node, "ctx", None), ast.Store) and ast.unparse(node) in (root, name)
              or isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and called(node.value).startswith(name + ".")]   # a new value, or a call that may change it
    return any(node is not line and is_check(node) and not any(min(node.lineno, line.lineno) < at <= max(node.lineno, line.lineno) for at in stored) and not isinstance(node, (ast.With, ast.AsyncWith)) and not SAYS_LITTLE.search(ast.unparse(node)) and not is_from_zero(node)
               and any(isinstance(part, ast.expr) and ast.unparse(part) == name for part in ast.walk(node)) for node in nodes)


def is_from_zero(check):
    return length_from_zero(condition_of(check)) is not None


def length_from_zero(condition):
    """The call of len() in `len(x) >= 0` or `0 <= len(x)`."""
    if not (isinstance(condition, ast.Compare) and len(condition.ops) == 1):
        return None
    left, right = condition.left, condition.comparators[0]
    if isinstance(condition.ops[0], ast.LtE):
        left, right = right, left
    elif not isinstance(condition.ops[0], ast.GtE):
        return None
    return left if isinstance(left, ast.Call) and called(left) == "len" and isinstance(right, ast.Constant) and right.value == 0 else None


def are_opposite(test):
    if not (isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or) and len(test.values) == 2 and all(isinstance(item, ast.Compare) and len(item.ops) == 1 for item in test.values)):
        return False
    first, second = test.values
    if any(isinstance(node, (ast.Call, ast.Await, ast.NamedExpr)) for node in ast.walk(test)):
        return False   # two calls may give two values
    return {type(first.ops[0]), type(second.ops[0])} in OPPOSITE_OPERATORS and ast.unparse(first.left) == ast.unparse(second.left) and ast.unparse(first.comparators[0]) == ast.unparse(second.comparators[0])


def is_a_mock_of_the_project(definition):
    """The project has a class of this name of its own, not one made from the class of the library."""
    return bool(getattr(definition, "file", None)) and not any("Mock" in ast.unparse(item) for item in getattr(getattr(definition, "node", None), "bases", ()))


TEST_FILE = re.compile(r"(?:^|/)(?:test[^/]*|[^/]*_test)\.py$")
DATA_FOLDER = re.compile(r"(?:^|/)(?:[^/]*fixtures?|corpus|conformance|testdata|test_data|data|samples?|examples?)/")   # tests that are the input of other tests
KNOWN_MARK = re.compile(r"^(?:pytest\.mark\.(?!mpl)|(?:mock\.|unittest\.mock\.)?patch|(?:django\.test\.)?(?:override_settings|modify_settings|tag)\b|mark\.)")
BUILTIN_VALUES = {"len", "str", "int", "float", "bool", "list", "dict", "set", "tuple", "sorted", "isinstance", "print", "range", "next", "iter", "type", "hasattr", "getattr", "any", "all", "sum", "min", "max", "repr", "enumerate", "zip"}


# ---- check-under-condition

def place_of_checks(test):
    """[(the check, the statements of the test around it, from the outside in)]"""
    found = []

    def walk(node, around):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (*base.FUNCTION_NODES, ast.ClassDef, ast.Lambda)):
                continue
            inside = [*around, (node, child)] if isinstance(node, (ast.If, ast.Try, ast.ExceptHandler, ast.For, ast.While, ast.AsyncFor)) else around
            if is_check(child) or isinstance(child, ast.Call) and (MAY_CHECK.search(called(child)) or base.last_part(called(child)) in SKIPS) or isinstance(child, ast.Raise):
                found.append((child, inside))
            walk(child, inside)
    walk(test, [])
    return found


def check_under_condition(model, file_path):
    known = known_checks(model)
    yield from test_by_test(tests_of_running_file(model, file_path), lambda test: checks_under_one_condition(model, file_path, test, known))


def checks_under_one_condition(model, file_path, test, known):
    if not is_run_as_it_is(model, file_path, test):
        return
    checks = place_of_checks(test)
    if not checks or not all(around for _check, around in checks):
        return
    block = checks[0][1][0][0]
    if not isinstance(block, ast.If) or block.orelse or any(around[0][0] is not block for _check, around in checks) or any(part is block.test for part, _around in checks) \
            or any(around[0][1] is block.test for _check, around in checks):
        return
    if any(isinstance(check, ast.Raise) or isinstance(check, ast.Call) and base.last_part(called(check)) in ("fail", "exit", *SKIPS) for check, _around in checks) \
            or PLATFORM.search(test.name.replace("_", " ") + "\n" + "\n".join(model.source(file_path).split("\n")[max(block.lineno - 4, 0):block.lineno + 1])):
        return   # `if it failed: fail()` is a check itself
    if not SUCCESS.search(ast.unparse(block.test)) and all(says_nothing_there(check) for check, _around in checks):
        return   # nothing found is as good as nothing wrong in what was found
    if is_optional_field(block.test) or RANDOM.search(ast.unparse(test)) or re.search(r":\s*#", model.source(file_path).split("\n")[block.lineno - 1]):
        return   # both results are right, or a comment beside the condition says why there are two
    under = {id(node) for item in block.body for node in ast.walk(item)}
    if any(isinstance(node, ast.Call) and id(node) not in under and known.checks(node, test, file_path) for node in own_nodes(test)) or known.around(test, file_path):
        return   # a helper or a fixture checks whatever the condition says
    stored = once_stored(own_nodes(test))
    names = {node.id for node in ast.walk(block.test) if isinstance(node, ast.Name)}
    values = [without_await(stored[name]) for name in names if name in stored]
    if len(values) != 1 or not isinstance(values[0], ast.Call) or ENVIRONMENT.search(ast.unparse(block.test)) or ENVIRONMENT.search(called(values[0])) or called(values[0]) in BUILTIN_VALUES or any(isinstance(node, ast.Call) and called(node) not in ("len", "isinstance") for node in ast.walk(block.test)):
        return
    yield ("check-under-condition", block.lineno, "every check stands under `if {}`: with another result the test passes and has checked nothing.".format(ast.unparse(block.test)[:80]),
           "assert the condition itself, then the rest without the `if`")


def is_optional_field(condition):
    """`answer["policy"] is not None`, `row.closed is not None`: a field that may be empty; `answer is not None` is about the whole result."""
    return isinstance(condition, ast.Compare) and isinstance(condition.ops[0], ast.IsNot) and isinstance(condition.left, (ast.Attribute, ast.Subscript))


def says_nothing_there(check):
    """`x not in y`, an empty list, None, False."""
    text = ast.unparse(check)
    return re.search(r"assertNot(?!None)|assertFalse|assertIsNone|\bnot\b|== 0\b|, 0[,)]|is None|is False|!=", text) is not None


# ---- prints-verdict, answer-not-read, empty-test

def without_any_check(model, file_path):
    if not TEST_FILE.search(file_path) or DATA_FOLDER.search(file_path):   # pytest and unittest do not open it
        return
    only_empty = is_silent_rule(*PARTS_OF_IDLE_TESTS["TEST_PROVES_NOTHING/answer-not-read"])
    known = known_checks(model)
    yield from test_by_test(tests_of_running_file(model, file_path), lambda test: checks_nothing(model, file_path, test, known, only_empty))


def checks_nothing(model, file_path, test, known, only_empty):
    if only_empty and not is_without_code(test) or not is_run_as_it_is(model, file_path, test, rows=True):
        return
    owner = model.enclosing_class(test, file_path)
    if owner is not None and not (owner.short_name.startswith("Test") or any("TestCase" in item.name for item in owner.mro)) \
            or any(not KNOWN_MARK.search(ast.unparse(item)) for item in test.decorator_list):
        return
    body = [item for item in statements_without_docstring(test) if not isinstance(item, ast.Pass)]
    if not body and any(ROWS.search(ast.unparse(item)) for item in test.decorator_list):
        return
    if is_without_code(test):
        if CHECKED_ELSEWHERE.search(said_about(model, file_path, test).removeprefix(test.name.replace("_", " "))) or is_stub_of_a_generator(model, file_path) or is_about_loading(test) or known.around(test, file_path) or given_work_by_a_mark(test) or len(re.findall(r"\b{}\b".format(test.name), model.source(file_path))) > 1 and owner is None:   # the input of another test
            return
        if owner is None or not owner.unknown_base and not any(isinstance(item, ClassInfo) and test.name in item.own_methods for item in owner.mro[1:])\
                and not any(test.name in item.own_methods for item in model.subclasses(owner)):
            yield ("empty-test", test.lineno, "{} has no code: the report of the tests counts it as passed.".format(test.name), "write the test, or delete it")
    elif any(isinstance(node, ast.Call) for item in body for node in ast.walk(item)) and known.none_in(test, file_path):
        yield from what_is_missing(model, file_path, test, body)


def is_without_code(test):
    return all(isinstance(item, ast.Pass) for item in statements_without_docstring(test))


def is_stub_of_a_generator(model, file_path):
    return MADE_BY_A_GENERATOR.search(model.source(file_path)[:1500]) is not None


def is_about_loading(test):
    """test_imports, or a test named after the fixture it takes: that the module loads and the fixture is made is the check."""
    return re.search(r"^test_(?:module_|package_)?imports?$|^test_can_import", test.name) is not None or any(test.name == "test_" + item.arg for item in test.args.args)


def given_work_by_a_mark(test):
    """@pytest.mark.command("ls") with a fixture that reads it: the fixture does what the body does not."""
    given = [item for item in test.args.args if item.arg not in ("self", "cls")]
    return bool(given) and any(isinstance(item, ast.Call) and "mark." in called(item) for item in test.decorator_list)


def what_is_missing(model, file_path, test, body):
    nodes = list(own_nodes(test))
    source = model.source(file_path)
    asked = answer_nobody_reads(model, file_path, test, body)
    if asked is not None:
        if not SAYS_ONLY_NO_ERROR.search(said_about(model, file_path, test)):
            yield ("answer-not-read", test.lineno, "{} checks nothing: it never looks at what `{}` gives back.".format(test.name, called(asked)[:60]), "assert the result")
        return
    returned = [node.value for node in nodes if isinstance(node, ast.Return) and node.value is not None and not (isinstance(node.value, ast.Constant) and node.value.value is None)]
    printed = [node for node in nodes if isinstance(node, ast.Call) and called(node) == "print"]
    if returned or printed:
        about = said_about(model, file_path, test)
        if "__main__" not in source and not ONLY_NO_ERROR.search(about) and not STORY.search(about) and len(re.findall(r"\b{}\b".format(test.name), source)) == 1 and all(is_verdict(item) for item in returned):
            yield ("prints-verdict", test.lineno, "{} checks nothing: it {} what it found, and a test runner does not read that.".format(test.name, "returns" if returned else "prints"), "assert the result")


def answer_nobody_reads(model, file_path, test, body):
    """The last request of the test, or its last look at the output, when what follows only cleans up, prints or takes the answer apart."""
    known = known_checks(model)
    fixtures = [node for name in (item.arg for item in test.args.args) for place in places_of_fixtures(file_path) for node in known.nodes_of(place) if fixture_name(node) == name]
    if any(CHECKING_CONTEXTS.search(ast.unparse(node)) for node in (test, *fixtures)):
        return None
    asked = last_request(model, file_path, test, body)
    return None if asked is None or known.checks_when_asked(test, file_path) else asked


def last_request(model, file_path, function, body, depth=0):
    body, dropped = list(body), set()
    for _step in range(40):   # a longer tail than this belongs to a script, not to a test
        if not body:
            return None
        last = body.pop()
        if isinstance(last, (ast.With, ast.AsyncWith)) and any(info.file for item in last.items if isinstance(item.context_expr, ast.Call) for info in [model.resolve(item.context_expr.func, file_path)] if info is not None):
            return None   # a block of the project may fail at its end
        if isinstance(last, (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor)):
            body += [*(ast.Expr(value=argument) for item in getattr(last, "items", ()) if isinstance(item.context_expr, ast.Call) and called(item.context_expr).endswith("closing") for argument in item.context_expr.args),
                     *(item for item in last.body if not isinstance(item, ast.Pass))]
            continue
        value = without_await(last.value) if isinstance(last, (ast.Expr, ast.Assign)) else None
        if value is None or isinstance(last, ast.Assign) and not is_read_by_nobody(model, file_path, function, last.targets, dropped):
            return None
        asked = [taken_from(item) for item in (value.elts if isinstance(value, ast.Tuple) else [value])]
        if asked and all(isinstance(item, ast.Call) and (base.last_part(called(item)) == "readouterr" or sends_a_request(model, file_path, function, item, depth)) for item in asked):
            return asked[-1]
        if not only_looks(value) and not (isinstance(value, ast.Call) and base.last_part(called(value)) in CLEANS_UP and not fails_when_missing(value)):
            return None
        dropped.update(id(node) for node in ast.walk(last))
    return None


def taken_from(value):
    """client.get("/").json(), client.get("/").text: the request itself."""
    value = without_await(value)
    while True:
        inner = value.func if isinstance(value, ast.Call) and not value.args else value
        if not (isinstance(inner, ast.Attribute) and (inner.attr in LOOKS or inner is value and inner.attr in ("data", "content")) and isinstance(without_await(inner.value), ast.Call)):
            return value
        value = without_await(inner.value)


def is_read_by_nobody(model, file_path, function, targets, dropped):
    """The name, or the attribute of the test object, is read at most by the lines that check nothing."""
    if len(targets) == 1 and isinstance(targets[0], ast.Tuple):   # request, response = app.test_client.get("/")
        return all(is_read_by_nobody(model, file_path, function, [item], dropped) for item in targets[0].elts)
    if len(targets) != 1 or not isinstance(targets[0], (ast.Name, ast.Attribute)):
        return False
    name = ast.unparse(targets[0])
    if any(isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names for node in ast.walk(function)):
        return False
    if isinstance(targets[0], ast.Attribute) and not re.fullmatch(r"self\.\w+", name):
        return False
    owner = model.enclosing_class(function, file_path) if isinstance(targets[0], ast.Attribute) else None
    return not any(isinstance(node, type(targets[0])) and isinstance(node.ctx, ast.Load) and id(node) not in dropped and ast.unparse(node) == name for node in ast.walk(owner.node if owner is not None else function))


def fails_when_missing(call):
    """os.remove("export.csv"), ROWS.pop("7"): an error when the request has made nothing."""
    return called(call) in ("os.remove", "os.unlink", "shutil.rmtree") or called(call).endswith(".pop") and len(call.args) == 1


def only_looks(value):
    """Printed, logged, or taken from the answer without a comparison."""
    return not any(isinstance(node, (ast.Await, ast.Subscript, ast.NamedExpr)) and node is not value or isinstance(node, ast.Call) and not (
        called(node) in BUILTIN_VALUES - {"next"} or base.last_part(called(node)) in LOOKS or LOGGING_WORDS.match(called(node))) for node in ast.walk(value)
        if not (isinstance(node, ast.Subscript) and any(isinstance(call, ast.Call) and (called(call) == "print" or LOGGING_WORDS.match(called(call))) for call in [value])))


def is_verdict(node):
    return isinstance(node, (ast.Compare, ast.BoolOp, ast.UnaryOp)) or isinstance(node, ast.Constant) and isinstance(node.value, bool)


def sends_a_request(model, file_path, test, call, depth=0):
    owner, _dot, verb = called(call).rpartition(".")
    if any(keyword.arg in ("status", "expect_errors") for keyword in call.keywords):
        return False   # the client compares the status itself
    if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Call):   # TestClient(app).get(...)
        made = ast.unparse(call.func.value)
        return call.func.attr in REQUEST_NAMES and not makes_a_client_of_its_own(model, call.func.value, file_path) and MAKES_A_CLIENT.search(made) is not None and not FAILS_BY_ITSELF.search(made)
    if isinstance(call.func, ast.Call) and called(call.func) == "getattr" and len(call.func.args) > 1 and call.args:   # getattr(self.client, verb)(path)
        chosen, owner = call.func.args[1], ast.unparse(call.func.args[0])
        verb = "get" if not isinstance(chosen, ast.Constant) else str(chosen.value)
    helpers = model.resolve_call(call, file_path) or methods_of_what_a_fixture_gives(model, file_path, test, call)
    if any(not base.is_test_path(info.file) for info in helpers):
        return False   # a method of the project that is called get or put
    if verb == "fetch" and owner == "self":   # tornado
        info = model.enclosing_class(test, file_path)
        if info is not None and any("HTTPTestCase" in ast.unparse(part) for item in info.mro if isinstance(item, ClassInfo) for part in item.node.bases):
            return True
    if verb in REQUEST_NAMES and owner:
        origins = origin_of(model, file_path, test, owner)
        made = "\n".join(node if isinstance(node, str) else ast.unparse(node) for node, _file in origins)
        return not any(makes_a_client_of_its_own(model, node, file) for node, file in origins if not isinstance(node, str)) and not FAILS_BY_ITSELF.search(made) and (CLIENT.search(owner) is not None or MAKES_A_CLIENT.search(made) is not None)
    if len(helpers) != 1 or depth > 2:
        return False
    helper = helpers[0]   # one that only sends, and hands the answer on or drops it
    given = [without_await(node.value) for node in own_nodes(helper.node) if isinstance(node, ast.Return) and node.value is not None]
    if not given:
        return not any(isinstance(node, (ast.Yield, ast.YieldFrom)) for node in own_nodes(helper.node)) and last_request(model, helper.file, helper.node, statements_without_docstring(helper.node), depth + 1) is not None
    if len(given) == 1 and isinstance(given[0], ast.Name):   # response = client.get(path); return response
        name, nodes = given[0].id, list(own_nodes(helper.node))
        made = [node.value for node in nodes if isinstance(node, ast.Assign) and [ast.unparse(target) for target in node.targets] == [name]]
        if len(made) != 1 or sum(isinstance(node, ast.Name) and node.id == name for node in nodes) != 2:
            return False
        given = made
    asked = taken_from(given[0]) if len(given) == 1 else None
    return isinstance(asked, ast.Call) and sends_a_request(model, helper.file, helper.node, asked, depth + 1)


def methods_of_what_a_fixture_gives(model, file_path, test, call):
    """web.open("home"), where the fixture web returns Web(client)."""
    if not (isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)):
        return []
    found = []
    for node, file in origin_of(model, file_path, test, call.func.value.id):
        if isinstance(node, base.FUNCTION_NODES):
            for item in own_nodes(node):
                if isinstance(item, (ast.Return, ast.Yield)) and isinstance(item.value, ast.Call):
                    definition = model.resolve(item.value.func, file)
                    info = model.class_info(definition) if definition is not None and definition.file and definition.kind == "class" else None
                    found.append(info.find(call.func.attr)[1] if info is not None else None)
    return found if found and all(isinstance(getattr(item, "node", None), base.FUNCTION_NODES) for item in found) else []


def makes_a_client_of_its_own(model, node, file):
    """ShopClient(app): a class of the project or its tests, which may look at the answer itself."""
    return any(definition is not None and bool(definition.file) for item in ast.walk(node) if isinstance(item, ast.Call) and base.last_part(called(item)).endswith("Client") for definition in [model.resolve(item.func, file)])


def origin_of(model, file_path, test, name):
    """[(code, its file)]: what makes the client: its assignment in the test, the class or the module, or its fixture; a text where there is no code."""
    owner = model.enclosing_class(test, file_path)
    head = name.removeprefix("self.")
    code, tree = [], model.tree(file_path)
    if name.startswith("self."):
        classes = [item for item in (owner.mro if owner is not None else ()) if isinstance(item, ClassInfo)]
        code += [(method.node, item.file) for item in classes for method in item.own_methods.values() if method.name in METHODS_AROUND]
        code += [(part, item.file) for item in classes for part in item.node.bases]
    else:
        code += [(node.context_expr if isinstance(node, ast.withitem) else node, file_path) for node in ast.walk(test) if isinstance(node, (ast.Assign, ast.withitem)) and re.search(r"\b{}\b".format(re.escape(head)), ast.unparse(node))]
        code += [(item, file_path) for item in (tree.body if tree is not None else ()) if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == head for target in item.targets)]
        if any(item.arg == head for item in (*test.args.args, *test.args.kwonlyargs)):
            for place in places_of_fixtures(file_path):
                found = next((node for node in known_checks(model).nodes_of(place) if fixture_name(node) == head), None)
                if found is not None:
                    code.append((found, place))
                    break
            else:
                code.append((head, file_path))
    return code


FINDERS = (message_for_value, always_holds, check_under_condition, without_any_check)
FORMS_OF = {message_for_value: ("message-for-value",), always_holds: ("always-holds",), check_under_condition: ("check-under-condition",), without_any_check: ("prints-verdict", "answer-not-read", "empty-test")}
OF_TESTS_WITH_CODE = ("prints-verdict", "answer-not-read")   # looked for together
PARTS_OF_IDLE_TESTS = {"TEST_PROVES_NOTHING/" + form: ["TEST_PROVES_NOTHING/" + item for item in (OF_TESTS_WITH_CODE if form in OF_TESTS_WITH_CODE else forms)]
                       for forms in (*FORMS_OF.values(), ("own-stand-in",)) for form in forms}   # nothing looks for the form when all of these are off
PARTS_OF_IDLE_TESTS["TEST_PROVES_NOTHING/replaced-itself"] = ["TEST_PROVES_NOTHING/own-stand-in", "TEST_PROVES_NOTHING/replaced-itself"]   # stand_ins.py looks for both
