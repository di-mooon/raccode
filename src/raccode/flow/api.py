"""Data flow inside one Python function for the review rules (Python 3.10+, standard library only).

    module = flow.Module(tree, "app/views.py", source)     # one per file: parents, scopes, functions
    flow = module.flow(function_node)                         # one per function, built on demand; the module body too

Questions a rule asks (every node is a node of module.tree, inside the function of the flow):
    flow.definitions(node)        reaching definitions of a Name, an attribute path (self.x) or an item (d["k"])
    flow.possible_values(expr)    the expressions the value can come from (names, ternary, "or" unfolded)
    flow.guards(node)             conditions that hold at the node: tests that dominate it, early exits, assert,
                                  the left part of and/or, the test of a ternary, filters of a comprehension;
                                  strict=False: tests passed on the way, even if a call could change the answer since
    flow.nullness(expr)           "none", "not_none", "maybe" or None (nothing is known)
    flow.truth(test)              True, False or None: the test always gives this value at its place

An answer that is not proven is None, an empty list or a Definition of the kind "unknown": a rule treats it as
"stay silent".

Three modes. module.flow(node) proves: what is inside an object the function did not make itself (attributes, items, length)
is unknown after any call, loop over an object, with, yield or await, and after a store to a place of the same name in any
object. module.flow(node, hidden=False) is for a rule that measures its precision: only a call that gets the object, or an
object that is visibly shared, counts. module.flow(node, hidden="near") proves too, but takes calls of functions and reading
calls in between for what they look like: they leave alone an object they are not given. A method of another object, a
callback, a loop over something that can be a generator and everything that waits still count. Names of variables are exact
in all of them. What the proof takes for granted:
  - reading has no side effects: an attribute, an item, a comparison, an operator, a truth, len(), str(), a gettext call; a
    store changes its own place only (properties and setters of the same file and Django's user / user_id are known); an import runs nothing;
  - self.method() is the method of this class, also when a class of another file has its own one;
  - x *= 2 is arithmetic; other threads are thought of only where the function waits, calls or gives control away;
  - a lock is released by a call that names it, that gets it, or by a function of the same file that does;
  - strip(), lower(), isoformat() and the other methods only texts and dates have are theirs; x.get("name") asks a dictionary;
  - a context manager from another file lets the error out; the kind of a context manager (lock, file) is told by its name;
  - guards, nullness and truth look at one function, its callers are not asked.

The control flow graph has one unit for a simple statement, a test, a loop step, a with item, an
except clause or a case; a finally block is copied for every way out of its try, so a return does not mix with the
normal end of the block. The word lists name the standard library, frameworks and builtin methods only.
"""
import ast
import builtins
import re

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
SCOPES = FUNCTIONS + (ast.Lambda, ast.ClassDef, ast.Module)
TRY_STATEMENTS = (ast.Try,) + ((ast.TryStar,) if hasattr(ast, "TryStar") else ())
MAX_UNITS = 6000        # generated tables and huge switch functions: the caller skips the function
MAX_DEPTH = 12          # of value chains: x = y; y = z; ...

# Fields without child nodes: the index pass over a file spends its time on getattr
_PLAIN_FIELDS = {"ctx", "op", "ops", "id", "attr", "arg", "module", "level", "kind", "type_comment", "lineno",
                 "simple", "is_async", "conversion", "asname", "rest", "type_ignores", "tag", "name"}
_NO_CHILDREN = (ast.Global, ast.Nonlocal, ast.Constant, ast.Import, ast.ImportFrom, ast.alias, ast.Pass, ast.Name)
_CHILD_FIELDS = {}

NEVER_RETURNS = {"sys.exit", "exit", "quit", "os._exit", "os.abort", "pytest.fail", "pytest.skip", "pytest.exit",
                 "pytest.xfail", "self.fail", "self.skipTest", "abort", "flask.abort", "parser.error", "parser.exit"}
NEVER_RETURNS_METHODS = {"fail_json", "exit_json"}      # Ansible modules
SWALLOWING_CONTEXTS = {"suppress", "raises", "assertRaises", "assertRaisesMessage", "assertRaisesRegex", "warns",
                       "deprecated_call", "subTest", "ExitStack", "AsyncExitStack"}
CATCH_ALL = {"Exception", "BaseException"}

# Calls that do not change their arguments or their object
PURE_FUNCTIONS = {
    "len", "str", "repr", "int", "float", "bool", "bytes", "isinstance", "issubclass", "hasattr", "getattr", "print",
    "type", "id", "hash", "list", "tuple", "dict", "set", "frozenset", "sorted", "min", "max", "sum", "any", "all",
    "abs", "round", "range", "enumerate", "zip", "map", "filter", "reversed", "format", "callable", "ord", "chr",
    "divmod", "pow", "Decimal", "_", "gettext", "ngettext", "gettext_lazy", "force_str", "smart_str", "iter",
    "deepcopy", "copy", "dumps", "Path", "quote", "escape", "reverse", "ascii", "bin", "hex", "oct", "vars", "dir"}
PURE_METHODS = {
    "get", "keys", "values", "items", "copy", "strip", "lstrip", "rstrip", "split", "rsplit", "splitlines", "join",
    "lower", "upper", "title", "capitalize", "startswith", "endswith", "find", "rfind", "index", "rindex", "count",
    "replace", "format", "encode", "decode", "isdigit", "isalpha", "isalnum", "isnumeric", "isspace", "zfill",
    "partition", "rpartition", "casefold", "swapcase", "center", "ljust", "rjust", "isoformat", "strftime",
    "timestamp", "date", "time", "total_seconds", "astimezone", "hexdigest", "digest", "exists", "filter",
    "exclude", "all", "first", "last", "values_list", "order_by", "select_related", "prefetch_related", "distinct",
    "only", "defer", "annotate", "aggregate", "union", "intersection", "difference", "issubset", "issuperset",
    "match", "search", "fullmatch", "findall", "finditer", "group", "groups", "groupdict", "debug", "info",
    "warning", "warn", "error", "exception", "critical", "log", "is_authenticated", "has_perm", "get_absolute_url",
    "model_dump", "json", "dict"}
# Pure calls whose answer still changes: the database, a disk, a clock, a stream
UNSTABLE_CALLS = {"exists", "count", "first", "last", "all", "aggregate", "filter", "time", "date", "json"}
# They read an iterator to its end: the second time the answer is another one
CONSUMING_CALLS = {"any", "all", "sum", "list", "tuple", "set", "frozenset", "dict", "sorted", "min", "max", "zip", "map",
                   "enumerate", "iter", "next"}
PATTERN_METHODS = {"match", "search", "fullmatch", "findall", "finditer"}   # of a parser too: that one moves on
SELF_CHANGING_METHODS = {"is_valid", "full_clean", "refresh_from_db"}       # they change their own object only
# The result is a new object that holds none of the arguments
FRESH_CALLS = {"len", "str", "int", "float", "bool", "sum", "hash", "repr", "abs", "round", "isinstance", "issubclass",
               "callable", "range", "id", "ord", "chr", "print", "format", "hasattr", "Decimal", "dumps", "quote", "escape",
               "deepcopy", "lower", "upper", "strip", "lstrip", "rstrip", "split", "rsplit", "splitlines", "join",
               "startswith", "endswith", "encode", "decode", "isoformat", "strftime", "count", "exists", "hexdigest",
               "render_to_string", "gettext", "_", "now", "utcnow", "today", "uuid4"}
MUTATING_METHODS = {
    "append", "extend", "insert", "remove", "pop", "popitem", "clear", "update", "setdefault", "sort", "reverse", "add",
    "discard", "difference_update", "intersection_update", "symmetric_difference_update", "appendleft", "extendleft",
    "popleft", "rotate", "__setitem__", "__delitem__"}

# Proof mode: calls that only read. Reading (an attribute, ==, a truth, len(), str()) is taken as free of side effects
READING_CALLS = {"len", "str", "repr", "int", "float", "bool", "bytes", "isinstance", "issubclass", "hasattr", "getattr",
                 "print", "type", "id", "hash", "abs", "round", "range", "format", "callable", "ord", "chr", "divmod", "pow",
                 "ascii", "bin", "hex", "oct", "Decimal", "_", "gettext", "ngettext", "gettext_lazy", "force_str", "escape",
                 "quote", "super"}
LIBRARY_READERS = {"Decimal", "_", "gettext", "ngettext", "gettext_lazy", "force_str", "escape", "quote"}     # imported
# Methods only a text, a number or a date has: they change nothing whoever the object is
TEXT_METHODS = {"strip", "lstrip", "rstrip", "split", "rsplit", "splitlines", "lower", "upper", "title", "capitalize",
                "startswith", "endswith", "rfind", "rindex", "encode", "decode", "isdigit", "isalpha", "isalnum",
                "isnumeric", "isspace", "zfill", "partition", "rpartition", "casefold", "swapcase", "ljust", "rjust",
                "isoformat", "strftime", "total_seconds", "astimezone", "hexdigest"}
# Built-in calls that go through their argument at once, and the ones that do it when their result is read
ITERATING_CALLS = {"list", "tuple", "dict", "set", "frozenset", "sorted", "min", "max", "sum", "any", "all"}
GENERATOR_READERS = {"join", "extend", "update", "bulk_create", "bulk_update", "add_all", "executemany", "writelines"}
LAZY_CALLS = {"enumerate", "zip", "map", "filter", "reversed", "iter", "islice", "chain"}
# Their result holds the items of the argument: a change of an item is a change inside the argument
ITEM_CALLS = {"min", "max", "list", "tuple", "set", "frozenset", "sorted", "enumerate", "zip", "reversed", "filter", "iter", "islice",
              "chain", "dict", "copy"}

# Other threads and tasks go on while they run
WAITING_CALLS = {"sleep", "wait", "join", "acquire", "gather", "result", "select", "poll", "communicate", "run_until_complete", "recv", "send",
                 "refresh_from_db", "wait_for", "as_completed"}


LOCK_WORDS = {"lock", "locks", "locked", "rlock", "redlock", "flock", "filelock", "mutex", "semaphore", "sem"}
NO_LOCK_WORDS = {"no", "without", "null", "dummy", "fake", "skip", "timeout", "wait"}      # no_lock(), lock_timeout(5)

MANAGERS = {"objects", "_default_manager", "_base_manager"}
_NOT_NONE_CALLS = {"len", "str", "int", "float", "bool", "list", "dict", "set", "tuple", "sorted", "repr", "range",
                   "bytes", "enumerate", "zip", "sum", "isinstance", "frozenset"}


# ---- nodes ------------------------------------------------------------------------------------------------------

def child_fields(kind):
    fields = _CHILD_FIELDS.get(kind)
    if fields is None:
        if kind in _NO_CHILDREN:
            fields = ()
        elif kind is ast.arg:
            fields = ("annotation",)
        else:
            fields = tuple(field for field in kind._fields if field not in _PLAIN_FIELDS)
        _CHILD_FIELDS[kind] = fields
    return fields


def children(node):
    """Child nodes in the order of the fields; without contexts and operators."""
    found = []
    for field in child_fields(type(node)):
        value = getattr(node, field, None)
        if value.__class__ is list:
            for item in value:
                if isinstance(item, ast.AST):
                    found.append(item)
        elif isinstance(value, ast.AST):
            found.append(value)
    return found


def walk(node):
    """ast.walk in source order, nested functions and lambdas included."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        below = children(current)
        below.reverse()
        stack.extend(below)


def dotted(node):
    """"a.b.c" of a Name or an Attribute chain, "" for anything else; a call inside the chain gives "a.b().c"."""
    parts = []
    while True:
        if isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Name):
            parts.append(node.id)
            return ".".join(reversed(parts))
        elif isinstance(node, ast.Call) and parts:
            inner = dotted(node.func)
            return inner + "()." + ".".join(reversed(parts)) if inner else ""
        else:
            return ""


def last_name(node):
    """The name a call or a reference ends with: save for order.save, atomic for transaction.atomic()."""
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def key(node):
    """Structural key of an expression: equal keys mean the same expression, whatever quotes and spaces."""
    kind = type(node)
    if kind is ast.Name:
        return node.id
    if kind is ast.Attribute:
        return key(node.value) + "." + node.attr
    if kind is ast.Constant:
        return type(node.value).__name__[0] + ":" + repr(node.value) if node.value is not None else "None"
    if kind is ast.Subscript:
        return key(node.value) + "[" + key(node.slice) + "]"
    if kind is ast.Call:
        parts = [key(argument) for argument in node.args]
        parts += [(word.arg or "**") + "=" + key(word.value) for word in node.keywords]
        return key(node.func) + "(" + ",".join(parts) + ")"
    if kind is ast.Starred:
        return "*" + key(node.value)
    if kind is ast.Await:
        return "await " + key(node.value)
    if kind is ast.NamedExpr:
        return key(node.value)
    return ast.dump(node)


def path_root(node):
    """The Name an attribute path or an item starts with: d for d["k"].x; None when it starts with a call."""
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node if isinstance(node, ast.Name) else None


def _root_id(node):   # "" for a path that starts with a call
    root = path_root(node)
    return root.id if root is not None else ""


def path_names(node):
    return {part.id for part in walk(node) if isinstance(part, ast.Name)}


def is_path(node):
    """self.x, d["k"], d[k], a.b["c"].d: a place that can be written and read back."""
    if not isinstance(node, (ast.Attribute, ast.Subscript)):
        return False
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        if isinstance(node, ast.Subscript):
            index = node.slice
            if isinstance(index, ast.UnaryOp):
                index = index.operand
            if not isinstance(index, (ast.Constant, ast.Name, ast.Attribute)):
                return False
        node = node.value
    return isinstance(node, ast.Name)


def item_key(container, index):
    """The key of the place container[index], for the test `index in container`; "" when it is not a place."""
    if (isinstance(container, ast.Name) or is_path(container)) and isinstance(
            index, (ast.Constant, ast.Name, ast.Attribute)):
        return key(container) + "[" + key(index) + "]"
    return ""


def covers(outer, inner):
    """The place self.x covers self.x, self.x.y and self.x["k"]."""
    return inner == outer or (inner.startswith(outer) and inner[len(outer)] in ".[")


def is_text_constant(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def is_none(node):
    return isinstance(node, ast.Constant) and node.value is None


def position(node):
    return (getattr(node, "lineno", 0), getattr(node, "col_offset", 0))


def inside(node, ancestor, parent):
    while node is not None:
        if node is ancestor:
            return True
        node = parent.get(id(node))
    return False


def targets_of(target, index=None):
    """(target node, place): a, (b, *c) gives a 0, b 1, c 1; a single target has the place None."""
    if isinstance(target, (ast.Tuple, ast.List)):
        found = []
        for number, element in enumerate(target.elts):
            found += targets_of(element, number if index is None else index)
        return found
    if isinstance(target, ast.Starred):
        return targets_of(target.value, -1 if index is None else index)
    return [(target, index)]


def parameters(arguments):
    found = list(arguments.posonlyargs) + list(arguments.args) + list(arguments.kwonlyargs)
    if arguments.vararg:
        found.append(arguments.vararg)
    if arguments.kwarg:
        found.append(arguments.kwarg)
    return found


def parameter_defaults(arguments):
    """{parameter name: default expression} of the parameters that have one."""
    positional = list(arguments.posonlyargs) + list(arguments.args)
    found = {}
    for argument, default in zip(positional[len(positional) - len(arguments.defaults):], arguments.defaults):
        found[argument.arg] = default
    for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults):
        if default is not None:
            found[argument.arg] = default
    return found


def _slots(node):
    """Children in the order Python evaluates them."""
    if isinstance(node, ast.IfExp):
        return [node.test, node.body, node.orelse]
    if isinstance(node, ast.Dict):
        return [part for pair in zip(node.keys, node.values) for part in pair if part is not None]
    if isinstance(node, ast.DictComp):
        return list(node.generators) + [node.key, node.value]
    if isinstance(node, COMPREHENSIONS):
        return list(node.generators) + [node.elt]
    if isinstance(node, ast.comprehension):
        return [node.iter, node.target] + list(node.ifs)
    if isinstance(node, ast.Assign):
        return [node.value] + list(node.targets)
    if isinstance(node, ast.NamedExpr):
        return [node.value, node.target]
    return children(node)


def _may_skip(above, child):
    """The parent can be evaluated without this child: b in `a and b`, the branches of a ternary, c in a < b < c."""
    if isinstance(above, ast.BoolOp):
        return above.values[0] is not child
    if isinstance(above, ast.IfExp):
        return above.test is not child
    if isinstance(above, ast.Compare):
        return any(child is part for part in above.comparators[1:])
    if isinstance(above, COMPREHENSIONS):
        return child is not above.generators[0]
    if isinstance(above, ast.comprehension):
        return child is not above.iter
    return isinstance(above, (ast.Lambda,) + FUNCTIONS)


def evaluation_order(first, second, parent):
    """Of two nodes of one statement: "always" when the first one is evaluated before the second one, "maybe" when a
    condition can skip it, "" when it comes later."""
    chain, node = {}, second
    while node is not None:
        above = parent.get(id(node))
        chain[id(above)] = node
        node = above
    order, child = "always", first
    while True:
        above = parent.get(id(child))
        if above is None:
            return ""
        if id(above) in chain:
            break
        if _may_skip(above, child) and not (isinstance(above, ast.comprehension) and id(parent.get(id(above))) in chain):
            order = "maybe"
        child = above
    other = chain[id(above)]
    if other is child:
        return ""
    for part in _slots(above):
        if part is child:
            return "" if isinstance(above, ast.IfExp) and child is not above.test else order    # one of the two runs
        if part is other:
            return ""
    return ""


def precedes(first, second, parent):
    """evaluation_order, and "maybe" when both are in one comprehension: the turn before comes first."""
    order = evaluation_order(first, second, parent)
    above = None if order else parent.get(id(first))
    while above is not None and not isinstance(above, ast.stmt):
        if isinstance(above, COMPREHENSIONS) and inside(second, above, parent) and not any(
                inside(one, above.generators[0].iter, parent) for one in (first, second)):
            return "maybe"
        above = parent.get(id(above))
    return order


def references(node):
    """Names and paths a value can be without a copy: x, self.items, a or b, a if c else b."""
    if isinstance(node, ast.Name) or is_path(node):
        return [node]
    if isinstance(node, ast.IfExp):
        return references(node.body) + references(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [one for value in node.values for one in references(value)]
    if isinstance(node, ast.NamedExpr):
        return references(node.value)
    return []


# ---- values of literals and conditions ---------------------------------------------------------------------------

def literal_nullness(node):
    if isinstance(node, ast.Constant):
        return "none" if node.value is None else "not_none"
    if isinstance(node, (ast.List, ast.Dict, ast.Set, ast.Tuple, ast.JoinedStr, ast.Lambda, ast.Compare, ast.BinOp,
                         ast.UnaryOp) + COMPREHENSIONS):
        return "not_none"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _NOT_NONE_CALLS:
        return "not_none"
    if isinstance(node, ast.IfExp):
        found = {literal_nullness(node.body), literal_nullness(node.orelse)}
        if "none" in found or "maybe" in found:
            return "none" if found == {"none"} else "maybe"
        return "not_none" if found == {"not_none"} else None
    return None


def literal_truth(node):
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        if not node.elts:
            return False
        return True if any(not isinstance(item, ast.Starred) for item in node.elts) else None
    if isinstance(node, ast.Dict):
        return False if not node.keys else (True if any(item is not None for item in node.keys) else None)
    if isinstance(node, (ast.Lambda, ast.GeneratorExp)):
        return True
    return None


def constant_truth(node):
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = constant_truth(node.operand)
        return None if inner is None else not inner
    return None


class Definition:
    """One place that gives a name or a path its value.

    kind: assign, unpack (value is the whole right side, index the place in it), aug, walrus, param (value: the
    default or None), for (value: what is iterated), comp, with, except, import, def, class, delete, case, global
    (assigned on module level), unknown (the value comes from outside: a call may have changed the object).
    """
    __slots__ = ("name", "node", "value", "kind", "unit", "index", "number", "statement")

    def __init__(self, name, node, value, kind, unit=-1, index=None, statement=None):
        self.name, self.node, self.value, self.kind = name, node, value, kind
        self.unit, self.index, self.number, self.statement = unit, index, -1, statement

    @property
    def line(self):
        return getattr(self.node, "lineno", 0)

    def __repr__(self):
        return "Definition({} {} line {})".format(self.kind, self.name, self.line)


class Guard:
    """One condition that holds: op is truthy, is, ==, in, <, <=, >, >=, isinstance; positive says which way.
    `a is not None` is op "is", right None, positive False."""
    __slots__ = ("op", "left", "right", "positive", "key", "test", "derived")

    def __init__(self, op, left, right, positive, test, derived=False):
        self.op, self.left, self.right, self.positive, self.test = op, left, right, positive, test
        self.derived = derived          # follows from another guard, the code does not ask it
        self.key = key(left) if right is None else "{} {} {}".format(key(left), op, key(right))

    def __repr__(self):
        return "Guard({}{})".format("" if self.positive else "not ", self.key)


_NEGATED = {ast.NotEq: "==", ast.IsNot: "is", ast.NotIn: "in"}
_PLAIN = {ast.Eq: "==", ast.Is: "is", ast.In: "in", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}


def atoms(test, positive=True):
    """Guards that follow from "test is true" (positive) or "test is false"."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return atoms(test.operand, not positive)
    if isinstance(test, ast.BoolOp):
        if isinstance(test.op, ast.And) == positive:
            return [atom for value in test.values for atom in atoms(value, positive)]
        return [Guard("truthy", test, None, positive, test)]
    if isinstance(test, ast.NamedExpr):
        return [Guard("truthy", test.target, None, positive, test)] + atoms(test.value, positive)
    if isinstance(test, ast.Compare):
        return _comparison_atoms(test, positive)
    if isinstance(test, ast.Call) and isinstance(test.func, ast.Name):
        if test.func.id == "bool" and len(test.args) == 1:
            return atoms(test.args[0], positive)
        if test.func.id == "isinstance" and len(test.args) == 2:
            return [Guard("isinstance", test.args[0], test.args[1], positive, test)]
    return [Guard("truthy", test, None, positive, test)]


def _comparison_atoms(test, positive):
    if len(test.ops) == 1:
        kind = type(test.ops[0])
        left, right = test.left, test.comparators[0]
        if kind in _NEGATED:
            guard = Guard(_NEGATED[kind], left, right, not positive, test)
        else:
            guard = Guard(_PLAIN[kind], left, right, positive, test)
        if isinstance(left, ast.NamedExpr):
            return [guard, Guard(guard.op, left.target, right, guard.positive, test)]
        return [guard]
    if not positive:
        return [Guard("truthy", test, None, False, test)]
    found, left = [], test.left
    for operator, right in zip(test.ops, test.comparators):
        kind = type(operator)
        found.append(Guard(_NEGATED.get(kind) or _PLAIN[kind], left, right, kind not in _NEGATED, test))
        left = right
    return found


BUILTIN_CLASSES = {"str", "bytes", "bytearray", "int", "float", "complex", "bool", "list", "tuple", "dict", "set", "frozenset",
                   "type", "range", "memoryview", "date", "datetime", "timedelta", "time", "defaultdict", "deque"}


def nullness_from(guard, name):
    """What the guard says about the expression with this key."""
    if guard.op == "truthy":
        return "not_none" if guard.positive and guard.key == name else None
    if key(guard.left) != name:
        return None
    if guard.op in ("is", "==") and is_none(guard.right):
        return "none" if guard.positive else "not_none"
    if guard.op == "==" and guard.positive and isinstance(guard.right, ast.Constant):
        return "not_none"
    if guard.op == "isinstance" and guard.positive and all(_is_class_name(one) for one in (
            guard.right.elts if isinstance(guard.right, ast.Tuple) else [guard.right])):
        return "not_none"
    return None


def _is_class_name(node):
    """A class None is no instance of. KINDS = (str, type(None)) is not one: what a constant holds is not known here."""
    name = last_name(node) if is_path(node) else ""
    if any(word in name for word in ("None", "Hashable", "Any", "Protocol")):
        return False
    return name in BUILTIN_CLASSES or name[:1].isupper() and not name.isupper()


def is_stable(guard):
    """Asking the condition again gives the same answer while its names keep their objects."""
    for side in (guard.left, guard.right):
        for part in walk(side) if side is not None else ():
            if isinstance(part, ast.Call):
                name, method = last_name(part), isinstance(part.func, ast.Attribute)
                if name in UNSTABLE_CALLS or name not in PURE_FUNCTIONS and name not in PURE_METHODS:
                    return False
                if method and (dotted(part.func.value) in ("self", "cls") or name == "get" and not part.args or name in
                               PATTERN_METHODS and dotted(part.func.value) not in ("re", "regex")):
                    return False
                if not method and name in CONSUMING_CALLS:
                    return False
            elif isinstance(part, (ast.Await, ast.Yield, ast.YieldFrom)):
                return False
    return True


def guard_names(guard):
    return path_names(guard.left) | (path_names(guard.right) if guard.right is not None else set())


def implied(asked, known):
    """The answer to one condition that another one gives; None when it says nothing."""
    if asked.key == known.key and asked.op == known.op:
        return asked.positive == known.positive
    left = key(asked.left)
    if left != key(known.left):
        return None
    if asked.op == "is" and is_none(asked.right):
        told = nullness_from(known, left)
        return None if told is None else (told == "none") == asked.positive
    if asked.op == "truthy":
        if known.op in ("is", "==") and is_none(known.right) and known.positive:
            return not asked.positive
        if known.op == "==" and known.positive and isinstance(known.right, ast.Constant):
            return bool(known.right.value) == asked.positive
        return None
    if asked.op == "==" and isinstance(asked.right, ast.Constant):
        if known.op == "==" and known.positive and isinstance(known.right, ast.Constant):
            return (asked.right.value == known.right.value) == asked.positive
        if known.op == "truthy" and not known.positive and asked.right.value:
            return not asked.positive
    return None


def follows(asked, known):
    """The answer to a condition that all the known ones about the same expression give together: x < 0 answers x > 100, not x
    answers x > 0 and x.startswith("a"). Every kind of value the expression can have there is tried: the numbers and texts of the
    conditions, one between each two of them, nothing, and a number that has no order."""
    about = _measured(asked)
    others = [one for one in map(_measured, known) if one is not None and about is not None and one[0] == about[0]] if about else []
    if not others:
        return None
    constants = [one[3] for one in others + [about] if one[2] != "truthy"]
    values = _values_between(constants)
    left = [value for value in values if all(_holds(value, one) for one in others)] if values else []
    answers = [_holds(value, about) for value in left]
    return False if answers and not any(answers) else True if answers and all(answers) else None


_MIRRORED = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "=="}
_NO_ORDER = float("nan")


def _measured(guard):
    """(expression, positive, operator, constant) of a comparison with a number or a text, of x.startswith("a") and of the bare x.
    a < b with two names is the distance between them compared with 0."""
    left, right, operator = guard.left, guard.right, guard.op
    if operator == "truthy":
        if isinstance(left, ast.Call) and isinstance(left.func, ast.Attribute) and left.func.attr in ("startswith", "endswith") and len(
                left.args) == 1 and not left.keywords and is_text_constant(left.args[0]):
            return key(left.func.value), guard.positive, left.func.attr, left.args[0].value
        return key(left), guard.positive, operator, None
    if operator not in _MIRRORED:
        return None
    if _number_or_text(left) is not None:
        left, right, operator = right, left, _MIRRORED[operator]
    constant = _number_or_text(right)
    if constant is not None:
        return key(left), guard.positive, operator, constant
    if isinstance(right, ast.Constant) or isinstance(left, ast.Constant):
        return None
    first, second = key(left), key(right)
    if first > second:
        first, second, operator = second, first, _MIRRORED[operator]
    return first + " - " + second, guard.positive, operator, 0


def _number_or_text(node):
    sign = -1 if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) else 1
    node = node.operand if sign < 0 else node
    if not isinstance(node, ast.Constant) or isinstance(node.value, (bool, complex)) or not isinstance(node.value, (int, float, str)):
        return None
    if isinstance(node.value, str):
        return node.value if sign > 0 else None
    return sign * node.value if abs(node.value) < 1e15 else None


def _values_between(constants):
    """One value of each kind the conditions can tell apart; none when numbers and texts are mixed."""
    if all(isinstance(one, str) for one in constants):
        parts = set(constants) | {""}
        return sorted(parts | {one + other for one in parts for other in parts} | {one + "\0" for one in parts} | {"\0" + one for one in parts}) + [None]
    if any(isinstance(one, str) for one in constants):
        return []
    points = sorted(set(constants) | {0})
    return points + [(one + other) / 2 for one, other in zip(points, points[1:])] + [points[0] - 1, points[-1] + 1, _NO_ORDER, None]


def _holds(value, condition):
    """The value can be there when the condition has this answer; a comparison that fails lets nothing through."""
    _, positive, operator, constant = condition
    if operator == "truthy":
        return bool(value) is positive
    if value is None and operator != "==":
        return False
    if operator in ("startswith", "endswith"):
        return getattr(value, operator)(constant) is positive
    if operator == "==":
        return (value == constant) is positive
    if isinstance(constant, str):
        return True                 # the order of two texts is not looked at
    return {"<": value < constant, "<=": value <= constant, ">": value > constant, ">=": value >= constant}[operator] is positive


# ---- control flow graph -------------------------------------------------------------------------------------------

class Unit:
    """One step of the control flow. next: [(unit, None or (test, bool))]; raises: units an exception goes to."""
    __slots__ = ("index", "kind", "node", "next", "raises", "back", "raised_from")

    def __init__(self, index, kind, node):
        self.index, self.kind, self.node = index, kind, node
        self.next, self.raises, self.back, self.raised_from = [], [], [], []

    def __repr__(self):
        return "Unit({} {} line {})".format(self.index, self.kind, getattr(self.node, "lineno", 0))


class FlowTooLarge(Exception):
    """The function has more units than MAX_UNITS: rules leave it out."""


def _quiet(node):
    """The expression cannot raise."""
    kind = type(node)
    if kind in (ast.Constant, ast.Name, ast.Lambda):
        return True
    if kind in (ast.Tuple, ast.List):
        return all(_quiet(item) for item in node.elts)
    if kind is ast.Dict:
        return not node.keys
    if kind is ast.UnaryOp:
        return isinstance(node.op, ast.Not) and _quiet(node.operand)
    if kind is ast.BoolOp:
        return all(_quiet(value) for value in node.values)
    if kind is ast.Compare:
        return all(isinstance(operator, (ast.Is, ast.IsNot)) for operator in node.ops) and _quiet(node.left) and all(
            _quiet(right) for right in node.comparators)
    return False


def _quiet_statement(node):
    kind = type(node)
    if kind in (ast.Pass, ast.Break, ast.Continue, ast.Global, ast.Nonlocal):
        return True
    if kind is ast.Assign:
        return all(isinstance(target, ast.Name) for target in node.targets) and _quiet(node.value)
    if kind is ast.AnnAssign:
        return isinstance(node.target, ast.Name) and (node.value is None or _quiet(node.value))
    if kind is ast.Return:
        return node.value is None or _quiet(node.value)
    if kind is ast.Expr:
        return isinstance(node.value, ast.Constant)
    return False


_LOOP, _HANDLER, _FINALLY = "loop", "handler", "finally"
_RETURN, _BREAK, _CONTINUE, _RAISE = "return", "break", "continue", "raise"


class _Frame:
    __slots__ = ("kind", "breaks", "head", "dispatch", "body", "landings")

    def __init__(self, kind, head=-1, dispatch=-1, body=()):
        self.kind, self.head, self.dispatch, self.body = kind, head, dispatch, body
        self.breaks, self.landings = [], {}


class _Builder:
    """Builds the units of one function body. A frontier is the list of open edges (unit, label)."""

    def __init__(self, module, body):
        self.module = module
        self.units, self.by_node, self.frames, self.leaves = [], {}, [], {}
        self.entry = self.unit("entry", None)
        self.exit = self.unit("exit", None)
        self.raise_exit = self.unit("raise_exit", None)
        self.leave(self.body(body, [(self.entry, None)]), _RETURN)
        for unit in self.units:
            for target, label in unit.next:
                self.units[target].back.append((unit.index, label))
            for target in unit.raises:
                self.units[target].raised_from.append(unit.index)

    def unit(self, kind, node, registered=None):
        index = len(self.units)
        if index > MAX_UNITS:
            raise FlowTooLarge()
        self.units.append(Unit(index, kind, node))
        registered = registered if registered is not None else node
        if registered is not None:
            self.by_node.setdefault(id(registered), []).append(index)
        return index

    def link(self, frontier, target):
        for source, label in frontier:
            self.units[source].next.append((target, label))

    def step(self, kind, node, frontier, registered=None, quiet=False):
        """A new unit after the frontier, with the way an exception takes."""
        index = self.unit(kind, node, registered)
        self.link(frontier, index)
        if not quiet:
            target = self.raise_target()
            self.units[index].raises.append(target)
        return index

    def raise_target(self):
        for place in range(len(self.frames) - 1, -1, -1):
            frame = self.frames[place]
            if frame.kind == _HANDLER:
                return frame.dispatch
            if frame.kind == _FINALLY:
                if _RAISE not in frame.landings:
                    self.leave([], _RAISE)
                return frame.landings[_RAISE]
        return self.raise_exit

    def leave(self, frontier, way):
        """Jump out: return, break, continue or raise, through the finally blocks on the way."""
        for place in range(len(self.frames) - 1, -1, -1):
            frame = self.frames[place]
            if frame.kind == _LOOP and way in (_BREAK, _CONTINUE):
                if way == _BREAK:
                    frame.breaks.extend(frontier)
                else:
                    self.link(frontier, frame.head)
                return
            if frame.kind == _HANDLER and way == _RAISE:
                self.link(frontier, frame.dispatch)
                return
            if frame.kind == _FINALLY:
                landing = frame.landings.get(way)
                if landing is not None:
                    self.link(frontier, landing)
                    return
                landing = frame.landings[way] = self.unit("join", None)
                self.link(frontier, landing)
                saved, self.frames = self.frames, self.frames[:place]
                self.leave(self.body(frame.body, [(landing, None)]), way)
                self.frames = saved
                return
        self.link(frontier, self.raise_exit if way == _RAISE else self.exit)

    def body(self, statements, frontier):
        for statement in statements:
            frontier = self.statement(statement, frontier)
        return frontier

    def statement(self, node, frontier):
        kind = type(node)
        if kind is ast.If:
            return self.if_statement(node, frontier)
        if kind in (ast.For, ast.AsyncFor):
            return self.for_statement(node, frontier)
        if kind is ast.While:
            return self.while_statement(node, frontier)
        if kind in TRY_STATEMENTS:
            return self.try_statement(node, frontier)
        if kind in (ast.With, ast.AsyncWith):
            return self.with_statement(node, frontier)
        if kind is ast.Match:
            return self.match_statement(node, frontier)
        if kind is ast.Assert:
            return self.assert_statement(node, frontier)
        index = self.step("statement", node, frontier, quiet=_quiet_statement(node))
        if kind is ast.Return:
            self.leave([(index, None)], _RETURN)
            return []
        if kind is ast.Raise:
            return []       # step() already has the way of the exception
        if kind is ast.Break:
            self.leave([(index, None)], _BREAK)
            return []
        if kind is ast.Continue:
            self.leave([(index, None)], _CONTINUE)
            return []
        if kind is ast.Expr and self.module.never_returns(node.value):
            return []
        return [(index, None)]

    def assert_statement(self, node, frontier):
        index = self.step("assert", node, frontier)
        known = constant_truth(node.test)
        if known is not True:
            self.leave([(index, (node.test, False))], _RAISE)
        return [] if known is False else [(index, (node.test, True))]

    def test(self, expression, frontier):
        index = self.step("test", expression, frontier, quiet=_quiet(expression))
        known = constant_truth(expression)
        yes = [] if known is False else [(index, (expression, True))]
        no = [] if known is True else [(index, (expression, False))]
        return index, yes, no

    def if_statement(self, node, frontier):
        _, yes, no = self.test(node.test, frontier)
        return self.body(node.body, yes) + (self.body(node.orelse, no) if node.orelse else no)

    def while_statement(self, node, frontier):
        head, yes, no = self.test(node.test, frontier)
        frame = _Frame(_LOOP, head=head)
        self.frames.append(frame)
        self.link(self.body(node.body, yes), head)
        self.frames.pop()
        return (self.body(node.orelse, no) if node.orelse else no) + frame.breaks

    def for_statement(self, node, frontier):
        iterated = self.step("iter", node.iter, frontier, quiet=_quiet(node.iter))
        head = self.step("next", None, [(iterated, None)])      # no item: the target keeps its old value
        bound = self.step("for", node, [(head, None)], registered=node.target)
        frame = _Frame(_LOOP, head=head)
        self.frames.append(frame)
        self.link(self.body(node.body, [(bound, None)]), head)
        self.frames.pop()
        done = [(head, None)]
        return (self.body(node.orelse, done) if node.orelse else done) + frame.breaks

    def with_statement(self, node, frontier):
        depth, landings = len(self.frames), []
        for item in node.items:
            frontier = [(self.step("with", item, frontier), None)]
            if self.module.swallows(item.context_expr):
                landing = self.unit("join", None)
                landings.append((landing, item.context_expr))
                self.frames.append(_Frame(_HANDLER, dispatch=landing))
        frontier = self.body(node.body, frontier)
        if frontier:
            leave = self.unit("leave", None)
            self.link(frontier, leave)
            self.leaves[id(node)] = [leave]
            frontier = [(leave, None)]
        while landings:
            landing, context = landings.pop()
            del self.frames[depth + len(landings):]
            frontier = frontier + [(landing, None)]
            if not any(last_name(argument) in CATCH_ALL for argument in getattr(context, "args", ())):
                self.leave([(landing, None)], _RAISE)
        return frontier

    def try_statement(self, node, frontier):
        final = None
        if node.finalbody:
            final = _Frame(_FINALLY, body=node.finalbody)
            self.frames.append(final)
        if node.handlers:
            dispatch = self.unit("join", None)
            self.frames.append(_Frame(_HANDLER, dispatch=dispatch))
            after = self.body(node.body, frontier)
            self.frames.pop()
            after = self.body(node.orelse, after)
            catches_all = False
            for handler in node.handlers:
                caught = self.step("except", handler, [(dispatch, None)], quiet=True)
                after = after + self.body(handler.body, [(caught, None)])
                kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
                catches_all = catches_all or handler.type is None or any(last_name(one) in CATCH_ALL for one in kinds)
            if not catches_all:
                self.leave([(dispatch, None)], _RAISE)
        else:
            after = self.body(node.orelse, self.body(node.body, frontier))
        if final is not None:
            self.frames.pop()
            if after:
                landing = self.unit("join", None)
                self.link(after, landing)
                after = self.body(node.finalbody, [(landing, None)])
        return after

    def match_statement(self, node, frontier):
        subject = self.step("subject", node.subject, frontier, quiet=_quiet(node.subject))
        frontier, after = [(subject, None)], []
        for case in node.cases:
            fits = self.step("pattern", case.pattern, frontier)
            index = self.step("case", case, [(fits, None)], quiet=True)
            frontier = [(fits, None)]
            if isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None:
                frontier = []       # case _ and case name fit everything
            if case.guard is None:
                after += self.body(case.body, [(index, None)])
            else:
                _, yes, no = self.test(case.guard, [(index, None)])
                after += self.body(case.body, yes)
                frontier += no
            if not frontier:
                return after
        return after + frontier


# ---- one file -------------------------------------------------------------------------------------------------------

class Module:
    """Parents and scopes of one parsed file, and the flows of its functions."""

    def __init__(self, tree, path="", source=""):
        self.tree, self.path, self.source = tree, path, source
        self.parent = {}                # id(node) -> parent
        self.functions = []             # every def, methods and nested ones included, in source order
        self.outer = {}                 # id(scope node) -> scope node around it
        self.nodes = {id(tree): {}}     # id(scope node) -> {node class: [nodes evaluated in this scope]}
        self._flows, self._globals, self._ends, self._swallowing, self._setters = {}, None, {}, None, None
        self._computed = self._plain_fields = None
        self._index()

    def _index(self):
        parent, nodes = self.parent, self.nodes
        stack = [(self.tree, self.tree, nodes[id(self.tree)])]
        while stack:
            node, scope, bucket = stack.pop()
            kind = node.__class__
            if kind in bucket:
                bucket[kind].append(node)
            else:
                bucket[kind] = [node]
            own_scope, own_bucket = scope, bucket
            if kind in SCOPES and node is not self.tree:
                own_scope, own_bucket = node, {}
                nodes[id(node)] = own_bucket
                self.outer[id(node)] = scope
                if kind in FUNCTIONS:
                    self.functions.append(node)
            below = []
            for field in child_fields(kind):
                value = getattr(node, field, None)
                if value.__class__ is list:
                    if field == "body":
                        for item in value:
                            parent[id(item)] = node
                            below.append((item, own_scope, own_bucket))
                    else:       # decorators, defaults and base classes run in the scope around the def
                        for item in value:
                            if isinstance(item, ast.AST):
                                parent[id(item)] = node
                                below.append((item, scope, bucket))
                elif isinstance(value, ast.AST):
                    parent[id(value)] = node
                    below.append((value, own_scope, own_bucket) if field == "body" else (value, scope, bucket))
            below.reverse()
            stack.extend(below)

    def scope_nodes(self, scope, *kinds):
        """Nodes of these classes evaluated in the scope itself, not in functions inside it."""
        bucket = self.nodes.get(id(scope), {})
        if len(kinds) == 1:
            return bucket.get(kinds[0], [])
        return [node for kind in kinds for node in bucket.get(kind, ())]

    def nodes_below(self, scope, *kinds):
        """Nodes of these classes in the scope and in every function, lambda and class inside it."""
        found = list(self.scope_nodes(scope, *kinds))
        for inner in self.scope_nodes(scope, *FUNCTIONS, ast.Lambda, ast.ClassDef):
            found += self.nodes_below(inner, *kinds)
        return found

    def scope(self, node):
        """The function, lambda, class or module whose code evaluates the node."""
        child, above = node, self.parent.get(id(node))
        while above is not None:
            if isinstance(above, SCOPES):
                body = above.body if isinstance(above.body, list) else [above.body]
                if above is self.tree or any(child is part for part in body):
                    return above
            child, above = above, self.parent.get(id(above))
        return self.tree

    def function_of(self, node):
        """The def around the node (a lambda belongs to its def), None on module or class level."""
        scope = self.scope(node)
        while isinstance(scope, ast.Lambda):
            scope = self.outer[id(scope)]
        return scope if isinstance(scope, FUNCTIONS) else None

    def class_of(self, function):
        """The class whose method this def is."""
        outer = self.outer.get(id(function))
        return outer if isinstance(outer, ast.ClassDef) else None

    def flow(self, scope, hidden=True):
        """Flow of a def, or of the module body. Raises FlowTooLarge. hidden: other code can hold every object that was not
        made here, the answers are proven; hidden=False: they are not (see the two modes above)."""
        flow = self._flows.get((id(scope), hidden))
        if flow is None:
            flow = self._flows[(id(scope), hidden)] = Flow(self, scope, hidden)
        return flow

    def forget_flows(self):
        self._flows.clear()

    @property
    def count_of_flows(self):
        return len(self._flows)

    def globals(self):
        """{name: [Definition]} of the module level; an import, a def and a class included."""
        if self._globals is None:
            found = {}
            for definition in self.flow(self.tree).names_defined():
                found.setdefault(definition.name, []).append(definition)
            for scope in [self.tree] + self.functions:
                for statement in self.scope_nodes(scope, ast.Global):
                    for name in statement.names:
                        found.setdefault(name, []).append(Definition(name, statement, None, "unknown"))
            self._globals = found
        return self._globals

    def never_returns(self, node):
        """The call always ends in an exception: sys.exit(), self.fail(), a function of this file that only raises."""
        if isinstance(node, ast.Await):
            node = node.value
        if not isinstance(node, ast.Call):
            return False
        name, own = dotted(node.func), None
        short = name
        if name.startswith("self."):
            short, own = name[5:], self.function_of(node)
            while own is not None and self.class_of(own) is None:
                own = self.function_of(own)
            own = self.class_of(own) if own is not None else None
        if name == short and name in self._parameters_around(node):
            return False                    # abort() is what the caller gave
        if short and "." not in short:
            mark = (short, id(own))
            if mark not in self._ends:
                # every function with this name in the file: a class below can have its own one
                matches = [function for function in self.functions if function.name == short]
                self._ends[mark] = all(self._always_raises(function) and not function.decorator_list
                                       for function in matches) if matches else None
            if self._ends[mark] is not None:
                return self._ends[mark]
        if name in ("self.fail", "self.skipTest"):
            return own is not None and any("test" in last_name(base).lower() for base in own.bases)
        return name in NEVER_RETURNS or last_name(node) in NEVER_RETURNS_METHODS

    def _parameters_around(self, node):
        function = self.function_of(node)
        if function is None:
            return ()
        given = function.args
        return {one.arg for one in given.posonlyargs + given.args + given.kwonlyargs}

    def swallows(self, context):
        """The with block goes on after an error inside it: suppress(), also under another name or kept in a variable, a
        class of this file whose __exit__ returns a value, a contextmanager of this file that catches around its yield.
        A context manager from another file is taken as one that lets the error out."""
        if self._swallowing is None:
            self._swallowing = set(SWALLOWING_CONTEXTS)
            while True:                     # quiet() can be built on another one of this file
                more = self._find_swallowing() - self._swallowing
                if not more:
                    break
                self._swallowing |= more
        return self._names_swallowing(context)

    def _names_swallowing(self, node):
        """suppress(E), also as a part: suppress(E) if quiet else nullcontext(), (cm := suppress(E))."""
        return any(isinstance(part, (ast.Name, ast.Attribute)) and last_name(part) in self._swallowing for part in walk(node))

    def _find_swallowing(self):
        found, known = set(), self._swallowing
        for scope in [self.tree] + self.functions + self.classes():
            for statement in self.scope_nodes(scope, ast.ImportFrom):
                found.update(one.asname for one in statement.names if one.asname and one.name in known)
            for statement in self.scope_nodes(scope, ast.Assign, ast.AnnAssign, ast.NamedExpr):
                if statement.value is not None and self._names_swallowing(statement.value):
                    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                    found.update(last_name(target) for target in targets if last_name(target))
        for one in self.classes():
            if any(last_name(base) in known for base in one.bases) or any(
                    isinstance(target, ast.Name) and target.id in ("__exit__", "__aexit__")
                    for statement in self.scope_nodes(one, ast.Assign) for target in statement.targets):
                found.add(one.name)
        for function in self.functions:
            found.update(name for name, value in parameter_defaults(function.args).items() if self._names_swallowing(value))
            if any(node.value is not None and self._names_swallowing(node.value) for node in self.scope_nodes(function, ast.Return)):
                found.add(function.name)
            if function.name in ("__exit__", "__aexit__") and self.class_of(function) is not None:
                if any(node.value is not None and constant_truth(node.value) is not False and not is_none(node.value)
                       for node in self.scope_nodes(function, ast.Return)):
                    found.add(self.class_of(function).name)
            elif any("contextmanager" in last_name(one) for one in function.decorator_list) and self._catches_around_yield(
                    function):
                found.add(function.name)
        return found

    def classes(self):
        return self.nodes_below(self.tree, ast.ClassDef)

    def setters(self):
        """Attributes of classes of this file that run code when they are set: @total.setter."""
        if self._setters is None:
            self._setters = {function.name for function in self.functions for one in function.decorator_list
                             if isinstance(one, ast.Attribute) and one.attr == "setter"}
        return self._setters

    def computed(self):
        """Attributes of classes of this file that are worked out from others: @property."""
        if self._computed is None:
            self._computed = {function.name for function in self.functions for one in function.decorator_list
                              if last_name(one) in ("property", "cached_property", "hybrid_property")}
        return self._computed

    def plain_fields(self):
        """Attributes this file gives a value: self.total = 0, total = models.IntegerField(). Any other one can be a property."""
        if self._plain_fields is None:
            found = {node.attr for node in self.nodes_below(self.tree, ast.Attribute) if isinstance(node.ctx, ast.Store)}
            for owner in self.nodes_below(self.tree, ast.ClassDef):
                found |= {node.id for node in self.scope_nodes(owner, ast.Name) if isinstance(node.ctx, ast.Store)}
            self._plain_fields = found - self.computed()
        return self._plain_fields

    def _catches_around_yield(self, function):
        def has_yield(statements):
            return any(isinstance(part, (ast.Yield, ast.YieldFrom)) for one in statements for part in ast.walk(one))

        def leaves(statements):             # the error does not get past these statements for sure
            return any(isinstance(part, (ast.Return, ast.Break, ast.Continue)) for one in statements for part in ast.walk(one))

        for node in self.scope_nodes(function, *TRY_STATEMENTS):
            if has_yield(node.body) and (leaves(node.finalbody) or any(
                    leaves(one.body) or not isinstance(one.body[-1], ast.Raise) for one in node.handlers)):
                return True
        return any(has_yield(node.body) and any(last_name(item.context_expr) in self._swallowing for item in node.items)
                   for node in self.scope_nodes(function, ast.With, ast.AsyncWith))

    def _always_raises(self, function):
        """The body ends in raise and has no return; a method that raises NotImplementedError is overridden."""
        bucket = self.nodes[id(function)]
        if any(kind in bucket for kind in (ast.Return, ast.Yield, ast.YieldFrom) + TRY_STATEMENTS):
            return False
        last = function.body[-1]
        return isinstance(last, ast.Raise) and last_name(last.exc) != "NotImplementedError"


# ---- one function ---------------------------------------------------------------------------------------------------

class Flow:
    """Control flow and data flow of one function (or of the module body)."""

    def __init__(self, module, scope, hidden=True):
        self.module, self.node, self.hidden = module, scope, hidden
        self.parent = module.parent
        builder = _Builder(module, scope.body)
        self.units, self.by_node = builder.units, builder.by_node
        self.entry, self.exit, self.raise_exit = builder.entry, builder.exit, builder.raise_exit
        self.leaves = builder.leaves        # id(with statement) -> the units where its block ends
        self._names = self._paths = self._facts = self._strict = self._uses = self._reachable = None
        self._open = self._shared = self._memory = self._callables = self._puts = None
        self._since, self._after = {}, {}
        self.foreign = {name for statement in self.nodes(ast.Global, ast.Nonlocal) for name in statement.names}

    # ---- places

    def units_of(self, node):
        """Units that evaluate the node: more than one inside a finally block, none outside this function."""
        by_node, parent = self.by_node, self.parent
        while node is not None:
            found = by_node.get(id(node))
            if found:
                return found
            node = parent.get(id(node))
        return []

    def units_after(self, starts):
        """A flag for each unit: it can run after one of these; a start itself only when a loop leads back to it."""
        mark = tuple(starts)
        if mark not in self._after:
            found, stack = bytearray(len(self.units)), list(mark)
            while stack:
                unit = self.units[stack.pop()]
                for target in [target for target, _ in unit.next] + unit.raises:
                    if not found[target]:
                        found[target] = 1
                        stack.append(target)
            self._after[mark] = found
        return self._after[mark]

    def is_deferred(self, node):
        """The node is inside a lambda or a nested function: it runs later, or never."""
        return self.module.scope(node) is not self.node

    def is_late(self, node):
        """is_deferred, or the node is a part of a generator expression that is kept and read later."""
        if self.is_deferred(node):
            return True
        child, above = node, self.parent.get(id(node))
        while above is not None and id(child) not in self.by_node:
            if isinstance(above, ast.GeneratorExp) and not inside(node, above.generators[0].iter, self.parent):
                user = self.parent.get(id(above))
                if isinstance(user, ast.Call):
                    at_once = last_name(user) in (ITERATING_CALLS if isinstance(user.func, ast.Name) else GENERATOR_READERS)
                else:
                    at_once = isinstance(user, (ast.For, ast.AsyncFor, ast.Starred, ast.YieldFrom, ast.comprehension))
                if not at_once:
                    return True
            child, above = above, self.parent.get(id(above))
        return False

    def nodes(self, *kinds):
        return self.module.scope_nodes(self.node, *kinds)

    def memory(self):
        if self._memory is None:
            self._memory = _Memory(self)
        return self._memory

    def callables(self):
        """Names of functions and classes, not of objects: every value made by build() is another object."""
        if self._callables is None:
            local = {one.name for one in self.names_defined() if one.kind not in ("def", "class", "import")}
            self._callables = {one.name for one in self.names_defined() if one.kind in ("def", "class")} | {
                call.func.id for call in self.nodes(ast.Call) if isinstance(call.func, ast.Name) and call.func.id not in local}
        return self._callables

    def reachable_units(self):
        if self._reachable is None:
            self._reachable = self._forward([self.entry])
        return self._reachable

    def reachable(self, node):
        alive = self.reachable_units()
        return any(unit in alive for unit in self.units_of(node))

    def _forward(self, starts):
        seen, stack = set(starts), list(starts)
        while stack:
            unit = self.units[stack.pop()]
            for target in [target for target, _ in unit.next] + unit.raises:
                if target not in seen:
                    seen.add(target)
                    stack.append(target)
        return seen

    def statement_of(self, node):
        while node is not None and not isinstance(node, ast.stmt):
            node = self.parent.get(id(node))
        return node

    # ---- names

    def name_table(self):
        if self._names is None:
            self._names = _NameTable(self)
        return self._names

    def path_table(self):
        if self._paths is None:
            self._paths = _PathTable(self)
        return self._paths

    def names_defined(self):
        """Every definition of a name in this scope, parameters included."""
        return self.name_table().definitions

    def places_defined(self):
        """Every definition of an attribute path or an item in this scope."""
        return self.path_table().definitions

    def open_names(self):
        """Names that code outside this function can give a new value: global and nonlocal, here or in a function
        inside; for the module body every name a function declares global."""
        if self._open is None:
            self._open = set(self.foreign)
            wanted = ast.Global if self.node is self.module.tree else ast.Nonlocal
            for statement in self.module.nodes_below(self.node, wanted):
                self._open.update(statement.names)
        return self._open

    def shared_names(self):
        """Names of objects other code can change during a call: not local, or used by a nested function too."""
        if self._shared is None:
            table = self.name_table()
            self._shared = {node.id for node in self.nodes(ast.Name) if node.id not in table.by_name}
            for inner in self.module.nodes_below(self.node, *FUNCTIONS, ast.Lambda):
                if inner is not self.node:
                    self._shared.update(node.id for node in ast.walk(inner) if isinstance(node, ast.Name))
            self._shared -= {"self", "cls"}
        return self._shared

    def is_imported(self, name):
        """The name is a module or another object of another file."""
        made = self.every_definition(name) or self.module.globals().get(name, ())
        return bool(made) and all(one.kind == "import" for one in made)

    def definitions(self, node):
        """Definitions that can reach this Name, attribute path or item; [] when nothing is known about it."""
        if isinstance(node, ast.Name):
            return self._name_definitions(node)
        if is_path(node):
            return self.path_table().definitions_at(node)
        return []

    def _name_definitions(self, node):
        name = node.id
        inner = self._inner_binding(node)
        if inner is not None:
            return [inner]
        if self.is_late(node):
            return self._captured(node)
        table = self.name_table()
        if name in self.foreign:
            return self._outside(name) + [Definition(name, None, None, "unknown")]
        if name not in table.by_name:
            return self._outside(name)
        found = 0
        for unit in self.units_of(node):
            same = [number for number in table.made_in.get(unit, ()) if table.definitions[number].name == name]
            if same and not isinstance(node.ctx, ast.Load):
                exact = [table.definitions[number] for number in same if table.definitions[number].node is node]
                return exact or [table.definitions[same[0]]]
            found |= self._inline(node, same, table.reaching[unit] & table.by_name[name])
        extra = [Definition(name, None, None, "unknown")] if name in self.open_names() else []
        return table.pick(found) + extra

    def _inline(self, node, same, before):
        """Definitions at a place inside a statement: the ones before it and (x := ...) evaluated earlier in it."""
        table = self.name_table()
        for number in same:
            named = table.definitions[number]
            if named.kind != "walrus":
                continue
            order = precedes(named.statement, node, self.parent)
            if order == "always":
                before = 1 << number
            elif order == "maybe":
                before |= 1 << number
        return before

    def _inner_binding(self, node):
        """The definition when a comprehension or a lambda around the node binds the name."""
        child, above = node, self.parent.get(id(node))
        while above is not None and id(child) not in self.by_node:
            if isinstance(above, COMPREHENSIONS):
                for number, generator in enumerate(above.generators):
                    if child is generator and number == 0 and inside(node, generator.iter, self.parent):
                        break       # the first iterable is evaluated outside the comprehension
                    for target, index in targets_of(generator.target):
                        if isinstance(target, ast.Name) and target.id == node.id:
                            return Definition(node.id, target, generator.iter, "comp", index=index, statement=above)
                    if child is generator:
                        break
            elif isinstance(above, ast.Lambda) and child is above.body:
                for argument in parameters(above.args):
                    if argument.arg == node.id:
                        return Definition(node.id, argument, None, "param", statement=above)
            child, above = above, self.parent.get(id(above))
        return None

    def _captured(self, node):
        """A name read in a nested function or lambda: its own flow, then every definition of this function."""
        scope = self.module.scope(node)
        while isinstance(scope, ast.Lambda):
            if any(one.target.id == node.id for one in self.module.scope_nodes(scope, ast.NamedExpr)):
                return [Definition(node.id, None, None, "unknown")]
            scope = self.module.outer[id(scope)]
        if scope is not self.node and isinstance(scope, FUNCTIONS):
            return self.module.flow(scope, self.hidden).definitions(node)
        while isinstance(scope, ast.ClassDef) and scope is not self.node:      # a class body has names of its own
            if any(one.id == node.id and not isinstance(one.ctx, ast.Load)
                   for one in self.module.scope_nodes(scope, ast.Name)):
                return [Definition(node.id, None, None, "unknown")]
            scope = self.module.outer[id(scope)]
        extra = [Definition(node.id, None, None, "unknown")] if node.id in self.open_names() else []
        return (self.every_definition(node.id) or self._outside(node.id)) + extra

    def every_definition(self, name):
        table = self.name_table()
        return table.pick(table.by_name.get(name, 0))

    def _outside(self, name):
        outer = self.module.outer.get(id(self.node))
        while outer is not None:
            if isinstance(outer, FUNCTIONS):
                flow = self.module.flow(outer, self.hidden)
                found = flow.every_definition(name)
                if found:       # another nested function can declare the name nonlocal, or change what it holds
                    return found + ([Definition(name, None, None, "unknown")] if name in flow.open_names() or not flow.is_only_read(name) else [])
            outer = self.module.outer.get(id(outer))
        if self.node is self.module.tree:
            return []
        kept = ("import", "def", "class", "unknown")
        return [Definition(name, one.node, one.value, one.kind if one.kind in kept else "global", index=one.index,
                           statement=one.statement) for one in self.module.globals().get(name, ())]

    def is_only_read(self, name):
        """The name holds no list, set or dictionary made here, or nothing in the function and in the ones inside it changes it
        or gives it away."""
        if not any(isinstance(one.value, (ast.List, ast.Dict, ast.Set) + COMPREHENSIONS) or isinstance(one.value, ast.Call) and (
                last_name(one.value) in ("list", "dict", "set", "defaultdict", "deque") or last_name(one.value)[:1].isupper())
                for one in self.every_definition(name)):
            return True
        for node in self.module.nodes_below(self.node, ast.Name):
            if node.id != name or not isinstance(node.ctx, ast.Load):
                continue
            above = self.module.parent.get(id(node))
            if isinstance(above, ast.Attribute):
                call = self.module.parent.get(id(above))
                if not (isinstance(call, ast.Call) and call.func is above and above.attr in PURE_METHODS):
                    return False
            elif isinstance(above, ast.Subscript):
                if above.value is node and not isinstance(above.ctx, ast.Load):
                    return False
            elif isinstance(above, ast.Call):
                if not (isinstance(above.func, ast.Name) and above.func.id in READING_CALLS | ITERATING_CALLS):
                    return False
            elif not isinstance(above, (ast.Compare, ast.If, ast.While, ast.UnaryOp, ast.BoolOp, ast.For, ast.comprehension, ast.IfExp,
                                        ast.FormattedValue, ast.Assert)):
                return False
        return True

    def reads_of(self, name):
        """Every read of the name in the function and in functions inside it."""
        return [node for node in self.module.nodes_below(self.node, ast.Name)
                if node.id == name and isinstance(node.ctx, ast.Load)]

    # ---- values

    def possible_values(self, expr, depth=0, seen=None):
        """[Value]: where the value of the expression can come from. Value.node is an expression that is not a plain
        reference (or None), Value.definition the last definition on the way."""
        seen = seen if seen is not None else set()
        if depth > MAX_DEPTH:
            return [Value(None, None, "unknown")]
        if isinstance(expr, ast.IfExp):
            return self.possible_values(expr.body, depth + 1, seen) + self.possible_values(expr.orelse, depth + 1, seen)
        if isinstance(expr, ast.BoolOp):
            goes_on = not isinstance(expr.op, ast.Or)       # `a or b` gives a only when a is true
            found = []
            for value in expr.values[:-1]:
                found += [one for one in self.possible_values(value, depth + 1, seen) if one.truth() is not goes_on]
            return found + self.possible_values(expr.values[-1], depth + 1, seen)
        if isinstance(expr, ast.NamedExpr):
            return self.possible_values(expr.value, depth + 1, seen)
        if isinstance(expr, ast.Name) or is_path(expr):
            definitions = self.definitions(expr)
            if not definitions:
                return [Value(expr, None, "outside" if isinstance(expr, ast.Name) else "expression")]
            found = []
            for definition in definitions:
                mark = (definition.kind, id(definition.node), definition.unit)
                if mark not in seen:
                    seen.add(mark)
                    found += self._values_of(definition, depth, seen)
            return found
        return [Value(expr, None, "expression")]

    def _values_of(self, definition, depth, seen):
        if definition.kind in ("assign", "walrus") and definition.value is not None:
            found = self.possible_values(definition.value, depth + 1, seen)
            for value in found:
                value.definition = value.definition or definition
                if isinstance(value.node, (ast.List, ast.Dict, ast.Set)) and not value.changed:
                    value.changed = self.is_touched(definition)
            return found
        return [Value(definition.value, definition, definition.kind)]

    # ---- conditions

    def fact_table(self):
        if self._facts is None:
            self._facts = _FactTable(self)
        return self._facts

    def strict_table(self):
        if self._strict is None:
            self._strict = _FactTable(self, strict=True)
        return self._strict

    def guards(self, node, strict=True):
        """Guards that hold whenever the node runs, until a name in them gets a new value. strict: also only until
        something can change an object in them (a call, another name of the object, another thread or task), and without
        tests that ask something with a state of its own (a disk, a clock). strict=False answers "was this tested on the
        way here", for a rule that then stays silent."""
        return [guard for guard in self._guards(node, strict) if not guard.derived]

    def _guards(self, node, strict):
        found, bound = self._inner_guards(node, strict)
        table = self.strict_table() if strict else self.fact_table()
        return self._add_guards(found, bound, table.pick(self.units_of(node), table.before), node, strict)

    def _add_guards(self, found, bound, more, node, strict):
        """The guards inside the statement and the ones that hold at its start, without those that ended before the node."""
        more = [guard for guard in more if not guard_names(guard) & bound]
        if strict and (more or found):
            late, memory = self.is_late(node), self.memory()
            events = memory.before(node) if more else ()

            def ends(guard):
                reads = reads_of_guard(guard) if late or events else ()
                if late and (reads or not all(self._is_settled(name) for name in guard_names(guard))):
                    return True
                return any(memory.changes(event, read) for event in events for read in reads)

            more = [guard for guard in more if not ends(guard)]
            if late:
                scope = self.module.scope(node)
                found = {mark: guard for mark, guard in found.items() if not reads_of_guard(guard)
                         or self.module.scope(guard.test) is scope and not self._is_lazy_part(guard.test, node)}
        table = self.strict_table() if strict else self.fact_table()
        for guard in more:
            found.setdefault((guard.key, guard.positive), table.nearest(guard, node))
        return list(found.values())

    def _is_lazy_part(self, test, node):
        """The test is outside the generator expression around the node: it was asked before the generator ran."""
        above = self.parent.get(id(node))
        while above is not None and not isinstance(above, ast.stmt):
            if isinstance(above, ast.GeneratorExp) and not inside(test, above, self.parent):
                return True
            above = self.parent.get(id(above))
        return False

    def _is_settled(self, name):
        """The name has one value for the whole function: a nested function that runs later sees the same."""
        every = self.every_definition(name)
        return name not in self.open_names() and (not every or len(every) == 1 and (
            every[0].kind == "param" or not self.loops(every[0].node)))

    def _inner_guards(self, node, strict):
        """Guards inside the statement, and the names a comprehension or a lambda around the node binds."""
        found, bound = {}, set()
        named = self.nodes(ast.NamedExpr)

        def add(test, positive):
            for guard in atoms(test, positive):
                names = guard_names(guard)
                if names & bound or strict and not is_stable(guard):
                    continue
                if any(one.target.id in names and one.target is not guard.left and inside(one, statement, self.parent)
                       and evaluation_order(guard.test, one, self.parent) and evaluation_order(one, node, self.parent)
                       for one in named):
                    continue        # (x := ...) gave the name another value after the test
                if strict and self._ended_between(guard, node):
                    continue
                found.setdefault((guard.key, guard.positive), guard)

        statement = self.statement_of(node) if named else None
        child, above = node, self.parent.get(id(node))
        while above is not None and id(child) not in self.by_node:
            if isinstance(above, ast.BoolOp):
                for value in above.values:
                    if value is child:
                        break
                    add(value, isinstance(above.op, ast.And))
            elif isinstance(above, ast.IfExp):
                if child is not above.test:
                    add(above.test, child is above.body)
            elif isinstance(above, COMPREHENSIONS):
                for generator in above.generators:
                    if generator is child:
                        break
                    for test in generator.ifs:
                        add(test, True)
                if child is not above.generators[0] or not inside(node, above.generators[0].iter, self.parent):
                    for generator in above.generators:
                        bound |= {target.id for target, _ in targets_of(generator.target) if isinstance(target, ast.Name)}
            elif isinstance(above, ast.comprehension) and child is not above.iter and child is not above.target:
                for test in above.ifs:
                    if test is child:
                        break
                    add(test, True)
            elif isinstance(above, ast.Lambda) and child is above.body:
                bound |= {argument.arg for argument in parameters(above.args)}
            elif isinstance(above, FUNCTIONS) and above is not self.node:
                bound |= {argument.arg for argument in parameters(above.args)}
                bound |= {one.id for one in self.module.nodes_below(above, ast.Name) if not isinstance(one.ctx, ast.Load)}
            elif isinstance(above, ast.ClassDef):
                bound |= {one.id for one in self.module.scope_nodes(above, ast.Name) if not isinstance(one.ctx, ast.Load)}
            child, above = above, self.parent.get(id(above))
        return found, bound

    def _ended_between(self, guard, node):
        """A call in the same expression can change what the test asked: `not self.x and self.load() and self.x`."""
        memory = self.memory()
        between = [event for event in memory.before(node) if event.node is not guard.test and evaluation_order(
            guard.test, event.node, self.parent)]
        reads = reads_of_guard(guard) if between else ()
        return any(memory.changes(event, read) for event in between for read in reads)

    def guards_since(self, definition, node):
        """Guards that hold at the node on every path this definition takes to it."""
        if definition.unit < 0 or definition.number < 0 or self.is_late(node):
            return self._guards(node, True)
        table, number = self.strict_table(), definition.number
        if number not in self._since:
            self._since[number] = table.along(definition)
        found, bound = self._inner_guards(node, True)
        units = [unit for unit in self.units_of(node) if self.name_table().reaching[unit] >> number & 1]
        return self._add_guards(found, bound, table.pick(units, self._since[number]), node, True)

    def feasible_definitions(self, node):
        """Reaching definitions without the ones the conditions rule out: x = None; if x is None: x = f(); x -> f()."""
        found = []
        for definition in self.definitions(node):
            if definition.kind in ("assign", "walrus") and definition.value is not None and definition.number >= 0:
                known, truth = literal_nullness(definition.value), literal_truth(definition.value)
                possible = True
                for guard in self.guards_since(definition, node):
                    told = nullness_from(guard, node.id)
                    if told and known in ("none", "not_none") and told != known:
                        possible = False
                    if guard.op == "truthy" and guard.key == node.id and truth is not None and guard.positive != truth:
                        possible = False
                if not possible:
                    continue
            found.append(definition)
        return found

    def nullness(self, expr):
        """"none", "not_none", "maybe" (None is one of the values), or None: not known."""
        name = key(expr)
        for guard in self._guards(expr, True):
            told = nullness_from(guard, name)
            if told:
                return told
        if not isinstance(expr, ast.Name):
            return literal_nullness(expr)
        found = set()
        for definition in self.feasible_definitions(expr):
            told = None
            if definition.kind in ("assign", "walrus") and definition.number >= 0:
                for guard in self.guards_since(definition, expr):
                    told = told or nullness_from(guard, name)
                told = told or literal_nullness(definition.value)
                if told is None and isinstance(definition.value, ast.Name) and definition.value.id != expr.id:
                    told = self.nullness(definition.value)
            elif definition.kind in ("except", "import", "def", "class"):
                told = "not_none"
            found.add(told)
        if "none" in found or "maybe" in found:
            return "none" if found == {"none"} else "maybe"
        return "not_none" if found == {"not_none"} else None

    def truth(self, test):
        """The value a test always has at its place: True, False, or None when it can be both."""
        if isinstance(test, ast.Constant):
            return bool(test.value)
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            inner = self.truth(test.operand)
            return None if inner is None else not inner
        if isinstance(test, ast.BoolOp):
            stop = isinstance(test.op, ast.Or)
            values = [self.truth(value) for value in test.values]
            if stop in values:
                return stop
            return (not stop) if all(value is (not stop) for value in values) else None
        if isinstance(test, ast.NamedExpr):
            return None
        answers = [self._answer(asked, test) for asked in atoms(test, True)]
        if False in answers:
            return False
        return True if all(answers) else None

    def _answer(self, asked, test):
        above = self.parent.get(id(asked.left))
        if not is_stable(asked) or isinstance(above, ast.NamedExpr) and above.target is asked.left:
            return None
        before = self._guards(test, True)
        for known in before:
            answer = implied(asked, known)
            if answer is not None:
                return answer
        answer = follows(asked, [known for known in before if is_stable(known)])
        return answer if answer is not None else self._truth_from_values(asked)

    def _truth_from_values(self, guard):
        left, right = guard.left, guard.right
        measured = _measured(guard) if guard.op != "truthy" or isinstance(left, ast.Call) else None
        if measured is not None and measured[2] not in ("truthy", "=="):
            asked = left.func.value if guard.op == "truthy" else right if _number_or_text(left) is not None else left if _number_or_text(
                right) is not None else None        # two names: how far they are apart is in no assignment
            return self._truth_of_measure(asked, measured) if asked is not None else None
        if guard.op == "in":
            place = item_key(right, left)
            if not place or not (is_text_constant(left) or self.is_mapping(right)):
                return None         # i in a list asks for the value, not for the index
            return guard.positive if self.path_table().surely_set(place, guard.test) else None
        if not (isinstance(left, ast.Name) or is_path(left)):
            return None
        values = self._settled_values(left)
        if guard.op == "truthy":
            found = {value.truth() for value in values}
        elif guard.op == "is" and is_none(right):
            found = {{"none": True, "not_none": False}.get(value.nullness()) for value in values}
        elif guard.op == "is" and isinstance(right, ast.Constant) and isinstance(right.value, bool):
            found = {value.node.value is right.value if value.kind == "expression" and isinstance(
                value.node, ast.Constant) else None for value in values}
        elif guard.op == "==" and isinstance(right, ast.Constant):
            found = {value.node.value == right.value if value.kind == "expression" and isinstance(
                value.node, ast.Constant) else None for value in values}
        else:
            return None
        if len(found) != 1 or None in found:
            return None
        return found.pop() is guard.positive

    def _truth_of_measure(self, node, measured):
        """limit = 5, then limit > 10; kind = "a", then kind.startswith("b"): the constants the name can have give the answer."""
        values = self._settled_values(node) if isinstance(node, ast.Name) or is_path(node) else ()
        constants = [_number_or_text(value.node) if value.kind == "expression" and value.node is not None and not value.changed else None for value in values]
        if not constants or any(one is None or isinstance(one, str) is not isinstance(measured[3], str) for one in constants) or isinstance(
                measured[3], str) and measured[2] not in ("startswith", "endswith"):
            return None
        found = {_holds(one, measured) for one in constants}
        return found.pop() if len(found) == 1 else None

    def is_mapping(self, node):
        """The object is a dict: made as one here, or used with methods only a dict has."""
        values = self.possible_values(node)
        if values and all(isinstance(value.node, (ast.Dict, ast.DictComp)) or isinstance(value.node, ast.Call) and last_name(
                value.node) in ("dict", "defaultdict", "OrderedDict", "Counter") for value in values):
            return True
        name = key(node)
        return any(isinstance(call.func, ast.Attribute) and call.func.attr in ("items", "keys", "setdefault", "get")
                   and key(call.func.value) == name for call in self.nodes(ast.Call))

    def is_touched(self, definition):
        """Something in the function can change the object behind this definition: a call that gets it, a method not
        known as pure, x[k] = v, another name for it, a nested function that reads it."""
        name, memory = definition.name, self.memory()
        place = place_of(definition.node)
        read = ("content",) + (place if place[0] else (name, ()))
        if any(memory.changes(event, read) for event in memory.events if event.node is not definition.node):
            return True
        return self._is_held_elsewhere(definition)

    def _is_held_elsewhere(self, definition):
        """A nested function reads the object, or it is kept in another object or under another name."""
        name = definition.name
        root = name.split(".")[0].split("[")[0]
        if any(self.is_deferred(node) for node in self.reads_of(root)):
            return True
        for other in self.names_defined() + self.places_defined():
            if other.name != name and other.value is not None and (other.value is definition.value or any(
                    covers(key(value), name) or covers(name, key(value)) for value in references(other.value))):
                return True
            if other.name == name and other.kind == "aug":
                return True
        for container in self.nodes(ast.List, ast.Tuple, ast.Dict, ast.Set, ast.Return, ast.Yield, ast.Starred):
            if any(isinstance(part, ast.Name) and part.id == root for part in children(container)) and not isinstance(
                    container, ast.Return):
                return True         # kept in another object: it can be changed through that one
        return False

    def _settled_values(self, expr):
        """Possible values without the definitions the conditions rule out."""
        if not isinstance(expr, ast.Name):
            return self.possible_values(expr) or [Value(None, None, "unknown")]
        found = []
        for definition in self.feasible_definitions(expr):
            found += self._values_of(definition, 0, set())
        return found or [Value(None, None, "unknown")]

    # ---- context

    def loops(self, node):
        """Loops and comprehensions that run the node again and again, innermost first."""
        found = []
        child, above = node, self.parent.get(id(node))
        while above is not None and child is not self.node:
            if isinstance(above, (ast.For, ast.AsyncFor)):
                if any(child is part for part in above.body):
                    found.append(above)
            elif isinstance(above, ast.While):
                if child is above.test or any(child is part for part in above.body):
                    found.append(above)
            elif isinstance(above, COMPREHENSIONS):
                if child is not above.generators[0] or not inside(node, above.generators[0].iter, self.parent):
                    found.append(above)
            elif isinstance(above, FUNCTIONS + (ast.Lambda,)):
                break
            child, above = above, self.parent.get(id(above))
        return found


class Value:
    """One possible value: node (an expression or None), definition it came through, kind: expression, global, param,
    for, comp, with, unpack, aug, except, import, def, class, delete, case, outside (a name nobody defines here), unknown.
    changed: the node is a list, dict or set literal that something can fill later."""
    __slots__ = ("node", "definition", "kind", "changed")

    def __init__(self, node, definition, kind):
        self.node, self.definition, self.kind, self.changed = node, definition, kind, False

    def truth(self):
        return literal_truth(self.node) if self.kind == "expression" and not self.changed else None

    def nullness(self):
        if self.kind == "expression":
            return literal_nullness(self.node)
        if self.kind == "import":       # `from x import NAME` can be a value that is None
            return "not_none" if isinstance(self.definition.statement, ast.Import) else None
        return "not_none" if self.kind in ("def", "class", "except") else None

    def __repr__(self):
        return "Value({} {})".format(self.kind, key(self.node) if self.node is not None else None)


def name_words(name):
    """Words of a name: DistributedLock, _cache_lock, RLock -> lock."""
    return [word.lower() for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", name)]


def context_kind(node):
    words = set(name_words(last_name(node)))
    name = last_name(node).lower()
    chain = dotted(node.func if isinstance(node, ast.Call) else node).lower()
    if name in ("atomic", "begin", "begin_nested"):
        return "atomic"
    if words & LOCK_WORDS and not words & NO_LOCK_WORDS:
        return "cache_lock" if "cache" in chain or "redis" in chain else "lock"
    if name in ("open", "namedtemporaryfile", "temporaryfile", "zipfile", "tarfile"):
        return "file"
    if name in ("connect", "connection", "cursor", "session", "client", "asyncclient", "clientsession"):
        return "connection"
    return "other"


# ---- memory: what a condition reads, what a statement can change ------------------------------------------------------

def place_of(node):
    """(root name, steps): self.items["a"][i] -> ("self", ((".", "items"), ("[", "s:'a'"), ("[", None))). The step of an
    index that is not a constant is None: it can be any item. The root is "" when the path starts with a call."""
    steps = []
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        if isinstance(node, ast.Attribute):
            steps.append((".", node.attr))
        else:
            index = node.slice.operand if isinstance(node.slice, ast.UnaryOp) else node.slice
            steps.append(("[", key(node.slice) if isinstance(index, ast.Constant) else None))
        node = node.value
    return (node.id if isinstance(node, ast.Name) else ""), tuple(reversed(steps))


def _same_step(one, other):
    """The two steps can lead to one place: a[-1] can be a[2], d[1] is d[True]."""
    if one[0] != other[0]:
        return False
    if one[1] == other[1] or one[1] is None or other[1] is None:
        return True
    if one[0] == ".":                   # Django: order.user = user sets order.user_id too
        return one[1] + "_id" == other[1] or other[1] + "_id" == one[1]
    texts = [name.startswith("s:") for name in (one[1], other[1])]
    if any(texts):
        return False                                    # another text, or a text and a number
    return not all(re.fullmatch(r"i:\d+", name) for name in (one[1], other[1]))


def _same_steps(one, other):
    """The shorter chain of steps can be the beginning of the longer one."""
    return all(_same_step(left, right) for left, right in zip(one, other))


def _any_position(steps):       # after a deletion a[1] can be what a[2] was
    return tuple((sign, None) if sign == "[" and not (name or "").startswith("s:") else (sign, name)
                 for sign, name in steps)


def _is_log(node):
    return (last_name(node) or "").lower().endswith(("logger", "log", "logging"))


def carried(node):
    """[(name or path, both ways)]: objects that can be inside the value of the expression. Both ways: the object holds
    the value too (x = d["a"], x = d.get("a")); one way: only the value can hold the object (x = f(a))."""
    if isinstance(node, ast.Name) or is_path(node):
        return [(node, True)]
    if isinstance(node, (ast.Attribute, ast.Subscript)):
        holder = node.value             # list(rows)[0] is an item of rows
        items = isinstance(holder, ast.Call) and isinstance(holder.func, ast.Name) and holder.func.id in ITEM_CALLS
        return [(one, both or items) for one, both in carried(holder)]
    if isinstance(node, (ast.Constant, ast.JoinedStr, ast.Compare, ast.UnaryOp)) or isinstance(
            node, ast.BinOp) and not isinstance(node.op, (ast.Add, ast.BitOr, ast.BitAnd, ast.Mult)):
        return []
    if isinstance(node, ast.Lambda):
        return [(part, False) for part in walk(node.body) if isinstance(part, ast.Name)]
    if isinstance(node, ast.Call):
        name, found = last_name(node), []
        if name in ITEM_CALLS and isinstance(node.func, ast.Name):
            return [(one, False) for argument in node.args for one, _ in carried(argument)]
        if name in FRESH_CALLS or is_query_call(node):
            return []
        if isinstance(node.func, ast.Attribute):
            found = carried(node.func.value)
        elif isinstance(node.func, ast.Name):
            found = [(node.func, False)]
        return found + [(one, False) for argument in list(node.args) + [word.value for word in node.keywords]
                        for one, _ in carried(argument) if not is_identifier(last_name(one))]
    if isinstance(node, (ast.IfExp, ast.BoolOp, ast.Await, ast.NamedExpr)):
        parts = {ast.IfExp: lambda: [node.body, node.orelse], ast.BoolOp: lambda: node.values}.get(
            type(node), lambda: [node.value])()
        return [one for part in parts for one in carried(part)]
    return [(one, False) for part in children(node) for one, _ in carried(part)]        # a new container


def is_identifier(name):
    return name in ("pk", "id") or name.endswith("_id")


def is_query_call(node):
    """A chain of calls on a manager of a model: the rows are new objects."""
    while isinstance(node, (ast.Call, ast.Attribute)):
        if isinstance(node, ast.Attribute) and node.attr in MANAGERS:
            return True
        node = node.func if isinstance(node, ast.Call) else node.value
    return False


def reads_of_expression(node, use, found):
    """Fills found with (use, root, steps): the places the value of the expression depends on. use: slot (which object
    is there), content (its items too: truth, length), deep (anything below it: ==, an argument of a call)."""
    if isinstance(node, ast.Name):
        if use != "slot":
            found.append((use, node.id, ()))
    elif isinstance(node, (ast.Attribute, ast.Subscript)):
        root, steps = place_of(node)
        found.append((use, root, steps))
        while isinstance(node, (ast.Attribute, ast.Subscript)):
            if isinstance(node, ast.Subscript):
                reads_of_expression(node.slice, "slot", found)
            node = node.value
        if not isinstance(node, ast.Name):
            reads_of_expression(node, "deep", found)
    elif isinstance(node, ast.Call):
        _reads_of_call(node, use, found)
    elif isinstance(node, ast.Compare):
        for number, operator in enumerate(node.ops):
            left = node.left if number == 0 else node.comparators[number - 1]
            _reads_of_comparison(_PLAIN.get(type(operator)) or _NEGATED[type(operator)], left, node.comparators[number],
                                 found)
    elif isinstance(node, ast.AST):
        for part in children(node):
            reads_of_expression(part, use if use == "deep" else "content", found)


def _reads_of_call(node, use, found):
    name, func, arguments = last_name(node), node.func, list(node.args) + [word.value for word in node.keywords]
    if isinstance(func, ast.Name) and name in ("hasattr", "getattr") and len(arguments) > 1 and is_text_constant(arguments[1]):
        root, steps = place_of(arguments[0])
        found.append((use, root, steps + ((".", arguments[1].value),)))
        reads_of_expression(arguments[0], "slot", found)
        return
    if isinstance(func, ast.Attribute) and name == "get" and arguments and isinstance(arguments[0], ast.Constant) and (
            isinstance(func.value, ast.Name) or is_path(func.value)):
        root, steps = place_of(func.value)
        found.append((use, root, steps + (("[", key(arguments[0])),)))
        return
    if isinstance(func, ast.Attribute) and not is_query_call(node):
        reads_of_expression(func.value, "deep", found)
    simple = {"len": "content", "bool": "content", "isinstance": "slot", "callable": "slot", "type": "slot", "id": "slot"}
    for argument in arguments:
        reads_of_expression(argument, simple.get(name, "deep"), found)


def _reads_of_comparison(operator, left, right, found):
    if operator == "in":
        reads_of_expression(left, "slot", found)
        if isinstance(left, ast.Constant) and (isinstance(right, ast.Name) or is_path(right)):
            root, steps = place_of(right)
            found.append(("slot", root, steps + (("[", key(left)),)))
        reads_of_expression(right, "slot" if isinstance(left, ast.Constant) else "content", found)
        return
    plain = operator == "is" or isinstance(left, ast.Constant) or isinstance(right, ast.Constant)
    reads_of_expression(left, "slot" if plain else "deep", found)
    reads_of_expression(right, "slot" if plain else "deep", found)


def reads_of_guard(guard):
    found = []
    if guard.op == "truthy":
        reads_of_expression(guard.left, "content", found)
    elif guard.op == "isinstance":
        reads_of_expression(guard.left, "slot", found)
    else:
        _reads_of_comparison(guard.op, guard.left, guard.right, found)
    return found


class Event:
    """Something that can change an object. store and delete: this place gets another value or goes away; change: the
    items of the object (append, update); touch: anything in the object (it was given to a call); run: code outside this
    function runs; wait: a with, an await, a yield, where other threads and tasks go on."""
    __slots__ = ("kind", "root", "steps", "node", "units")

    def __init__(self, kind, root, steps, node, units):
        self.kind, self.root, self.steps, self.node, self.units = kind, root, steps, node, units

    def __repr__(self):
        return "Event({} {}{} line {})".format(self.kind, self.root, self.steps, getattr(self.node, "lineno", 0))


class _Memory:
    """The events of one function and the question every query asks: can this event change what that value reads?"""

    def __init__(self, flow):
        self.flow, self.events, self._reach, self._own = flow, [], {}, {}
        self._proven = {}                   # asked while the calls are noted
        self._leads = self._same = self._places = None
        for node in flow.nodes(ast.Attribute, ast.Subscript):
            if not isinstance(node.ctx, ast.Load):
                self._add("delete" if isinstance(node.ctx, ast.Del) else "store", node, node)
        for call in flow.nodes(ast.Call):
            self._call(call)
        for node in flow.nodes(ast.Await, ast.Yield, ast.YieldFrom):
            self.events.append(Event("wait", "", (), node, flow.units_of(node)))
        for node in flow.nodes(ast.With, ast.AsyncWith):
            for item in node.items:
                if isinstance(node, ast.AsyncWith) or context_kind(item.context_expr) not in ("file", "atomic", "connection"):
                    units = flow.units_of(item.context_expr) + flow.leaves.get(id(node), [])
                    self.events.append(Event("wait", "", (), item.context_expr, units))
                    for one, _ in carried(item.context_expr):
                        self._add("touch", one, item.context_expr, units)
        for node in flow.nodes(ast.AugAssign):          # rows += [row] changes the list under all its names
            if isinstance(node.target, ast.Name) and isinstance(node.op, (ast.Add, ast.BitOr, ast.BitAnd, ast.Sub, ast.BitXor)):
                if isinstance(node.value, (ast.List, ast.Set, ast.Dict) + COMPREHENSIONS) or flow.hidden and not isinstance(
                        node.value, (ast.Constant, ast.JoinedStr)):
                    self._add("change", node.target, node)
        if flow.hidden:
            self._add_hidden_runs()
        self.in_unit = {}
        for event in self.events:
            for unit in event.units:
                self.in_unit.setdefault(unit, []).append(event)

    def _add(self, kind, place, node, units=None):
        root, steps = place_of(place)
        self.events.append(Event(kind, root, steps, node, self.flow.units_of(node) if units is None else units))

    def _call(self, call):
        func, name = call.func, last_name(call)
        arguments = list(call.args) + [word.value for word in call.keywords]
        if isinstance(func, ast.Attribute):
            own = isinstance(func.value, ast.Name) and func.value.id in ("self", "cls")     # a method the project wrote
            if not own and name in SELF_CHANGING_METHODS:
                self._touch_all([func.value], call)
                return
            if not own and name in MUTATING_METHODS:
                for one, _ in carried(func.value):
                    self._add("change", one, call)
                return
            if name in PURE_METHODS and not own:
                self._callbacks(arguments, call)
                if self.flow.hidden == "near" and name not in TEXT_METHODS and not _is_log(func.value):
                    self._touch_all(arguments, call)
                return
            if isinstance(func.value, ast.Call) and last_name(func.value) == "super":
                self.events.append(Event("touch", "self", (), call, self.flow.units_of(call)))
            self._touch_all([func.value] + arguments, call)
        elif name in PURE_FUNCTIONS:
            self._callbacks(arguments, call)
            return
        else:
            self._touch_all(([func] if isinstance(func, ast.Name) else []) + arguments, call)
        quiet = self.flow.hidden == "near" and self._is_quiet(call)
        self.events.append(Event("run", "quiet" if quiet else "", (), call, self.flow.units_of(call)))

    def _is_quiet(self, call):
        """Mode "near": the call looks as if it leaves alone what it is not given: a function or a class of a module, a reading
        method, a log message. A method of another object, a callback and a call that waits do not."""
        func, name = call.func, last_name(call)
        if isinstance(func, ast.Name):
            if name in ITERATING_CALLS | LAZY_CALLS:                # list(rows) can run a generator to its end
                return all(self._is_plain(one) for one in call.args)
            return name not in WAITING_CALLS and not self.flow.every_definition(name) and name != "next" and not (
                name == "print" and any(word.arg == "file" for word in call.keywords))
        if not isinstance(func, ast.Attribute):
            return False
        holder = func.value
        if name in WAITING_CALLS:
            return name == "join" and (isinstance(holder, (ast.Constant, ast.JoinedStr)) or last_name(holder) == "path")
        if isinstance(holder, ast.Call):
            return (name in PURE_METHODS or name in TEXT_METHODS) and self._is_quiet(holder)
        root = _root_id(holder)
        if name in TEXT_METHODS or name in PURE_METHODS and _is_log(holder):
            return True
        if root and (self.flow.is_imported(root) or root[:1].isupper() and not self.flow.every_definition(root)):
            return True
        if name in ("append", "extend", "insert", "appendleft", "setdefault", "discard"):
            return bool(root)           # noted as a change of this list
        if name == "get":               # queue.get(timeout=1) waits, client.get("/users") asks another machine
            return bool(call.args) and not call.keywords and not (is_text_constant(call.args[0]) and "/" in call.args[0].value)
        return name in ("keys", "values", "items", "copy") and not call.args

    # ---- proof mode: everything runs code of others, except what is known not to

    def _add_hidden_runs(self):
        flow = self.flow

        def run(node, units):
            self.events.append(Event("run", "", (), node, units))

        for call in flow.nodes(ast.Call):
            if not self._only_reads(call) and not (flow.hidden == "near" and self._is_quiet(call)):
                run(call, flow.units_of(call))
        for loop in flow.nodes(ast.For, ast.AsyncFor):
            if isinstance(loop, ast.AsyncFor) or not self._is_plain(loop.iter):
                run(loop.iter, flow.units_of(loop.target) + flow.units_of(loop.iter))
        for node in flow.nodes(*COMPREHENSIONS):
            if any(one.is_async or not self._is_plain(one.iter) for one in node.generators):
                run(node, flow.units_of(node))
        for node in flow.nodes(ast.Starred):
            if isinstance(node.ctx, ast.Load) and not self._is_plain(node.value):
                run(node, flow.units_of(node))
        for node in flow.nodes(ast.Assign):
            if any(isinstance(target, (ast.Tuple, ast.List)) for target in node.targets) and not self._is_plain(node.value):
                run(node.value, flow.units_of(node))
        for node in flow.nodes(*FUNCTIONS, ast.ClassDef):       # @register def f(): ..., class A(Base): ...
            if node.decorator_list or isinstance(node, ast.ClassDef):
                run(node, flow.units_of(node))
        for node in flow.nodes(ast.AugAssign):                  # self.rows += other goes through the other
            if not isinstance(node.target, ast.Name) and isinstance(node.op, (ast.Add, ast.BitOr)) and not self._is_plain(node.value):
                run(node, flow.units_of(node))
        setters = flow.module.setters()
        for node in flow.nodes(ast.Attribute, ast.Subscript):
            if isinstance(node.ctx, ast.Store) and (
                    isinstance(node, ast.Attribute) and (node.attr in setters or node.attr == "__dict__")
                    or isinstance(node, ast.Subscript) and (isinstance(node.slice, ast.Slice) or last_name(node.value) == "__dict__")):
                run(node, flow.units_of(node))
        for node in flow.nodes(ast.With, ast.AsyncWith):
            for item in node.items:
                run(item.context_expr, flow.units_of(item.context_expr) + flow.leaves.get(id(node), []))

    def _is_plain(self, node):
        """Going through it runs no code of others: a literal, a container made here, range()."""
        if isinstance(node, ast.GeneratorExp):
            return all(self._is_plain(one.iter) for one in node.generators)
        if isinstance(node, (ast.Constant, ast.JoinedStr, ast.List, ast.Tuple, ast.Set, ast.Dict) + COMPREHENSIONS):
            return True
        if isinstance(node, ast.Name):
            return self.is_proven_own(node.id)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return node.func.id == "range" or node.func.id in (ITERATING_CALLS | LAZY_CALLS) and all(
                self._is_plain(one) for one in node.args) and node.func.id not in ("map", "filter")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            return node.func.attr in ("split", "rsplit", "splitlines") or node.func.attr in (
                "items", "keys", "values", "copy") and self._is_plain(node.func.value)
        return False

    def _only_reads(self, call):
        func, name = call.func, last_name(call)
        arguments = list(call.args) + [word.value for word in call.keywords]
        given_function = any(word.arg in ("key", "default") and not isinstance(word.value, ast.Constant) for word in call.keywords)
        if isinstance(func, ast.Name):
            if not self._is_builtin(name) or any(word.arg == "file" for word in call.keywords):
                return False
            if name in READING_CALLS or name in ("min", "max") and len(arguments) > 1 and not given_function:
                return True
            return name in ITERATING_CALLS | LAZY_CALLS and name not in ("map", "filter") and not given_function and all(
                self._is_plain(one) for one in arguments)
        if not isinstance(func, ast.Attribute):
            return False
        if name in TEXT_METHODS or self._is_logger(func.value) and name in PURE_METHODS:
            return True
        if name == "join":              # ", ".join(parts); thread.join(5) waits for others
            return len(arguments) == 1 and self._is_plain(arguments[0]) and not (
                isinstance(arguments[0], ast.Constant) and not isinstance(arguments[0].value, str))
        if self._is_plain(func.value) and name in ("extend", "update", "union", "intersection", "difference"):
            return all(self._is_plain(one) for one in arguments)
        return self._is_plain(func.value) and name in PURE_METHODS | MUTATING_METHODS and not given_function

    def _is_builtin(self, name):
        """The name is not one the file gave to something of its own; gettext as _ and the like are imported."""
        flow = self.flow
        if flow.every_definition(name) and flow.node is not flow.module.tree:
            return False
        own = flow.module.globals().get(name, ())
        return all(one.kind == "import" for one in own) and (name in LIBRARY_READERS or not own and hasattr(builtins, name))

    def _is_logger(self, node):
        if not isinstance(node, ast.Name):
            return False
        made = self.flow.every_definition(node.id) or self.flow.module.globals().get(node.id, ())
        return node.id == "logging" or bool(made) and all(
            isinstance(one.value, ast.Call) and last_name(one.value) == "getLogger" for one in made)

    def is_proven_own(self, name):
        """A list, dictionary, set or text made in this function that nothing else has: every use of the name is one that
        cannot give the object away."""
        if name not in self._proven:
            self._proven[name] = False          # x = list(x): asked again while it is not known
            self._proven[name] = self._never_given(name)
        return self._proven[name]

    def _never_given(self, name):
        flow = self.flow
        made = flow.every_definition(name)
        if not made or name in flow.open_names() or name in flow.shared_names() or flow.node is flow.module.tree:
            return False
        if any(isinstance(call.func, ast.Name) and call.func.id in ("locals", "vars", "eval", "exec") for call in flow.nodes(ast.Call)):
            return False
        for one in made:
            value = one.value
            if one.kind == "aug" and isinstance(value, (ast.Constant, ast.JoinedStr, ast.List, ast.Set, ast.Dict)):
                continue
            if one.kind not in ("assign", "walrus") or not (
                    isinstance(value, (ast.Constant, ast.JoinedStr, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp,
                                       ast.SetComp, ast.DictComp))
                    or isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in (
                        "list", "dict", "set", "sorted")):
                return False
            statement = one.statement
            if isinstance(statement, ast.Assign) and len(statement.targets) > 1:
                return False                    # a = b = []
        return all(self._keeps(node) for node in flow.reads_of(name))

    def _keeps(self, node):
        """This use of the object does not give it to anybody."""
        flow = self.flow
        if flow.is_late(node):
            return False
        above = flow.parent.get(id(node))
        if isinstance(above, ast.Attribute):
            call = flow.parent.get(id(above))
            return isinstance(call, ast.Call) and call.func is above
        if isinstance(above, ast.Subscript):
            return above.value is node
        if isinstance(above, ast.BoolOp):               # `x or y` gives the object itself, a test only asks
            while isinstance(above, (ast.BoolOp, ast.UnaryOp)):
                node, above = above, flow.parent.get(id(above))
            return isinstance(above, (ast.If, ast.While)) or isinstance(above, ast.IfExp) and above.test is node
        if isinstance(above, ast.IfExp):
            return above.test is node
        if isinstance(above, ast.Call):
            return isinstance(above.func, ast.Name) and above.func.id in READING_CALLS | {
                "list", "dict", "set", "tuple", "sorted", "frozenset", "sum", "any", "all"} and above.func.id not in (
                    "getattr", "super")
        if isinstance(above, (ast.For, ast.AsyncFor, ast.comprehension)):
            return above.iter is node
        return isinstance(above, (ast.Compare, ast.If, ast.While, ast.UnaryOp, ast.Return, ast.AugAssign, ast.FormattedValue,
                                  ast.Expr, ast.Assert, ast.Delete))

    def _changes_in_proof(self, event, read):
        """Is it possible at all that the event changes what is read? An object nobody else has changes only under its own
        name. Any other one can change whenever code of others runs, and by a store to a place of the same name in any
        object: two names can always be one object."""
        use, root, steps = self._with_its_source(read)
        if use == "slot" and not steps:
            return False
        if root and self.is_proven_own(root) and (not steps or len(steps) == 1 and use == "slot"):
            return event.root == root and self._changes_same(event, use, steps)
        if self.flow.hidden == "near":
            if event.kind == "run" and event.root:      # a quiet call: it can only change what the whole module has
                return not root or root in self.flow.shared_names() or self.flow.is_imported(root)
            if event.kind in ("touch", "change") and event.root and root:
                if event.root == root or self.is_same(event.root, root):
                    return self._changes_same(event, use, steps)
                return self.linked(event.root, root) and (use == "deep" or self.may_hold(event.root, root)) and self._changes_other(
                    event, use, steps)
        if event.kind in ("run", "wait", "touch"):
            return True
        if event.kind == "change":
            return event.root == root or not self.is_proven_own(event.root)
        last = event.steps[-1]
        if event.kind == "delete":
            (last,), steps = _any_position((last,)), _any_position(steps)
        if use == "deep" or any(_same_step(last, step) for step in steps):
            return True
        if event.kind == "store" and last[0] == "." and steps and steps[-1][0] == "." and event.steps[:-1] == steps[:-1] and (
                event.root == root or self.linked(event.root, root)) and steps[-1][1] not in self.flow.module.plain_fields():
            return True         # person.first_name = "x": person.full_name can be worked out from it
        return use == "content" and last[0] == "["

    def _with_its_source(self, read):
        """order.is_paid is a property of this file: it reads anything of the order."""
        use, root, steps = read
        for number, (sign, name) in enumerate(steps):
            if sign == "." and name in self.flow.module.computed():
                return "deep", root, steps[:number]
        return read

    def _touch_all(self, nodes, call):
        for node in nodes:
            if isinstance(node, ast.Attribute) and node.attr in MUTATING_METHODS and is_path(node):
                self._add("change", node.value, call)           # os.walk(path, onerror=errors.append)
            for one, _ in carried(node):
                self._add("touch", one, call)

    def _callbacks(self, arguments, call):
        """map(rows.append, new), sorted(rows, key=f): the function given to a pure one runs, and it can change things."""
        runs = False
        for argument in arguments:
            if isinstance(argument, ast.Attribute) and argument.attr in MUTATING_METHODS and is_path(argument):
                self._add("change", argument.value, call)
            elif isinstance(argument, ast.Lambda):
                inner = [node for node in ast.walk(argument.body) if isinstance(node, ast.Call)]
                runs |= any(last_name(node) not in PURE_FUNCTIONS and (
                    last_name(node) not in PURE_METHODS or last_name(node) in MUTATING_METHODS) for node in inner)
            elif isinstance(argument, ast.Name) and isinstance(call.func, ast.Name) and call.func.id in (
                    "map", "filter") and argument is arguments[0]:
                runs |= argument.id not in PURE_FUNCTIONS and argument.id not in FRESH_CALLS
        if runs:
            self._touch_all(arguments, call)
            self.events.append(Event("run", "", (), call, self.flow.units_of(call)))

    # ---- which names lead to one object

    def _links(self):
        """leads[y]: names whose object y can hold or be; same[y]: names that are plainly the same object; places[y]:
        where y was taken from: y = rows[0] -> ("rows", (("[", "i:0"),)), steps None when a method gave it."""
        leads, same, places = {}, {}, {}
        flow = self.flow

        def link(name, value, whole=True, stored=False):
            items = not whole and isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in ITEM_CALLS
            for one, both in carried(value):
                root, both = _root_id(one), both or items       # for number, row in enumerate(rows)
                if not root or root == name or root[:1].isupper() and not root.isupper() or root in flow.callables():
                    continue
                leads.setdefault(name, set()).add(root)
                if both and not stored:
                    plain = any(one is part for part in references(value))
                    if plain:
                        steps = place_of(one)[1] + (() if whole else (("[", None),))
                    else:
                        steps = self._item_taken(value, one)
                    places.setdefault(name, set()).add((root, steps))
                    if whole and plain and isinstance(one, ast.Name):
                        same.setdefault(name, set()).add(root)
                        same.setdefault(root, set()).add(name)

        for definition in flow.names_defined():
            if definition.value is not None and definition.kind not in ("param", "except"):
                link(definition.name, definition.value, whole=definition.kind in ("assign", "walrus"))
        for node in flow.nodes(*COMPREHENSIONS):
            for generator in node.generators:
                for target, _ in targets_of(generator.target):
                    if isinstance(target, ast.Name):
                        link(target.id, generator.iter, whole=False)
        for statement in flow.nodes(ast.Assign, ast.AnnAssign):
            for target in statement.targets if isinstance(statement, ast.Assign) else [statement.target]:
                if isinstance(target, (ast.Attribute, ast.Subscript)) and statement.value is not None and _root_id(target):
                    link(_root_id(target), statement.value, stored=True)
        for call in flow.nodes(ast.Call):               # rows.append(row): rows leads to row
            if isinstance(call.func, ast.Attribute) and call.func.attr in MUTATING_METHODS and _root_id(call.func.value):
                for argument in list(call.args) + [word.value for word in call.keywords]:
                    link(_root_id(call.func.value), argument, stored=True)
        self._leads, self._same, self._places = leads, same, places

    @staticmethod
    def _item_taken(value, source):
        """d.get("a") gives d["a"]; another method: not known what."""
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.value is source and (
                value.func.attr in ("get", "setdefault", "pop")) and value.args and isinstance(value.args[0], ast.Constant):
            return place_of(source)[1] + (("[", key(value.args[0])),)
        return None

    @staticmethod
    def _closure(name, edges):
        seen, stack = {name}, [name]
        while stack:
            for other in edges.get(stack.pop(), ()):
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        return seen

    def reach(self, name):
        if name not in self._reach:
            if self._leads is None:
                self._links()
            self._reach[name] = self._closure(name, self._leads)
        return self._reach[name]

    def linked(self, one, other):
        """The two names can lead to one object."""
        return not self.reach(one).isdisjoint(self.reach(other))

    def may_hold(self, one, name):
        """Through `one` the object `name` can be reached: it was put there, was taken out of it, or both were taken out
        of one object. `name = f(one)` does not count: that needs hidden sharing."""
        self.reach(one)
        parts = {part: {root for root, _ in places} for part, places in self._places.items()}
        return name in self.reach(one) or not self._closure(name, parts).isdisjoint(self._closure(one, parts))

    def is_same(self, one, other):
        if self._leads is None:
            self._links()
        return one == other or other in self._closure(one, self._same)

    def is_own(self, name):
        """The object was made here and nothing outside this function has it: a call cannot change it by itself."""
        if name not in self._own:
            self._own[name] = self._made_here(name)
        return self._own[name]

    def _made_here(self, name):
        flow = self.flow
        made = flow.every_definition(name)
        if not made or name in flow.open_names() or name in flow.shared_names():
            return False
        for definition in made:
            value = definition.value
            if definition.kind not in ("assign", "walrus") or not (
                    isinstance(value, (ast.List, ast.Dict, ast.Set, ast.Constant) + COMPREHENSIONS) or isinstance(
                        value, ast.Call) and (last_name(value)[:1].isupper() or is_query_call(value)
                                              or last_name(value) in ("list", "dict", "set"))):
                return False
        for event in self.events:
            if event.kind == "touch" and event.root and self.linked(event.root, name) and not (
                    isinstance(event.node, ast.Call) and isinstance(event.node.func, ast.Attribute)
                    and inside(event.node.func, event.node, flow.parent) and _root_id(event.node.func.value) == event.root
                    and event.root == name):
                return False
        return not any(name in self.reach(root) for root in self._leads if root != name)

    # ---- the question

    def changes(self, event, read, loose=False):
        """The event can change what is read. loose: only what the function itself does to this very place."""
        if self.flow.hidden and not loose:
            return self._changes_in_proof(event, read)
        use, root, steps = self._with_its_source(read)
        if event.kind in ("run", "wait"):
            if loose:
                return False
            if steps and self.flow.is_imported(root):
                return True             # settings.DEBUG: every module has this object
            if any(sign == "." for sign, _ in steps):
                if use != "deep" and steps[-1][0] == "." and is_identifier(steps[-1][1]):
                    return False        # the key of a row stays when other code runs
                if event.kind == "run":
                    return not root or root in self.flow.shared_names()
                return not (root and self.is_own(root))
            return bool(steps or use != "slot") and (not root or root in self.flow.shared_names())
        if not root or not event.root:
            return not loose and self._changes_other(event, use, steps)
        if event.root == root or not loose and self.is_same(event.root, root):
            return (event.kind != "touch" or not loose) and self._changes_same(event, use, steps)
        if loose or not self.linked(event.root, root) or not (use == "deep" or self.may_hold(event.root, root)):
            return False
        return self._changes_other(event, use, steps)

    @staticmethod
    def _changes_same(event, use, steps):
        """Both paths start at one object: compare them step by step."""
        ours = event.steps
        if event.kind == "delete":
            ours, steps = _any_position(ours), _any_position(steps)
        if not _same_steps(ours, steps):
            return False
        if event.kind in ("store", "delete"):
            if len(ours) <= len(steps):
                return True
            return use == "deep" or use == "content" and len(ours) == len(steps) + 1 and ours[-1][0] == "["
        if len(ours) < len(steps):
            return event.kind == "touch" or steps[len(ours)][0] == "[" or not ours      # x.update() of an own class
        return use == "deep" or use == "content" and len(ours) == len(steps)

    @staticmethod
    def _changes_other(event, use, steps):
        """The paths start at different names that can lead to one object: only the kind of the last step tells."""
        if event.kind == "touch" or use == "deep":
            return bool(steps) or use != "slot"
        if event.kind == "change" or event.steps and event.steps[-1][0] == "[":
            return use == "content" or any(sign == "[" for sign, _ in steps)
        return bool(event.steps) and event.steps[-1] in steps

    def before(self, node):
        """Events in the statement of the node that happen, or can happen, before the node is evaluated."""
        found = []
        for unit in self.flow.units_of(node)[:1]:
            for event in self.in_unit.get(unit, ()):
                if event.node is not node and precedes(event.node, node, self.flow.parent):
                    found.append(event)
        return found


# ---- reaching definitions ---------------------------------------------------------------------------------------------

def solve_union(units, made, killed, early):
    """Bits that can reach the start of every unit. An exception leaves a unit before its own assignment; early: bits
    a part of the statement has already made by then, (x := ...) or a call that changed the object."""
    count = len(units)
    before, after = [0] * count, [0] * count
    pending, queued = list(range(count - 1, -1, -1)), [True] * count
    while pending:
        index = pending.pop()
        queued[index] = False
        unit = units[index]
        bits = 0
        for source, _ in unit.back:
            bits |= after[source]
        for source in unit.raised_from:
            bits |= before[source] | early[source]
        out = (bits & ~killed[index]) | made[index]
        changed_before, changed_after = bits != before[index], out != after[index]
        before[index], after[index] = bits, out
        targets = [target for target, _ in unit.next] if changed_after else []
        if changed_before:
            targets += unit.raises
        for target in targets:
            if not queued[target]:
                queued[target] = True
                pending.append(target)
    return before


def pick_bits(definitions, bits):
    found = []
    while bits:
        found.append(definitions[(bits & -bits).bit_length() - 1])
        bits &= bits - 1
    return found


def is_conditional(node, flow):
    """The node runs only when a part of its own expression is true: a and (x := f()), a filter of a comprehension."""
    child, above = node, flow.parent.get(id(node))
    while above is not None and id(child) not in flow.by_node:
        if _may_skip(above, child):
            return True
        child, above = above, flow.parent.get(id(above))
    return False


class _NameTable:
    """Reaching definitions of local names with bit sets: definition number n is the bit 1 << n."""

    def __init__(self, flow):
        self.flow = flow
        self.definitions, self.by_name, self.made_in = [], {}, {}
        self._collect()
        self._solve()

    def add(self, name, node, value, kind, unit, index=None, statement=None):
        definition = Definition(name, node, value, kind, unit, index, statement)
        definition.number = len(self.definitions)
        self.definitions.append(definition)
        self.by_name[name] = self.by_name.get(name, 0) | 1 << definition.number
        self.made_in.setdefault(unit, []).append(definition.number)

    def pick(self, bits):
        return pick_bits(self.definitions, bits)

    def _bind(self, target, value, kind, unit, statement):
        for node, index in targets_of(target):
            if not isinstance(node, ast.Name):
                continue
            if index is None:
                self.add(node.id, node, value, kind, unit, None, statement)
            elif kind == "assign":
                element = matching_element(target, node, value)
                if element is not None:
                    self.add(node.id, node, element, "assign", unit, None, statement)
                else:
                    self.add(node.id, node, value, "unpack", unit, index, statement)
            else:
                self.add(node.id, node, value, kind, unit, index, statement)

    def _collect(self):
        flow = self.flow
        scope = flow.node
        if isinstance(scope, FUNCTIONS):
            defaults = parameter_defaults(scope.args)
            for argument in parameters(scope.args):
                self.add(argument.arg, argument, defaults.get(argument.arg), "param", flow.entry, None, scope)
        walrus = {}
        for node in flow.nodes(ast.NamedExpr):
            for unit in flow.units_of(node):
                walrus.setdefault(unit, []).append(node)
        for unit in flow.units:
            node, index = unit.node, unit.index
            for named in walrus.get(index, ()):
                self.add(named.target.id, named.target, named.value, "walrus", index, None, named)
            if node is not None:
                self._collect_unit(unit, node, index)
        for node in flow.nodes(ast.ImportFrom):
            if node.names[0].name == "*":           # any name can have another value after it
                for name in list(self.by_name):
                    for unit in flow.units_of(node):
                        self.add(name, node, None, "unknown", unit, None, node)

    def _collect_unit(self, unit, node, index):
        kind = type(node)
        if kind is ast.Assign:
            for target in node.targets:
                self._bind(target, node.value, "assign", index, node)
        elif kind is ast.AnnAssign:
            if node.value is not None:
                self._bind(node.target, node.value, "assign", index, node)
        elif kind is ast.AugAssign:
            if isinstance(node.target, ast.Name):
                self.add(node.target.id, node.target, node.value, "aug", index, None, node)
        elif unit.kind == "for":
            self._bind(node.target, node.iter, "for", index, node)
        elif unit.kind == "with":
            if node.optional_vars is not None:
                self._bind(node.optional_vars, node.context_expr, "with", index, node)
        elif unit.kind == "except":
            if node.name:
                self.add(node.name, node, node.type, "except", index, None, node)
        elif unit.kind == "case":
            for part in walk(node.pattern):
                name = getattr(part, "name", None) or getattr(part, "rest", None)
                if isinstance(name, str):
                    self.add(name, part, None, "case", index, None, node)
        elif kind in (ast.Import, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    self.add(alias.asname or alias.name.split(".")[0], node, None, "import", index, None, node)
        elif kind in FUNCTIONS:
            self.add(node.name, node, None, "def", index, None, node)
        elif kind is ast.ClassDef:
            self.add(node.name, node, None, "class", index, None, node)
        elif kind is ast.Delete:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self.add(target.id, target, None, "delete", index, None, node)

    def _solve(self):
        units = self.flow.units
        made, killed, early = [0] * len(units), [0] * len(units), [0] * len(units)
        self.partial = set()            # numbers of (x := ...) that may not run
        for unit, numbers in self.made_in.items():
            for number in numbers:
                definition = self.definitions[number]
                bit, mask = 1 << number, self.by_name[definition.name]
                if definition.kind == "walrus":
                    early[unit] |= bit
                if definition.kind == "walrus" and is_conditional(definition.statement, self.flow):
                    self.partial.add(number)
                    made[unit] |= bit
                else:
                    made[unit] = (made[unit] & ~mask) | bit
                    killed[unit] |= mask
        self.reaching, self.killed = solve_union(units, made, killed, early), killed


def matching_element(target, node, value):
    """The element of the tuple on the right that belongs to the node in the tuple on the left: a, b = 1, f()."""
    if isinstance(value, (ast.Tuple, ast.List)) and isinstance(target, (ast.Tuple, ast.List)) and len(
            value.elts) == len(target.elts) and not any(isinstance(item, ast.Starred)
                                                        for item in value.elts + target.elts):
        for left, right in zip(target.elts, value.elts):
            if left is node:
                return right
    return None


class _PathTable:
    """Reaching definitions of attribute paths and items. Every path has one more bit, "unknown": the value from
    before the function, or after a call that can change the object."""

    def __init__(self, flow):
        self.flow = flow
        self.definitions, self.by_path, self.unknown, self.names = [], {}, {}, {}
        self.made_in, self.stores, self.partial, self.reads = {}, {}, set(), {}
        for node in flow.nodes(ast.Attribute, ast.Subscript):
            if not isinstance(node.ctx, ast.Load) and is_path(node):
                self._collect(node)
        self._solve()

    def _collect(self, node):
        flow, whole, above = self.flow, node, self.flow.parent.get(id(node))
        while isinstance(above, (ast.Tuple, ast.List, ast.Starred)):
            whole, above = above, flow.parent.get(id(above))
        kinds = {ast.Assign: "assign", ast.AnnAssign: "assign", ast.AugAssign: "aug", ast.For: "for",
                 ast.AsyncFor: "for", ast.withitem: "with", ast.Delete: "delete"}
        kind = kinds.get(type(above))
        if kind is None:
            return
        value = getattr(above, "iter" if kind == "for" else "context_expr" if kind == "with" else "value", None)
        if isinstance(above, ast.AnnAssign) and value is None:
            return
        index = None
        if whole is not node and kind == "assign":
            element = matching_element(whole, node, value)
            if element is not None:
                value = element
            else:
                kind, index = "unpack", 0
        path = key(node)
        for unit in flow.units_of(node):
            definition = Definition(path, node, value, kind, unit, index, above)
            definition.number = len(self.definitions)
            self.definitions.append(definition)
            self.by_path[path] = self.by_path.get(path, 0) | 1 << definition.number
            self.names[path] = path_names(node)
            self.stores.setdefault(path, node)
            self.made_in.setdefault(unit, []).append(definition.number)

    def _solve(self):
        flow, count = self.flow, len(self.definitions)
        size = len(flow.units)
        made, killed = [0] * size, [0] * size
        self.reaching = made
        if not self.by_path:
            return
        for number, path in enumerate(self.by_path):
            self.unknown[path] = 1 << (count + number)
            made[flow.entry] |= self.unknown[path]
        self._forget_rebound(made, killed)
        early = [0] * size
        memory = flow.memory()
        for path, node in self.stores.items():
            reads = []
            reads_of_expression(node, "slot", reads)
            self.reads[path] = reads
            for event in memory.events:
                if any(memory.changes(event, read) for read in reads):
                    for unit in event.units:
                        made[unit] |= self.unknown[path]
                        if event.kind not in ("store", "delete"):
                            early[unit] |= self.unknown[path]
        for unit, numbers in self.made_in.items():
            for number in numbers:
                path = self.definitions[number].name
                mask = self.by_path[path] | self.unknown[path]
                made[unit] = (made[unit] & ~mask) | 1 << number
                last = place_of(self.stores[path])[1][-1]
                if last[0] == "." and last[1] in flow.module.setters():
                    made[unit] |= self.unknown[path]        # the setter can keep another value
                killed[unit] |= mask
                for other in self.by_path:
                    if other != path and covers(path, other):      # self.x = ... replaces self.x.y
                        killed[unit] |= self.by_path[other]
                        made[unit] |= self.unknown[other]
        self.reaching = solve_union(flow.units, made, killed, early)

    def _forget_rebound(self, made, killed):
        """x = other: the object behind x.y is another one now."""
        flow, names, roots = self.flow, self.flow.name_table(), {}
        for path in self.by_path:
            for name in self.names[path]:
                roots.setdefault(name, []).append(path)
        for unit, numbers in names.made_in.items():
            if unit == flow.entry:
                continue
            for number in numbers:
                for path in roots.get(names.definitions[number].name, ()):
                    killed[unit] |= self.by_path[path]
                    made[unit] |= self.unknown[path]

    def _pick(self, bits, path):
        found = pick_bits(self.definitions, bits & self.by_path[path])
        if bits & self.unknown[path]:
            found.append(Definition(path, None, None, "unknown"))
        return found

    def _bits(self, unit, path, node):
        """What can be in the place when the node is evaluated: a call earlier in the statement counts too."""
        memory, bits = self.flow.memory(), self.reaching[unit]
        if any(memory.changes(event, read) for event in memory.before(node) for read in self.reads[path]):
            bits |= self.unknown[path]
        return bits

    def definitions_at(self, node):
        path = key(node)
        if path not in self.by_path:
            return []
        if self.flow.is_late(node):
            return self._pick(self.by_path[path] | self.unknown[path], path)
        found = 0
        for unit in self.flow.units_of(node):
            if isinstance(node.ctx, ast.Store):
                return [self.definitions[number] for number in self.made_in.get(unit, ())
                        if self.definitions[number].name == path]
            found |= self._bits(unit, path, node)
        return self._pick(found, path)

    def surely_set(self, path, node):
        """Every way to the node goes through an assignment of this place, and nothing touched it after."""
        if path not in self.by_path or self.flow.is_late(node):
            return False
        units = self.flow.units_of(node)
        for unit in units:
            bits = self._bits(unit, path, node)
            if bits & self.unknown[path] or not bits & self.by_path[path]:
                return False
            if any(definition.kind == "delete" for definition in self._pick(bits, path)):
                return False
        return bool(units)


# ---- conditions that hold ------------------------------------------------------------------------------------------------

def _told_by_truth(test, positive):
    """`if x` says that x is not None, and that stays true when the items of x change."""
    return [Guard("is", guard.left, ast.Constant(value=None), False, guard.test, derived=True)
            for guard in atoms(test, positive) if guard.op == "truthy" and guard.positive
            and (isinstance(guard.left, ast.Name) or is_path(guard.left))]


class _FactTable:
    """Guards that hold at the start of every unit: intersection over the ways into it."""

    def __init__(self, flow, strict=False):
        self.flow, self.strict = flow, strict
        self.guards, self.number, self.edges, self.places = [], {}, {}, {}
        for unit in flow.units:
            for _, label in unit.next:
                if label is None or (id(label[0]), label[1]) in self.edges:
                    continue
                bits = 0
                named = [one for one in flow.nodes(ast.NamedExpr) if inside(one, label[0], flow.parent)]
                memory = flow.memory() if strict else None
                events = [event for event in memory.in_unit.get(unit.index, ())
                          if inside(event.node, label[0], flow.parent)] if strict else ()
                for guard in atoms(*label) + (_told_by_truth(*label) if strict else []):
                    if strict and not (is_stable(guard) and (not flow.hidden or self._is_proven_stable(guard))) or any(
                            one.target.id in guard_names(guard) and one.target is not guard.left
                            and evaluation_order(guard.test, one, flow.parent) for one in named):
                        continue        # (x := ...) in the same test gave the name another value
                    after = [event for event in events if evaluation_order(guard.test, event.node, flow.parent)]
                    reads = reads_of_guard(guard) if after else ()
                    if any(memory.changes(event, read) for event in after for read in reads):
                        continue
                    name = (guard.key, guard.op, guard.positive)
                    if name not in self.number:
                        self.number[name] = len(self.guards)
                        self.guards.append(guard)
                    self.places.setdefault(name, []).append(guard)
                    bits |= 1 << self.number[name]
                self.edges[(id(label[0]), label[1])] = bits
        self.every = (1 << len(self.guards)) - 1
        self.killed = [0] * len(flow.units)
        if self.guards:
            self._kills()
            self.before = self._solve(None)
        else:
            self.before = [0] * len(flow.units)

    def _is_proven_stable(self, guard):
        """Proof mode: the calls in the condition only read. x.get("name") is taken as a dictionary; with an address
        (get("/users")) it is a client."""
        memory = self.flow.memory()
        for side in (guard.left, guard.right):
            for part in walk(side) if side is not None else ():
                if isinstance(part, ast.Call) and not memory._only_reads(part):
                    asked = part.args[0] if part.args else None
                    if last_name(part) != "get" or not isinstance(part.func, ast.Attribute) or isinstance(
                            asked, ast.JoinedStr) or is_text_constant(asked) and "/" in asked.value:
                        return False
        return True

    def _kills(self):
        """In which units a guard ends: a name in it gets a new value, or something can change what it reads."""
        flow, memory, by_name, reads = self.flow, self.flow.memory(), {}, []
        for number, guard in enumerate(self.guards):
            for name in guard_names(guard):
                by_name[name] = by_name.get(name, 0) | 1 << number
            reads += [(1 << number, read) for read in set(reads_of_guard(guard))]
        names = flow.name_table()
        for unit, numbers in names.made_in.items():
            for number in numbers:
                self.killed[unit] |= by_name.get(names.definitions[number].name, 0)
        opened = 0
        for name in flow.open_names() if self.strict else ():
            opened |= by_name.get(name, 0)
        known = {}          # run and wait have no place: one answer for all of them
        for event in memory.events:
            mark = (event.kind, event.root, event.steps)
            if mark not in known:
                bits = opened if event.kind in ("run", "wait") else 0
                for bit, read in reads:
                    if not bits & bit and memory.changes(event, read, loose=not self.strict):
                        bits |= bit
                known[mark] = bits
            for unit in event.units:
                self.killed[unit] |= known[mark]

    def _solve(self, definition):
        """Of the whole function, or (definition) of the paths on which this definition is still the value."""
        units, killed, every = self.flow.units, self.killed, self.every
        before, after = [every] * len(units), [every] * len(units)
        reaching = names = None
        bit = 0
        if definition is not None:
            names = self.flow.name_table()
            reaching, bit = names.reaching, 1 << definition.number
        changed = True
        while changed:
            changed = False
            for unit in units:
                index = unit.index
                if definition is not None and index == definition.unit:
                    bits = 0
                elif definition is None and index == self.flow.entry:
                    bits = 0
                else:
                    bits = every
                    for source, label in unit.back:
                        if definition is not None and source != definition.unit and not (
                                reaching[source] & bit and not names.killed[source] & bit):
                            continue
                        way = after[source]
                        if label is not None:
                            way |= self.edges[(id(label[0]), label[1])]
                        bits &= way
                    for source in unit.raised_from:
                        if definition is None or reaching[source] & bit:
                            bits &= before[source] & ~killed[source]
                out = bits & ~killed[index]
                if bits != before[index] or out != after[index]:
                    before[index], after[index], changed = bits, out, True
        return before

    def nearest(self, guard, node):
        """The same condition can stand in several places: the last one before the node."""
        places = self.places[(guard.key, guard.op, guard.positive)]
        if len(places) == 1:
            return guard
        return max((one for one in places if position(one.test) < position(node)), key=lambda one: position(one.test), default=guard)

    def along(self, definition):
        return self._solve(definition) if self.guards else [0] * len(self.flow.units)

    def pick(self, units, before):
        alive = self.flow.reachable_units()
        units = [unit for unit in units if unit in alive]
        if not units:
            return []
        bits = self.every
        for unit in units:
            bits &= before[unit]
        return pick_bits(self.guards, bits)
