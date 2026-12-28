"""ARGUMENT_LOST: a caller of the project gives a parameter a value, and the body never reads it.

    def upload(path, data, content_type): write(path, data)          upload(name, body, "image/png")   the type is lost
A linter sees the parameter, not who counts on it. forgotten: the default says what happens without it (force=False, limit=10) and the caller
asks for something else, so the behaviour is wrong. forgotten-hint: the default is None or empty, only the description promises a use, or every caller hands
on a parameter of its own that nobody fills or that its base class asks for.
left-over: nothing speaks for a use, so it goes together with the arguments."""
import ast
import collections
import re

from raccode.core import CHECK, finding_rule_id, is_generated_file, is_silent_rule, is_skipped_path, is_test_file, is_whole_project, join_in_folders, sub_rule_of
from raccode.model.base import ExternalClass, ExternalMethod, all_nodes, dotted_text, is_test_path as is_path_of_tests, last_part as end_of_dotted
from raccode.model.reach import named_nodes
from raccode.rules.kept_apart import COPIED_FOLDER
from raccode.shared import files_with, project_model

# others: how many more calls give a value
LostValue = collections.namedtuple("LostValue", "file line function name kind given_file given_line value others places last")
ANY_DEF = (ast.FunctionDef, ast.AsyncFunctionDef)
PASSING_DECORATORS = {"staticmethod", "classmethod", "contextmanager", "asynccontextmanager", "override", "final"}
SEES_ALL = {"locals", "vars", "eval", "exec", "globals", "inspect"}
SAID = re.compile(r"(?i)\bun-?used\b|\bignor\w+|\breserved\b|\bcompat\w*|\bkept (?:for|only|so|because|in the signature)\b|\bkeeps? (?:for|the signature)\b|\bdeprecated\b|\blegacy\b|\bnot (?:yet )?(?:used|needed|read|supported|retained|stored|kept)\b|\bfuture\b|"
                  r"\bno longer\b|\bno-op\b|\bnoop\b|\bsignature\b|\binterface\b|\bparity\b|\bsymmetry\b|\b(?:has|have|with) no effect\b|\bdisabled\b|\bcommented out\b|"
                  r"未使用|保留|兼容|不再|仍传入|не использ")
ARG_NOTE = re.compile(r"noqa:?[^#\n]*\bARG|pylint:\s*disable=[^#\n]*unused-argument|noinspection PyUnusedLocal")
NOT_READY = re.compile(r"(?i)\bstubs?\b|\bplaceholder\b|\bsimulat\w*|\bmock(?:ed|s)?\b|\bnot (?:yet )?implemented\b|\btodo\b|\bfixme\b|\bdummy\b|\bfake\b|\bin (?:a real|real|production)\b|\bfor now\b|"
                       r"\bwould (?:be|call|use|need)\b|模拟|占位|заглушк")
GIVEN_BY_FRAMEWORK = {"Depends", "Security", "Inject", "Provide"}   # the default does work of its own: it lets the caller in
PROJECT_DOCUMENTS = ("*.md", "*.rst")
OF_OTHERS = re.compile(r"(?:^|/)(?:external_(?:deps|libs?)|vendored|third_?party_\w+|archived?)/", re.IGNORECASE)   # beside COPIED_FOLDER
STAND_IN = re.compile(r"(?:^|_)(?:stub|mock|fake|dummy|noop)(?![a-z])|(?:Stub|Mock|Fake|Dummy|Noop|NoOp)(?![a-z])")
FORGOTTEN, HINT = "ARGUMENT_LOST/forgotten", "ARGUMENT_LOST/forgotten-hint"
NOT_PROVEN = "; not proven: the value may be left out on purpose"
LOST_PATTERN = re.compile(r"(.*?`\)) (?:is|are) never read, ")
LEAST_FAMILY = 3   # functions of one parameter list in a file: a table calls them all in one way


def check_lost_arguments(changed_lines_by_file, base_commit, findings):
    if is_silent_rule(FORGOTTEN, HINT, "ARGUMENT_LOST/left-over"):
        return
    lost, by_function, told = LostArguments(project_model()), {}, set()
    for path, lines in changed_lines_by_file.items():
        if not path.endswith(".py") or not lines or is_test_file(path) or is_skipped_path(path):
            continue
        for one in [*lost.find(path), *(() if is_whole_project(base_commit) else lost.called_in(path, lines))]:
            call = next((place for place in one.places if place[1] in changed_lines_by_file.get(place[0], ())), None)
            is_changed = one.line in changed_lines_by_file.get(one.file, ())
            if (one.file, one.line, one.name) not in told and (is_changed or call is not None):
                told.add((one.file, one.line, one.name))
                by_function.setdefault((one.file, one.last, one.kind == "left-over"), []).append((one, (one.file, one.line) if is_changed else call))
    taken = set()
    for found in by_function.values():
        report_lost(found, findings, taken)


def report_lost(found, findings, taken):
    """One line for a function: a reader opens it once, however many of its parameters are lost. One that is proven says it for the others.
    taken: the places told already: of a call inside another call the line is taken, and one finding stays for a line."""
    one, place = next((item for item in found if item[0].kind == "forgotten"), found[0])
    place = (one.file, one.line) if place in taken else place
    taken.add(place)
    names = ", ".join(item.name for item, _place in found)
    values = "; ".join("{} at `{}:{}` ({})".format(item.name, item.given_file, item.given_line, shortened(item.value)) for item, _place in found[:3])
    are, them = ("is", "it") if len(found) == 1 else ("are", "them")
    findings.add(CHECK, *place, "ARGUMENT_LOST", "{} of {} (`{}:{}`) {} never read, the value a caller passes is lost: {}{}.".format(
        names, one.function, one.file, one.line, are, values, NOT_PROVEN if one.kind == "forgotten-hint" else ""),
                 "the caller counts on {0}: use {0} in the body; what is not needed goes together with the arguments".format(them) if one.kind != "left-over" else
                 "delete {0} together with the arguments, or use {0} where {1} meant".format(them, "it was" if len(found) == 1 else "they were"),
                 sub_rule=sub_rule_of("ARGUMENT_LOST", one.kind))


def join_lost_values(findings, is_whole, command):
    """forgotten and forgotten-hint, each by itself: one line for a top folder of a whole project, one for a branch; it names every place. command: how to list them one by one."""
    join_in_folders(findings, is_whole, lambda finding: finding_rule_id(finding) if finding_rule_id(finding) in (FORGOTTEN, HINT) else "", lambda rule_id, folder, found: (
        "{} functions{} never read a parameter their callers give a value{}: {}.".format(
            len(found), " called or defined in {}/".format(folder) if folder else "", NOT_PROVEN if rule_id == HINT else "", ", ".join(LOST_PATTERN.match(finding[4]).group(1) for finding in found)),
        "use it in the body where the caller counts on it; the rest goes together with the arguments; each with its call: " + command))


def has_a_meaning(default):
    """force=False, limit=10, folder="upload", kind=Kind.PNG: what the function does without the argument. None and an empty value say nothing."""
    empty = isinstance(default, ast.Constant) and default.value in (None, "", b"") and default.value is not False or \
        isinstance(default, (ast.List, ast.Tuple, ast.Set)) and not default.elts or isinstance(default, ast.Dict) and not default.keys
    is_empty_call = isinstance(default, ast.Call) and not default.args and not default.keywords and end_of_dotted(dotted_text(default.func) or "") in ("object", "dict", "list", "set", "tuple", "str")
    return default is not None and not empty and not is_empty_call


def shortened(text):
    return text if len(text) <= 50 else text[:47] + "..."


class LostArguments:
    def __init__(self, model):
        self.model = model
        self._quoted = {}

    def find(self, file):
        if is_path_of_tests(file) or "/migrations/" in "/" + file or self._is_of_others(file):
            return
        tree = self.model.tree(file)
        if tree is None:
            return
        for function, owner in self._functions(tree):
            yield from self.of_function(function, owner, file)

    def _is_of_others(self, file):
        """A copied library or the work of a generator: the next copy writes the signature anew."""
        return OF_OTHERS.search(file) is not None or COPIED_FOLDER.search(file) is not None or is_generated_file(file, (self.model.source(file) or "")[:2000].encode("utf-8", "replace"))

    def _functions(self, tree):
        """(function, its class or None) of a file, without those of a family that a table calls in one way."""
        owners = [(tree, None)] + [(node, node) for node in all_nodes(tree) if isinstance(node, ast.ClassDef)]
        found = [(function, owner) for body, owner in owners for function in functions_of(body.body)]
        lists = collections.Counter(named_parameters(function) for function, _owner in found)
        return [(function, owner) for function, owner in found if lists[named_parameters(function)] < LEAST_FAMILY]

    def of_function(self, function, owner, file):
        free = unread_of(function)
        if free and self._is_own_form(function, owner, file):
            yield from self._lost(function, owner, free, file)

    def called_in(self, file, lines):
        """What the calls of these lines lose in functions of other files."""
        tree, seen = self.model.tree(file), set()
        for call in [node for node in all_nodes(tree) if isinstance(node, ast.Call) and (node.args or node.keywords) and node.lineno in lines] if tree is not None else ():
            for info in self.model.resolve_call(call, file):
                if getattr(info, "file", None) in (None, file) or info.key in seen or is_path_of_tests(info.file) or self._is_of_others(info.file):
                    continue
                seen.add(info.key)
                for function, owner in self._functions(self.model.tree(info.file)):
                    if function.lineno == info.node.lineno:
                        yield from self.of_function(function, owner, info.file)

    def _is_own_form(self, function, owner, file):
        """The project alone decides about the parameters: no base, no subclass, no namesake and no table asks for them."""
        if any(end_of_dotted(dotted_text(item.func if isinstance(item, ast.Call) else item) or "") not in PASSING_DECORATORS for item in function.decorator_list):
            return False
        info = self.model.function_info(function, file)
        if info is None or owner is not None and is_stand_in(owner) or NOT_READY.search(ast.get_source_segment(self.model.source(file), function) or ""):
            return False
        if owner is not None:
            if info.cls is None or function.name.startswith("__") and function.name != "__init__":
                return False
            strange = has_strange_base(info.cls)
            if function.name != "__init__" and not function.name.startswith("_") and self._is_mixed_in(info.cls):
                return False
            if strange and (function.name == "__init__" or not function.name.startswith("_")) or function.name != "__init__" and self.model.overrides(info):
                return False
            if any(function.name in item.own_methods for item in self.model.subclasses(info.cls)) or not function.name.startswith("_") and is_policy(function):
                return False
            plain = re.sub(r"^(_?)(?:async_|a(?=[a-z]))", r"\1", function.name)   # _async_do_update beside _do_update of the library
            if strange and any(isinstance(item, ExternalClass) and {plain, function.name.replace("_async", "")} & set(item.members) for item in info.cls.mro[1:]):
                return False
        return function.name == "__init__" or not self._is_value(info)

    def _is_mixed_in(self, cls):
        """A mixin for a class of a library: super() asks for a method no class of the project has, or a subclass adds such a base. That class may ask for the signature."""
        inherited = {name for item in cls.mro[1:] if not isinstance(item, ExternalClass) for name in item.own_methods}
        for node in ast.walk(cls.node):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == "super" \
                    and node.attr not in inherited and not node.attr.startswith("__"):
                return True
        return any(has_strange_base(item) for item in self.model.subclasses(cls))

    def _read_by_namesakes(self, function, file):
        """Parameters another function of this name reads: the callers do not care which of the two they have."""
        found = set()
        if function.name == "__init__":
            return found
        for other in self.model.files_with(function.name):
            tree = self.model.tree(other) if not is_path_of_tests(other) else None
            for node in all_nodes(tree) if tree is not None else ():
                if isinstance(node, ANY_DEF) and node.name == function.name and (other, node.lineno) != (file, function.lineno):
                    found |= set(named_parameters(node)) - {item.arg for item in unread_of(node)}
        return found

    def _is_value(self, info):
        """The function is handed over, stands in a table or is found by its name as a text."""
        name = info.name
        for other in self.model.files_with(name):
            tree = None if is_path_of_tests(other) else self.model.tree(other)   # a test replaces it by its name, that is no use
            if tree is None:
                continue
            called = {id(node.func) for node in all_nodes(tree) if isinstance(node, ast.Call)}
            if any(id(node) not in called and self._may_be(info, node, other) for node in named_nodes(self.model, other).get(name, ())):
                return True
            if other not in self._quoted:
                self._quoted[other] = {node.value for node in all_nodes(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.isidentifier()}
            if name in self._quoted[other] and not other.endswith("__init__.py"):
                return True
        return False

    def _may_be(self, info, node, file):
        """A variable of the same name is no function: summary = summary(rows)."""
        definition = self.model.resolve(node, file)
        return definition is None and (isinstance(node, ast.Attribute) or not self._is_variable(node, file)) or \
            definition is not None and (definition.ambiguous or definition.name.rpartition(".")[2] == info.name)

    def _is_variable(self, node, file):
        return any(isinstance(item, ast.Name) and item.id == node.id and not isinstance(item.ctx, ast.Load) or isinstance(item, ast.arg) and item.arg == node.id
                   for item in all_nodes(self.model.tree(file)))

    def _lost(self, function, owner, free, file):
        info = self.model.function_info(function, file)
        lines = (self.model.source(file) or "").split("\n")
        body = lines[function.lineno - 1:function.end_lineno]
        if ARG_NOTE.search("\n".join([*comments_above(function, lines), *body])):
            return
        document = ast.get_docstring(function) or ""
        said = said_lines(function, body)
        others = self._read_by_namesakes(function, file) if free else set()
        if function.name == "__init__" and info.cls is not None:   # Child(key) is made as Parent(key) is
            others |= {name for item in info.cls.mro[1:] if not isinstance(item, ExternalClass) and "__init__" in item.own_methods for name in named_parameters(item.own_methods["__init__"].node)}
        free = [argument for argument in free if argument.arg not in others and not is_said(argument.arg, body, said)]
        if not free:
            return
        sites = [site for site in self.model.callers(info, tests=False) if not (site.file == file and function.lineno <= site.line <= function.end_lineno)]
        is_bound = owner is not None and not any(end_of_dotted(dotted_text(item) or "") == "staticmethod" for item in function.decorator_list)
        for argument in free:
            default = default_of_parameter(function, argument)
            given = [(site, value) for site in sites for value in [value_given(site.node, function, argument, is_bound)]
                     if value is not None and not (isinstance(value, ast.Constant) and value.value is None) and (default is None or ast.dump(value) != ast.dump(default))]
            if not given or files_with("def {}(".format(function.name), *PROJECT_DOCUMENTS) and function.name != "__init__":   # the documents show how to write one's own
                continue
            is_promised = re.search(r"(?m)^\s*(?::param (?:[\w\[\], ]+ )?|[-*]\s*)?`{{0,2}}{}`{{0,2}}\s*(?:\([^)\n]*\))?\s*:".format(re.escape(argument.arg)), document)
            kind = "forgotten" if has_a_meaning(default) and not self._is_a_mark(default, file) else "forgotten-hint" if default is not None or is_promised else "left-over"
            if kind == "forgotten" and all(is_equal_value(given_value, default) or self._is_only_handed_on(one, given_value, default) for one, given_value in given):
                kind = "forgotten-hint"
            site, value = given[0]
            places = [(one.file, one.line) for one, _value in given]
            yield LostValue(file, argument.lineno, owner.name if function.name == "__init__" else function.name, argument.arg, kind,
                       site.file, site.line, ast.unparse(value), len(given) - 1, places, function.end_lineno)

    def _is_a_mark(self, default, file):
        """UNSET = object(), def upload(path, limit=UNSET): the default only says that nothing was given."""
        value = self.model.value_of(self.model.resolve(default, file)) if isinstance(default, (ast.Name, ast.Attribute)) else None
        return value is not None and not has_a_meaning(value)

    def _is_only_handed_on(self, site, value, default):
        """def rows(self, page=1): return fetch(page=page). The value is a parameter of the caller, and no call of the project fills it and both defaults are the
        same, or a base class of the caller has it in the signature: nobody has asked for something else here."""
        caller = site.function
        if not isinstance(value, ast.Name) or caller is None or value.id not in named_parameters(caller.node) or caller.node.decorator_list:
            return False
        argument = next(item for item in caller.node.args.posonlyargs + caller.node.args.args + caller.node.args.kwonlyargs if item.arg == value.id)
        if any(isinstance(node, ast.Name) and node.id == value.id and not isinstance(node.ctx, ast.Load) or isinstance(node, ast.arg) and node.arg == value.id and node is not argument
               for node in ast.walk(caller.node)):
            return False   # page = page or 5, lambda page: fetch(page=page): it is no longer what the caller got
        if caller.name != "__init__" and any(isinstance(base, ExternalMethod) or value.id in named_parameters(base.node) for base in self.model.overrides(caller)):
            return True
        own_default, calls = default_of_parameter(caller.node, argument), self.model.callers(caller, tests=False)
        return bool(calls) and is_equal_value(own_default, default) and all(
            is_left_out(call.node, caller.node, argument, caller.cls is not None) for call in calls) and (caller.name == "__init__" or not self._is_value(caller))   # partial(rows, page=3)


def has_strange_base(cls):
    """A base that is not of the project: a library decides about the methods too."""
    return any(base is None for base in cls.bases) or any(isinstance(item, ExternalClass) and item.name != "builtins.object" for item in cls.mro[1:])


def functions_of(body):
    for node in body:
        if isinstance(node, ANY_DEF):
            yield node
        elif isinstance(node, (ast.If, ast.Try)):
            yield from functions_of(node.body)


def named_parameters(function):
    return tuple(item.arg for item in function.args.posonlyargs + function.args.args + function.args.kwonlyargs)


def unread_of(function):
    """Parameters whose name does not stand in the body; nothing for a body that does no work yet."""
    left = {name for name in named_parameters(function) if name not in ("self", "cls", "mcs")}
    if not left:
        return []
    body = [node for node in function.body if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))]
    if not body or all(isinstance(node, (ast.Pass, ast.Raise)) or isinstance(node, ast.Return) and is_fixed(node.value) for node in body):
        return []
    if function.args.kwarg is not None and function.args.kwarg.arg.startswith("_"):   # **_ignored: it takes what others give and says so
        return []
    used = set()
    for statement in body:   # most functions have read all of them after a few lines
        used.update(node.id for node in ast.walk(statement) if isinstance(node, ast.Name))
        if left <= used:
            return []
    if used & SEES_ALL:
        return []
    first = [item for item in function.args.posonlyargs + function.args.args if item.arg not in ("self", "cls", "mcs")][:1]
    return [item for item in function.args.posonlyargs + function.args.args + function.args.kwonlyargs
            if item.arg not in used and item.arg not in ("self", "cls", "mcs") and not item.arg.startswith("_") and not (item in first and item.arg == "request")
            and not is_given_by_framework(default_of_parameter(function, item), item.annotation)]


def is_given_by_framework(*nodes):
    return any(isinstance(part, ast.Call) and end_of_dotted(dotted_text(part.func) or "") in GIVEN_BY_FRAMEWORK for node in nodes if node is not None for part in ast.walk(node))


def is_policy(function):
    """def closes_at(self, day): return time(hour=20). One answer whatever comes in, for a class that wants another one."""
    body = [node for node in function.body if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))]
    if len(body) == 1 and isinstance(body[0], ast.Return) and isinstance(body[0].value, ast.Name):   # def before_save(self, row, kind): return row
        return True
    return len(body) == 1 and isinstance(body[0], ast.Return) and not {node.id for node in ast.walk(body[0]) if isinstance(node, ast.Name)} & {"self", "cls", *named_parameters(function)}


def is_fixed(value):
    """return None, return {}, return {"status": "ok"}: an answer without work."""
    return value is None or not any(isinstance(node, (ast.Name, ast.Call, ast.Attribute)) for node in ast.walk(value))


def is_stand_in(owner):
    """class StoreStub whose methods call nothing: it takes what the real class takes. OrderServiceStub that sends requests is a client."""
    return STAND_IN.search(owner.name) is not None and not any(
        isinstance(node, ast.Call) for method in owner.body if isinstance(method, ANY_DEF) and method.name != "__init__" for part in method.body for node in ast.walk(part))


def said_lines(function, body):
    """The words of the function for people, line by line: its description and its comments."""
    document = function.body[0] if ast.get_docstring(function) else None
    first, last = (document.lineno - function.lineno, document.end_lineno - function.lineno) if document is not None else (0, -1)
    return [line if first <= index <= last else line.partition("#")[2] for index, line in enumerate(body)]


def comments_above(function, lines):
    """The comments that stand directly over the function and its decorators."""
    first = min([function.lineno, *(item.lineno for item in function.decorator_list)]) - 1
    while first > 0 and lines[first - 1].lstrip().startswith("#"):
        first -= 1
    return lines[first:function.lineno - 1]


def is_said(name, body, said):
    """The code says that it does not read the parameter: beside its line in the signature, or in a sentence that has its name."""
    word = re.compile(r"\b{}\b".format(re.escape(name)))
    return any(word.search(line) and SAID.search(" ".join(said[max(0, index - 1):index + 3])) for index, line in enumerate(body))


def default_of_parameter(function, argument):
    positional = function.args.posonlyargs + function.args.args
    if argument in positional:
        index = positional.index(argument) - len(positional) + len(function.args.defaults)
        return function.args.defaults[index] if index >= 0 else None
    return function.args.kw_defaults[function.args.kwonlyargs.index(argument)]


def is_equal_value(value, default):
    """scale(1) for scale=1.0: the call asks for what it would get anyway, so nothing is wrong yet. True is no 1."""
    if value is None or default is None:
        return False
    numbers = [number_of(node) for node in (value, default)]
    return numbers[0] == numbers[1] if None not in numbers else ast.dump(value) == ast.dump(default)


def number_of(node):
    """5, 1.0 or -1 as it is written; None for anything else, True too."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        number = number_of(node.operand)
        return None if number is None else -number
    return node.value if isinstance(node, ast.Constant) and type(node.value) in (int, float) else None


def is_left_out(call, function, argument, is_bound):
    """The call surely gives the parameter no value: *args and **kwargs may hold one."""
    return not any(isinstance(item, ast.Starred) for item in call.args) and all(item.arg is not None for item in call.keywords) and value_given(call, function, argument, is_bound) is None


def value_given(call, function, argument, is_bound):
    """The value the call has for the parameter; None: none, or it stands in *args or **kwargs."""
    if any(isinstance(item, ast.Starred) for item in call.args) or any(item.arg is None for item in call.keywords):
        return None
    named = next((item.value for item in call.keywords if item.arg == argument.arg), None)
    positional = function.args.posonlyargs + function.args.args
    if named is not None or argument not in positional:
        return named
    index = positional.index(argument) - is_bound
    return call.args[index] if 0 <= index < len(call.args) else None
