"""Which sure copies the code alone proves (a module of clones/api.py).

A sure copy has the same statements in a row. That says the text is the same, not that anybody should join it: a few lines
that test the input, a stub in two scripts, a list of options are the same text too. doubt() names what the reader has to
decide; "" when nothing is left to decide: no place differs, enough of the lines do work, both sides are code of one program
that its authors change, and nothing says that the copy is wanted."""
import ast
import collections
import functools
import os
import posixpath
import re

from raccode.clones.report import CORE, line_of
from raccode.clones.index import SHAPES
from raccode.clones.risks import reached_modules
from raccode.clones.shape import shape_of
from raccode.clones.tree import Step, flat_heads
from raccode.clones.worth import CHOICES, LOG, OLD_PATTERN, SAMPLE_PATTERN, Side, first_line, is_put_away

QUIET_DECORATORS = {"login_required", "permission_required", "staff_member_required", "csrf_exempt", "require_POST", "require_GET", "atomic", "wraps",
                    "lru_cache", "cache", "contextmanager", "asynccontextmanager", "staticmethod", "classmethod", "property"}   # they register the function nowhere
LEAST_LINES = 10   # fewer equal lines are a copy too, but whether a shared function is worth it is a matter of taste
LEAST_WORK = 3   # statements that compute, call or decide something
LARGE_STATEMENT = 40   # nodes of the syntax tree: a query with its filters. Three statements of a part are worth a function when one is as large
MOST_VALUES = 8   # a part that is given and gives back more than that is no function of its own
LONGEST_ARGUMENT = 40   # characters
LITTLE_WORK = "little work is the same"
ONE_SIDED = ", a statement stands in only one of the two"
STANDS_ALONE = "one of the two is a script, a sample or old code"
ENDS_LOOP = "the lines end a loop around them, a function cannot do that for its caller"
LEAST_DECISIONS, LEAST_EQUAL_WORK, FEW_PLACES = 2, 4, 2   # of likely copies: is_small_likeness()
LEAST_EQUAL_LINES = 5   # equal in every place
TWO_PACKAGES = "one package stands in two places"
RETURNS_EARLY = "the lines return early, a call cannot do that for its caller"
NOBODY = "no code "
TWO_KINDS = "one works on a "
NOBODY_CALLS = NOBODY + "calls {}, one copy may be dead code"
NOBODY_NAMES = NOBODY + "names the class {}, one copy may be dead code"
SAMPLES_PATTERN = re.compile(r"(^|/)(examples?|tutorials?|samples?|demos?|lessons?|exercises?|leetcode)/", re.IGNORECASE)
GUIDE_CODE_PATTERN = re.compile(r"(^|/)docs_src/|(^|/)0\d+[-_][^/]*/[^/]*$", re.IGNORECASE)   # a file in 02-lists/: a lesson, no name an import can hold
COMPUTES = (ast.BinOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.UnaryOp, ast.JoinedStr, ast.Slice, ast.Lambda, ast.Await)
SAYS = re.compile(r"flash(_(message|success|notice|info|warning|error))?|(\w+\.)*secho|(\w+\.)*messages\.(add_message|success)|(\w+\.)*(stdout|stderr)\.write(ln)?")   # with those of LOG: a line of output, no work
TELLS_PATTERN = re.compile(r"message|error|flash|notify|warn|abort|fail|toast|alert", re.IGNORECASE)
LIBRARY_TELLS = {"message_user", "fail_json", "abort"}   # Django admin, Ansible, Flask: they show a text or end with one
TELLING_DEPTH = 2   # calls followed to see whether a function of the project only prints
FRAME_FUNCTIONS = 10   # when more functions of the project have every one of the statements, they are its way to write this
PACKAGE_FILES = ("pyproject.toml", "setup.py", "setup.cfg", "Dockerfile")   # each folder with one is installed or shipped alone
VENDORED_PATTERN = re.compile(r"(^|/)(_?vendor(ed|s)?|third[-_]?party|external(_libs?)?|extern|site-packages|bundled)/", re.IGNORECASE)
WAITING_WORD = re.compile(r"_?(asyncio|async|aio|sync)_?", re.IGNORECASE)
# the author knows of the other place and says so
WANTED_PATTERN = re.compile(r"\b(cop(y|ied) (of|from)|duplicate[ds]? (of|from|in|here|to|on purpose)|mirror(s|ed)?|circular|in sync|vendored|self-contained|"
                            r"(adapted|taken|borrowed|extended) from)\b", re.IGNORECASE)
HOME_PATTERN = re.compile(r"(^|[/_])(common|utils?|utilities|helpers?|shared|tools?|base|core)\.py$")   # called like a place for shared code
WORK_NODES = 12   # a method of a base class with fewer only raises NotImplementedError or returns a default
LINES_ABOVE = 4   # a comment of a function stands so near
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
EXITS = (ast.Return, ast.Raise, ast.Continue, ast.Break)
BARE = (ast.Pass, ast.Break, ast.Continue, ast.Global, ast.Nonlocal, ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef,
        ast.ClassDef)
PLAIN = (ast.Name, ast.Constant, ast.Attribute)


def inner_blocks(statement):
    for part in ("body", "orelse", "finalbody"):
        yield getattr(statement, part, None) or []
    for part in (*getattr(statement, "handlers", ()), *getattr(statement, "cases", ())):
        yield part.body


def every_statement(block):
    for statement in block:
        yield statement
        for inner in inner_blocks(statement):
            yield from every_statement(inner)


def is_logged(statement):
    call = getattr(statement, "value", None)
    if not isinstance(statement, ast.Expr) or not isinstance(call, ast.Call):
        return False
    return getattr(call.func, "attr", getattr(call.func, "id", "")) in LOG


def says_something(statement):
    """self.stdout.write(...), flash(...): the text is for a person."""
    call = getattr(statement, "value", None)
    return is_logged(statement) or isinstance(statement, ast.Expr) and isinstance(call, ast.Call) \
        and SAYS.fullmatch(ast.unparse(call.func)) is not None


def is_test_with_answer(statement):
    """if order.is_paid: flash_error(...); return redirect(...): a test of the input that tells the person before it leaves."""
    return isinstance(statement, ast.If) and not statement.orelse and isinstance(statement.body[-1], EXITS) \
        and all(isinstance(inner, EXITS) or says_something(inner) for inner in statement.body)


def is_guard(statement):
    """if not user: return: a test of the input, with a log line before it leaves."""
    return isinstance(statement, ast.If) and not statement.orelse and isinstance(statement.body[-1], EXITS) \
        and all(isinstance(inner, EXITS) or is_logged(inner) for inner in statement.body)


def is_plain(value):
    """A name, a constant, an empty list: nothing is computed."""
    return value is None or isinstance(value, PLAIN) or isinstance(value, (ast.List, ast.Dict, ast.Tuple, ast.Set)) \
        and not any(isinstance(node, (ast.Call, ast.Name)) for node in ast.walk(value))


def does_work(statement):
    if isinstance(statement, BARE) or is_logged(statement) or is_guard(statement) or isinstance(statement, (ast.Raise, ast.Try)):
        return False
    return not is_plain(statement.value) if isinstance(statement, (ast.Expr, ast.Return, ast.Assign, ast.AnnAssign)) else True


def working_statements(side):
    inside_tests = {id(inner) for statement in every_statement(side.body) if is_test_with_answer(statement) for inner in statement.body}
    return [statement for statement in every_statement(side.body) if id(statement) not in inside_tests
            and does_work(statement) and not says_something(statement) and not is_test_with_answer(statement)]


def tells_somebody(statement):
    """self.message_user(...), report_error(...): the text of a refusal, whatever the project calls the function that shows it."""
    call = getattr(statement, "value", None)
    call = call.value if isinstance(call, ast.Await) else call
    return says_something(statement) or isinstance(statement, ast.Expr) and isinstance(call, ast.Call) \
        and TELLS_PATTERN.search(getattr(call.func, "attr", getattr(call.func, "id", ""))) is not None


def is_refusal(statement):
    """if response.status != 200: body = response.text; log(body); return {"error": body}: a test whose lines only make the answer."""
    return isinstance(statement, ast.If) and not statement.orelse and isinstance(statement.body[-1], EXITS) \
        and all(isinstance(inner, (*EXITS, ast.Assign, ast.AnnAssign)) or tells_somebody(inner) for inner in statement.body)


def called_name(statement):
    """notify_owner(...) or self.mail.send(...) as a statement of its own: the last name of what is called, else ""."""
    call = getattr(statement, "value", None)
    call = call.value if isinstance(call, ast.Await) else call
    if not isinstance(statement, ast.Expr) or not isinstance(call, ast.Call):
        return ""
    return getattr(call.func, "attr", getattr(call.func, "id", ""))


def makes_text(statement):
    """text = "{} rows".format(count): the words of a message."""
    value = getattr(statement, "value", None)
    if isinstance(value, ast.Call):
        return isinstance(value.func, ast.Attribute) and value.func.attr in ("format", "join") and isinstance(value.func.value, ast.Constant)
    return isinstance(value, ast.JoinedStr) or isinstance(value, ast.BinOp) and isinstance(value.left, (ast.Constant, ast.JoinedStr)) \
        and isinstance(getattr(value.left, "value", ""), str)


def only_tells(index, statement, depth=TELLING_DEPTH):
    """A line for a person. Of a function of the project its own statements decide, not its name: one that stores or sends
    something works. Of a library only calls known to print are lines."""
    if says_something(statement):
        return True
    name = called_name(statement)
    entries = index.functions_named(name) if name else ()
    if not entries:
        return name in LIBRARY_TELLS
    return depth > 0 and all(map(functools.partial(is_teller, index, depth=depth - 1), entries))


def is_teller(index, entry, depth):
    side = Side(entry, None)
    return bool(side.body) and all(makes_text(statement) or only_tells(index, statement, depth) for statement in working_statements(side))


def core_statements(side, tells=tells_somebody):
    """The statements that do the work: without the tests of the input, what follows an error and what only tells somebody."""
    answers = set()
    for statement in every_statement(side.body):
        blocks = [handler.body for handler in statement.handlers] if isinstance(statement, ast.Try) else [statement.body] if is_refusal(statement) else []
        answers.update(id(inner) for block in blocks for inner in every_statement(block))
    return [statement for statement in working_statements(side)
            if id(statement) not in answers and not is_refusal(statement) and not tells(statement)]


def last_line_of(statement):
    block = getattr(statement, "body", None)
    return max(block[0].lineno - 1, statement.lineno) if isinstance(block, list) else statement.end_lineno


def is_mostly_refusals(side):
    """Without the tests of the input and what follows an error, fewer than three statements are left for a shared function to do."""
    return len(core_statements(side)) < LEAST_WORK


def work_in(side):
    """(lines of code, statements that do work)"""
    return (side.code_lines, len(working_statements(side))) if side.body else (0, 0)


def is_small_work(side):
    """Three statements and none of them large: save(), commit() and a call that hands on what was given."""
    statements = working_statements(side)
    return len(statements) == LEAST_WORK and max(sum(1 for _node in ast.walk(statement)) for statement in statements) < LARGE_STATEMENT


def is_parameter(place):
    """A name or a short constant stands for another one: a shared function takes it as an argument. Not a statement, a call or a
    query that differs, and not a helper each module defines its own way."""
    return all(node is not None and node.kind != "bound" and node.size <= 2 and len(str(getattr(node, "value", ""))) <= LONGEST_ARGUMENT
               for node in (place.own, place.other))


def leaves_loop(block):
    """A break or a continue of a loop that stands outside of the lines."""
    return any(isinstance(statement, (ast.Break, ast.Continue)) or not isinstance(statement, DEFINITIONS)
               and any(map(leaves_loop, [statement.orelse] if isinstance(statement, (ast.For, ast.While, ast.AsyncFor)) else inner_blocks(statement)))
               for statement in block)


def called_in(statement):
    """The last names of what the head of the statement calls."""
    last = last_line_of(statement)
    return {getattr(node.func, "attr", getattr(node.func, "id", "")) for node in ast.walk(statement) if isinstance(node, ast.Call) and node.lineno <= last}


def is_other_work(statement, places):
    """places: (node of this side, is it a value a shared function could be given). Another function called is no value."""
    lines = range(statement.lineno, last_line_of(statement) + 1)
    return any(node.line in lines and (not is_value or node.value in called_in(statement)) for node, is_value in places)


def is_bare_frame(index, finding, match):
    """Every statement that does work does another one, not the same with another value: the two have the frame of a handler or
    a command in common, its tests, its answers and what follows an error, and each fills it with work of its own."""
    is_part = finding.code == "DUPLICATE_BLOCK"
    holes = [(hole, bool(is_parameter(hole))) for hole in (match.region if is_part else match).holes]
    for entry, lines, places in ((finding.pair.own, finding.lines, [(hole.own, is_value) for hole, is_value in holes if hole.own is not None]),
                                 (finding.pair.other, finding.other_lines, [(hole.other, is_value) for hole, is_value in holes if hole.other is not None])):
        side = Side(entry, lines if is_part else None) if places else None
        work = core_statements(side, functools.partial(only_tells, index)) if side is not None and side.body else ()
        if work and all(is_other_work(statement, places) for statement in work):
            return True
    return False


def is_small_likeness(finding, match, decisions):
    """Of the work of the two almost nothing is equal without a place that differs: fewer than two decisions (a test, a loop, a
    raise) and fewer than four statements that work. That says nothing of what is equal, not only alike: lines without any place that
    differs count by their number. A whole function that decides something and differs in one or two places is one rule written
    twice, however short. Lines that a function of the project does already cost only a call."""
    if decisions >= LEAST_DECISIONS or match.region is None or finding.sub_rule == "existing-helper" and finding.fix.startswith("call "):
        return False
    is_part = finding.code == "DUPLICATE_BLOCK"
    holes = (match.region if is_part else match).holes
    sides = [(Side(entry, lines if is_part else None), {node.line for node in nodes if node is not None}) for entry, lines, nodes in (
        (finding.pair.own, finding.lines, [hole.own for hole in holes]), (finding.pair.other, finding.other_lines, [hole.other for hole in holes]))]
    if not all(side.body for side, _ in sides):
        return False   # nothing to count
    lines = min(side.code_lines for side, _ in sides)
    if not holes and lines >= LEAST_EQUAL_LINES:
        return False
    if not is_part and len(holes) <= FEW_PLACES and all(any(isinstance(node, CHOICES) for statement in side.body for node in ast.walk(statement)) for side, _ in sides):
        return False
    return min(sum(numbers.isdisjoint(range(statement.lineno, last_line_of(statement) + 1)) for statement in core_statements(side, says_something))
               for side, numbers in sides) < LEAST_EQUAL_WORK


def is_hardly_worth_joining(finding):
    """Copies with a doubt that are seldom worth one function: the report has only their number, --weak lists them. When one
    package stands in two places, one of the two is a script, a sample, old code or code put away, lines that end a loop around
    them, and whole functions of which a comment says that the copy is known. How little the lines do is no reason."""
    text, pair = finding.doubt, finding.pair
    if not text:
        return False
    if text in (TWO_PACKAGES, STANDS_ALONE) or is_put_away(pair.own.file) or is_put_away(pair.other.file) or is_left_apart(finding):
        return True
    if finding.code != "DUPLICATE_BLOCK":
        return pair.own.kind != "class" and len(finding.parts) == 1 and (is_wanted(pair.own) or is_wanted(pair.other))
    return text == ENDS_LOOP


def is_left_apart(finding):
    """Similar code nobody makes one function of: every copy stands in a sample or a lesson, or the lines only build one object of values as they are.
    Two programs that are started by their path are no reason: a rule both hold is changed in one and forgotten in the other."""
    if finding.sub_rule == "module-copy":
        return False
    pair = finding.pair
    files = finding.files()
    if len(files) > 1 and all(map(is_sample_code, files)):
        return True
    if pair.own.kind == "class" or len(finding.parts) > 1:
        return False
    lines, other_lines = (finding.lines, finding.other_lines) if finding.code == "DUPLICATE_BLOCK" else (None, None)
    return only_hands_on(Side(pair.own, lines)) and only_hands_on(Side(pair.other, other_lines))


def is_in_package(file_path):
    return os.path.exists(os.path.join(os.path.dirname(file_path), "__init__.py"))


def is_sample_code(file_path):
    """An app of a school may be named lessons/ or samples/: it is a package."""
    return bool(GUIDE_CODE_PATTERN.search(file_path) or SAMPLES_PATTERN.search(file_path) and not is_in_package(file_path))


def only_hands_on(side):
    """return Price(id=row.id, name=row.name): one object or dict of values as they are. A computation, a filter, a call with arguments and a
    chosen value (a default, a state, an amount) are a rule of the project, also inside of the object."""
    if len(side.body) != 1 or not isinstance(side.body[0], ast.Return):
        return False
    value = side.body[0].value
    if isinstance(value, ast.Dict):
        named, parts = [key for key in value.keys if not isinstance(key, ast.Constant)], value.values
    elif isinstance(value, ast.Call) and is_name_of_class(value.func):
        named, parts = [value.func], [*value.args, *(keyword.value for keyword in value.keywords)]
    else:
        return False
    if any(not isinstance(node, (ast.Name, ast.Attribute, ast.expr_context)) for part in named if part is not None for node in ast.walk(part)):
        return False
    return any(isinstance(node, ast.Name) for part in parts for node in ast.walk(part)) and all(map(is_handed_on, parts))


def is_name_of_class(node):
    """Price and shop.Price; Q and F of Django build a filter."""
    name = getattr(node, "id", None) or getattr(node, "attr", "")
    return name[:1].isupper() and name[1:2].islower()


def is_handed_on(part):
    """row.id, names["first"], str(error), item.to_dict(), [line.name for line in row.lines], and nothing: 0, False, ""."""
    for node in ast.walk(part):
        if isinstance(node, COMPUTES) or isinstance(node, ast.comprehension) and node.ifs:
            return False
        if isinstance(node, ast.Call) and isinstance(getattr(node.func, "value", None), ast.Call):   # row.name.strip().lower()
            return False
        if isinstance(node, ast.Call) and (node.args or node.keywords) and not (
                getattr(node.func, "id", "") == "str" and len(node.args) == 1 and not node.keywords):
            return False
        if isinstance(node, ast.Constant) and node.value and node is part:
            return False
        if isinstance(node, (ast.Dict, ast.List, ast.Set, ast.Tuple)) and any(isinstance(item, ast.Constant) for item in ast.walk(node)):
            return False
    return True


def doubt_of_pair(pair, is_part, most_places):
    """most_places: so many places that differ are a parameter of the shared function."""
    region = pair.match.region
    places = (region if is_part else pair.match).holes
    if len(places) > most_places or not all(map(is_parameter, places)):
        is_sided = any(None in (place.own, place.other) and isinstance(place.own or place.other, Step) for place in places)
        return "{} place{} differ{}{}".format(len(places), *(("", "s") if len(places) == 1 else ("s", "")), ONE_SIDED if is_sided else "")
    for entry, lines in ((pair.own, region.own_lines), (pair.other, region.other_lines)):
        side = Side(entry, lines if is_part else None)
        code_lines, work = work_in(side)
        if is_part and side.body and side.inputs + side.outputs > MOST_VALUES:
            return "a function for the lines would take and give back many values"
        if is_part and leaves_loop(side.body):
            return ENDS_LOOP
        if code_lines < LEAST_LINES or work < LEAST_WORK or is_part and (is_small_work(side) or is_mostly_refusals(side)):
            return LITTLE_WORK
    return ""


def are_alone(own_file, other_file):
    """Both files are run or read each on its own."""
    files = own_file, other_file
    return any(SAMPLE_PATTERN.search(path) or OLD_PATTERN.search(path) or is_put_away(path) for path in files) \
        or own_file != other_file and (any(map(CORE.is_program_script, files)) or all(map(CORE.SCRIPT_FOLDER_PATTERN.search, files))
                                       and os.path.dirname(own_file) != os.path.dirname(other_file))


def have_one_home(index, own_file, other_file):
    """The two modules stand in one folder, one of them loads the other one, or in the folder both stand in is a module both load: what they share
    has a place there. Plug-ins and packages that are shipped alone load nothing in common."""
    if os.path.dirname(own_file) == os.path.dirname(other_file):
        return True
    own, other = (reached_modules(index, path).files for path in (own_file, other_file))
    folder = posixpath.commonpath([os.path.dirname(own_file), os.path.dirname(other_file)]) \
        if os.path.dirname(own_file) and os.path.dirname(other_file) else ""
    return other_file in own or own_file in other or any(not folder or path.startswith(folder + "/") for path in own & other)


def shared_module(index, own_file, other_file):
    """The module for what the two share: it stands beside one of them, both load it and it loads neither. "" when there is none, or
    when one of the two loads the other one already."""
    if own_file == other_file or other_file in reached_modules(index, own_file).files or own_file in reached_modules(index, other_file).files:
        return ""
    folders = {os.path.dirname(path) for path in (own_file, other_file)}
    found = [path for path in modules_in_common(index, own_file, other_file) if os.path.dirname(path) in folders
             and not {own_file, other_file} & reached_modules(index, path).files]
    return min(found, key=lambda path: (HOME_PATTERN.search(path) is None, path), default="")


def modules_in_common(index, own_file, other_file):
    """The files of the project that both load. An import that fits two files (a folder that stands there twice) proves nothing: each side may load
    its own; and an __init__.py is no place for a function."""
    common = reached_modules(index, own_file).files & reached_modules(index, other_file).files
    ends = collections.Counter(map(end_of_path, common))
    return {path for path in common if ends[end_of_path(path)] == 1 and os.path.basename(path) != "__init__.py"}


def end_of_path(path):
    return "/".join(path.split("/")[-2:])


def are_one_package_twice(own_file, other_file):
    """shop/orders.py and plugins/kiosk/shop/orders.py: the package is carried along whole, for a program that is shipped
    without the other one."""
    shorter, longer = sorted((own_file, other_file), key=len)
    return "/" in shorter and longer.endswith("/" + shorter)


def package_folder(path):
    """The nearest folder above the file that is installed or shipped alone, "" for the project."""
    folder = os.path.dirname(path)
    while folder and not any(os.path.isfile(os.path.join(folder, name)) for name in PACKAGE_FILES):
        folder = os.path.dirname(folder)
    return folder


def equal_tail(own_file, other_file):
    """How many of the last parts of both paths are the same; fn.js and fn.ts are one name."""
    pairs = zip(*(reversed(os.path.splitext(path)[0].split("/")) for path in (own_file, other_file)))
    return next((count for count, (own, other) in enumerate(pairs) if own != other), min(own_file.count("/"), other_file.count("/")) + 1)


def are_plugins(index, own_file, other_file):
    """slack/extension.py and mattermost/extension.py: the same file of two folders side by side that do not know each other."""
    folders = [os.path.dirname(path) for path in (own_file, other_file)]
    return folders[0] != folders[1] and os.path.dirname(folders[0]) == os.path.dirname(folders[1]) \
        and os.path.basename(own_file) == os.path.basename(other_file) \
        and other_file not in reached_modules(index, own_file).files and own_file not in reached_modules(index, other_file).files


def are_sync_and_async(own, other):
    """assistant.py and async_assistant.py, Client and AsyncClient: the second one is kept beside the first by hand."""
    texts = ["{}:{}".format(entry.file, entry.name) for entry in (own, other)]
    return texts[0] != texts[1] and WAITING_WORD.sub("", texts[0]).lower() == WAITING_WORD.sub("", texts[1]).lower()


def is_wanted(entry):
    """A comment or a docstring at the function says that it repeats another one."""
    rows = (CORE.read_text(entry.file) or "").split("\n")
    tree = CORE.parsed_repository_file(entry.file)
    node = CORE.function_node_at(tree, entry.line, entry.name) if tree is not None else None
    comments = [row.partition("#")[2] for row in rows[max(entry.line - 1 - LINES_ABOVE, 0):entry.end_line] if "#" in row]
    return any(map(WANTED_PATTERN.search, [*comments, node and ast.get_docstring(node) or ""]))


def decorators_of(entry):
    tree = CORE.parsed_repository_file(entry.file)
    node = CORE.function_node_at(tree, entry.line, entry.name) if tree is not None else None
    return [] if node is None else sorted(map(ast.unparse, node.decorator_list))


def statements_in(index, finding):
    """The statements of the finding in the normal form."""
    first, last = finding.lines if finding.code == "DUPLICATE_BLOCK" else (0, finding.pair.own.end_line)
    return [head.node for head in flat_heads(index.steps(finding.pair.own)) if first <= head.node.line <= last]


def is_frame(index, finding):
    """More than a few functions of the project have every one of these statements: its way to write a handler or a repr."""
    return all(index.count_of(SHAPES, shape_of(node)) > FRAME_FUNCTIONS + len(finding.copies) for node in statements_in(index, finding))


def names_known(function):
    arguments = function.args
    return {argument.arg for argument in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)} | {
        node.id for node in ast.walk(function) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}


def other_value(own, other):
    """(name here, name there): the lines read another value there although the function has one of this name too. generator
    here and torch_gen there, where both stand in the signature: with the same names the lines are not the same."""
    known = [names_known(side.function) for side in (own, other)]
    inside = [{node.id for statement in side.body for node in ast.walk(statement)
               if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)} for side in (own, other)]
    names = [[node.id for statement in side.body for node in ast.walk(statement) if isinstance(node, ast.Name)] for side in (own, other)]
    if len(names[0]) != len(names[1]):
        return None   # the same work written in another way
    return next(((here, there) for here, there in zip(*names) if here != there and here in known[0] - inside[0]
                 and there in known[1] - inside[1] and (here in known[1] or there in known[0])), None)


def base_has_its_own(index, finding, hierarchy):
    """Both methods replace one that does something else in a class both extend: in that class the shared one has no place."""
    own, other = finding.pair.own, finding.pair.other
    if finding.code == "DUPLICATE_BLOCK" or own.kind != "method" or other.kind != "method" or own.short_name != other.short_name:
        return False
    shared = set(hierarchy.ancestors(own.file, own.owner)) & set(hierarchy.ancestors(other.file, other.owner))
    return any(entry.short_name == own.short_name and (entry.file, entry.owner) in shared and "stub" not in entry.marks
               and entry.nodes >= WORK_NODES for entry in index.entries)


def reason_to_stay(index, finding, hierarchy):
    """Why the two may be meant to be two, "" when nothing says so."""
    own, other = finding.pair.own, finding.pair.other
    is_part = finding.code == "DUPLICATE_BLOCK"
    if any(VENDORED_PATTERN.search(entry.file) for entry in (own, other)):
        return "the code comes from another project"
    is_function = own.kind != "class" and len(finding.parts) == 1   # else a class or a module: its functions are asked one by one
    if is_function and not is_part and decorators_of(own) != decorators_of(other):
        return "the decorators differ"
    if own.file != other.file:
        if equal_tail(own.file, other.file) > 1 or are_plugins(index, own.file, other.file):
            return "each folder has the same files"
        if package_folder(own.file) != package_folder(other.file):
            return "each folder is shipped alone"
    if are_sync_and_async(own, other):
        return "one is for sync code, the other for async code"
    if not is_function:
        return ""
    if own.owner and (own.file, own.owner) == (other.file, other.owner) and own.short_name.strip("_") == other.short_name.strip("_"):
        return "two names of one method"
    kinds = classes_worked_on(finding, hierarchy)
    if kinds:
        return TWO_KINDS + "{}, the other on a {}".format(*kinds)
    if base_has_its_own(index, finding, hierarchy):
        return "a class both extend has another method of this name"
    if is_wanted(own) or is_wanted(other):
        return "a comment says that the copy is known"
    if is_frame(index, finding):
        return "more than {} functions of the project have each of these lines".format(FRAME_FUNCTIONS)
    sides = [] if is_part else [Side(entry, None) for entry in (own, other)]
    names = other_value(*sides) if sides and all(side.body for side in sides) else None
    return "one reads {}, the other {}, and both have the two".format(*names) if names else ""


def classes_worked_on(finding, hierarchy):
    """("Thread", "Post"): the first parameter is of one class of the project here and of an unrelated one there. The same actions on
    two kinds of rows are often meant to be two: the text says that they are equal today, not that they are one rule."""
    own, other = finding.pair.own, finding.pair.other
    functions = [Side(entry, None).function for entry in (own, other)] if finding.code == "DUPLICATE_FUNCTION" else [None]
    if None in functions:
        return None
    first = [next((item for item in (*node.args.posonlyargs, *node.args.args) if item.arg not in ("self", "cls")), None) for node in functions]
    names = [class_annotated(item.annotation) if item is not None else "" for item in first]
    if "" in names or names[0] == names[1]:
        return None
    places = [[found] if found else hierarchy.by_name.get(name, []) for name, entry in zip(names, (own, other)) for found in [hierarchy.find(name, entry.file)]]
    above = [{place for start in side for place in (start, *hierarchy.ancestors(*start))} for side in places]
    read = [{node.attr for node in ast.walk(function) if isinstance(node, ast.Attribute) and getattr(node.value, "id", "") == item.arg} for function, item in zip(functions, first)]
    if all(places) and places[1][0] not in above[0] and places[0][0] not in above[1] \
            and not any((read[0] & read[1]) & fields_of(place) for place in above[0].intersection(above[1])):   # one function for the class above both would do
        return tuple(names)
    return None


def fields_of(place):
    """The names a class itself gives to its objects."""
    tree = CORE.parsed_repository_file(place[0])
    node = next((item for item in ast.walk(tree) if isinstance(item, ast.ClassDef) and item.name == place[1].rpartition(".")[2]), None) if tree is not None else None
    if node is None:
        return set()
    return {getattr(item, "name", "") for item in node.body} | {target.id for item in node.body if isinstance(item, (ast.Assign, ast.AnnAssign)) for target in getattr(
        item, "targets", [getattr(item, "target", None)]) if isinstance(target, ast.Name)} | {
        item.attr for item in ast.walk(node) if isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Store) and getattr(item.value, "id", "") == "self"}


def class_annotated(annotation):
    """Thread of thread: Thread, "Thread", Thread | None and Optional[Thread]; "" of anything else."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            annotation = ast.parse(annotation.value, mode="eval").body
        except SyntaxError:
            return ""
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.right, ast.Constant) and annotation.right.value is None:
        annotation = annotation.left
    if isinstance(annotation, ast.Subscript) and ast.unparse(annotation.value).rpartition(".")[2] == "Optional":
        annotation = annotation.slice
    return annotation.id if isinstance(annotation, ast.Name) else annotation.attr if isinstance(annotation, ast.Attribute) else ""


def deletes_that_go_on(function):
    """The "del item" after which the function runs on: not one with a return, a raise or a continue behind it."""
    for holder in ast.walk(function):
        for block in inner_blocks(holder):
            for place, item in enumerate(block if isinstance(block, list) else ()):
                if isinstance(item, ast.Delete) and not any(isinstance(later, EXITS) for later in block[place + 1:]):
                    yield item


def name_lost_before(finding):
    """elem, when "del elem" may run before the lines and they read it inside of their own try: there the error is caught, at a call it is not."""
    region = finding.pair.match.region if finding.code == "DUPLICATE_BLOCK" and not finding.fix.startswith("delete") else None
    for entry, lines in zip((finding.pair.own, finding.pair.other), (region.own_lines, region.other_lines) if region is not None else ()):
        side = Side(entry, lines)
        if not side.body:
            continue
        start = min(node.lineno for node in side.body)
        lost = {target.id: node.lineno for node in deletes_that_go_on(side.function) if node.lineno < start for target in node.targets if isinstance(target, ast.Name)}
        for name, line in sorted(lost.items()):
            is_set_again = any(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store) and line < node.lineno < start for node in ast.walk(side.function))
            reads = [node for statement in side.body for node in ast.walk(statement) if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)]
            in_try = {id(node) for statement in side.body for tried in ast.walk(statement) if isinstance(tried, ast.Try) for part in tried.body for node in ast.walk(part)}
            if reads and not is_set_again and all(id(node) in in_try for node in reads):
                return name
    return ""


def cannot_be_called_for(finding):
    """call find_cached() for these lines, and among them stands an early return: the lines leave their function there, the call comes back and the rest runs."""
    pair = finding.pair
    caller = finding.sub_rule == "existing-helper" and finding.fix.startswith("call ") and (
        (pair.other, pair.match.region.other_lines) if finding.fix.startswith("call {} in ".format(pair.own.short_name)) else (pair.own, pair.match.region.own_lines))
    side = Side(*caller) if caller else None
    return bool(side and side.body and side.leaves_early)


def is_called_by_nobody(entry):
    """A function or method no code reads, no decorator registers and no library asks for: it is to be deleted, not to share its lines."""
    name, is_method = entry.short_name, entry.kind == "method"
    if entry.kind not in ("function", "method") or not is_method and "." in entry.name or name.startswith(("test", "__")):
        return False
    decorators = {re.split(r"[(]", text)[0].rpartition(".")[2] for text in decorators_of(entry)}
    if not decorators <= QUIET_DECORATORS:
        return False
    place = entry.file, line_of(entry), name, is_method
    return not CORE.is_read_by_code(*place) and not CORE.may_be_called_from_outside(*place)


def dead_side(finding):
    """Of a part of two functions the one nobody calls. Of two whole functions one goes anyway, whoever calls them."""
    return next(filter(is_called_by_nobody, (finding.pair.own, finding.pair.other)), None) if finding.code == "DUPLICATE_BLOCK" else None


def unread_side(finding):
    """What the hint says of a part whose one side no code reads although it cannot be proved dead: a message names it, a class of the project
    is above it, a decorator wraps it, only a file that is no part of the review uses it, or its class is used nowhere. "" when each side may be in use."""
    for entry in (finding.pair.own, finding.pair.other) if finding.code == "DUPLICATE_BLOCK" else ():
        name, is_method = entry.short_name, entry.kind == "method"
        if entry.kind not in ("function", "method") or not is_method and "." in entry.name or name.startswith(("test", "__")):
            continue
        place = entry.file, line_of(entry), name, is_method
        if CORE.is_read_by_code(*place, is_message_read=False) or CORE.may_a_library_call_it(*place):
            continue
        users = CORE.skipped_users(name)
        return "only {} uses {}, a file the review skips".format(users[0], entry.name) if users else NOBODY_CALLS.format(entry.name)
    methods = [entry for entry in (finding.pair.own, finding.pair.other) if finding.code == "DUPLICATE_BLOCK" and entry.kind == "method"]
    owner = next(filter(None, (CORE.unnamed_class(entry.file, line_of(entry), entry.short_name) for entry in methods)), "")
    return NOBODY_NAMES.format(owner) if owner else ""


def is_surely_dead(entry):
    """The rule of unused code proves it too. Never of a method: a library may call it on an object it was given (a middleware, a pipeline)."""
    return entry.kind == "function" and not CORE.open_doubt(entry.file, line_of(entry), entry.short_name, entry.kind)


def is_replaced(own, other):
    """Two definitions in one block of which the later one takes the place of the first."""
    first, second = sorted((own.line, other.line))
    return line_of_successor(own.file, own.short_name, first) == second


def stand_in_one_block(own, other):
    """Both run one after the other, with no if or try between them that would take one of the two."""
    tree = CORE.parsed_repository_file(own.file) if own.file.endswith(".py") else None
    for holder in ast.walk(tree) if tree is not None else ():
        block = holder.body if isinstance(holder, (ast.Module, *DEFINITIONS)) else ()
        found = [item for item in block if isinstance(item, DEFINITIONS) and item.name == own.short_name and {item.lineno, first_line(item)} & {own.line, other.line}]
        if len(found) == 2:
            return any(item.decorator_list for item in found)
    return False


def line_of_successor(file_path, name, line):
    """The line of the next definition of the name in the same block, when nothing that runs between the two reads the name: the first one is lost.
    Both are plain statements of the block: one in each branch of an if or a try is for another case; a decorator (overload, setter, a route) may
    keep the first. 0 without one."""
    if len(re.findall(r"\b(?:def|class)[\s\\]+" + re.escape(name), CORE.read_text(file_path) or "")) < 2:
        return 0   # the usual answer, long before the whole tree is read
    tree = CORE.parsed_repository_file(file_path) if file_path.endswith(".py") else None
    for holder in ast.walk(tree) if tree is not None else ():
        block = holder.body if isinstance(holder, (ast.Module, *DEFINITIONS)) else ()
        places = [place for place, item in enumerate(block) if isinstance(item, DEFINITIONS) and item.name == name and not item.decorator_list and item.lineno >= line]
        if len(places) > 1 and block[places[0]].lineno == line:
            between = block[places[0] + 1:places[1]]
            own = {item.name for item in ast.walk(tree) if isinstance(item, DEFINITIONS)} | {"globals", "locals", "vars", "getattr"}
            is_read = any(isinstance(node, ast.Name) and node.id in (name, "__name__") for item in between for node in nodes_run_at_once(item)) or any(
                isinstance(node, ast.Call) and getattr(node.func, "id", "") in own for item in between if not isinstance(item, DEFINITIONS) for node in ast.walk(item))   # RUN = run() may call it
            return 0 if is_read else block[places[1]].lineno
    return 0


def nodes_run_at_once(node):
    """Without the bodies of functions: they run when somebody calls them."""
    yield node
    is_function = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
    for part, value in ast.iter_fields(node):
        if not (is_function and part == "body"):
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    yield from nodes_run_at_once(child)


def doubt(index, finding, hierarchy, is_whole=True):
    """is_whole: of the whole project. In a branch nobody calls the new function yet, and an old one is of use again once it is called here."""
    own, other = finding.pair.own, finding.pair.other
    if are_alone(own.file, other.file):
        return STANDS_ALONE
    if own.file == other.file and own.name == other.name:
        return "the second definition replaces the first, which never runs" if is_replaced(own, other) else \
            "one name is defined twice in a row, the second takes its place unless a decorator keeps the first" if stand_in_one_block(own, other) else "one name is defined twice, each for another case"
    if are_one_package_twice(own.file, other.file):
        return TWO_PACKAGES
    if not have_one_home(index, own.file, other.file):
        return "the two modules load nothing of the project in common"
    pairs = [pair for pair in finding.parts if pair.own.kind != "class"]
    doubts = [doubt_of_pair(pair, finding.code == "DUPLICATE_BLOCK", int(len(finding.parts) == 1)) for pair in pairs]
    different = next((text for text in doubts if "differ" in text), "")   # what is said of all is true only without one
    reason = different or ("" if "" in doubts else next(iter(doubts), "only fields are the same")) or reason_to_stay(index, finding, hierarchy)
    if reason:
        return reason
    if cannot_be_called_for(finding):
        return RETURNS_EARLY
    lost = name_lost_before(finding)
    if lost:
        return "{} may be deleted before the lines run: they catch that, a call with it fails".format(lost)
    unused = dead_side(finding) if is_whole else None   # asked last: it searches the repository
    if unused is None:
        return unread_side(finding) if is_whole else ""
    return "" if is_surely_dead(unused) and not (finding.copies or finding.further) else NOBODY_CALLS.format(unused.name)


def is_against_the_imports(index, finding):
    """The advice is to call the function of the other file, whose package is built on the package of this one: the call
    would turn the direction of the imports."""
    own_folder, other_folder = (os.path.dirname(entry.file) for entry in (finding.pair.own, finding.pair.other))
    if own_folder == other_folder or not finding.fix.startswith("call "):
        return False

    def reaches(path, folder):
        return any(os.path.dirname(found) == folder for found in reached_modules(index, path).files)
    return reaches(finding.pair.other.file, own_folder) and not reaches(finding.pair.own.file, other_folder)
