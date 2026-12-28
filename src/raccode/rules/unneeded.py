"""What a function offers and no caller takes: a switch nobody passes, an answer nobody reads, a layer with one caller.

All callers have to be proven known (AlreadyThere.all_callers), otherwise nothing is said.

    unneeded = Unneeded(known)
    for one in unneeded.parameters("app/views.py", before, lost): ...
    for one in unneeded.returns("app/views.py", lines): ..."""
import bisect
from collections import Counter, namedtuple

from raccode.core import MIGRATION_FILE_PATTERN, is_test_file
from raccode.flow.api import FUNCTIONS as FUNCTION_KINDS, last_name as end_of_name
from raccode.flow.conditions import constant_of
from raccode.flow.project import has_star_arguments, own_node
from raccode.rules.contracts import result_with_default
from raccode.rules.decided import is_named_in_tests
from raccode.rules.unused import MINIMUM_FACADE_FUNCTIONS, is_needless_name
from raccode.syntax import ast

SWITCHES = (None, True, False, 0, "")
MINIMUM_ROW = 4                     # so many other functions named alike with the same option keep their one form
ASSIGNMENTS = (ast.Assign, ast.AnnAssign, ast.AugAssign)
MAXIMUM_KNOWN_CALLERS = 40
SMALL_MATTERS = frozenset(("warning", "warn", "info", "debug"))      # log.warning(): the author calls it no failure

Unneeded_ = namedtuple("Unneeded_", "path line function owner name kind value callers tests")
# kind: "switch" (None, True, False, 0, "" by default), "failure", "return", "second-name", "layer"; callers, tests: [(path, line)]


class Unneeded:
    def __init__(self, known):
        self.known, self.model, self.engine = known, known.model, known.engine

    def parameters(self, path, before=None, lost=frozenset()):
        """before: the syntax tree of the file at the base or a function that reads it, None for a new file; lost: {(function name, parameter)} of the calls
        this branch took the argument from. Only parameters that are new or lost a caller. Another default (limit=20) names an
        amount, and a parameter the tests pass is made for them: both stay. So does one the function only hands on: without it no code goes away."""
        module, found = self._module(path), []
        if module is None:
            return found
        offers = [function for function in module.functions if any(is_switch(default) for _, default in optional_parameters(function))]
        old = parameters_of(before() if callable(before) else before) if offers else {}
        lost_places = {}
        for name, count in lost if offers else ():
            if count.isdigit():
                lost_places[name] = max(int(count), lost_places.get(name, 0))
        for function in offers:
            owner = module.class_of(function)
            name = owner.name if owner is not None and function.name == "__init__" else function.name
            mark = (owner.name if owner is not None else "", function.name)
            named = function.args.posonlyargs + function.args.args
            given = lost_places.get(name, 0) + (owner is not None)      # places a lost call filled
            wanted = [one for one in optional_parameters(function) if (name, one[0].arg) in lost or one[0].arg not in old.get(mark, ())
                      or any(each is one[0] for each in named[:given])]
            wanted = [one for one in wanted if is_switch(one[1]) and waits_for_another_value(module, function, one[0].arg, constant_of(one[1])[0])]
            calls = self._calls(module, function) if wanted and not self._has_a_given_head(module, function, owner) else None
            if calls is None:
                continue
            for argument, default in wanted:
                if not any(argument.arg in given for _, given in calls):
                    found.append(Unneeded_(path, argument.lineno, function, owner, argument.arg, "switch", " ".join(ast.unparse(default).split()),
                                           places(site for site, _ in calls if not is_test_file(site.file)), []))
        return found

    def returns(self, path, lines=None):
        """Answers like True, False, 1 or the own argument. A function that gives the object it made or a count back offers it to
        later callers: that is no mistake."""
        module, found = self._module(path), []
        if module is None:
            return found
        for function in module.functions:
            values = [one for one in module.scope_nodes(function, ast.Return)]
            if lines is not None and lines.isdisjoint([function.lineno] + [one.lineno for one in values]):
                continue
            if not values or not all(is_plain_answer(function, one.value) for one in values):
                continue
            if any(module.scope_nodes(function, ast.Yield, ast.YieldFrom)) or all(is_own(function, one.value) for one in values):
                continue
            calls = self._calls(module, function)
            if calls is None:
                continue
            read, unread = [], []
            for site, _ in calls:
                (unread if self._is_dropped(site) else read).append(site)
            if any(not is_test_file(site.file) for site in read):
                continue
            owner = module.class_of(function)
            is_failure = not read and tells_failure(module, function, values)
            found.append(Unneeded_(path, values[0].lineno, function, owner, function.name, "failure" if is_failure else "return", " ".join(ast.unparse(values[0].value).split()),
                                   places(one for one in unread if not is_test_file(one.file)), places(read)))
        return found

    def layers(self, path, lines=None):
        """A function that only gives its own arguments on to another function of the project, and one place calls it. A public method
        is the face of its class, and a constant argument gives the call a meaning: both stay."""
        module, found = self._module(path), []
        if module is None:
            return found
        for function in module.functions:
            if lines is not None and function.lineno not in lines or function.decorator_list or function.name.startswith("__") or isinstance(module.parent.get(id(function)), FUNCTION_KINDS):
                continue
            call = forwarded(function)
            if call is None or module.class_of(function) is not None and not function.name.startswith("_"):
                continue
            targets = [one for one in self.model.resolve_call(call, path) if one.node is not None and one.name != "__init__"]
            if len(targets) != 1 or targets[0].node is function or targets[0].name == function.name:
                continue
            if targets[0].name.startswith("_") and not function.name.startswith("_") or has_siblings(module, function) or is_facade(module, function) or has_another_like_it(module, function):
                continue                    # the public name of a private helper; one of register_routes(), register_static(), ...
            calls = self._calls(module, function)
            real = [site for site, _ in calls or () if not is_test_file(site.file)]
            if calls is None or len(real) != 1 or len(calls) > 1 or self._is_in_the_way(module, function, call, targets[0], real[0]) or self._is_a_habit(
                    function, path, targets[0]) or is_named_in_tests(self.model, function.name):
                continue
            owner = module.class_of(function)
            found.append(Unneeded_(path, function.lineno, function, owner, function.name, "second-name" if is_needless_name(path, function, ast.unparse(call.func)) else "layer", ast.unparse(call.func), places(real), []))
        return found

    def _is_in_the_way(self, module, function, call, target, site):
        """The caller cannot call the target itself: it is private to the other module, its name means something else there, or the answer has to be awaited."""
        parts = [one.id if isinstance(one, ast.Name) else one.attr for one in ast.walk(call.func) if isinstance(one, (ast.Name, ast.Attribute))]
        if isinstance(function, ast.AsyncFunctionDef) and not isinstance(target.node, ast.AsyncFunctionDef):
            return True
        if len(parts) > 1 and parts[-1] in {one.arg for one in function.args.args[module.class_of(function) is not None:]}:
            return True                     # rows_of(shelf, day): return shelf.rows(day): it says which method of a given object is the step
        if module.path.endswith("__init__.py") and not function.name.startswith("_"):
            return True                     # the name a package gives to the outside
        if site.file != module.path and any(one.startswith("_") for one in parts):
            return True
        owner = self.engine.module(site.file)
        above = own_node(owner, site.node) if owner is not None else None
        while above is not None and not isinstance(above, FUNCTION_KINDS):
            above = owner.parent.get(id(above))
        return above is not None and parts[-1] not in ("self", "cls") and any(isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store) and one.id == parts[-1] or isinstance(one, ast.arg) and one.arg == parts[-1]
                                                                              for one in ast.walk(above))

    def _is_a_habit(self, function, path, target):
        """Another function of the project does nothing but call the same one, or begins with it and takes the same: a row of names for one thing, where one less
        makes the others stand alone."""
        sites = self.model.calls_named(target.name)
        if len(sites) > MAXIMUM_KNOWN_CALLERS:
            return False
        for site in sites:
            owner = self.engine.module(site.file)
            node = own_node(owner, site.node) if owner is not None else None
            above = owner.parent.get(id(node)) if node is not None else None
            while above is not None and isinstance(above, (ast.Await, ast.Return, ast.Expr)):
                above = owner.parent.get(id(above))
            if isinstance(above, FUNCTION_KINDS) and (site.file, above.lineno) != (path, function.lineno) and (only_call(above) is node or is_variant(function, above, node)) and target in self.model.resolve_call(site.node, site.file):
                return True
        return False

    def _has_a_given_head(self, module, function, owner):
        """The constructor of a class with a library class above it, or one that takes **options: others decide what it is given."""
        if function.name != "__init__" or owner is None:
            return False
        info = self.model.class_info(owner, file=module.path)
        return function.args.kwarg is not None or info is None or info.unknown_base or any(
            not hasattr(one, "own_methods") and getattr(one, "name", "") != "builtins.object" for one in info.mro)

    def _module(self, path):
        if is_test_file(path) or MIGRATION_FILE_PATTERN.search(path):
            return None
        return self.engine.module(path)

    def _calls(self, module, function):
        """[(call site, names of the parameters it gives)] of every caller, one of them outside of the tests; None when others are possible."""
        info = self.model.function_info(function, module.path)
        if info is None or function.name.startswith("__") and function.name != "__init__" or self.known.is_public(module, function):
            return None
        if info.cls is not None and function.name != "__init__" and (self.model.overrides(info) or any(function.name in one.own_methods for one in self.model.subclasses(info.cls)) or info.cls.unknown_base):
            return None
        sites, unknown = self.known.all_callers(info)
        if unknown or len(sites) > MAXIMUM_KNOWN_CALLERS or all(is_test_file(site.file) for site in sites):
            return None
        found = []
        for site in sites:
            names = self.known._names_for(site.node, function, False, info.cls is not None)
            if names is None:
                return None
            found.append((site, set(names)))
        return found

    def _is_dropped(self, site):
        owner = self.engine.module(site.file)
        call = own_node(owner, site.node) if owner is not None else None
        above = owner.parent.get(id(call)) if call is not None else None
        if isinstance(above, ast.Await):
            above = owner.parent.get(id(above))
        return isinstance(above, ast.Expr)


def waits_for_another_value(module, function, name, default):
    """Some code of the function runs only when a caller passes the parameter: a branch, or the given value in `site or SITE`. A row of functions with the same
    option (log_create(actor=None), log_submit(actor=None)) keeps its one form for the sake of the second."""
    waiting = what_never_runs(function, name, default)
    if "branch" in waiting and has_a_row_with(module, function, name, default):
        return False
    return "branch" in waiting or "value" in waiting and not any(
        one is not function and any(argument.arg == name for argument, _ in optional_parameters(one)) for one in module.functions)


def has_a_row_with(module, function, name, default):
    """open_list(closing=False), open_group(closing=False) and more of them: the row has one form, and one function without the option breaks it."""
    alike = [one for one in module.functions if one is not function and is_named_like(function, one) and any(
        argument.arg == name and constant_of(given) == (default,) for argument, given in optional_parameters(one))]
    return len(alike) >= MINIMUM_ROW


def is_named_like(function, other):
    words, others = function.name.strip("_").split("_"), other.name.strip("_").split("_")
    return min(len(words), len(others)) > 1 and (words[0] == others[0] or words[-1] == others[-1])


def what_never_runs(function, name, default):
    """{"branch", "value"} of the code that waits for another value than the default. `if site is None: site = SITE` always runs, nothing waits there. After the
    function sets the name anew the default says nothing."""
    nodes = [node for statement in function.body for node in ast.walk(statement)]
    ends = {id(one): node.end_lineno for node in nodes if isinstance(node, ASSIGNMENTS) for one in ast.walk(node)}
    renewed = min((ends.get(id(node), node.lineno) for node in nodes if isinstance(node, ast.Name) and node.id == name and not isinstance(node.ctx, ast.Load)), default=function.end_lineno)
    found = set()
    for node in nodes:
        if isinstance(node, (ast.If, ast.While, ast.IfExp)) and node.lineno <= renewed:
            answer = result_with_default(node.test, name, default)
            waiting = node.body if answer is False else node.orelse if answer else None
            if isinstance(waiting, ast.Name) and waiting.id == name:
                found.add("value")          # SITE if site is None else site
            elif waiting or answer and isinstance(node, ast.If) and isinstance(node.body[-1], (ast.Return, ast.Raise)):
                found.add("branch")         # if site is None: return SITE, and more lines for a given one
        elif isinstance(node, ast.BoolOp) and node.lineno <= renewed:
            first = node.values[0]
            answer = result_with_default(first, name, default)
            if answer is False and isinstance(node.op, ast.And):
                found.add("branch")
            elif answer is False and isinstance(first, ast.Name):
                found.add("value")
    return found


def has_siblings(module, function):
    """Another function of the module starts or ends with the same word: a set of steps that is read by its names."""
    words = function.name.strip("_").split("_")
    others = [one.name.strip("_").split("_") for one in module.functions if one is not function]
    if len(words) == 1 and any(not short.islower() and longer.startswith(short) and longer[len(short):][:1].isupper() for one in others if len(one) == 1 for short, longer in [sorted((words[0], one[0]), key=len)]):
        return True                         # rowLimit, rowLimitNames: two names of one thing
    return len(words) > 1 and any(len(other) > 1 and (other[0] == words[0] or other[-1] == words[-1]) for other in others)


def is_facade(module, function):
    """The class or the module gives several calls on in this way: it is the face of what lies behind it, and one method less makes it uneven. In a module only
    those over one object count, a file has wrappers of many things."""
    owner = module.class_of(function)
    calls = [call for call in map(forwarded, (one for one in (owner or module.tree).body if isinstance(one, FUNCTION_KINDS))) if call is not None]
    if owner is None:
        mine = forwarded(function).func
        calls = [call for call in calls if isinstance(mine, ast.Attribute) and isinstance(call.func, ast.Attribute) and ast.dump(call.func.value) == ast.dump(mine.value)]
    return len(calls) >= MINIMUM_FACADE_FUNCTIONS


def has_another_like_it(module, function):
    """The module or the class has another private function that only passes its parameters on: a habit of the file, not a name left over."""
    owner = module.class_of(function)
    return any(one is not function and isinstance(one, FUNCTION_KINDS) and one.name.startswith("_") and forwarded(one) is not None for one in (owner or module.tree).body)


def forwarded(function):
    """The only call of a body that gives nothing but its parameters on; None for a body that does more."""
    if ast.get_docstring(function) is not None:
        return None                         # the text says what the name adds
    body = function.body
    value = body[0].value if len(body) == 1 and isinstance(body[0], (ast.Return, ast.Expr)) else None
    call = value.value if isinstance(value, ast.Await) else value
    if not isinstance(call, ast.Call) or has_star_arguments(call) or any(isinstance(one, (ast.Call, ast.Subscript)) for one in ast.walk(call.func)):
        return None                         # Code.from_text(text).date(): the work is done on the way to the call
    given = call.args + [word.value for word in call.keywords]
    own = {one.arg for one in function.args.posonlyargs + function.args.args + function.args.kwonlyargs}
    if not all(isinstance(one, ast.Name) and one.id in own for one in given) or any(word.arg != word.value.id for word in call.keywords):
        return None                         # keep_rights=copy_rights: the function gives the argument another meaning
    return call


def only_call(function):
    """The call a body consists of; imports and the text of the function do not count. A constant argument gives the call a meaning of its own."""
    body = [one for one in function.body if not isinstance(one, (ast.Import, ast.ImportFrom)) and not (isinstance(one, ast.Expr) and isinstance(one.value, ast.Constant))]
    value = body[0].value if len(body) == 1 and isinstance(body[0], (ast.Return, ast.Expr)) else None
    call = value.value if isinstance(value, ast.Await) else value
    return call if isinstance(call, ast.Call) and not any(isinstance(one, ast.Constant) for one in call.args + [word.value for word in call.keywords]) else None


def is_variant(function, other, call):
    """send_day(row): send(row); send_week(row): send(row), and more: the other one takes the same and begins with the same call."""
    names = [one.arg for one in other.args.args]
    return bool(names) and names == [one.arg for one in function.args.args] and any(one is call for one in ast.walk(other.body[0])) and sorted(ast.unparse(one) for one in call.args) == sorted(names)


def tells_failure(module, function, values):
    """Any error is caught and becomes False, and another way gives another answer: the function hides that its work failed. A False without an error behind it is
    mostly "there was nothing to do", which nobody has to read; so is a named error the function expects, and one it only warns of."""
    told = [constant_of(one.value) for one in values]
    others = any(one is not None and one != (False,) for one in told) or any(one.value is None for one in module.scope_nodes(function, ast.Return))
    return others and any(_hides_any_error(handler) and any(isinstance(one, ast.Return) and one.value is not None and constant_of(one.value) == (False,) for one in ast.walk(handler))
                          for handler in module.scope_nodes(function, ast.ExceptHandler))


def _hides_any_error(handler):
    kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(one is None or isinstance(one, ast.Name) and one.id in ("Exception", "BaseException") for one in kinds) and not any(
        isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute) and one.func.attr in SMALL_MATTERS for one in ast.walk(handler))


def is_switch(default):
    told = constant_of(default)
    return told is not None and any(told[0] is one or told[0] == one and type(told[0]) is type(one) for one in SWITCHES)


def is_plain_answer(function, value):
    """A constant but None, or a parameter the function never sets anew."""
    told = constant_of(value) if value is not None else None
    if told is not None:
        return told[0] is not None
    return isinstance(value, ast.Name) and value.id in {one.arg for one in function.args.posonlyargs + function.args.args + function.args.kwonlyargs} and not any(
        isinstance(one, ast.Name) and one.id == value.id and isinstance(one.ctx, ast.Store) for one in ast.walk(function))


def is_own(function, value):
    """return self: the caller may go on with it, it is no result."""
    first = (function.args.posonlyargs + function.args.args)[:1]
    return isinstance(value, ast.Name) and bool(first) and value.id == first[0].arg and value.id in ("self", "cls")


def places(sites):
    return sorted((site.file, site.node.lineno) for site in sites)


def optional_parameters(function):
    """[(argument, default)]"""
    named = function.args.posonlyargs + function.args.args
    found = list(zip(named[len(named) - len(function.args.defaults):], function.args.defaults))
    return found + [(one, default) for one, default in zip(function.args.kwonlyargs, function.args.kw_defaults) if default is not None]


def parameters_of(tree):
    """{(class, function): names of the parameters}; a function inside another one stands under its own name."""
    found, methods = {}, {}
    nodes = list(ast.walk(tree)) if tree is not None else []
    for node in nodes:
        if isinstance(node, ast.ClassDef):
            methods.update({id(one): node.name for one in node.body if isinstance(one, FUNCTION_KINDS)})
    for one in nodes:
        if isinstance(one, FUNCTION_KINDS):
            found.setdefault((methods.get(id(one), ""), one.name), set()).update(each.arg for each in one.args.posonlyargs + one.args.args + one.args.kwonlyargs)
    return found


def lost_arguments(before, after):
    """{(function name, parameter)} a call gives by its name in the trees of the base and not as often in those of the branch;
    (function name, "2") for a call with two arguments without names."""
    return lost_of(*(arguments_given(calls_of(tree) for tree in trees if tree is not None) for trees in (before, after)))


def lost_of(before, after):
    return {pair for pair, _ in (before - after).items() if pair[0]}


def calls_of(tree):
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call)]


def arguments_given(calls_by_file):
    found = Counter()
    for calls in calls_by_file:
        for node in calls:
            if node.args or node.keywords:
                name = end_of_name(node)
                found.update((name, word.arg) for word in node.keywords if word.arg)
                if node.args:
                    found[name, str(len(node.args))] += 1
    return found


def touched(nodes, spans):
    """The nodes a branch changed. spans: [(first, last)] of the changed lines, (5, 4) for a place between the lines 4 and 5 where the
    other version has lines. What stands wholly outside of them is the same in both versions."""
    firsts = [first for first, _ in spans]
    found = []
    for node in nodes:
        place = bisect.bisect_right(firsts, node.end_lineno) - 1           # the last span that begins in the node or above it
        if place >= 0 and (spans[place][1] >= node.lineno if spans[place][1] >= firsts[place] else firsts[place] > node.lineno):
            found.append(node)
    return found
