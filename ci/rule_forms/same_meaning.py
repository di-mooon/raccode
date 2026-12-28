"""Transformations that keep the meaning: the finding has to stay.

Each one takes a Case and returns a Variant or a list of them; NotApplicable when there is nothing to change or the
meaning would not surely stay. ci/unit/test_rule_forms_check.py runs the code before and after and compares what it did."""
import ast
import re
import sys

from rule_forms.source import (BUILTINS, COMPREHENSIONS, FUNCTIONS, LOOPS, SCOPES, SUSPENDS, Edit, NotApplicable, bound_names,
                               free_names, fresh_name, grouped, has_calls, is_load, item_of, local_names, need, outer_names,
                               own_nodes, parameters, stored_names, wrapped)

SIMPLE_VALUES = (ast.Name, ast.Constant, ast.Lambda, ast.Starred)
TRANSFORMATIONS = {}


def transformation(name):
    def register(function):
        TRANSFORMATIONS[name] = function
        return function
    return register


# shared parts
def value_field(statement):
    """The expression a statement evaluates first and completely before anything else."""
    if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Return, ast.Expr)):
        if isinstance(statement, ast.AugAssign):
            need(isinstance(statement.target, ast.Name))
        return statement.value
    if isinstance(statement, (ast.For, ast.AsyncFor)):
        return statement.iter
    if isinstance(statement, ast.If):
        return statement.test
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        return statement.items[0].context_expr
    if isinstance(statement, ast.Raise):
        return statement.exc
    return None


def usable_value(case):
    """The value of the marked statement in a function; an elif is no statement of its own."""
    text, statement = case.text, case.statement
    function = in_function(case)
    value = value_field(statement)
    need(value is not None)
    if isinstance(statement, ast.If):
        need(text.of(statement).startswith("if"))
    if isinstance(statement, ast.AugAssign):
        need(statement.target.id not in outer_names(function))
    text.line_start(statement)
    return value


def in_function(case, statement=None):
    """The function whose names the statement binds; no statement of a class body and no name of another scope."""
    text, function, statement = case.text, case.function, statement or case.statement
    need(function is not None and statement is not function and isinstance(statement, ast.stmt))
    need(text.scope_of(statement) is function)
    return function


def is_in_try(case, node):
    """A handler or a finally of the function may see what was done before an error."""
    for item in case.text.ancestors(node):
        if item is case.function:
            return False
        if isinstance(item, (ast.Try, ast.With, ast.AsyncWith) + ((ast.TryStar,) if hasattr(ast, "TryStar") else ())):
            return True
    return False


def before(case, statement, line, is_place=True):
    """An edit that puts lines before a statement, with its indentation."""
    if "\n" in line:
        for node in ast.walk(ast.parse(line)):   # an indentation inside of a text would change it
            need(not (isinstance(node, (ast.Constant, ast.JoinedStr)) and node.lineno != node.end_lineno))
    start = case.text.line_start(statement)
    indent = case.text.indent(statement)
    return Edit(start, start, "".join(indent + item + "\n" for item in line.split("\n")), is_place)


def path_to(value, node):
    """The nodes from the value of a statement down to one of its parts."""
    if value is node:
        return [node]
    for child in ast.iter_child_nodes(value):
        below = path_to(child, node)
        if below:
            return [value] + below
    return []


def earlier_parts(value, node):
    """What runs before a part of an expression; NotApplicable when the part does not always run exactly once."""
    path, parts = path_to(value, node), []
    need(path)
    for item, below in zip(path, path[1:]):
        if isinstance(item, ast.Lambda):
            raise NotApplicable
        if isinstance(item, COMPREHENSIONS):
            need(below is item.generators[0])
        elif isinstance(item, ast.comprehension):
            need(below is item.iter)
        elif isinstance(item, ast.IfExp):
            need(below is item.test)
        elif isinstance(item, ast.BoolOp):
            need(below is item.values[0])
        elif isinstance(item, ast.Compare):
            need(below is item.left or below is item.comparators[0])
            parts += [item.left] if below is not item.left else []
        elif isinstance(item, ast.Dict):
            for key, given in zip(item.keys, item.values):
                if below is key:
                    break
                parts += [key] if key is not None else []
                if below is given:
                    break
                parts.append(given)
        elif isinstance(item, ast.Call):
            given = list(item.args) + list(item.keywords)
            need(below is item.func or not any(isinstance(one, ast.Starred) or isinstance(one, ast.keyword) and one.arg is None for one in given))
            if below is not item.func:
                parts += [item.func] + given[:given.index(below)]
        else:
            for child in ast.iter_child_nodes(item):
                if child is below:
                    break
                parts.append(child)
    return parts


def runs_code(node):
    return any(isinstance(item, (ast.Call, ast.NamedExpr) + SUSPENDS) for item in ast.walk(node))


def reads_state(case, node, is_called=False):
    """An attribute or an item that a call may change: not a member of an import or of a class of the module, not a method."""
    if isinstance(node, ast.Call):
        return reads_state(case, node.func, True) or any(reads_state(case, item) for item in node.args + node.keywords)
    if isinstance(node, ast.Attribute):
        root = node
        while isinstance(root, ast.Attribute):
            root = root.value
        if isinstance(root, ast.Name) and root.id not in local_names(case.function) and (root.id in case.imports or root.id in case.module_names()):
            return False
        return not is_called or reads_state(case, node.value)
    if isinstance(node, ast.Subscript):
        return True
    return any(reads_state(case, item) for item in ast.iter_child_nodes(node))


def is_independent(case, earlier, moved):
    """The moved part may run before the earlier ones: none of them sees what the other did."""
    moved = moved if isinstance(moved, list) else [moved]
    if any(isinstance(item, ast.NamedExpr) for part in earlier + moved for item in ast.walk(part)):
        return False
    if any(runs_code(item) for item in earlier):
        return not any(runs_code(item) or reads_state(case, item) for item in moved)
    return not (any(runs_code(item) for item in moved) and any(reads_state(case, item) for item in earlier))


def can_move_out(case, value, node):
    """The part may be computed in a statement before the one that holds it."""
    try:
        return is_independent(case, earlier_parts(value, node), node) and not case.text.is_in_f_string(node)
    except NotApplicable:
        return False


def is_surely_bound(case, name, statement):
    """The name has a value whenever the statement runs: a parameter, or bound before it on every way."""
    text, function = case.text, case.function
    if any(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Del) for node in ast.walk(function)):
        return False
    if name in parameters(function):
        return True
    node = statement
    while node is not function:
        parent = text.parents[node]
        if isinstance(parent, (ast.For, ast.AsyncFor)) and node in parent.body and name in bound_names(parent.target):
            return True
        if isinstance(parent, (ast.With, ast.AsyncWith)) and any(item.optional_vars is not None and name in bound_names(item.optional_vars) for item in parent.items):
            return True
        if isinstance(parent, ast.ExceptHandler) and parent.name == name:
            return True
        for field in ("body", "orelse", "finalbody", "handlers"):
            block = getattr(parent, field, None)
            if isinstance(block, list) and node in block and field != "handlers":
                for item in block[:block.index(node)]:
                    if isinstance(item, (ast.Assign, ast.AnnAssign, ast.Import, ast.ImportFrom) + FUNCTIONS + (ast.ClassDef,)) \
                            and not (isinstance(item, ast.AnnAssign) and item.value is None):
                        if name in stored_names([part for target in getattr(item, "targets", [getattr(item, "target", item)]) for part in ast.walk(target)]
                                                if isinstance(item, (ast.Assign, ast.AnnAssign)) else [item]):
                            return True
        node = parent
    return False


EAGER = ("any", "all", "sum", "list", "set", "dict", "tuple", "sorted", "min", "max", "join", "frozenset")


def binds_late(case, nodes):
    """A lambda, a function or a generator in the code keeps a name of the function that gets another value later."""
    function, text = case.function, case.text
    known = local_names(function)
    for root in nodes:
        for node in ast.walk(root):
            if not isinstance(node, FUNCTIONS + (ast.Lambda, ast.GeneratorExp)):
                continue
            call = text.parents.get(node)
            if isinstance(node, ast.GeneratorExp) and isinstance(call, ast.Call) \
                    and getattr(call.func, "id", getattr(call.func, "attr", "")) in EAGER:
                continue
            for name in set(free_names(node)) & known:
                stores = [item for item in ast.walk(function) if isinstance(item, ast.Name) and item.id == name and not is_load(item)]
                if len(stores) + (name in parameters(function)) != 1 or name in outer_names(function):
                    return True
                if stores and any(isinstance(item, LOOPS) for item in text.ancestors(stores[0]) if function in text.ancestors(item)):
                    return True
    return False


def plain(node):
    """No await, yield, walrus or super() in it: it can move to another function."""
    for item in ast.walk(node):
        if isinstance(item, SUSPENDS + (ast.NamedExpr,)):
            return False
        if isinstance(item, ast.Name) and item.id in ("super", "locals", "__class__"):
            return False
    return True


# 1. names
@transformation("rename-locals")
def rename_locals(case):
    text, function = case.text, in_function(case)
    given = set(parameters(function))
    names = {node.id for node in own_nodes(function) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)} - given
    inside = [node for item in function.body for node in ast.walk(item)]   # not the decorators, defaults and annotations
    fixed = outer_names(function)
    for node in inside:
        if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            fixed.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            fixed.add(node.rest)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            fixed.update((item.asname or item.name.split(".")[0]) for item in node.names)
        elif isinstance(node, SCOPES):
            fixed.update(parameters(node) if not isinstance(node, ast.ClassDef) else bound_names(node))
            fixed.add(getattr(node, "name", ""))
            if isinstance(node, FUNCTIONS):
                fixed.update(local_names(node))
        elif isinstance(node, COMPREHENSIONS):
            fixed.update(name for item in node.generators for name in bound_names(item.target))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            need(node.func.id not in ("locals", "vars", "eval", "exec"))
        elif isinstance(node, ast.Name) and text.is_in_f_string(node):
            need(sys.version_info >= (3, 12))   # positions inside of an f-string are wrong before
            if text.is_in_debug_text(node):
                fixed.add(node.id)
    names = sorted(names - fixed)
    need(names)
    new = {}
    for number, name in enumerate(names, 1):
        new[name] = fresh_name(text, "value_" + "abcdefghijklmnopqrstuvwxyz"[(number - 1) % 26] * ((number - 1) // 26 + 1))
    return case.variant("rename-locals", [Edit(text.start(node), text.end(node), new[node.id], False)
                                          for node in inside if isinstance(node, ast.Name) and node.id in new])


# 2. variables
@transformation("extract-value")
def extract_value(case):
    """x = V -> found = V; x = found. return V, for ... in V, if V, with V likewise."""
    text, statement = case.text, case.statement
    value = usable_value(case)
    need(not isinstance(value, SIMPLE_VALUES) and not isinstance(value, ast.Yield))
    name = fresh_name(text, "found", "outcome", "taken")
    line = "{} = {}".format(name, wrapped(text, value))
    if isinstance(statement, ast.Expr):
        return case.variant("extract-value", [Edit(text.start(statement), text.start(statement), name + " = ")])
    return case.variant("extract-value", [before(case, statement, line), Edit(text.start(value), text.end(value), name)])


@transformation("extract-argument")
def extract_argument(case):
    """f(a(), b) -> given = a(); f(given, b)."""
    text, statement = case.text, case.statement
    value = usable_value(case)
    for node in sorted((item for item in ast.walk(value) if isinstance(item, ast.Call)), key=lambda item: item.end_col_offset, reverse=True):
        for argument in list(node.args) + [item.value for item in node.keywords if item.arg]:
            if isinstance(argument, SIMPLE_VALUES + (ast.GeneratorExp,)) or not plain(argument):
                continue
            if not can_move_out(case, value, argument):
                continue
            name = fresh_name(text, "given", "passed")
            return case.variant("extract-argument", [
                before(case, statement, "{} = {}".format(name, wrapped(text, argument))),
                Edit(text.start(argument), text.end(argument), name)])
    raise NotApplicable


def receivers(value):
    """Receivers of the calls and attributes of a chain, the outermost first."""
    node = value
    while True:
        if isinstance(node, ast.Await):
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, (ast.Attribute, ast.Subscript)):
            node = node.value
            yield node
        else:
            return


@transformation("split-chain")
def split_chain(case):
    """Order.objects.filter(a).first() -> rows = Order.objects.filter(a); rows.first()."""
    text, statement = case.text, case.statement
    value = usable_value(case)
    found = [node for call in ast.walk(value) if isinstance(call, ast.Call) for node in receivers(call)
             if isinstance(node, ast.Call) and can_move_out(case, value, node)]
    need(found and plain(found[0]))
    node = found[0]
    name = fresh_name(text, "rows", "chain")
    return case.variant("split-chain", [before(case, statement, "{} = {}".format(name, wrapped(text, node))),
                                        Edit(text.start(node), text.end(node), name)])


@transformation("alias-receiver")
def alias_receiver(case):
    """Order.objects.get(...) -> manager = Order.objects; manager.get(...)."""
    text, statement = case.text, case.statement
    value = usable_value(case)
    for call in ast.walk(value):
        if not isinstance(call, ast.Call):
            continue
        for node in receivers(call):
            root = node
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(node, ast.Attribute) and isinstance(root, ast.Name) and can_move_out(case, value, node):
                need(root.id not in case.imports or not isinstance(case.imports[root.id][0], ast.Import))
                name = fresh_name(text, "holder", "alias")
                return case.variant("alias-receiver", [before(case, statement, "{} = {}".format(name, wrapped(text, node))),
                                                       Edit(text.start(node), text.end(node), name)])
    raise NotApplicable


@transformation("inline-variable")
def inline_variable(case):
    """x = V; f(x) -> f(V), when x is used only there."""
    text, statement, function = case.text, case.statement, in_function(case)
    block, index = text.block_of(statement)
    for first, second in ((index, index + 1), (index - 1, index)):
        if first < 0 or second >= len(block):
            continue
        source, target = block[first], block[second]
        if not (isinstance(source, ast.Assign) and len(source.targets) == 1 and isinstance(source.targets[0], ast.Name)):
            continue
        name = source.targets[0].id
        uses = [node for node in ast.walk(function) if isinstance(node, ast.Name) and node.id == name]
        try:
            value = value_field(target)
        except NotApplicable:
            continue
        if value is None or isinstance(target, ast.AugAssign) or len(uses) != 2 or name in outer_names(function) or name in parameters(function) \
                or isinstance(target, ast.If) and not text.of(target).startswith("if"):
            continue
        use = next((node for node in uses if is_load(node)), None)
        if use is None or text.is_in_f_string(use) or not path_to(value, use):
            continue
        if isinstance(source.value, SUSPENDS + (ast.Starred,)) or text.has_multiline_text(text.start(source), text.end(source)):
            continue
        try:
            if not is_independent(case, earlier_parts(value, use), source.value):
                continue
        except NotApplicable:
            continue
        return case.variant("inline-variable", [Edit(text.line_start(source), text.line_end(source), ""),
                                                Edit(text.start(use), text.end(use), grouped(text, source.value))])
    raise NotApplicable


# 3. another function
def moved_parameters(case, nodes):
    """(names of the functions around the code that it takes, other names it takes)."""
    text, known = case.text, set(local_names(case.function))
    for item in text.ancestors(case.function):   # a function around it: its names have to be handed on as well
        if isinstance(item, FUNCTIONS):
            known |= local_names(item)
    names = free_names(nodes)
    taken = [name for name in names if name in known]
    own = local_names(case.function)
    need(all(is_surely_bound(case, name, case.statement) for name in taken if name in own))
    need(not binds_late(case, nodes if isinstance(nodes, list) else [nodes]))
    need(not set(taken) & outer_names(case.function))
    return taken, [name for name in names if name not in known]


def helper_place(case):
    """Offset before the top level statement that holds the finding."""
    return case.text.line_start(case.text.top_level(case.statement))


@transformation("helper-same-module")
def helper_same_module(case):
    """x = V(a, b) -> x = _part(a, b), and _part returns V(a, b)."""
    text = case.text
    value = usable_value(case)
    need(plain(value) and not isinstance(value, SIMPLE_VALUES) and has_calls(value))
    taken, _ = moved_parameters(case, value)
    need("self" not in taken and "cls" not in taken and not text.has_multiline_text(text.start(value), text.end(value)))
    name = fresh_name(text, "_part", "_step")
    place = helper_place(case)
    code = "def {}({}):\n    return {}\n\n\n".format(name, ", ".join(taken), wrapped(text, value))
    return case.variant("helper-same-module", [Edit(place, place, code), Edit(
        text.start(value), text.end(value), "{}({})".format(name, ", ".join(taken)))])


@transformation("helper-same-class")
def helper_same_class(case):
    text = case.text
    value = usable_value(case)
    function = case.function
    need(isinstance(text.parents.get(function), ast.ClassDef) and plain(value) and has_calls(value))
    need(parameters(function)[:1] == ["self"] and not text.has_multiline_text(text.start(value), text.end(value)))
    taken, _ = moved_parameters(case, value)
    others = [name for name in taken if name != "self"]
    name = fresh_name(text, "_part", "_step")
    place, indent = text.line_start(function), text.indent(function)
    code = "{0}def {1}({2}):\n{0}    return {3}\n\n".format(indent, name, ", ".join(["self"] + others), wrapped(text, value))
    return case.variant("helper-same-class", [Edit(place, place, code), Edit(
        text.start(value), text.end(value), "self.{}({})".format(name, ", ".join(others)))])


@transformation("helper-other-module")
def helper_other_module(case):
    text = case.text
    value = usable_value(case)
    need(plain(value) and not isinstance(value, SIMPLE_VALUES) and has_calls(value) and "/" in case.path)
    need(not text.has_multiline_text(text.start(value), text.end(value)))
    taken, others = moved_parameters(case, value)
    need("self" not in taken and "cls" not in taken)
    path, module = case.neighbour_module("steps")
    lines = case.import_lines([name for name in others if name not in BUILTINS or name.startswith("__")])   # NotApplicable when it is no import
    code = "{}\n\n\ndef part({}):\n    return {}\n".format("\n".join(lines), ", ".join(taken), wrapped(text, value)).lstrip("\n")
    name = fresh_name(text, "part")
    alias = "" if name == "part" else " as " + name
    return case.variant("helper-other-module", [
        case.import_edit("from {} import part{}".format(module, alias)),
        Edit(text.start(value), text.end(value), "{}({})".format(name, ", ".join(taken)))], {path: code}, [path])


@transformation("move-body")
def move_body(case):
    """def f(a): BODY -> def f(a): return _f(a); def _f(a): BODY."""
    text, function = case.text, case.function
    need(function is not None and not isinstance(function, ast.AsyncFunctionDef))
    given = function.args
    need(not (given.vararg or given.kwarg or given.posonlyargs or given.kwonlyargs))
    body = function.body
    if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    need(body and not any(isinstance(node, SUSPENDS) for node in own_nodes(function)))   # a generator has to stay one
    need(not any(isinstance(node, ast.Name) and node.id in ("super", "locals", "__class__") for item in body for node in ast.walk(item)))
    names = parameters(function)
    owner = text.parents.get(function)
    is_method = isinstance(owner, ast.ClassDef)
    need(isinstance(owner, ast.Module) or is_method and names[:1] == ["self"])
    need(not any(ast.unparse(item).split(".")[-1] in ("staticmethod", "classmethod") for item in function.decorator_list))
    new = fresh_name(text, "_" + function.name.strip("_") + "_steps")
    indent = text.indent(function)
    begin, end = text.line_start(body[0]), text.line_end(body[-1])
    place = text.line_start(function)
    call = "{}{}({})".format("self." if is_method else "", new, ", ".join(names[1:] if is_method else names))
    code = "{}def {}({}):\n{}{}".format(indent, new, ", ".join(names), text.between(begin, end), "\n" if is_method else "\n\n")
    return case.variant("move-body", [Edit(place, place, code), Edit(begin, end, "{}    return {}\n".format(indent, call))])


@transformation("helper-loop-body")
def helper_loop_body(case):
    """for x in rows: BODY -> for x in rows: _one(x), and _one runs BODY."""
    text, function = case.text, in_function(case)
    loop = next((item for item in [case.statement] + list(text.ancestors(case.statement)) if isinstance(item, LOOPS)), None)
    need(loop is not None and not isinstance(loop, ast.AsyncFor) and text.scope_of(loop) is function)
    inner = [node for item in loop.body for node in ast.walk(item)]
    need(not any(isinstance(node, (ast.Break, ast.Continue, ast.Return, ast.Nonlocal, ast.Global, ast.Import, ast.ImportFrom, ast.Match,
                                   ast.ClassDef) + FUNCTIONS + SUSPENDS) for node in inner))
    need(all(plain(item) for item in loop.body))
    caught = {node.name for node in inner if isinstance(node, ast.ExceptHandler) and node.name}
    in_handlers = {id(node) for item in inner if isinstance(item, ast.ExceptHandler) for node in ast.walk(item)}
    need(not any(isinstance(node, ast.Name) and node.id in caught and id(node) not in in_handlers for node in ast.walk(function)))
    stored = {node.id for node in inner if isinstance(node, ast.Name) and not is_load(node)}
    inside = {id(node) for node in inner}
    outside = {node.id for node in ast.walk(function) if isinstance(node, ast.Name) and id(node) not in inside}
    need(not stored & (outside | caught | outer_names(function)))
    need(not any(isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) for node in inner))
    for name in stored:   # a value of the pass before: the first use has to be a store that surely runs
        first = min((node for node in inner if isinstance(node, ast.Name) and node.id == name), key=lambda node: (node.lineno, node.col_offset))
        home = next((item for item in loop.body if path_to(item, first)), None)
        need(isinstance(home, (ast.Assign, ast.With)) and not is_load(first))
        need(not any(is_load(node) and node.id == name for node in ast.walk(home)))
    known = local_names(function)
    for item in text.ancestors(function):
        if isinstance(item, FUNCTIONS):
            known |= local_names(item)
    taken = [name for name in free_names(loop.body) if name in known and name not in stored | caught]
    own = local_names(function)
    need(all(is_surely_bound(case, name, loop.body[0]) for name in taken if name in own) and not set(taken) & outer_names(function))
    need(not binds_late(case, loop.body))
    is_method = "self" in taken
    need("cls" not in taken)
    name = fresh_name(text, "_one", "_one_step")
    if is_method:
        need(isinstance(text.parents.get(function), ast.ClassDef))
        place, indent = text.line_start(function), text.indent(function)
        others = [item for item in taken if item != "self"]
        head, call, gap = "{}def {}({}):\n".format(indent, name, ", ".join(["self"] + others)), "self.{}({})".format(name, ", ".join(others)), "\n"
    else:
        place, indent = helper_place(case), ""
        head, call, gap = "def {}({}):\n".format(name, ", ".join(taken)), "{}({})".format(name, ", ".join(taken)), "\n\n"
    begin, end = text.line_start(loop.body[0]), text.line_end(loop.body[-1])
    body = text.reindented(begin, end, text.indent(loop.body[0]), indent + "    ")
    return case.variant("helper-loop-body", [Edit(place, place, head + body + gap),
                                             Edit(begin, end, text.indent(loop.body[0]) + call + "\n")])


# 4. loops
def loop_around(case):
    text, function = case.text, in_function(case)
    loop = next((item for item in [case.statement] + list(text.ancestors(case.statement)) if isinstance(item, LOOPS)), None)
    need(isinstance(loop, ast.For) and not loop.orelse and text.scope_of(loop) is function)
    return loop


def is_new_collection(case, name, method):
    """The name holds a list (append) or a set (add) that the function made itself."""
    function = case.function
    need(name not in parameters(function) and name not in outer_names(function))
    stores = [node for node in own_nodes(function) if isinstance(node, ast.Assign) and any(name in bound_names(item) for item in node.targets)]
    kinds = {"append": ((ast.List, ast.ListComp), "list"), "add": ((ast.Set, ast.SetComp), "set")}[method]
    return bool(stores) and all(len(item.targets) == 1 and (isinstance(item.value, kinds[0]) or isinstance(item.value, ast.Call)
                                and getattr(item.value.func, "id", "") == kinds[1]) for item in stores)


LAZY = {"cycle", "repeat", "count", "reader", "DictReader", "chain", "islice", "scan", "open"}
LAZY_BUILTINS = LAZY | {"map", "filter", "zip", "reversed"}


def is_state_of(case, node):
    """The whole name of something the function got or made: order.lines, rows; not a name of the module."""
    root = node
    while isinstance(root, ast.Attribute):
        root = root.value
    parent = case.text.parents.get(node)
    return isinstance(root, ast.Name) and root.id in local_names(case.function) and not (
        isinstance(parent, ast.Attribute) or isinstance(parent, ast.Call) and parent.func is node)


@transformation("for-to-comprehension")
def for_to_comprehension(case):
    """items = []; for x in rows: items.append(V) -> items = [V for x in rows]."""
    text, loop = case.text, loop_around(case)
    body, condition = loop.body, None
    if len(body) == 1 and isinstance(body[0], ast.If) and not body[0].orelse:
        condition = body[0].test
        need(plain(condition))
        body = body[0].body
    need(len(body) == 1 and plain(body[0]) and not isinstance(loop.target, (ast.Attribute, ast.Subscript)))
    names = bound_names(loop.target)
    around = {id(node) for node in ast.walk(loop)}
    need(not any(isinstance(node, ast.Name) and node.id in names and id(node) not in around for node in ast.walk(case.function)))
    need(not binds_late(case, [body[0]] + ([condition] if condition else [])))
    step = body[0]
    tail = " for {} in {}{}".format(text.of(loop.target), item_of(text, loop.iter), " if " + item_of(text, condition) if condition else "")
    others = [loop.iter] + ([condition] if condition else [])
    block, index = text.block_of(loop)
    empty = None
    if index and isinstance(block[index - 1], ast.Assign) and len(block[index - 1].targets) == 1 and isinstance(block[index - 1].targets[0], ast.Name):
        empty = block[index - 1]
        need(empty.targets[0].id not in outer_names(case.function))
    span = (text.start(loop), text.end(loop))
    if isinstance(step, ast.Expr) and isinstance(step.value, ast.Call) and isinstance(step.value.func, ast.Attribute) \
            and step.value.func.attr in ("append", "add") and isinstance(step.value.func.value, ast.Name) and len(step.value.args) == 1 \
            and not step.value.keywords and is_new_collection(case, step.value.func.value.id, step.value.func.attr):
        owner, added = step.value.func.value.id, item_of(text, step.value.args[0])
        need(owner not in names and owner not in free_names([step.value.args[0]] + others))
        kind = step.value.func.attr
        if empty is not None and empty.targets[0].id == owner and text.of(empty.value) == {"append": "[]", "add": "set()"}[kind]:
            need(not is_in_try(case, loop))   # a handler would see the part that was collected before the error
            new = "{} = {}{}{}{}".format(owner, "[{"[kind == "add"], added, tail, "]}"[kind == "add"])
            return case.variant("for-to-comprehension", [Edit(text.start(empty), span[1], new)])
        return case.variant("for-to-comprehension", [Edit(*span, "{}.{}({}{})".format(
            owner, {"append": "extend", "add": "update"}[kind], added, tail))])
    if isinstance(step, ast.Assign) and len(step.targets) == 1 and isinstance(step.targets[0], ast.Subscript) \
            and isinstance(step.targets[0].value, ast.Name) and empty is not None \
            and empty.targets[0].id == step.targets[0].value.id and text.of(empty.value) == "{}":
        key, owner = step.targets[0].slice, empty.targets[0].id
        need(owner not in names and owner not in free_names([step.value, key] + others) and not is_in_try(case, loop))
        need(is_independent(case, [step.value], key) and not isinstance(key, ast.Slice))   # the value is computed before the key, in a comprehension after it
        return case.variant("for-to-comprehension", [Edit(text.start(empty), span[1], "{} = {{{}: {}{}}}".format(
            owner, item_of(text, key), item_of(text, step.value), tail))])
    need(isinstance(step, ast.Expr) and isinstance(step.value, ast.Call))
    return case.variant("for-to-comprehension", [Edit(*span, "[{}{}]".format(item_of(text, step.value), tail))])


@transformation("comprehension-to-for")
def comprehension_to_for(case):
    """items = [V for x in rows if c] -> items = []; for x in rows: if c: items.append(V)."""
    text, statement, function = case.text, case.statement, in_function(case)
    need(isinstance(statement, (ast.Assign, ast.Return)) and not is_in_try(case, statement))
    value = statement.value
    wrapper = ""
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in ("list", "set") \
            and len(value.args) == 1 and isinstance(value.args[0], ast.GeneratorExp) and not value.keywords:
        wrapper, value = value.func.id, value.args[0]
    need(isinstance(value, (ast.ListComp, ast.SetComp, ast.DictComp)) or wrapper)
    need(len(value.generators) == 1 and not value.generators[0].is_async)
    if isinstance(statement, ast.Assign):
        need(len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name))
        name = statement.targets[0].id
        need(name not in free_names(value) and name not in outer_names(function))
    else:
        name = fresh_name(text, "items", "collected")
    generator = value.generators[0]
    inside = {id(node) for node in ast.walk(value)}   # the target becomes a name of the function
    outside = {node.id for node in ast.walk(function) if isinstance(node, ast.Name) and id(node) not in inside} | set(parameters(function))
    need(not bound_names(generator.target) & (outside | outer_names(function) | set(free_names(value))))
    need(not binds_late(case, [value]) and not any(isinstance(node, FUNCTIONS + (ast.Lambda,)) for node in ast.walk(value)))
    indent = text.indent(statement)
    need(not text.has_multiline_text(text.start(value), text.end(value)))
    lines = ["{} = {}".format(name, {"list": "[]", "set": "set()"}.get(wrapper) or {
        ast.ListComp: "[]", ast.SetComp: "set()", ast.DictComp: "{}"}[type(value)]),
        "for {} in {}:".format(text.of(generator.target), wrapped(text, generator.iter))]
    deeper = "    "
    for condition in generator.ifs:
        lines.append(deeper + "if {}:".format(wrapped(text, condition)))
        deeper += "    "
    if isinstance(value, ast.DictComp):
        need(is_independent(case, [value.key], value.value))
        lines.append(deeper + "{}[{}] = {}".format(name, item_of(text, value.key), wrapped(text, value.value)))
    else:
        method = "add" if wrapper == "set" or isinstance(value, ast.SetComp) else "append"
        lines.append(deeper + "{}.{}({})".format(name, method, item_of(text, value.elt)))
    if isinstance(statement, ast.Return):
        lines.append("return " + name)
    return case.variant("comprehension-to-for", [Edit(text.start(statement), text.end(statement), ("\n" + indent).join(lines))])


@transformation("for-to-while")
def for_to_while(case):
    """for x in rows: BODY -> left = list(rows); while left: x = left.pop(0); BODY."""
    text, loop = case.text, loop_around(case)
    called = loop.iter.func if isinstance(loop.iter, ast.Call) else None
    word = getattr(called, "attr", getattr(called, "id", ""))
    need(not word.startswith(("iter", "stream", "read")) and word not in (LAZY_BUILTINS if isinstance(called, ast.Name) else LAZY))
    for source in case.files.values():   # a generator of the project does its work between the passes
        need("def " + word + "(" not in source or not word or "yield" not in source)
    parts = {ast.unparse(node) for node in ast.walk(loop.iter) if isinstance(node, (ast.Name, ast.Attribute)) and is_state_of(case, node)}
    inside = {id(node) for node in ast.walk(loop.iter)}
    for node in ast.walk(case.function):   # an iterator used again, a list that is changed in its own loop
        if id(node) not in inside and isinstance(node, (ast.Name, ast.Attribute)) and ast.unparse(node) in parts:
            need(isinstance(called, ast.Call) or node.lineno < loop.lineno and not any(isinstance(item, LOOPS) for item in text.ancestors(loop)))
    name = fresh_name(text, "left", "remaining")
    head_end = text.line_start(loop.body[0])
    indent, inner = text.indent(loop), text.indent(loop.body[0])
    new = "{0} = list({1})\n{2}while {0}:\n{3}{4} = {0}.pop(0)\n".format(name, item_of(text, loop.iter), indent, inner, text.of(loop.target))
    return case.variant("for-to-while", [Edit(text.start(loop), head_end, new)])


@transformation("for-enumerate")
def for_enumerate(case):
    text, loop = case.text, loop_around(case)
    need(not (isinstance(loop.iter, ast.Call) and isinstance(loop.iter.func, ast.Name) and loop.iter.func.id == "enumerate"))
    target = text.of(loop.target)
    if isinstance(loop.target, ast.Tuple) and not target.startswith("("):
        target = "(" + target + ")"
    name = fresh_name(text, "number", "position")
    first = text.start(loop.iter)
    gap = "" if text.data[first - 1:first] in (b" ", b"(") else " "
    return case.variant("for-enumerate", [Edit(text.start(loop.target), text.end(loop.target), "{}, {}".format(name, target)),
                                          Edit(first, text.end(loop.iter), "{}enumerate({})".format(gap, item_of(text, loop.iter)))])


# 5. conditions
OPPOSITE = {ast.Eq: "!=", ast.NotEq: "==", ast.Is: "is not", ast.IsNot: "is", ast.In: "not in", ast.NotIn: "in"}


def negated(text, test):
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return item_of(text, test.operand)
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and type(test.ops[0]) in OPPOSITE:
        return "{} {} {}".format(grouped(text, test.left), OPPOSITE[type(test.ops[0])], grouped(text, test.comparators[0]))
    return "not " + grouped(text, test)


def leaves(statement):
    return isinstance(statement, (ast.Return, ast.Continue, ast.Break, ast.Raise))


@transformation("guard-to-nesting")
def guard_to_nesting(case):
    """if c: return; REST -> if not c: REST."""
    text, function = case.text, in_function(case)
    node = case.statement
    while node is not function:
        block, index = text.block_of(node) if isinstance(node, ast.stmt) else ([], 0)
        for place in range(index, -1, -1):
            guard = block[place] if block else None
            if not (isinstance(guard, ast.If) and not guard.orelse and len(guard.body) == 1 and leaves(guard.body[0])
                    and place + 1 < len(block) and text.of(guard).startswith("if")):
                continue
            begin, end = text.line_start(block[place + 1]), text.line_end(block[-1])
            indent = text.indent(guard)
            rest = text.reindented(begin, end, indent, indent + "    ")
            leave, parent = guard.body[0], text.parents[guard]
            is_plain = isinstance(leave, ast.Return) and leave.value is None and block is function.body \
                or isinstance(leave, ast.Continue) and isinstance(parent, LOOPS) and block is parent.body
            tail = "" if is_plain else "{}else:\n{}    {}\n".format(indent, indent, text.of(leave))
            new = "if {}:\n{}{}".format(negated(text, guard.test), rest if rest.endswith("\n") else rest + "\n", tail)
            return case.variant("guard-to-nesting", [Edit(text.start(guard), end, new, False)])
        node = text.parents[node]
        while not isinstance(node, (ast.stmt, ast.Module)):
            node = text.parents[node]
        need(not isinstance(node, ast.Module))
    raise NotApplicable


@transformation("nesting-to-guard")
def nesting_to_guard(case):
    """The last statement if c: BODY of a function or a loop -> if not c: return / continue; BODY."""
    text, function = case.text, case.function
    need(function is not None)
    for node in [case.statement] + list(text.ancestors(case.statement)):
        if node is function:
            break
        if not (isinstance(node, ast.If) and not node.orelse and text.of(node).startswith("if")):
            continue
        parent = text.parents[node]
        if not (parent is function or isinstance(parent, LOOPS)) or parent.body[-1] is not node:
            continue
        indent, begin, end = text.indent(node), text.line_start(node.body[0]), text.line_end(node.body[-1])
        body = text.reindented(begin, end, text.indent(node.body[0]), indent)
        leave = "return" if parent is function else "continue"
        new = "if {}:\n{}    {}\n{}".format(negated(text, node.test), indent, leave, body)
        return case.variant("nesting-to-guard", [Edit(text.start(node), end, new, False)])
    raise NotApplicable


@transformation("else-after-return")
def else_after_return(case):
    """if c: return a; return b -> if c: return a; else: return b."""
    text, function = case.text, case.function
    need(function is not None and case.statement is not function)
    block, index = text.block_of(case.statement)
    for place in (index, index - 1):
        if place < 0 or place + 1 >= len(block):
            continue
        guard = block[place]
        if isinstance(guard, ast.If) and not guard.orelse and leaves(guard.body[-1]) and text.of(guard).startswith("if"):
            begin, end = text.line_start(block[place + 1]), text.line_end(block[-1])
            indent = text.indent(guard)
            rest = text.reindented(begin, end, indent, indent + "    ")
            return case.variant("else-after-return", [Edit(begin, end, indent + "else:\n" + rest, False)])
    raise NotApplicable


@transformation("flip-compare")
def flip_compare(case):
    """a == B -> B == a, n > 0 -> 0 < n."""
    text, statement = case.text, case.statement
    in_function(case)
    value = value_field(statement) if not isinstance(statement, (ast.While, ast.Assert)) else statement.test
    need(value is not None)
    swapped = {ast.Eq: "==", ast.NotEq: "!=", ast.Gt: "<", ast.Lt: ">", ast.GtE: "<=", ast.LtE: ">="}
    for node in ast.walk(value):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in swapped and not text.is_in_f_string(node):
            left, right = node.left, node.comparators[0]
            if is_independent(case, [left], right):
                return case.variant("flip-compare", [Edit(text.start(node), text.end(node), "{} {} {}".format(
                    grouped(text, right), swapped[type(node.ops[0])], grouped(text, left)))])
    raise NotApplicable


@transformation("count-compare")
def count_compare(case):
    """n > 0 -> n >= 1, n != 0, n for len() and count()."""
    text, statement = case.text, case.statement
    value = value_field(statement) if not isinstance(statement, (ast.While, ast.Assert)) else statement.test
    need(value is not None)
    variants = []
    for node in ast.walk(value):
        if not (isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.left, ast.Call)) or text.is_in_f_string(node):
            continue
        called = node.left.func
        is_len = isinstance(called, ast.Name) and called.id == "len"
        if not (is_len or isinstance(called, ast.Attribute) and called.attr == "count" and not node.left.args and not node.left.keywords):
            continue   # func.count(x) == 0 is a condition of a query
        kind, limit = type(node.ops[0]), text.of(node.comparators[0])
        many = (kind, limit) in ((ast.Gt, "0"), (ast.GtE, "1"), (ast.NotEq, "0"))
        none = (kind, limit) in ((ast.Eq, "0"), (ast.Lt, "1"))
        left = text.of(node.left)
        for new in ([left + " > 0", left + " >= 1", left + " != 0"] if many else [left + " == 0", left + " < 1", "not " + left] if none else []):
            if new.startswith("not ") and not (node is value or isinstance(text.parents[node], ast.BoolOp)):
                continue
            if new != text.of(node):
                variants.append(case.variant("count-compare", [Edit(text.start(node), text.end(node), new)]))
        break
    need(variants)
    return variants


@transformation("walrus")
def walrus(case):
    """x = V; if x: -> if (x := V):"""
    text, statement, function = case.text, case.statement, in_function(case)
    block, index = text.block_of(statement)
    for first in (index, index - 1):
        if first < 0 or first + 1 >= len(block):
            continue
        source, target = block[first], block[first + 1]
        if not (isinstance(source, ast.Assign) and len(source.targets) == 1 and isinstance(source.targets[0], ast.Name)
                and isinstance(target, ast.If) and text.of(target).startswith("if") and "\n" not in text.of(source.value)):
            continue
        name = source.targets[0].id
        uses = sorted((node for node in ast.walk(target.test) if isinstance(node, ast.Name) and node.id == name), key=lambda node: (node.lineno, node.col_offset))
        if not uses or isinstance(source.value, SUSPENDS + (ast.Tuple,)) or name in outer_names(function) or text.is_in_f_string(uses[0]):
            continue
        try:   # the walrus runs at its place: it must always run, and nothing before it may matter
            if not is_independent(case, earlier_parts(target.test, uses[0]), source.value):
                continue
        except NotApplicable:
            continue
        return case.variant("walrus", [Edit(text.line_start(source), text.line_end(source), ""),
                                       Edit(text.start(uses[0]), text.end(uses[0]), "({} := {})".format(name, item_of(text, source.value)))])
    raise NotApplicable


@transformation("if-to-match")
def if_to_match(case):
    """if x == A: ... elif x == B: ... else: ... -> match x: case A: ..."""
    text = case.text
    for node in [case.statement] + list(text.ancestors(case.statement)):
        if not isinstance(node, ast.If) or not text.of(node).startswith("if"):
            continue
        subject, branches, current = None, [], node
        while True:
            test = current.test
            if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
                    and isinstance(test.left, (ast.Name, ast.Attribute)) and not has_calls(test.left)):
                break
            pattern = root = test.comparators[0]
            while isinstance(root, ast.Attribute):
                root = root.value
            is_dotted = isinstance(pattern, ast.Attribute) and isinstance(root, ast.Name)
            if not (is_dotted or isinstance(pattern, ast.Constant) and isinstance(pattern.value, (str, int)) and not isinstance(pattern.value, bool)):
                break
            if subject not in (None, text.of(test.left)):
                break
            subject = text.of(test.left)
            branches.append((text.of(pattern), current.body))
            if len(current.orelse) == 1 and isinstance(current.orelse[0], ast.If) and text.of(current.orelse[0]).startswith("elif"):
                current = current.orelse[0]
                continue
            if current.orelse:
                branches.append(("_", current.orelse))
            current = None
            break
        if current is not None:
            continue
        indent = text.indent(node)
        lines = "match {}:\n".format(subject)
        for pattern, body in branches:
            block = text.reindented(text.line_start(body[0]), text.line_end(body[-1]), text.indent(body[0]), indent + "        ")
            lines += "{}    case {}:\n{}{}".format(indent, pattern, block, "" if block.endswith("\n") else "\n")
        return case.variant("if-to-match", [Edit(text.start(node), text.line_end(node), lines)])
    raise NotApplicable


@transformation("if-to-ternary")
def if_to_ternary(case):
    """if c: x = a; else: x = b -> x = a if c else b."""
    text = case.text
    for node in [case.statement] + list(text.ancestors(case.statement)):
        if not (isinstance(node, ast.If) and len(node.body) == 1 and len(node.orelse) == 1 and text.of(node).startswith("if")):
            continue
        first, second = node.body[0], node.orelse[0]
        if isinstance(first, ast.Return) and isinstance(second, ast.Return) and first.value and second.value:
            head = "return "
        elif isinstance(first, ast.Assign) and isinstance(second, ast.Assign) and len(first.targets) == len(second.targets) == 1 \
                and isinstance(first.targets[0], ast.Name) and text.of(first.targets[0]) == text.of(second.targets[0]):
            head = text.of(first.targets[0]) + " = "
        else:
            continue
        parts = [item_of(text, item) for item in (first.value, node.test, second.value)]
        need(not any("\n" in part for part in parts))
        return case.variant("if-to-ternary", [Edit(text.start(node), text.end(node), "{}{} if {} else {}".format(head, *parts))])
    raise NotApplicable


@transformation("ternary-to-if")
def ternary_to_if(case):
    text, statement = case.text, case.statement
    in_function(case)
    need(isinstance(statement, (ast.Assign, ast.Return)) and isinstance(statement.value, ast.IfExp))
    value, indent = statement.value, text.indent(statement)
    if isinstance(statement, ast.Assign):   # the value is computed before the target in both
        need(not any(has_calls(item) for item in statement.targets))
    head = text.between(text.start(statement), text.start(value))
    need("(" not in head and not text.has_multiline_text(text.start(value), text.end(value)))
    new = "if {2}:\n{0}    {1}{3}\n{0}else:\n{0}    {1}{4}".format(
        indent, head, wrapped(text, value.test), wrapped(text, value.body), wrapped(text, value.orelse))
    return case.variant("ternary-to-if", [Edit(text.start(statement), text.end(statement), new)])


# 6. order and neighbours
@transformation("swap-independent")
def swap_independent(case):
    """Two neighbours change places when one only binds a name to constants and names."""
    text, statement, function = case.text, case.statement, in_function(case)
    need(not is_in_try(case, statement))
    block, index = text.block_of(statement)
    for first, second in ((index - 1, index), (index, index + 1)):
        if first < 0 or second >= len(block):
            continue
        left, right = block[first], block[second]
        if not all(isinstance(item, (ast.Assign, ast.Expr, ast.AugAssign, ast.AnnAssign)) for item in (left, right)):
            continue
        if isinstance(left, ast.Expr) and isinstance(left.value, ast.Constant):
            continue
        quiet = [item for item in (left, right) if isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name)
                 and all(isinstance(node, (ast.Constant, ast.Name, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.expr_context))
                         and not (isinstance(node, ast.Dict) and None in node.keys) for node in ast.walk(item.value))]
        if not quiet or quiet[0].targets[0].id in outer_names(function):
            continue
        names = [{node.id for node in ast.walk(item) if isinstance(node, ast.Name)} for item in (left, right)]
        stored = [{node.id for node in ast.walk(item) if isinstance(node, ast.Name) and not is_load(node)} for item in (left, right)]
        if stored[0] & names[1] or stored[1] & names[0] or any(isinstance(node, SUSPENDS + (ast.Lambda,)) for item in (left, right) for node in ast.walk(item)):
            continue
        if not all(is_surely_bound(case, name, left) for name in free_names(quiet[0].value) if name in local_names(function)):
            continue   # an unbound name would raise at another place
        need(left.end_lineno < right.lineno)
        return case.variant("swap-independent", [Edit(text.start(left), text.end(left), text.of(right)),
                                                 Edit(text.start(right), text.end(right), text.of(left))])
    raise NotApplicable


@transformation("insert-between")
def insert_between(case):
    """An assignment of a constant to a new name before and after the statement."""
    text, statement = case.text, case.statement
    in_function(case)
    block, index = text.block_of(statement)
    need(text.of(statement)[:4] != "elif")
    name = fresh_name(text, "stage", "phase")
    edits = [before(case, statement, name + " = 1", False)]
    if index + 1 < len(block):
        edits.append(before(case, block[index + 1], name + " = 2", False))
    return case.variant("insert-between", edits)


@transformation("wrap-try")
def wrap_try(case):
    """The statement in try: ... except ValueError: raise."""
    text, statement, function = case.text, case.statement, case.function
    need(function is not None and statement is not function and isinstance(statement, (ast.Assign, ast.Expr, ast.AugAssign, ast.Return)))
    need(isinstance(text.parents[statement], (ast.For, ast.If, ast.With, ast.While) + FUNCTIONS))
    begin, end, indent = text.line_start(statement), text.line_end(statement), text.indent(statement)
    body = text.reindented(begin, end, indent, indent + "    ")
    return case.variant("wrap-try", [Edit(begin, end, "{0}try:\n{1}{2}{0}except ValueError:\n{0}    raise\n".format(
        indent, body, "" if body.endswith("\n") else "\n"))])


# 7. arguments
SIGNATURES = {"requests.get": ["url", "params"], "requests.post": ["url", "data", "json"], "requests.delete": ["url"],
              "requests.put": ["url", "data"], "requests.request": ["method", "url"], "open": ["file", "mode"],
              "django.shortcuts.render": ["request", "template_name", "context"], "subprocess.run": ["args"], "subprocess.Popen": ["args"],
              "rest_framework.response.Response": ["data", "status"], "urllib.request.urlopen": ["url", "data", "timeout"]}


def signature(case, call):
    """Parameters by position: a function of the files that the name surely is, or a library one of the table."""
    root = call.func
    while isinstance(root, ast.Attribute):
        root = root.value
    need(isinstance(root, ast.Name) and (case.function is None or root.id not in local_names(case.function)))
    rest = ast.unparse(call.func)[len(root.id):]
    if root.id in case.imports:
        statement, alias = case.imports[root.id]
        need(isinstance(statement, ast.Import) and not (alias.asname and "." in alias.name) or not getattr(statement, "level", 0))
        origin = (statement.module + "." if isinstance(statement, ast.ImportFrom) else "") + alias.name + rest
    else:
        origin = root.id + rest
        need(root.id not in case.module_names() or not rest)
    if origin in SIGNATURES and root.id not in case.module_names():
        return SIGNATURES[origin]
    need(not rest)
    if root.id in case.imports:
        path = origin.rpartition(".")[0].replace(".", "/") + ".py"
        need(path in case.files)
        source, name = ast.parse(case.files[path]), origin.rpartition(".")[2]
    else:
        source, name = case.text.tree, root.id
    found = [node for node in ast.walk(source) if isinstance(node, FUNCTIONS) and node.name == name]
    need(len(found) == 1 and found[0] in source.body and not found[0].decorator_list and not found[0].args.posonlyargs)
    return [item.arg for item in found[0].args.args]


@transformation("keyword-arguments")
def keyword_arguments(case):
    text = case.text
    value = value_field(case.statement)
    need(value is not None)
    for call in ast.walk(value):
        if not isinstance(call, ast.Call) or not call.args or any(isinstance(item, (ast.Starred, ast.GeneratorExp)) for item in call.args) \
                or text.is_in_f_string(call):
            continue
        try:
            names = signature(case, call)
        except NotApplicable:
            continue
        if len(names) < len(call.args):
            continue
        begin, end = text.data.index(b"(", text.end(call.func)) + 1, text.end(call) - 1
        return case.variant("keyword-arguments", [Edit(text.outer_span(item, begin, end)[0], text.outer_span(item, begin, end)[0], name + "=")
                                                  for name, item in zip(names, call.args)])
    raise NotApplicable


@transformation("positional-arguments")
def positional_arguments(case):
    text = case.text
    value = value_field(case.statement)
    need(value is not None)
    for call in ast.walk(value):
        if not isinstance(call, ast.Call) or not call.keywords or any(isinstance(item, ast.Starred) for item in call.args) or text.is_in_f_string(call):
            continue
        try:
            names = signature(case, call)
        except NotApplicable:
            continue
        given = [item.arg for item in call.keywords]
        if names[len(call.args):len(call.args) + len(given)] != given:
            continue
        return case.variant("positional-arguments", [Edit(text.offset(item.lineno, item.col_offset), after_name(text, item), "") for item in call.keywords])
    raise NotApplicable


def after_name(text, item):
    """Offset behind "name=" of a keyword argument."""
    begin = text.offset(item.lineno, item.col_offset)
    return begin + re.match(rb"\w+\s*=\s*", text.data[begin:]).end()


@transformation("arguments-from-dict")
def arguments_from_dict(case):
    """get(pk=pk) -> filters = {"pk": pk}; get(**filters)."""
    text, statement = case.text, case.statement
    value = usable_value(case)
    for call in ast.walk(value):
        if not isinstance(call, ast.Call) or not call.keywords or any(item.arg is None for item in call.keywords) \
                or any(isinstance(item, ast.Starred) for item in call.args) or text.is_in_f_string(call):
            continue
        given = [item.value for item in call.keywords]
        try:
            if not is_independent(case, earlier_parts(value, given[0]), given):
                continue
        except NotApplicable:
            continue
        need(all(plain(item) for item in given))
        name = fresh_name(text, "options", "chosen")
        line = "{} = {{{}}}".format(name, ", ".join('"{}": {}'.format(item.arg, item_of(text, item.value)) for item in call.keywords))
        need("\n" not in line)
        first, last = call.keywords[0], call.keywords[-1]
        end = text.outer_span(last.value, after_name(text, last), text.end(call) - 1)[1]
        return case.variant("arguments-from-dict", [before(case, statement, line), Edit(
            text.offset(first.lineno, first.col_offset), end, "**" + name)])
    raise NotApplicable


# 8. imports
def names_near(case):
    """Imported names used by the function (or the statement) of the finding, in the order of the text."""
    root = case.function or case.cls or case.statement
    parts = [root]
    if case.cls is not None:
        parts += case.cls.bases
    return [name for part in parts for name in free_names(part) if name in case.imports]


def is_taken_elsewhere(case, name):
    """Another file takes the name from this one, or a text of the files names it here (mock.patch("shop.views.Order"))."""
    stem = case.path[:-3].replace("/__init__", "").replace("/", ".").rpartition(".")[2]
    for path, source in case.files.items():
        if not path.endswith(".py"):
            continue
        if re.search(r"\b{}\.{}\b".format(re.escape(stem), re.escape(name)), source) and path != case.path:
            return True
        if path == case.path:
            if any(isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search(r"(^|\W){}($|\W)".format(re.escape(name)), node.value)
                   and len(node.value) < 80 for node in ast.walk(case.text.tree)):
                return True   # __all__, an annotation in quotes
            continue
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ImportFrom) and (node.module or "").rpartition(".")[2] in (stem, "") \
                    and any(item.name in (name, "*") for item in node.names) and (node.level or (node.module or "").endswith(stem)):
                return True
    return False


def is_member(case, statement, alias, uses):
    """from a.b import N takes a member of a.b, not a module under it (import a; a.b fails when nobody loaded a.b)."""
    module = "." * statement.level + (statement.module or "")
    folder = case.path.rpartition("/")[0]
    if statement.level:
        parts = folder.split("/") if folder else []
        parts = parts[:len(parts) - statement.level + 1] + (statement.module or "").split(".")
        path = "/".join(part for part in parts if part)
    else:
        path = module.replace(".", "/")
    if path + "/" + alias.name + ".py" in case.files or path + "/" + alias.name + "/__init__.py" in case.files:
        return False
    if path + ".py" in case.files:   # the package must not hide its module behind a member of the same name
        parent = path.rpartition("/")[0] + "/__init__.py"
        return not re.search(r"\b{}\b".format(re.escape(path.rpartition("/")[2])), case.files.get(parent, ""))
    return alias.name[:1].isupper() or bool(uses) and all(isinstance(case.text.parents[node], ast.Call) and case.text.parents[node].func is node
                                                         or isinstance(case.text.parents[node], FUNCTIONS) for node in uses)


@transformation("import-alias")
def import_alias(case):
    """from m import N -> from m import N as NN."""
    text, variants = case.text, []
    for name in dict.fromkeys(names_near(case)):
        statement, alias = case.imports[name]
        if alias.asname or isinstance(statement, ast.Import) and "." in alias.name or is_taken_elsewhere(case, name):
            continue
        new = fresh_name(text, ("Base" + name if name[:1].isupper() else name + "_alias"))
        try:
            uses = case.uses(name)
        except NotApplicable:
            continue
        variants.append(case.variant("import-alias", [Edit(text.start(alias), text.end(alias), "{} as {}".format(alias.name, new), False)]
                                     + [Edit(text.start(node), text.end(node), new, False) for node in uses]))
    need(variants)
    return variants[:4]


@transformation("import-module")
def import_module(case):
    """from a.b import N -> from a import b; b.N. import m; m.f -> from m import f."""
    text, variants = case.text, []
    for name in dict.fromkeys(names_near(case)):
        statement, alias = case.imports[name]
        try:
            uses = case.uses(name)
        except NotApplicable:
            continue
        if is_taken_elsewhere(case, name):
            continue
        if len(statement.names) == 1:
            place = (text.start(statement), text.end(statement))
        else:
            place = None
        if isinstance(statement, ast.ImportFrom):
            if not statement.module or statement.module == "__future__" or not is_member(case, statement, alias, uses):
                continue
            parent, _, last = statement.module.rpartition(".")
            line = "{} import {}".format("from " + "." * statement.level + parent, last) if parent or statement.level else "import " + last
            new = last if last not in local_bindings(case) | names_read(case) | BUILTINS else fresh_name(text, last + "_module")
            line += "" if new == last else " as " + new
            changed = [Edit(text.start(node), text.end(node), "{}.{}".format(new, alias.name), False) for node in uses]
        else:
            around = [text.parents[node] for node in uses]
            if alias.asname or "." in alias.name or not around or not all(is_load_attribute(item) for item in around):
                continue
            used = {item.attr for item in around}
            words = names_read(case) | local_bindings(case)
            new = {item: fresh_name(text, item + "_of_" + name) if item in words or item in BUILTINS else item for item in used}
            line = "from {} import {}".format(alias.name, ", ".join(sorted(
                item if new[item] == item else "{} as {}".format(item, new[item]) for item in used)))
            changed = [Edit(text.start(item), text.end(item), new[item.attr], False) for item in around]
        if place:
            edits = [Edit(place[0], place[1], line, False)]
        else:
            others = [item for item in statement.names if item is not alias]
            head = "import " if isinstance(statement, ast.Import) else "from {}{} import ".format("." * statement.level, statement.module)
            edits = [Edit(text.start(statement), text.end(statement), "{}{}\n{}".format(head, ", ".join(text.of(item) for item in others), line), False)]
        variants.append(case.variant("import-module", edits + changed))
    need(variants)
    return variants[:4]


def names_read(case):
    return {node.id for node in ast.walk(case.text.tree) if isinstance(node, ast.Name)}


def is_load_attribute(node):
    return isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load)


def local_bindings(case):
    """Every name some scope of the file binds: an import of it would clash."""
    names = set(case.imports)
    for node in ast.walk(case.text.tree):
        if isinstance(node, ast.Name) and not is_load(node):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, FUNCTIONS + (ast.ClassDef,)):
            names.add(node.name)
    return names


@transformation("import-inside")
def import_inside(case):
    """The import goes into the function when only this function needs it."""
    text, function, variants = case.text, case.function, []
    need(function is not None)
    first = function.body[0]
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
        need(len(function.body) > 1)
        first = function.body[1]
    inside = {id(node) for item in function.body for node in ast.walk(item)}
    for name in dict.fromkeys(names_near(case)):
        statement, alias = case.imports[name]
        if statement.end_lineno != statement.lineno and len(statement.names) == 1 or is_taken_elsewhere(case, name):
            continue
        try:
            uses = case.uses(name)
        except NotApplicable:
            continue
        if not uses or not all(id(node) in inside for node in uses):
            continue
        line = case.import_lines([name])[0]
        others = [item for item in statement.names if item is not alias]
        if others:
            head = "import " if isinstance(statement, ast.Import) else "from {}{} import ".format("." * statement.level, statement.module or "")
            edit = Edit(text.start(statement), text.end(statement), head + ", ".join(text.of(item) for item in others), False)
        else:
            edit = Edit(text.line_start(statement), text.line_end(statement), "", False)
        variants.append(case.variant("import-inside", [edit, before(case, first, line, False)]))
    need(variants)
    return variants[:4]


@transformation("import-relative")
def import_relative(case):
    """from app.models import N -> from .models import N in a file of app/."""
    text, folder = case.text, case.path.rpartition("/")[0].replace("/", ".")
    need(folder)
    edits = []
    for statement in text.tree.body:
        if isinstance(statement, ast.ImportFrom) and not statement.level and (statement.module + ".").startswith(folder + "."):
            source = text.of(statement)
            edits.append(Edit(text.start(statement), text.end(statement), source.replace(statement.module, "." + statement.module[len(folder) + 1:], 1), False))
    need(edits)
    return case.variant("import-relative", edits)


# 9. classes
def class_with_member(case):
    """(class, its member that holds the finding)."""
    text = case.text
    node = case.statement
    while node in text.parents:
        parent = text.parents[node]
        if isinstance(parent, ast.ClassDef) and isinstance(text.parents[parent], ast.Module):
            return parent, node
        node = parent
    raise NotApplicable


def is_model(case, cls, depth=0):
    """A table: a model of Django or SQLAlchemy, by its base classes (also those of the files) or its columns."""
    names = [ast.unparse(base).split("[")[0].split(".")[-1] for base in cls.bases]
    if any(name in ("Model", "AbstractUser", "AbstractBaseUser", "Base", "DeclarativeBase", "SQLModel", "Document", "db") for name in names):
        return True
    for node in cls.body:
        value = getattr(node, "value", None)
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(value, ast.Call):
            called = ast.unparse(value.func)
            if called.split(".")[-1] in ("Column", "mapped_column", "relationship") or called.startswith("models."):
                return True
    if depth < 4:
        for source in case.files.values():
            if any("class " + name in source for name in names):
                for node in ast.walk(ast.parse(source)):
                    if isinstance(node, ast.ClassDef) and node.name in names and node is not cls and is_model(case, node, depth + 1):
                        return True
    return False


SPECIAL_BASES = ("Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "TextChoices", "IntegerChoices", "Choices", "NamedTuple", "TypedDict", "Protocol",
                 "Generic", "Struct", "BaseModel", "BaseSettings", "Schema", "type")
VIEW_ENDINGS = ("View", "ViewSet", "Viewset", "Admin", "Mixin", "Inline", "Command", "Permission", "Test", "TestCase")


def is_plain_class(cls):
    """No enumeration, named tuple, protocol, data class and the like: these read their own body or allow no other bases."""
    names = [ast.unparse(base).split("[")[0].split(".")[-1] for base in cls.bases]
    return not any(name in SPECIAL_BASES for name in names) and not any(isinstance(base, ast.Subscript) for base in cls.bases) \
        and not any("dataclass" in ast.unparse(item) or ast.unparse(item).startswith(("attr", "define", "total_ordering")) for item in cls.decorator_list) \
        and not getattr(cls, "type_params", None)


def class_level_names(member):
    """Names the class body reads while it is made; the bodies of its functions run later."""
    if isinstance(member, FUNCTIONS):
        given = member.args
        parts = member.decorator_list + given.defaults + [item for item in given.kw_defaults if item]
        parts += [item.annotation for item in ast.walk(given) if isinstance(item, ast.arg) and item.annotation] + ([member.returns] if member.returns else [])
        return set(free_names(parts))
    return set(free_names(member))


@transformation("base-between")
def base_between(case):
    """class C(B) -> class Middle(B): pass; class C(Middle)."""
    text, cls = case.text, case.cls
    need(cls is not None and cls.bases and isinstance(text.parents[cls], ast.Module) and not is_model(case, cls) and is_plain_class(cls))
    need(not any(isinstance(item, ast.AnnAssign) for item in cls.body))
    name = fresh_name(text, "Middle" + cls.name)
    first, last = cls.bases[0], cls.bases[-1]
    code = "class {}({}):\n    pass\n\n\n".format(name, text.between(text.start(first), text.end(last)))
    place = text.line_start(cls)
    return case.variant("base-between", [Edit(place, place, code, False), Edit(text.start(first), text.end(last), name, False)])


def moved_to_mixin(case, name):
    """(code of the mixin, edits of the class)."""
    text = case.text
    cls, member = class_with_member(case)
    need(not is_model(case, cls) and is_plain_class(cls) and isinstance(member, FUNCTIONS + (ast.Assign, ast.ClassDef)))
    if isinstance(member, ast.Assign) and has_calls(member.value):   # fields of a serializer or a form are collected from their own kind only
        need(all(ast.unparse(base).split(".")[-1].endswith(VIEW_ENDINGS) for base in cls.bases))
    need(all(isinstance(item, ast.Name) for item in getattr(member, "targets", [])))
    target = {member.name} if hasattr(member, "name") else bound_names(member)
    for other in cls.body:
        if other is not member:
            bound = stored_names([other]) if isinstance(other, FUNCTIONS + (ast.ClassDef,)) else stored_names(ast.walk(other))
            need(not target & (bound | class_level_names(other)) and not bound & class_level_names(member))
    words = {node.id for node in ast.walk(member) if isinstance(node, ast.Name)} | {node.attr for node in ast.walk(member) if isinstance(node, ast.Attribute)}
    need("super" not in words and "__class__" not in words and not any(
        word.startswith("__") and not word.endswith("__") for word in words | target))
    begin, end = text.line_start(member), text.line_end(member)
    body = text.between(begin, end)
    code = "class {}:\n{}".format(name, body if body.endswith("\n") else body + "\n")
    rest = "    pass\n" if len(cls.body) == 1 else ""
    if cls.bases or cls.keywords:
        first = cls.bases[0] if cls.bases else cls.keywords[0]
        head = Edit(text.offset(first.lineno, first.col_offset), text.offset(first.lineno, first.col_offset), name + ", ", False)
    else:
        colon = text.data.index(b":", text.offset(cls.lineno, cls.col_offset))
        need(b"(" not in text.data[text.offset(cls.lineno, cls.col_offset):colon])
        head = Edit(colon, colon, "({})".format(name), False)
    return cls, code, [head, Edit(begin, end, rest)]


@transformation("mixin")
def mixin(case):
    """The member with the finding goes into a mixin of the same module."""
    text = case.text
    cls, _ = class_with_member(case)
    name = fresh_name(text, cls.name + "Mixin")
    cls, code, edits = moved_to_mixin(case, name)
    place = text.line_start(cls)
    return case.variant("mixin", [Edit(place, place, code + "\n\n")] + edits)


@transformation("mixin-other-module")
def mixin_other_module(case):
    text = case.text
    need("/" in case.path)
    cls, member = class_with_member(case)
    name = fresh_name(text, cls.name + "Mixin")
    _, code, edits = moved_to_mixin(case, name)
    lines = case.import_lines([item for item in free_names(member) if item not in BUILTINS or item.startswith("__")])
    path, module = case.neighbour_module("mixins")
    return case.variant("mixin-other-module", [case.import_edit("from {} import {}".format(module, name))] + edits,
                        {path: "{}\n\n\n{}".format("\n".join(lines), code).lstrip("\n")}, [path])


@transformation("function-to-staticmethod")
def function_to_staticmethod(case):
    """def f(a): BODY -> class Service: @staticmethod def f(a): BODY; f = Service.f."""
    text, function = case.text, case.function
    need(function is not None and isinstance(text.parents[function], ast.Module) and not function.decorator_list)
    words = {node.id for node in ast.walk(function) if isinstance(node, ast.Name)} | {node.attr for node in ast.walk(function) if isinstance(node, ast.Attribute)}
    need(function.name not in words and not any(word.startswith("__") and not word.endswith("__") for word in words))
    name = fresh_name(text, "Service", "Actions")
    begin, end = text.line_start(function), text.line_end(function)
    code = text.reindented(begin, end, "", "    ")
    new = "class {0}:\n    @staticmethod\n{1}{2}\n\n{3} = {0}.{3}\n".format(name, code, "" if code.endswith("\n") else "\n", function.name)
    return case.variant("function-to-staticmethod", [Edit(begin, end, new, False)])


# 10. decorators and views
@transformation("decorator-to-call")
def decorator_to_call(case):
    """@d def f(): ... -> def f(): ...; f = d(f)."""
    text, function = case.text, case.function
    target = case.statement if isinstance(case.statement, FUNCTIONS + (ast.ClassDef,)) else function
    need(target is not None and target.decorator_list)
    names = [grouped(text, item) for item in target.decorator_list]
    need(not any(re.split(r"[(.]", name.split("(")[0])[-1] in ("setter", "getter", "deleter", "overload", "property", "staticmethod", "classmethod",
                                                               "dataclass") for name in names))
    need(not any("\n" in name for name in names))
    others = [node for node in ast.walk(target) if isinstance(node, ast.Name) and node.id == target.name]
    need(not others)
    call = target.name
    for name in reversed(names):
        call = "{}({})".format(name, call)
    begin = text.start(target)
    head = text.offset(target.lineno, target.col_offset)
    end, indent = text.line_end(target), text.indent(target)
    gap = "" if text.data[:end].endswith(b"\n") else "\n"
    return case.variant("decorator-to-call", [Edit(begin, head, ""), Edit(end, end, "{}\n{}{} = {}\n".format(gap, indent, target.name, call))])


HTTP_METHODS = ("get", "post", "put", "patch", "delete")


@transformation("class-view-to-function")
def class_view_to_function(case):
    """class V(APIView): def get(self, request) -> @api_view(["GET"]) def V(request)."""
    text, cls = case.text, case.cls
    need(cls is not None and isinstance(text.parents[cls], ast.Module) and not cls.decorator_list and not cls.keywords)
    members = [item for item in cls.body if not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant))]
    methods = [item for item in members if isinstance(item, FUNCTIONS)]
    need(len(methods) == 1 and methods[0].name in HTTP_METHODS and not methods[0].decorator_list)
    method = methods[0]
    need(not any(isinstance(node, ast.Name) and node.id in ("self", "super", cls.name) for node in ast.walk(method)))
    need([ast.unparse(base).split(".")[-1] for base in cls.bases] == ["APIView"] and parameters(method)[:2] == ["self", "request"])
    decorators = ["@api_view([\"{}\"])".format(method.name.upper())]
    imported = ["api_view"]
    for item in members:
        if item is method:
            continue
        need(isinstance(item, ast.Assign) and text.of(item.targets[0]) in ("permission_classes", "authentication_classes", "throttle_classes", "renderer_classes", "parser_classes"))
        decorators.append("@{}({})".format(text.of(item.targets[0]), text.of(item.value)))
        imported.append(text.of(item.targets[0]))
    need(not any(cls.name in source for path, source in case.files.items() if path != case.path and path.endswith(".py")))
    need(not any(isinstance(node, ast.Name) and node.id == cls.name for node in ast.walk(text.tree)))
    begin, end = text.line_start(method), text.line_end(method)
    body = text.reindented(begin, end, text.indent(method), "")
    head = "def {}(self, ".format(method.name)
    need(body.startswith(head))
    body = "def {}(".format(cls.name) + body[len(head):]
    return case.variant("class-view-to-function", [
        case.import_edit("from rest_framework.decorators import " + ", ".join(sorted(imported))),
        Edit(text.line_start(cls), text.line_end(cls), "\n".join(decorators) + "\n" + body)])


@transformation("function-view-to-class")
def function_view_to_class(case):
    """@api_view(["GET"]) def v(request) -> class V(APIView): def get(self, request)."""
    text, function = case.text, case.function
    need(function is not None and isinstance(text.parents[function], ast.Module) and parameters(function)[:1] == ["request"])
    members, methods = [], []
    for decorator in function.decorator_list:
        need(isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Name) and len(decorator.args) == 1)
        name = decorator.func.id
        if name == "api_view":
            need(isinstance(decorator.args[0], (ast.List, ast.Tuple)))
            methods = [item.value for item in decorator.args[0].elts if isinstance(item, ast.Constant)]
        else:
            need(name in ("permission_classes", "authentication_classes", "throttle_classes"))
            members.append("    {} = {}\n".format(name, text.of(decorator.args[0])))
    need(len(methods) == 1 and methods[0].lower() in HTTP_METHODS)
    need(not any(isinstance(node, ast.Name) and node.id == function.name for node in ast.walk(text.tree)))
    need(not any(function.name in source for path, source in case.files.items() if path != case.path and path.endswith(".py")))
    begin, end = text.offset(function.lineno, function.col_offset), text.line_end(function)
    code = text.reindented(begin, end, "", "    ")
    head = "    def {}(".format(function.name)
    need(code.startswith(head))
    code = "    def {}(self, ".format(methods[0].lower()) + code[len(head):]
    return case.variant("function-view-to-class", [
        case.import_edit("from rest_framework.views import APIView") if "APIView" not in case.imports else Edit(0, 0, "", False),
        Edit(text.start(function), end, "class {}(APIView):\n{}{}{}".format(function.name, "".join(members), "\n" if members else "", code))])


# 11. notation
@transformation("annotated-assignment")
def annotated_assignment(case):
    text, statement = case.text, case.statement
    need(isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name))
    function = in_function(case)
    target = statement.targets[0]
    need(target.id not in outer_names(function))
    need(sum(isinstance(node, ast.AnnAssign) and text.of(node.target) == target.id for node in ast.walk(function)) == 0)
    edits = [] if "Any" in case.imports else [case.import_edit("from typing import Any")]
    return case.variant("annotated-assignment", edits + [Edit(text.end(target), text.end(target), ": Any")])


@transformation("annotated-signature")
def annotated_signature(case):
    text, function = case.text, case.function
    need(function is not None)
    given = [item for item in function.args.args if not item.annotation and item.arg not in ("self", "cls")]
    need(given)
    edits = [] if "Any" in case.imports else [case.import_edit("from typing import Any")]
    for item in given:
        after = text.between(text.end(item), text.end(item) + 1)
        edits.append(Edit(text.end(item), text.end(item), ": Any" + (" " if after == "=" else ""), False))
    return case.variant("annotated-signature", edits)


def texts_of(case):
    value = value_field(case.statement)
    need(value is not None)
    return [node for node in ast.walk(value) if isinstance(node, (ast.JoinedStr, ast.Call, ast.BinOp))]


def format_parts(node):
    """[(text, expression or None)] of an f-string with plain fields only."""
    parts = []
    for item in node.values:
        if isinstance(item, ast.Constant):
            need("{" not in item.value and "}" not in item.value and "%" not in item.value)
            parts.append((item.value, None))
        else:
            need(item.conversion == -1 and item.format_spec is None)
            parts.append((None, item.value))
    return parts


def quoted(value):
    """A text literal, with double quotes where that needs no other escapes."""
    source = repr(value)
    return '"' + source[1:-1] + '"' if source[0] == "'" and '"' not in value and "\\'" not in source else source


@transformation("f-string-to-format")
def f_string_to_format(case):
    text, variants = case.text, []
    for node in texts_of(case):
        if not isinstance(node, ast.JoinedStr) or not any(isinstance(item, ast.FormattedValue) for item in node.values) or text.is_in_f_string(node):
            continue
        need(not any(text.is_in_debug_text(item) for item in ast.walk(node) if isinstance(item, ast.FormattedValue)))
        parts = format_parts(node)
        given = [item_of(text, item) for _, item in parts if item is not None]
        parent = text.parents.get(node)
        is_tight = isinstance(parent, (ast.Attribute, ast.BinOp, ast.UnaryOp, ast.Await)) or isinstance(parent, ast.Subscript) and parent.value is node
        span = (text.start(node), text.end(node))
        form = quoted("".join(part if part is not None else "{}" for part, _ in parts))
        variants.append(case.variant("f-string-to-format", [Edit(*span, "{}.format({})".format(form, ", ".join(given)))]))
        form = quoted("".join(part if part is not None else "%s" for part, _ in parts))
        variants.append(case.variant("f-string-to-percent", [Edit(*span, ("({} % ({},))" if is_tight else "{} % ({},)").format(form, ", ".join(given)))]))
        joined = " + ".join(quoted(part) if part is not None else "str({})".format(item_of(text, item)) for part, item in parts)
        variants.append(case.variant("f-string-to-plus", [Edit(*span, "({})".format(joined) if is_tight else joined)]))
        break
    need(variants)
    return variants


@transformation("format-to-f-string")
def format_to_f_string(case):
    text = case.text
    for node in texts_of(case):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" \
                and isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str) and not node.keywords:
            pattern, given, mark = node.func.value.value, node.args, r"\{\}"
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
            pattern, mark = node.left.value, "%s"
            need(isinstance(node.right, ast.Tuple))   # "%s" % value unpacks the value when it is a tuple
            given = node.right.elts
        else:
            continue
        pieces = re.split(mark, pattern)
        need(len(pieces) == len(given) + 1 and not any(char in piece for piece in pieces for char in "{}%\"\\\n\r"))
        sources = [item_of(text, item) for item in given]
        need(not any('"' in item or "\n" in item or "\\" in item or "{" in item or isinstance(kind, (ast.Starred, ast.Lambda)) for item, kind in zip(sources, given)))
        new = 'f"' + pieces[0] + "".join("{" + item + "}" + piece for item, piece in zip(sources, pieces[1:])) + '"'
        return case.variant("format-to-f-string", [Edit(text.start(node), text.end(node), new)])
    raise NotApplicable


@transformation("literal-to-constant")
def literal_to_constant(case):
    """f("x") -> LITERAL = "x" on the level of the module; f(LITERAL)."""
    text, statement = case.text, case.statement
    value = value_field(statement)
    need(value is not None and case.function is not None)
    for node in ast.walk(value):
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float)) and not isinstance(node.value, bool) and node.value not in ("", 0, 1):
            if text.is_in_f_string(node):
                continue
            name = fresh_name(text, "GIVEN_VALUE")
            place = helper_place(case)
            return case.variant("literal-to-constant", [Edit(place, place, "{} = {}\n\n\n".format(name, wrapped(text, node))),
                                                        Edit(text.start(node), text.end(node), name)])
    raise NotApplicable


@transformation("lambda-to-def")
def lambda_to_def(case):
    text, statement = case.text, case.statement
    value = usable_value(case)
    for node in ast.walk(value):
        if isinstance(node, ast.Lambda) and not node.args.defaults and not any(node.args.kw_defaults) and plain(node):
            need(not any(isinstance(item, COMPREHENSIONS + (ast.Lambda,)) for item in path_to(value, node)[:-1]) and not text.is_in_f_string(node))
            name = fresh_name(text, "run_later", "callback")
            code = "def {}({}):\n    return {}".format(name, ast.unparse(node.args), wrapped(text, node.body))
            return case.variant("lambda-to-def", [before(case, statement, code), Edit(text.start(node), text.end(node), name)])
    raise NotApplicable


@transformation("lines-split")
def lines_split(case):
    """The arguments of the call of the statement on lines of their own."""
    text, statement = case.text, case.statement
    need(isinstance(statement, (ast.Assign, ast.Return, ast.Expr)) and isinstance(statement.value, ast.Call))
    call = statement.value
    given = sorted(list(call.args) + list(call.keywords), key=lambda item: (item.lineno, item.col_offset))
    need(given and "\n" not in text.of(statement) and not any(isinstance(item, ast.GeneratorExp) for item in given))
    indent = text.indent(statement)
    opening = text.end(call.func)
    need(text.between(opening, opening + 1) == "(")
    new = "(\n" + "".join("{}    {},\n".format(indent, text.of(item)) for item in given) + indent + ")"
    return case.variant("lines-split", [Edit(opening, text.end(call), new)])


@transformation("unparse")
def unparse(case):
    """The whole file as ast.unparse writes it: other quotes, no comments, one line per statement."""
    text = case.text
    source = ast.unparse(text.tree) + "\n"
    need(source != text.text)
    nodes = [node for node in ast.walk(text.tree) if isinstance(node, (ast.stmt, ast.ExceptHandler))]
    again = [node for node in ast.walk(ast.parse(source)) if isinstance(node, (ast.stmt, ast.ExceptHandler))]
    need(len(nodes) == len(again) and case.statement in nodes)
    twin = again[nodes.index(case.statement)]
    first = min([twin.lineno] + [item.lineno for item in getattr(twin, "decorator_list", [])])
    body = getattr(twin, "body", None)
    last = max(twin.lineno, body[0].lineno - 1) if isinstance(body, list) and body and not isinstance(body[0], ast.match_case) else twin.end_lineno
    from rule_forms.case import Variant
    return Variant("unparse", {case.path: source}, {case.path: set(range(first, last + 1))})


@transformation("augmented-assignment")
def augmented_assignment(case):
    """x += 1 <-> x = x + 1."""
    text, statement = case.text, case.statement
    signs = {ast.Add: "+", ast.Sub: "-"}

    def is_number(node):   # += changes an array of the caller in place
        return case.function is not None and not (isinstance(node, ast.Name) and node.id in parameters(case.function)) and not has_calls(node)
    if isinstance(statement, ast.AugAssign) and type(statement.op) in signs and isinstance(statement.value, ast.Constant):
        need(isinstance(statement.value.value, int) and is_number(statement.target))
        target = text.of(statement.target)
        return case.variant("augmented-assignment", [Edit(text.start(statement), text.end(statement), "{0} = {0} {1} {2}".format(
            target, signs[type(statement.op)], text.of(statement.value)))])
    need(isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.value, ast.BinOp))
    value = statement.value
    need(type(value.op) in signs and isinstance(value.right, ast.Constant) and isinstance(value.right.value, int))
    need(text.of(value.left) == text.of(statement.targets[0]) and is_number(value.left))
    return case.variant("augmented-assignment", [Edit(text.start(statement), text.end(statement), "{} {}= {}".format(
        text.of(value.left), signs[type(value.op)], text.of(value.right)))])
