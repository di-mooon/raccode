"""Where a name of a function gets its value: bindings of a scope and which of them reach a place.

Part of the project model (model/api.py). Works on structured statements: walks back from the place of use through the
blocks around it. An approximation is always wider than the truth (more bindings reach), never narrower."""
import ast

from raccode.model.base import (
    COMPREHENSION_NODES, FUNCTION_NODES, SCOPE_NODES, Record, child_blocks, dotted_text, first_line, own_nodes,
    parameters_of, target_names,
)

SWALLOWS = {"suppress", "raises", "assertRaises", "assertRaisesRegex", "assertRaisesMessage"}   # context managers that end an error
EXIT_CALLS = {"sys.exit", "exit", "quit", "os._exit", "os.abort", "pytest.fail", "pytest.skip", "self.fail", "self.skipTest"}


class Binding(Record):
    """One place that gives a name a value. kind: assign, annotation, augment, for, with, except, import, function,
    class, parameter, comprehension, match, delete. value: the expression behind it (iterable of a for, context of a
    with). path: position in an unpacked tuple, () for a plain name, None when the position is not known (star)."""
    __slots__ = ("kind", "name", "value", "annotation", "statement", "path", "parameter", "alias", "line", "is_async")


def unpack_paths(target, path=()):
    """[(name, path)] of the names in an assignment target; path None after a starred element."""
    if isinstance(target, ast.Name):
        return [(target.id, path)]
    if isinstance(target, ast.Starred):
        return [(name, None) for name in target_names(target)]
    if isinstance(target, (ast.Tuple, ast.List)):
        found, starred = [], False
        for index, element in enumerate(target.elts):
            starred = starred or isinstance(element, ast.Starred)
            element_path = None if starred or path is None else path + (index,)
            found.extend(unpack_paths(element, element_path))
        return found
    return []


def statement_bindings(statement):
    """[Binding] of the statement itself: header of a compound statement included, nested blocks not."""
    found = []

    def add(kind, target, value, **extra):
        for name, path in unpack_paths(target):
            found.append(Binding(kind=kind, name=name, value=value, statement=statement, path=path,
                                 line=statement.lineno, **extra))

    if isinstance(statement, ast.Assign):
        for target in statement.targets:
            add("assign", target, statement.value)
    elif isinstance(statement, ast.AnnAssign):
        if isinstance(statement.target, ast.Name):
            add("annotation", statement.target, statement.value, annotation=statement.annotation)
    elif isinstance(statement, ast.AugAssign):
        add("augment", statement.target, statement.value)
    elif isinstance(statement, (ast.For, ast.AsyncFor)):
        add("for", statement.target, statement.iter, is_async=isinstance(statement, ast.AsyncFor))
    elif isinstance(statement, (ast.With, ast.AsyncWith)):
        for item in statement.items:
            if item.optional_vars is not None:
                add("with", item.optional_vars, item.context_expr, is_async=isinstance(statement, ast.AsyncWith))
    elif isinstance(statement, FUNCTION_NODES):
        found.append(Binding(kind="function", name=statement.name, value=statement, statement=statement, path=(),
                             line=statement.lineno))
    elif isinstance(statement, ast.ClassDef):
        found.append(Binding(kind="class", name=statement.name, value=statement, statement=statement, path=(),
                             line=statement.lineno))
    elif isinstance(statement, (ast.Import, ast.ImportFrom)):
        for alias in statement.names:
            if alias.name != "*":
                found.append(Binding(kind="import", name=alias.asname or alias.name.split(".")[0], value=statement,
                                     statement=statement, path=(), alias=alias, line=statement.lineno))
    elif isinstance(statement, ast.Delete):
        for target in statement.targets:
            add("delete", target, None)
    return found


def header_expressions(statement):
    """Expressions of a statement that run in its own scope, without its nested blocks and function bodies."""
    if isinstance(statement, SCOPE_NODES):
        found = list(getattr(statement, "decorator_list", ()))
        if isinstance(statement, ast.ClassDef):
            found += statement.bases + [keyword.value for keyword in statement.keywords]
        else:
            found += statement.args.defaults + [default for default in statement.args.kw_defaults if default is not None]
        return found
    return [child for child in ast.iter_child_nodes(statement)
            if isinstance(child, (ast.expr, ast.withitem, ast.keyword))]


def walrus_bindings(statement):
    found, pending = [], header_expressions(statement)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.NamedExpr):
            found.append(Binding(kind="assign", name=node.target.id, value=node.value, statement=statement, path=(),
                                 line=node.lineno))
        if not isinstance(node, SCOPE_NODES):
            pending.extend(ast.iter_child_nodes(node))
    return found


def pattern_names(pattern):
    found = []
    for node in ast.walk(pattern):
        name = getattr(node, "name", None) if type(node).__name__ in ("MatchAs", "MatchStar") else getattr(node, "rest", None)
        if name:
            found.append(name)
    return found


# ---------- what a test says about None ----------

def with_prefixes(dotted):
    """x.y.z is read, so x and x.y are not None either."""
    parts = dotted.split(".")
    return {".".join(parts[:count]) for count in range(1, len(parts) + 1)}


def not_none_when(test, truth):
    """Dotted names that are certainly not None when the test is true (truth) or false."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return not_none_when(test.operand, not truth)
    if isinstance(test, ast.BoolOp):
        if isinstance(test.op, ast.And) == truth:   # all parts are true, or all parts of an «or» are false
            return set().union(*(not_none_when(value, truth) for value in test.values))
        parts = [not_none_when(value, truth) for value in test.values]
        return set.intersection(*parts)
    if isinstance(test, ast.NamedExpr):
        return not_none_when(test.value, truth) | ({test.target.id} if truth else set())
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        left, operator, right = dotted_text(test.left), test.ops[0], test.comparators[0]
        if isinstance(test.left, ast.NamedExpr):
            left = test.left.target.id
        is_none = isinstance(right, ast.Constant) and right.value is None
        if left is None:
            return set()
        if is_none and isinstance(operator, (ast.IsNot, ast.NotEq)):
            return with_prefixes(left) if truth else set()
        if is_none and isinstance(operator, (ast.Is, ast.Eq)):
            return set() if truth else with_prefixes(left)
        if truth and isinstance(operator, (ast.Eq, ast.Is)) and isinstance(right, ast.Constant):
            return with_prefixes(left)
        if truth and isinstance(operator, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
            return with_prefixes(left)
        return set()
    if isinstance(test, ast.Call) and truth:
        function = dotted_text(test.func)
        if function in ("isinstance", "issubclass") and test.args:
            subject = dotted_text(test.args[0])
            may_be_none = len(test.args) > 1 and "None" in ast.dump(test.args[1])   # isinstance(x, (int, type(None)))
            return with_prefixes(subject) if subject and not may_be_none else set()
        if function and "." in function:   # x.is_ready() ran, x is an object
            return with_prefixes(function.rsplit(".", 1)[0])
        return set()
    dotted = dotted_text(test)
    return with_prefixes(dotted) if dotted and truth else set()


# ---------- where a place is ----------

def starts(node):
    return (first_line(node), 0 if getattr(node, "decorator_list", None) else node.col_offset)


def ends(node):
    return (node.end_lineno, node.end_col_offset)


def block_range(block):
    """(start, end) of a block; match cases have no position of their own."""
    first, last = block[0], block[-1]
    if not hasattr(first, "lineno"):
        first = first.body[0]
    if not hasattr(last, "lineno"):
        last = last.body[-1]
    return starts(first), ends(last)


class Frame(Record):
    """A scope around the place: node (Module, def or class) and steps [(owner, field, block, index)] from its body to
    the innermost statement."""
    __slots__ = ("node", "steps")

    @property
    def statement(self):
        _owner, _field, block, index = self.steps[-1]
        return block[index]


def locate(tree, line, column):
    """[Frame] from the module to the innermost scope whose code holds the position; [] when nothing does."""
    frames, owner, field, block = [Frame(node=tree, steps=[])], tree, "body", tree.body
    place = (line, column)
    while block:
        found = None
        low, high = 0, len(block)
        if hasattr(block[0], "end_lineno"):   # statements are ordered: skip those that end before the place
            while low < high:
                middle = (low + high) // 2
                if ends(block[middle]) <= place:
                    low = middle + 1
                else:
                    high = middle
            if low < len(block) and starts(block[low]) <= place:
                found = low
        else:
            for index, case in enumerate(block):
                if ends(case.body[-1]) > place:
                    found = index
                    break
        if found is None:
            break
        statement = block[found]
        frames[-1].steps.append((owner, field, block, found))
        if isinstance(statement, SCOPE_NODES):
            if starts(statement.body[0]) <= place:
                frames.append(Frame(node=statement, steps=[]))
                owner, field, block = statement, "body", statement.body
                continue
            break
        next_block = None
        for child_field, child in child_blocks(statement):
            start, end = block_range(child)
            if child_field == "cases" and start > place >= (child[0].pattern.lineno, child[0].pattern.col_offset):
                next_block = (child_field, child)
            if start <= place < end or (child_field == "handlers" and start <= place <= end):
                next_block = (child_field, child)
        if next_block is None:
            break
        owner, (field, block) = statement, next_block
    if not frames[-1].steps:
        frames.pop()
    return frames


def contains(node, place):
    return hasattr(node, "lineno") and (node.lineno, node.col_offset) <= place < (node.end_lineno, node.end_col_offset)


def expressions_around(statement, line, column):
    """Expressions of the statement that hold the position, outermost first."""
    place, found = (line, column), []
    pending = header_expressions(statement)
    while pending:
        inner = None
        for node in pending:
            if contains(node, place):
                inner = node
                break
            if isinstance(node, (ast.withitem, ast.keyword, ast.comprehension, ast.arguments)):   # no position of its own
                if any(contains(child, place) for child in ast.walk(node) if isinstance(child, ast.expr)):
                    inner = node
                    break
        if inner is None:
            return found
        found.append(inner)
        pending = list(ast.iter_child_nodes(inner))
    return found


# ---------- a scope ----------

class Scope:
    """Bindings of one function, class body or module and the walk back from a place to those that reach it."""

    def __init__(self, node, swallowers=frozenset, decide=None):
        """swallowers(): names of the context managers of the project that end an error, asked for at the first with.
        decide(test): True or False for a test whose answer is known (the scope of one action of a view), else None."""
        self.node, self.swallowers, self.decide = node, swallowers, decide or (lambda test: None)
        self.is_function = isinstance(node, FUNCTION_NODES + (ast.Lambda,))
        self.parameters = {parameter.name: parameter for parameter in parameters_of(node)} if self.is_function else {}
        self.globals, self.nonlocals, self.poisoned = set(), set(), set()
        self.bindings = {}
        self._bound, self._exits, self._statement_bindings = {}, {}, {}
        body = node.body if isinstance(getattr(node, "body", None), list) else []
        self._collect(body)

    def _collect(self, block):
        for statement in block:
            for binding in self.bindings_of(statement):
                self.bindings.setdefault(binding.name, []).append(binding)
            if isinstance(statement, ast.Global):
                self.globals.update(statement.names)
            elif isinstance(statement, ast.Nonlocal):
                self.nonlocals.update(statement.names)
            elif isinstance(statement, FUNCTION_NODES) and self.is_function:
                for inner in ast.walk(statement):
                    if isinstance(inner, ast.Nonlocal):
                        self.poisoned.update(inner.names)
            if isinstance(statement, SCOPE_NODES):
                continue
            for field, child in child_blocks(statement):
                if field in ("handlers", "cases"):
                    for part in child:
                        self._collect(part.body)
                else:
                    self._collect(child)

    def bindings_of(self, statement):
        """Bindings of the statement, of walrus targets in it, of its except names and match patterns."""
        found = self._statement_bindings.get(id(statement))
        if found is None:
            found = statement_bindings(statement) + walrus_bindings(statement)
            for handler in getattr(statement, "handlers", ()):
                if handler.name:
                    found.append(Binding(kind="except", name=handler.name, value=handler.type, statement=handler, path=(),
                                         line=handler.lineno))
            for case in getattr(statement, "cases", ()):
                for name in pattern_names(case.pattern):
                    found.append(Binding(kind="match", name=name, value=None, statement=statement, path=None,
                                         line=statement.lineno))
            self._statement_bindings[id(statement)] = found
        return found

    def all_bindings(self, name):
        """Every binding of the name in the scope, its parameter first."""
        found = list(self.bindings.get(name, ()))
        parameter = self.parameters.get(name)
        if parameter is not None:
            found.insert(0, self.parameter_binding(parameter))
        return found

    def parameter_binding(self, parameter):
        return Binding(kind="parameter", name=parameter.name, value=parameter.default, annotation=parameter.annotation,
                       statement=self.node, path=(), parameter=parameter, line=self.node.lineno)

    def binds(self, name):
        return (name in self.bindings or name in self.parameters) and name not in self.globals and name not in self.nonlocals

    # ---- effect of statements ----
    def bound_names(self, statement):
        """Names bound anywhere in the statement, nested blocks included."""
        found = self._bound.get(id(statement))
        if found is None:
            found = {binding.name for binding in self.bindings_of(statement)}
            if not isinstance(statement, SCOPE_NODES):
                for field, child in child_blocks(statement):
                    for part in child:
                        inner = part.body if field in ("handlers", "cases") else [part]
                        for nested in inner:
                            found |= self.bound_names(nested)
            self._bound[id(statement)] = found
        return found

    def nested_bindings(self, block, name):
        """Every binding of the name in a block, however deep."""
        found = []
        for statement in block:
            if name not in self.bound_names(statement):
                continue
            found.extend(binding for binding in self.bindings_of(statement) if binding.name == name)
            if isinstance(statement, SCOPE_NODES):
                continue
            for field, child in child_blocks(statement):
                for part in child:
                    found.extend(self.nested_bindings(part.body if field in ("handlers", "cases") else [part], name))
        return found

    def leaves(self, block):
        """The code after the block does not run when the block ran: return, raise, continue, break, exit."""
        return any(self.statement_leaves(statement) for statement in block)

    def statement_leaves(self, statement):
        known = self._exits.get(id(statement))
        if known is None:
            known = self._exits[id(statement)] = self._statement_leaves(statement)
        return known

    def _statement_leaves(self, statement):
        if isinstance(statement, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
            return True
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
            return dotted_text(statement.value.func) in EXIT_CALLS
        if isinstance(statement, ast.If):
            answer = self.decide(statement.test)
            if answer is not None:
                return self.leaves(statement.body if answer else statement.orelse)
            return bool(statement.orelse) and self.leaves(statement.body) and self.leaves(statement.orelse)
        if isinstance(statement, (ast.With, ast.AsyncWith)):
            return self.leaves(statement.body) and not self.swallows(statement)
        if isinstance(statement, ast.Try) or type(statement).__name__ == "TryStar":
            if self.leaves(statement.finalbody):
                return True
            normal = self.leaves(statement.body) or self.leaves(statement.orelse)
            return normal and all(self.leaves(handler.body) for handler in statement.handlers)
        if isinstance(statement, ast.While):
            endless = isinstance(statement.test, ast.Constant) and bool(statement.test.value)
            return endless and not any(isinstance(node, ast.Break) for node in own_nodes(statement))
        if type(statement).__name__ == "Match":
            return self._covers_all(statement) and all(self.leaves(case.body) for case in statement.cases)
        return False

    def swallows(self, statement):
        """The with statement may end an error of its body: contextlib.suppress() and what the project writes like it."""
        for item in statement.items:
            called = item.context_expr.func if isinstance(item.context_expr, ast.Call) else item.context_expr
            name = (dotted_text(called) or "").rsplit(".", 1)[-1]
            if name in SWALLOWS or name in self.swallowers():
                return True
        return False

    @staticmethod
    def _covers_all(statement):
        """The last case of a match is `case _:` or a bare name."""
        last = statement.cases[-1]
        return last.guard is None and getattr(last.pattern, "pattern", 0) is None

    def after_block(self, block, name, not_none=False):
        """(bindings, definite, guards) after the block has run to its end: [(Binding, not_none)]."""
        found = []
        for statement in reversed(block):
            bindings, definite, guards = self.after_statement(statement, name)
            found.extend((binding, flag or not_none) for binding, flag in bindings)
            if definite:
                return found, True, not_none
            not_none = not_none or guards
        return found, False, not_none

    def after_statement(self, statement, name):
        """(bindings that reach the end of the statement, no older binding reaches it, an older one is not None)."""
        if isinstance(statement, ast.Assert):
            return [], False, name in not_none_when(statement.test, True)
        if name not in self.bound_names(statement):
            if isinstance(statement, ast.If):
                return [], False, self._guards(statement, name)
            return [], False, False
        own = [binding for binding in self.bindings_of(statement) if binding.name == name]
        if isinstance(statement, SCOPE_NODES) or not child_blocks(statement):
            return [(binding, False) for binding in own], True, False
        kind = type(statement).__name__
        if kind == "If":
            return self._after_if(statement, name, own)
        if kind in ("With", "AsyncWith"):
            found, definite, not_none = self.after_block(statement.body, name)
            if self.swallows(statement):   # any part of the body may have been the last one that ran
                found = [(binding, False) for binding in self.nested_bindings(statement.body, name) + own]
                return found, False, False
            if not definite and own:
                return found + [(binding, not_none) for binding in own], True, False
            return found, definite, not_none
        if kind in ("Try", "TryStar"):
            return self._after_try(statement, name)
        if kind == "Match":
            found, definite = [(binding, False) for binding in own], self._covers_all(statement)
            for case in statement.cases:
                if self.leaves(case.body):
                    continue
                bindings, case_definite, _guard = self.after_block(case.body, name)
                found.extend(bindings)
                definite = definite and case_definite
            return found, definite, False
        # loops: the body may not run; any binding in it may be the last one (break, continue)
        inner = self.nested_bindings(statement.body, name) + own
        found = [(binding, False) for binding in inner]
        orelse, definite, _guard = self.after_block(statement.orelse, name) if statement.orelse else ([], False, False)
        return found + orelse, definite and not any(isinstance(node, ast.Break) for node in own_nodes(statement)), False

    def _guards(self, statement, name):
        """if x is None: return - after it an older binding of x is not None."""
        if self.leaves(statement.body) and name in not_none_when(statement.test, False):
            return True
        return bool(statement.orelse) and self.leaves(statement.orelse) and name in not_none_when(statement.test, True)

    def _after_if(self, statement, name, own):
        found, open_ways, guards = [], 0, []
        answer = self.decide(statement.test)
        if answer is not None and not own:
            return self.after_block(statement.body if answer else statement.orelse, name)
        for block, truth in ((statement.body, True), (statement.orelse, False)):
            if block and self.leaves(block):
                continue
            not_none = name in not_none_when(statement.test, truth)
            bindings, definite, passed = self.after_block(block, name) if block else ([], False, False)
            found.extend(bindings)
            if not definite:
                open_ways += 1
                guards.append(not_none or passed)
        if own and open_ways:   # a walrus in the test
            found.extend((binding, all(guards)) for binding in own)
            open_ways = 0
        return found, open_ways == 0, bool(guards) and all(guards)

    def _after_try(self, statement, name):
        found, definite, _guard = self.after_block(statement.finalbody, name) if statement.finalbody else ([], False, False)
        if definite:
            return found, True, False
        all_definite = True
        if not (self.leaves(statement.body) or self.leaves(statement.orelse)):
            bindings, all_definite, _guard = self.after_block(list(statement.body) + list(statement.orelse), name)
            found.extend(bindings)
        body_bindings = [(binding, False) for binding in self.nested_bindings(statement.body, name)]
        for handler in statement.handlers:
            if self.leaves(handler.body):
                continue
            bindings, handler_definite, _guard = self.after_block(handler.body, name)
            found.extend(bindings)
            if not handler_definite:
                all_definite = False
                found.extend(body_bindings)
        return found, all_definite, False

    # ---- reaching a place ----
    def reaching(self, name, steps, around=()):
        """[(Binding, not None there)] of the bindings that may hold at the place given by the steps of its Frame;
        around: expressions_around() of its statement. The parameter is one of them when nothing overwrites it."""
        found = []
        not_none = name in self.held_in_expression(around)
        _owner, _field, last_block, last_index = steps[-1]
        if any(isinstance(node, (ast.BoolOp, ast.IfExp)) for node in around):   # x := f() earlier in the same expression
            for binding in walrus_bindings(last_block[last_index]) if hasattr(last_block[last_index], "lineno") else ():
                if binding.name == name:
                    return [(binding, not_none)]
        for owner, field, block, index in reversed(steps):
            if field in ("handlers", "cases"):
                before, definite = self._before_part(owner, field, block[index], name)
                found.extend((binding, not_none or flag) for binding, flag in before)
                if definite:
                    return found
                continue
            bindings, definite, guards = self.after_block(block[:index], name)
            found.extend((binding, flag or not_none) for binding, flag in bindings)
            if definite:
                return found
            not_none = not_none or guards
            before, definite, guards = self._enter(owner, field, name)
            found.extend((binding, flag or not_none) for binding, flag in before)
            if definite:
                return found
            not_none = not_none or guards
        parameter = self.parameters.get(name)
        if parameter is not None:
            found.append((self.parameter_binding(parameter), not_none))
        return found

    def _before_part(self, owner, field, part, name):
        if field == "handlers":
            if part.name == name:
                return [(binding, False) for binding in self.bindings_of(owner) if binding.statement is part], True
            return [(binding, False) for binding in self.nested_bindings(owner.body, name)], False
        if name in pattern_names(part.pattern):
            return [(binding, False) for binding in self.bindings_of(owner) if binding.name == name], True
        return [], False

    def _enter(self, owner, field, name):
        """(bindings, definite, not None) of going into a block of the statement from above."""
        kind = type(owner).__name__
        own = [binding for binding in self.bindings_of(owner) if binding.name == name] if isinstance(owner, ast.stmt) else []
        if kind in ("For", "AsyncFor", "While"):
            again = [(binding, False) for binding in self.nested_bindings(owner.body, name)]
            targets = [(binding, False) for binding in own]
            if field == "body":
                guards = kind == "While" and name in not_none_when(owner.test, True)
                if targets:
                    return targets, True, False
                return [(binding, guards) for binding, _flag in again], False, guards
            return again + targets, False, False
        if kind == "If":
            guards = name in not_none_when(owner.test, field == "body")
            return [(binding, guards) for binding in own], bool(own), guards
        if kind in ("With", "AsyncWith"):
            return [(binding, False) for binding in own], bool(own), False
        if kind in ("Try", "TryStar"):
            if field == "orelse":
                return self.after_block(owner.body, name)
            if field == "finalbody":
                nested = self.nested_bindings(list(owner.body) + list(owner.orelse), name)
                for handler in owner.handlers:
                    nested += self.nested_bindings(handler.body, name)
                return [(binding, False) for binding in nested], False, False
        return [], False, False

    @staticmethod
    def held_in_expression(around):
        """Names not None at a place inside `x and x.y`, `a if x else b`, a comprehension with `if x`."""
        held = set()
        for outer, inner in zip(around, list(around)[1:]):
            if isinstance(outer, ast.BoolOp):
                truth = isinstance(outer.op, ast.And)
                for value in outer.values:
                    if value is inner:
                        break
                    held |= not_none_when(value, truth)
            elif isinstance(outer, ast.IfExp) and inner is not outer.test:
                held |= not_none_when(outer.test, inner is outer.body)
            elif isinstance(outer, COMPREHENSION_NODES) and not isinstance(inner, ast.comprehension):
                for generator in outer.generators:
                    for test in generator.ifs:
                        held |= not_none_when(test, True)
            elif isinstance(outer, ast.comprehension):
                for test in outer.ifs:
                    if test is inner:
                        break
                    if inner is not outer.iter:
                        held |= not_none_when(test, True)
        return held

    def dotted_not_none(self, dotted, steps, around=()):
        """x.y is known not to be None at the place: a test above it says so and nothing assigned x or x.y since."""
        if dotted in self.held_in_expression(around):
            return True
        root = dotted.split(".")[0]
        prefixes = with_prefixes(dotted)
        for owner, field, block, index in reversed(steps):
            if field not in ("handlers", "cases"):
                for statement in reversed(block[:index]):
                    if isinstance(statement, ast.Assert) and dotted in not_none_when(statement.test, True):
                        return True
                    if isinstance(statement, ast.If) and self._guards(statement, dotted):
                        return True
                    if root in self.bound_names(statement) or self._assigns(statement, prefixes):
                        return False
            if isinstance(owner, (ast.If, ast.While)) and field in ("body", "orelse"):
                if dotted in not_none_when(owner.test, field == "body"):
                    return True
            if isinstance(owner, (ast.For, ast.AsyncFor, ast.While)) and (root in self.bound_names(owner) or self._assigns(owner, prefixes)):
                return False   # a round of the loop before this one may have changed it
        return False

    @staticmethod
    def _assigns(statement, prefixes):
        for node in ast.walk(statement):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and dotted_text(node) in prefixes:
                return True
        return False


def is_reached(scope, steps):
    """The place may run in this scope: no branch above it is decided the other way, nothing before it leaves for sure."""
    for owner, field, block, index in steps:
        if isinstance(owner, ast.If) and scope.decide(owner.test) is not None and scope.decide(owner.test) != (field == "body"):
            return False
        if field not in ("handlers", "cases") and scope.leaves(block[:index]):
            return False
    return True


def comprehension_binding(around, name):
    """Binding of a comprehension target visible at the place, innermost first; None when no comprehension binds it."""
    for position in range(len(around) - 1, -1, -1):
        node = around[position]
        if not isinstance(node, COMPREHENSION_NODES):
            continue
        inner = around[position + 1] if position + 1 < len(around) else None
        visible = node.generators
        if isinstance(inner, ast.comprehension):
            index = next(number for number, generator in enumerate(node.generators) if generator is inner)
            deeper = around[position + 2] if position + 2 < len(around) else None
            visible = node.generators[:index] if deeper is inner.iter else node.generators[:index + 1]
        for generator in reversed(visible):
            for bound, path in unpack_paths(generator.target):
                if bound == name:
                    return Binding(kind="for", name=name, value=generator.iter, statement=None, path=path,
                                   line=node.lineno, is_async=bool(generator.is_async))
    return None


def lambda_parameter(around, name):
    """The name is a parameter of a lambda around the place."""
    return any(isinstance(node, ast.Lambda) and any(parameter.name == name for parameter in parameters_of(node))
               for node in around)
