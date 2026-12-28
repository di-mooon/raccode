"""New functions, methods and classes of the program that only tests use (UNUSED_NEW_CODE/only-tests-use-it).

Not told: what is there for the tests on purpose, a module no part of the program imports yet (it is built ahead of its caller, all of it),
a public name of a library (its callers are other projects),
a definition whose tests mean another one of the same name, a definition the program looks up by a name it puts together."""
import posixpath
import re

from raccode.core import MIGRATION_FILE_PATTERN, is_test_file
from raccode.flow.api import FUNCTIONS as FUNCTION_KINDS
from raccode.rules.left_behind import NEUTRAL_DECORATORS, TEST_HELPER_PATTERN, definitions_in, has_public_name, is_handed_over, is_module_at, may_come_from, module_asked, name_at_end, uses_now
from raccode.syntax import ast, code_of_comment, node_source

BETWEEN_TESTS = re.compile(r"^_*(reset|clear|flush|purge|clean_?up|teardown|invalidate)(_|$)", re.IGNORECASE)
AROUND_A_TEST = re.compile(r"^(set_?up|tear_?down|async_?(set_?up|tear_?down))", re.IGNORECASE)
FOR_TESTS_TEXT = re.compile(r"\b(tests?|testing|unittests?|pytest)\b", re.IGNORECASE)
# for the tests, not "for test orders", "for testing the connection", nor the same in Russian
SAID_FOR_TESTS = re.compile(r"\b(for|only (in|by|from|for)|used (only )?(in|by|from)) ((the|our|unit|automated) )*((unit|auto)-?)?(tests\b(?! of\b)|testing( purposes| only)?(?=\s*([.:,;)]|$)))|\btests?[- ]only\b"
                            r"|\b(для|только (в|из|для)|используется (только )?(в|из)) ((наших|юнит|модульных|авто)[- ]?)*(тестов|тестах|тестирования(?=\s*([.:,;)]|$)))\b", re.IGNORECASE)
SWITCHED_OFF = re.compile(r"^@(?=[\w.]+\()|^else:\s*(?=\S)")   # "# @refund(1)", "# else: refund(order)": the call by itself is code
LINES_OF_A_CALL = 12   # of a commented call written over several lines
FOR_TESTS_PATH = re.compile(r"(^|[_/])(tests?|testing|fixtures?|mocks?|fakes?|stubs?)([_/.]|$)", re.IGNORECASE)
FOUND_BY_NAME = re.compile(r"(^|/)(models|admin|apps|urls|views|tasks|signals|settings|wsgi|asgi|__main__|manage|setup)\.py$|(^|/)(management/commands|templatetags|migrations)/")
BY_VALUE = r"\b(getattr|vars|dir|getmembers|globals|import_module|__import__)\s*\(|\b__dict__\b|\bmodules\s*\["
BY_ITS_NAME = re.compile(r"""\bgetattr\s*\([^,()]+,\s*['"]\w+['"]\s*[,)]""")     # getattr(settings, "DEBUG", False) takes nothing by a value
IMPORTS_BY_NAME = re.compile(r"\b(import_module|__import__)\b")
DEFINED = re.compile(r"^[ \t]*(?:async[ \t]+)?(?:def|class)[ \t]+(\w+)", re.MULTILINE)
DEFINED_OUTSIDE = re.compile(r"^(?:async[ \t]+)?(?:def|class)[ \t]+(\w+)", re.MULTILINE)
IN_A_BRANCH = re.compile(r"^(?:if|try)\b(?![^\n]*__name__)", re.MULTILINE)
WORD = re.compile(r"[^\W\d]\w*")
LONGEST_ADDRESS = 300
THE_FILE_ITSELF = ""
ADDRESS_OF_A_FILE = re.compile(r"(?P<scheme>file:(?://)?)?(?P<file>[\w./\\${}-]+\.py)(?:::?(?P<name>[^\W\d]\w*))?")
WORD_OF_A_SETTING = re.compile(r"""[^\s"'`,;()\[\]<>|&]+""")
CATALOG = re.compile(r"^\s*classifiers?\s*=", re.MULTILINE)
WRITTEN_FOR_PEOPLE = re.compile(r"\.(md|rst|txt|adoc|html?|ipynb|lock|po|svg)$", re.IGNORECASE)


def only_for_tests(base, head, lines_by_file):
    """[(definition, places in the tests, the call of the program that is commented out or None)]. base: None for the code as it is; methods are asked about only where a branch adds them to a class that was there."""
    in_tests, asked = words_of_tests(head), {}
    for path in lines_by_file:
        if is_test_file(path) or MIGRATION_FILE_PATTERN.search(path) or FOR_TESTS_PATH.search(path):
            continue
        text = head.text(path) or ""
        names = in_tests.intersection((DEFINED if base is not None or IN_A_BRANCH.search(text) else DEFINED_OUTSIDE).findall(text))
        if names:                               # without them there is nothing to ask about, the file is not parsed
            asked[path] = names
    names = set().union(*asked.values())
    head.ask(names)
    places = head.places(names)
    found, by_value = [], None
    for one in (one for path in asked for one in new_definitions(base, head, path, lines_by_file[path]) if one.name in asked[path]):    # file by file: its tree is at hand
        uses = uses_now(head, one, places.get(one.name, {}), [])
        tests = sorted(place for place in uses[0] if means_it(head, one, place[0])) if uses is not None else []
        if not tests:
            continue
        if by_value is None:
            by_value = taken_by_value(head)
        shapes, names, read_whole = by_value
        if one.owner is None and (one.name in names or any(shape.fullmatch(one.name) for shape in shapes)):
            continue
        if one.owner is None and is_read_of_a_module(head, one, places.get(one.name, {})):
            continue
        if head.is_offered(one) or is_in_a_catalog(head, one) or is_for_the_tests(head, one, tests):
            continue
        if one.owner is None and any(is_module_at(one.path, module) for module in read_whole):
            continue
        found.append((one, tests))
    modules = {one.path for one, _tests in found}
    named = head.places({last_word_of_module(path) for path in modules.union(*({path for path, _line in tests} for _one, tests in found))}) if found else {}
    run_by_the_program = {path: program_imports(head, path, named) for path in {path for _one, tests in found for path, _line in tests}}     # ab_test.py can be a file of the program
    reached = {path: is_reached(head, path, named) for path in modules}
    given = {path: names_given_with_the_file(head, path, named) if reached[path] else set() for path in modules}
    return [(one, tests, commented_call(head, one, places.get(one.name, {}))) for one, tests in found if reached[one.path] and not given[one.path] & {one.name, THE_FILE_ITSELF} and not any(run_by_the_program[path] for path, _line in tests)]


def new_definitions(base, head, path, lines):
    if head.tree(path) is None:
        return []
    old = base.tree(path) if base is not None and base.text(path) else None
    known = {(one.name, one.owner.name if one.owner is not None else "") for one in definitions_in(old, path)} if old is not None else set()
    return [one for one in definitions_in(head.tree(path), path) if one.kind in ("function", "method", "class") and one.line in lines and not TEST_HELPER_PATTERN.search(one.name)
            and (one.name, one.owner.name if one.owner is not None else "") not in known and len(one.name) > 2 and not is_handed_over(one) and not is_known_by_its_parts(one)
            and (one.owner is None or not one.owner.bases and (one.owner.name, "") in known)]


def last_word_of_module(path):
    return posixpath.basename(posixpath.splitext(path[:-len("/__init__.py")] if path.endswith("/__init__.py") else path)[0])


def words_of_tests(head):
    """Most functions stand in no test: one look at the text of the tests spares the search for each of them."""
    return {word for path in head.python_files() if is_test_file(path) for word in WORD.findall(head.text(path) or "")}


def is_known_by_its_parts(definition):
    """class Command(BaseCommand): whoever knows the base finds the class; a class with a registered method: the registry finds it."""
    return definition.kind == "class" and (any(name_at_end(base) != "object" for base in definition.node.bases) or any(
        name_at_end(decorator) not in NEUTRAL_DECORATORS for method in definition.node.body if isinstance(method, FUNCTION_KINDS) for decorator in method.decorator_list))


def is_read_of_a_module(head, definition, places):
    """gui.apply(...) where gui is a parameter: a module can be passed on, and no class has a member of that name."""
    is_read = False
    for path in places:
        if not path.endswith(".py") or is_test_file(path):
            continue
        for mention in (head.mentions_of_asked(path, definition.name) or ((),))[0]:
            if mention.how == "store" and isinstance(mention.node, ast.Attribute) or mention.how == "define" and mention.node is not definition.node and mention.node.col_offset:
                return False                    # a member of some class: the read means that one
            is_read = is_read or mention.how == "read" and isinstance(mention.node, ast.Attribute) and isinstance(mention.node.value, ast.Name) and mention.node.value.id not in ("self", "cls")
    return is_read


def is_in_a_catalog(head, definition):
    """A public name of a package that describes itself for a catalog (classifiers), also when it has a command of its own: its other callers are not seen here."""
    if not has_public_name(definition):
        return False
    folder = posixpath.dirname(definition.path)
    while True:
        texts = [head.text(posixpath.join(folder, name)) or "" for name in ("setup.py", "setup.cfg", "pyproject.toml")]
        if any(CATALOG.search(text) for text in texts):
            return not any("Private ::" in text for text in texts)
        if not folder:
            return False
        folder = posixpath.dirname(folder)


def taken_by_value(head):
    """(shapes of names, {names}, modules read whole) of the program: getattr(module, f"HBC{version}"); module.from_uri in a file that imports a module by its name;
    the modules, as (folder/module, is_exact), whose names are listed or taken by a value: getattr(services, name), vars(services), globals()."""
    shapes, names, modules = set(), set(), set()
    for path in sorted({path for path, _line, text in head.grep(BY_VALUE) if path.endswith(".py") and not is_test_file(path) and re.search(BY_VALUE, BY_ITS_NAME.sub("", text))}):
        tree, text, read = head.tree(path), head.text(path) or "", set()
        is_looked_up, by_name = "getattr" in text or "import" in text and IMPORTS_BY_NAME.search(text), IMPORTS_BY_NAME.search(text)
        for node in ast.walk(tree) if tree is not None else ():
            if by_name and isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                names.add(node.attr)
            if isinstance(node, (ast.JoinedStr, ast.BinOp, ast.Call)) and is_looked_up:
                shapes.add(shape_of(node))
            if isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
                read.add(read_whole_by(node))
        if "" in read:
            modules.add((path[:-len("/__init__.py")] if path.endswith("/__init__.py") else path[:-len(".py")], True))
        for node in ast.walk(tree) if read - {"", None} else ():
            if isinstance(node, ast.ImportFrom):
                start, is_exact = module_asked(node, path)
                modules.update((posixpath.join(start, alias.name), is_exact) for alias in node.names if (alias.asname or alias.name) in read)
            elif isinstance(node, ast.Import):
                modules.update((alias.name.replace(".", "/"), False) for alias in node.names if (alias.asname or alias.name) in read)
    return [re.compile(shape) for shape in sorted(shapes - {None})], names, sorted(modules)


def read_whole_by(node):
    """The name whose members are all read, "" for the module the line stands in."""
    if isinstance(node, ast.Attribute) and node.attr == "__dict__" and isinstance(node.value, (ast.Name, ast.Attribute)):
        return node_source(node.value)
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "modules" and isinstance(node.slice, ast.Name) and node.slice.id == "__name__":
        return ""
    if not isinstance(node, ast.Call):
        return None
    name = name_at_end(node.func)
    if name == "globals":
        return ""
    if node.args and isinstance(node.args[0], (ast.Name, ast.Attribute)) and (name in ("vars", "dir", "getmembers") or name == "getattr" and len(node.args) > 1 and not isinstance(node.args[1], ast.Constant) and shape_of(node.args[1]) is None):
        return node_source(node.args[0])
    return None


def shape_of(node):
    """The names a text with a gap can become: f"get_{kind}", "get_%s" % kind, "get_{}".format(kind), "get_" + kind."""
    if isinstance(node, ast.JoinedStr):
        parts = [part.value if isinstance(part, ast.Constant) else None for part in node.values]
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
        parts = with_gaps(node.left.value.split("%s"))
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" and isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str):
        parts = with_gaps(re.split(r"\{\w*\}", node.func.value.value))
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        parts = [side.value if isinstance(side, ast.Constant) and isinstance(side.value, str) else None for side in (node.left, node.right)]
    else:
        return None
    said = "".join(part for part in parts if part)
    if None not in parts or not re.fullmatch(r"\w{3,}", said):
        return None
    return "".join(r"\w+" if part is None else part for part in parts)


def with_gaps(texts):
    return [part for text in texts for part in (text, None)][:-1]


def means_it(head, definition, path):
    """The test does not import the name from another module."""
    if definition.owner is not None:
        return True
    if any(node.name == definition.name for node in ast.walk(head.tree(path)) if isinstance(node, FUNCTION_KINDS + (ast.ClassDef,))):
        return False                            # the test file has one of its own
    asked = [node.module for node in ast.walk(head.tree(path)) if isinstance(node, ast.ImportFrom) and any(alias.name == definition.name for alias in node.names)]
    return not asked or any(may_come_from(definition, module) for module in asked)


def is_for_the_tests(head, definition, tests):
    """Its text says so, or it takes away between two tests what the first one left."""
    said = ast.get_docstring(definition.node) or ""
    if FOR_TESTS_TEXT.search(said) or SAID_FOR_TESTS.search(said) or SAID_FOR_TESTS.search(author_says_above(head.text(definition.path) or "", definition)):
        return True
    return bool(BETWEEN_TESTS.search(definition.name)) and any(path.endswith("conftest.py") or is_around_a_test(head.tree(path), line) for path, line in tests)


def author_says_above(text, definition):
    """The comment lines right above the definition and its decorators, and the one at the end of its first line."""
    lines = text.split("\n")
    first = min([definition.node.lineno, *(decorator.lineno for decorator in definition.node.decorator_list)]) - 1
    said, line = [], first - 1
    while 0 <= line < len(lines) and lines[line].lstrip().startswith("#"):
        said.insert(0, lines[line].strip().lstrip("#").strip())
        line -= 1
    return " ".join([*said, lines[definition.node.lineno - 1].partition("#")[2]])


def commented_call(head, definition, places):
    """(path, line) of "# refund(order)" in the program: somebody switched the call off. The comment has to be code; at the edge of its own module it shows how to use it."""
    for path in sorted(places):
        if not path.endswith(".py") or is_test_file(path):
            continue
        lines = (head.text(path) or "").split("\n")
        for number in sorted(set(places[path])):
            line = lines[number - 1] if number <= len(lines) else ""
            if line.lstrip().startswith("#") and not (path == definition.path and line.startswith("#")) \
                    and any(may_call_it(node, definition, path) for node in calls_in_a_comment(lines, number - 1)):
                return path, number
    return None


def calls_in_a_comment(lines, at):
    """The calls of the statement in the comment that has the line number at: it begins there, or above it with a bracket that is still open."""
    for start in range(at, max(-1, at - LINES_OF_A_CALL), -1):
        if not lines[start].strip().startswith("#"):
            break
        text = ""
        for number, line in enumerate(lines[start:start + LINES_OF_A_CALL], start):
            if not line.strip().startswith("#"):
                break
            text += SWITCHED_OFF.sub("", line.strip().lstrip("#").strip()) + "\n"
            if text.count("(") <= text.count(")"):
                if number >= at:
                    tree = code_of_comment(text)
                    found = [node for node in ast.walk(tree) if isinstance(node, ast.Call)] if tree is not None else []
                    if found:
                        return found
                break
    return []


def may_call_it(call, definition, path):
    """refund(...), services.refund(...) of its module; of a method shop.refund(...) where the object is named like the class, self.refund(...) in its own file."""
    owner = definition.owner if definition.kind == "method" else None
    if isinstance(call.func, ast.Name):
        return owner is None and call.func.id == definition.name
    if not isinstance(call.func, ast.Attribute) or call.func.attr != definition.name:
        return False
    receiver = name_at_end(call.func.value).replace("_", "").lower()
    if owner is None:
        return receiver == last_word_of_module(definition.path).replace("_", "").lower()
    return receiver == "self" and path == definition.path or len(receiver) > 2 and receiver in owner.name.lower()


def is_around_a_test(tree, line):
    return any(isinstance(node, FUNCTION_KINDS) and node.lineno <= line <= node.end_lineno
               and (AROUND_A_TEST.search(node.name) or any("fixture" in name_at_end(decorator) for decorator in node.decorator_list)) for node in ast.walk(tree))


def is_reached(head, path, places):
    """Some part of the program imports the module, names its file, or a framework loads it by its place."""
    if FOUND_BY_NAME.search(path) or "__main__" in (head.text(path) or ""):
        return True
    module = path[:-len("/__init__.py")] if path.endswith("/__init__.py") else path[:-len(".py")]
    folder, name = posixpath.split(module)
    above = posixpath.basename(folder)
    named = re.compile(r"\b" + (re.escape(above) + "[./]" if above else "") + re.escape(name) + (r"\b" if above else r"(\.py|:\w+)\b"))   # storage.local, storage/local.py; app.py, app:main
    for other in places.get(name, ()):
        if other == path or is_test_file(other) or WRITTEN_FOR_PEOPLE.search(other):
            continue
        if not other.endswith(".py"):
            if named.search(head.text(other) or ""):
                return True
            continue
        tree = head.tree(other)
        if tree is None or any(imports_it(node, other, path) or isinstance(node, ast.Constant) and isinstance(node.value, str) and named.search(node.value) for node in ast.walk(tree)):
            return True
    return False


def names_given_with_the_file(head, path, places):
    """{"run"} of "tools/prices.py:run", path: tools/prices.py; THE_FILE_ITSELF of f"file://{HERE / 'prices.py'}": whoever gets that address loads the file and
    takes from it what nobody can read here. The bare name of the file says too little: a command that starts it, a list of files for a linter, a COPY."""
    found = set()
    for other in places.get(last_word_of_module(path), ()):
        if other == path or is_test_file(other) or WRITTEN_FOR_PEOPLE.search(other):
            continue
        if other.endswith(".py"):
            texts = (text_with_gaps(node) for node in ast.walk(head.tree(other) or ast.Module([], [])) if isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp)))
        else:
            texts = WORD_OF_A_SETTING.findall(head.text(other) or "")
        for text in texts:
            given = ADDRESS_OF_A_FILE.fullmatch(text) if len(text) <= LONGEST_ADDRESS else None
            if given is not None and (given["scheme"] or given["name"]) and is_address_of(head, given["file"], path, other):
                found.add(given["name"] or THE_FILE_ITSELF)
    return found


def is_address_of(head, address, path, other):
    """The address stands in the file other. A file at that address, seen from there or from the root, is meant first; in file:///app/shop/prices.py the root is that of another machine."""
    said = [part for part in address.rpartition("}")[2].replace("\\", "/").split("/") if part not in ("", ".", "..")]
    names = path.split("/")
    shorter = min(len(said), len(names))
    if not said or said[-shorter:] != names[-shorter:]:
        return False
    meant = {posixpath.join(posixpath.dirname(other), *said), "/".join(said)}.intersection(head.python_files())
    return not meant or path in meant


def text_with_gaps(node):
    """What can be read of a text that is put together: "file:///prices.py" of f"file://{HERE / 'prices.py'}"."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else ""
    if isinstance(node, ast.JoinedStr):
        return "".join(text_with_gaps(part) for part in node.values)
    if isinstance(node, ast.FormattedValue):
        return text_with_gaps(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div)):
        return text_with_gaps(node.left) + ("/" if isinstance(node.op, ast.Div) else "") + text_with_gaps(node.right)
    if isinstance(node, ast.Call):      # str(HERE / "prices.py"), os.path.join(HERE, "prices.py")
        return "/".join(map(text_with_gaps, node.args))
    return ""


def program_imports(head, path, places):
    """A file of the program imports it, whatever its name says."""
    name = last_word_of_module(path)
    return not name.startswith("__") and any(
        other != path and other.endswith(".py") and not is_test_file(other) and any(imports_it(node, other, path) for node in ast.walk(head.tree(other) or ast.Module([], [])))
        for other in places.get(name, ()))


def imports_it(node, path, module):
    """module: its path."""
    if isinstance(node, ast.Import):
        return any(is_module_at(module, (alias.name.replace(".", "/"), False)) for alias in node.names)
    if not isinstance(node, ast.ImportFrom):
        return False
    start, is_exact = module_asked(node, path)
    return is_module_at(module, (start, is_exact)) or any(is_module_at(module, (posixpath.join(start, alias.name), is_exact)) for alias in node.names)
