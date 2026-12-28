"""Goes through a function on every way at once and notes what each condition may answer.

    trace = Ways(project, body, Known()).go()
    trace.answers[test]      {True}: the condition holds whenever it is asked; {True, False}: it depends
    trace.at_calls[call]     [Known]: what is known when the call runs (only for the calls that were asked for)
    trace.returns, trace.end    what is known at each return, and whenever the function comes back

What is known (Known) is a table {text of an expression: Possible}. The texts are written with the names the values came from: after
`user = request.user` the condition user.is_staff stands under request.user.is_staff, so one question has one text however it is written.
An assignment, a call or an await takes away what it may change. What functions of the project give and change is asked of `project`
(rules/decided.py); a function too large to follow raises TooManySteps."""
import ast
import copy
import functools
import re

from raccode.flow.api import FUNCTIONS, dotted
from raccode.flow.possible import (
    ANYTHING, IMPOSSIBLE, NOTHING_BUT_NONE, NOT_NONE, Possible, both, constant, either, made_of, number_from,
)

MOST_STEPS = 5_000          # statements and expressions of one reading; a loop is read until nothing changes
ROUNDS_OF_A_LOOP = 6
LONGEST_TEXT = 300
# Functions that change nothing of what they are given
SAFE_FUNCTIONS = frozenset(
    "len isinstance issubclass str int float bool repr print sorted min max sum any all abs round type hasattr id format enumerate range zip map filter tuple list dict "
    "set frozenset iter hash callable Response JsonResponse HttpResponse redirect render get_object_or_404 reverse _ gettext gettext_lazy Decimal timedelta datetime date "
    "Path cast super vars ord chr Q F Count Sum getattr reversed Exception ValueError TypeError KeyError RuntimeError HTTPException PermissionDenied ValidationError "
    "Http404 NotFound NotImplementedError".split())
READING_METHODS = frozenset(
    "get exists has_perm has_perms count filter exclude all values values_list first last order_by startswith endswith keys items strip lower upper split join format copy "
    "isoformat replace encode decode debug info warning error exception critical log warn index find title rstrip lstrip splitlines total_seconds strftime group groups match "
    "search fullmatch findall sub is_file is_dir as_posix get_full_name getlist select_related prefetch_related distinct annotate only defer is_absolute hexdigest "
    "digest now today utcnow timestamp model_dump dict json getvalue intersection union difference issubset".split())
# Calls whose answer may be remembered: asked again with nothing changed in between, they answer the same
REPEATED_CALLS = frozenset("get exists has_perm has_perms count startswith endswith lower upper strip isinstance len bool int str hasattr issubclass callable is_file is_dir "
                           "getattr filter".split())
SECOND_READING_CALLS = {"get", "exists", "has_perm", "has_perms", "count", "isinstance", "len", "startswith", "endswith"}
CONTAINER_CHANGES = frozenset("add remove set clear append extend insert pop popitem setdefault update discard sort reverse appendleft popleft".split())
ANY_ATTRIBUTE = "*"           # among the changed attributes: setattr(row, name, value), row.refresh_from_db()
WHOLE_OBJECT_CHANGES = {"refresh_from_db", "save", "delete", "update", "login", "logout", "refresh", "setattr", "__setattr__"}
LOCKED_CONTEXT = re.compile(r"lock|mutex|semaphore|atomic|condition", re.IGNORECASE)
RAISING_CONTEXT = re.compile(r"(self\.)?_?\w*lock\w*$|open\(|transaction\.atomic|atomic\(|patch|tempfile\.|requests\.|httpx\.|zipfile\.|io\.")   # __exit__ lets an exception through
CONTAINERS = {"list", "dict", "set"}
MAKERS = {"list", "dict", "set", "sorted", "tuple", "defaultdict", "deque", "OrderedDict"}
WAITING = {"sleep", "wait", "acquire", "result", "recv", "select", "poll"}      # others work meanwhile
PLAIN_TYPES = {"int", "str", "float", "list", "dict", "tuple", "set", "bytes", "bool"}
SIGNS = {ast.Eq: "==", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.In: "in", ast.Is: "is"}
OPPOSITE = {ast.NotEq: ast.Eq, ast.IsNot: ast.Is, ast.NotIn: ast.In}
ORDERING = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)


class TooManySteps(Exception):
    """The function is too large to follow."""


class Body:
    """A function of the project, or the body of a module (name "<module>"): module (flow.api.Module), node, owner (its class or None)."""

    def __init__(self, module, node):
        self.module, self.node = module, node
        self.is_function = isinstance(node, FUNCTIONS)
        self.name = node.name if self.is_function else "<module>"
        self.line = node.lineno if self.is_function else 1
        self.mark = (module.path, self.line, node.col_offset if self.is_function else 0)
        self.owner = module.class_of(node) if self.is_function else None
        arguments = node.args if self.is_function else None
        self.parameters = [one.arg for one in arguments.posonlyargs + arguments.args] if arguments else []
        self.keyword_only = [one.arg for one in arguments.kwonlyargs] if arguments else []
        self.defaults = dict(zip(reversed(self.parameters), reversed(arguments.defaults))) if arguments else {}
        self.defaults.update({one.arg: value for one, value in zip(arguments.kwonlyargs, arguments.kw_defaults) if value is not None} if arguments else {})
        self.decorators = [end_of(one.func if isinstance(one, ast.Call) else one) for one in getattr(node, "decorator_list", ())]

    @property
    def is_method(self):
        return self.owner is not None and "staticmethod" not in self.decorators

    @functools.cached_property
    def stored(self):
        """Names the function gives a value itself."""
        found = {node.id for node in self.module.nodes_below(self.node, ast.Name) if isinstance(node.ctx, (ast.Store, ast.Del))} if self.is_function else set()
        return found | {node.name for node in self.module.nodes_below(self.node, *FUNCTIONS, ast.ClassDef) if node is not self.node} if self.is_function else found

    @functools.cached_property
    def names(self):
        """Its parameters and the names it gives a value."""
        return self.stored | set(self.parameters) | set(self.keyword_only) if self.is_function else set()

    @functools.cached_property
    def given_to(self):
        """{name: [the expressions it gets a value from]}: assignments, loops, with."""
        found = {}
        for node in self.module.scope_nodes(self.node, ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr, ast.For, ast.AsyncFor, ast.withitem):
            source = getattr(node, "value", None) or getattr(node, "iter", None) or getattr(node, "context_expr", None)
            for target in getattr(node, "targets", None) or [getattr(node, "target", None) or getattr(node, "optional_vars", None)]:
                for part in ast.walk(target) if target is not None and source is not None else ():
                    if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store):
                        found.setdefault(part.id, []).append(source)
        return found

    @functools.cached_property
    def handed_on(self):
        """Names and attributes whose object gets another holder here: what is in a list may change without its name."""
        found = set()
        for node in self.module.nodes_below(self.node, ast.Name, ast.Attribute):
            if isinstance(node.ctx, ast.Load) and end_of(node) not in found and (self._gets_a_holder(node) or isinstance(node, ast.Name) and self._is_in_a_function_below(node)):
                found.add(end_of(node))
        return found

    @functools.cached_property
    def private(self):
        """Names of lists, sets and dicts made here and given to nobody: only a line that names them changes them."""
        kinds = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.SetComp, ast.DictComp, ast.Constant)
        made = {name for name, sources in self.given_to.items() if all(isinstance(one, kinds) or isinstance(one, ast.Call) and isinstance(one.func, ast.Name) and one.func.id in MAKERS for one in sources)}
        passed = {part.id for call in self.module.nodes_below(self.node, ast.Call) if isinstance(call.func, ast.Attribute) and call.func.attr not in READING_METHODS or end_of(call.func) not in SAFE_FUNCTIONS | READING_METHODS
                  for one in list(call.args) + [word.value for word in call.keywords] for part in ast.walk(one) if isinstance(part, ast.Name)}
        return made - passed - self.handed_on - set(self.parameters) - set(self.keyword_only)

    def _gets_a_holder(self, node):
        above, child = self.module.parent.get(id(node)), node
        while isinstance(above, (ast.IfExp, ast.BoolOp, ast.Starred)) and child is not getattr(above, "test", None):
            above, child = self.module.parent.get(id(above)), above
        if isinstance(above, ast.Attribute):                 # add = found.append
            call = self.module.parent.get(id(above))
            return above.attr in CONTAINER_CHANGES and not (isinstance(call, ast.Call) and call.func is above)
        if isinstance(above, ast.keyword):
            above = self.module.parent.get(id(above))
        if isinstance(above, ast.Call):                      # Sink(found) keeps it
            return above.func is not child and end_of(above.func)[:1].isupper() and end_of(above.func) not in SAFE_FUNCTIONS
        return isinstance(above, (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.Dict, ast.List, ast.Tuple, ast.Set, ast.Yield, ast.withitem))

    def _is_in_a_function_below(self, node):
        around = self.module.parent.get(id(node))
        while around is not None and around is not self.node:
            if isinstance(around, FUNCTIONS + (ast.Lambda,)):
                return self.is_function
            around = self.module.parent.get(id(around))
        return False

    @functools.cached_property
    def shared(self):
        return {name for node in self.module.nodes_below(self.node, ast.Global, ast.Nonlocal) for name in node.names} if self.is_function else set()

    @functools.cached_property
    def captured(self):
        """Names of the functions around it."""
        found, outer = set(), self.module.outer.get(id(self.node)) if self.is_function else None
        while outer is not None:
            if isinstance(outer, FUNCTIONS):
                around = Body(self.module, outer)
                found |= set(around.parameters) | set(around.keyword_only) | around.stored
            outer = self.module.outer.get(id(outer))
        return found

    def is_generator(self):
        return bool(self.module.scope_nodes(self.node, ast.Yield, ast.YieldFrom))


class Known:
    """values: {text: Possible}; stands: {local name: the text it stands for}."""
    __slots__ = ("values", "stands")

    def __init__(self, values=None, stands=None):
        self.values, self.stands = values or {}, stands or {}

    def copy(self):
        return Known(dict(self.values), dict(self.stands))

    def __eq__(self, other):
        return self.values == other.values and self.stands == other.stands

    __hash__ = None


def on_either_way(one, other):
    """What is known where two ways meet; None is a way that is never taken."""
    if one is None or other is None:
        return one or other
    values = {}
    stands = {name: text for name, text in one.stands.items() if other.stands.get(name) == text}
    for name in sorted((set(one.stands) | set(other.stands)) - set(stands)):
        first, second = one.values.get(one.stands.get(name, name)), other.values.get(other.stands.get(name, name))
        if first is not None and second is not None:
            values[name] = either(first, second)
    for text, value in one.values.items():
        if text in other.values and text not in values:
            found = either(value, other.values[text])
            if found != ANYTHING:
                values[text] = found
    return Known(values, stands)


def with_any_content(value):
    """The same container, empty or not."""
    return Possible(value.none, True, True, value.types) if value.constants is None and (value.true or value.false) else value


def still_known(old, new):
    """What still changes after some rounds of a loop is unknown."""
    return Known({text: value for text, value in new.values.items() if old.values.get(text) == value}, {name: text for name, text in new.stands.items() if old.stands.get(name) == text})


class Trace:
    def __init__(self):
        self.answers, self.at_calls, self.returns, self.end, self.is_unfinished = {}, {}, [], None, False


@functools.lru_cache(100_000)
def parts_of(text):
    """(names it starts from, attributes, containers it looks into, whether it calls something whose answer can change) of a text."""
    try:
        tree = ast.parse(text, mode="eval").body
    except (SyntaxError, RecursionError, ValueError):
        return frozenset(), frozenset(), frozenset(), True
    roots, attributes, containers, calls = set(), set(), set(), False
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            roots.add(node.id)
        elif isinstance(node, ast.Attribute):
            attributes.add(node.attr)
        elif isinstance(node, ast.Subscript):
            containers.add(end_of(node.value))
        elif isinstance(node, ast.Compare) and isinstance(node.ops[0], ast.In):
            containers.add(end_of(node.comparators[0]))
        elif isinstance(node, ast.Call):
            method, name = isinstance(node.func, ast.Attribute), end_of(node.func)
            calls = calls or not (method and name == "get" and len(node.args) in (1, 2) and not node.keywords or not method and name in (
                "len", "isinstance", "callable", "bool", "str", "int"))
            if method:
                containers.add(end_of(node.func.value))
            elif name == "len" and node.args:
                containers.add(end_of(node.args[0]))
    return frozenset(roots), frozenset(attributes), frozenset(containers), calls


def end_of(node):
    """total of order.lines[0].total() - the last name of a place."""
    while isinstance(node, (ast.Subscript, ast.Call)):
        node = node.value if isinstance(node, ast.Subscript) else node.func
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else "?"


def name_of_function(call, own=()):
    """The last name of the function; "?" for a value: getattr(self, name)(), a parameter called like a builtin."""
    if isinstance(call.func, (ast.Call, ast.Subscript)) or isinstance(call.func, ast.Name) and call.func.id in own:
        return "?"
    return end_of(call.func)


@functools.lru_cache(100_000)
def end_of_text(text):
    """errors of self.errors; "" for a question or a call."""
    found = re.fullmatch(r"(?:.*[\w\])]\.)?(\w+)", text)
    return found.group(1) if found else ""


def start_of(node):
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call, ast.Starred)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else ""


def as_read(target):
    target = copy.copy(target)
    target.ctx = ast.Load()
    return target


class Ways:
    """One reading of one function. at_entry: what is known when it starts; watched: calls whose Known is kept."""

    def __init__(self, project, body, at_entry, watched=()):
        self.project, self.body, self.module, self.at_entry = project, body, body.module, at_entry
        self.watched, self.calls_watched = {id(call) for call in watched}, watched
        self.trace, self.steps, self.frames = Trace(), 0, []
        self.own = body.names
        self.shared = body.shared

    # ---- statements: each gives what is known after it, None when it is never left at its end

    def go(self):
        after = self.block(self._to_the_last_watched(self.body.node.body), self.at_entry.copy())
        if after is not None:
            self.trace.returns.append((None, after))
            self.trace.end = on_either_way(self.trace.end, after)
        return self.trace

    def _to_the_last_watched(self, statements):
        """What comes after the calls that were asked for says nothing about them."""
        if not self.watched:
            return statements
        last = max((index for index, one in enumerate(statements) if any(id(part) in self.watched for part in self.module.nodes_below(one, ast.Call))), default=len(statements) - 1)
        return statements[:last + 1]

    def block(self, statements, known):
        for one in statements:
            if known is None:
                return None
            known = self.statement(one, known)
        return known

    def may_raise(self, known):
        """An exception may leave from here: the handlers around see this."""
        for kind, seen, _more in reversed(self.frames):
            if kind == "try":
                seen.append(known.copy())
                return

    def count(self):
        self.steps += 1
        if self.steps > MOST_STEPS:
            raise TooManySteps

    def statement(self, node, known):
        self.count()
        do = getattr(self, "do_" + type(node).__name__, None)
        if do is None:
            for part in ast.iter_child_nodes(node):
                if isinstance(part, ast.expr):
                    self.value(part, known)
            return known
        guarded = any(frame[0] == "try" for frame in self.frames)
        if guarded:
            self.may_raise(known)
        after = do(node, known)
        if guarded and after is not None:
            self.may_raise(after)
        return after

    def do_Expr(self, node, known):
        return None if self.value(node.value, known).is_impossible() else known

    def do_Pass(self, _node, known):
        return known

    do_Global = do_Nonlocal = do_Pass

    def do_Import(self, node, known):
        for alias in node.names:
            self.forget_name((alias.asname or alias.name).split(".")[0], known)
        return known

    do_ImportFrom = do_Import

    def do_FunctionDef(self, node, known):
        for one in node.decorator_list:
            self.value(one, known)
        self.forget_name(node.name, known)
        known.values[node.name] = made_of("function")
        return known

    do_AsyncFunctionDef = do_FunctionDef

    def do_ClassDef(self, node, known):
        self.forget_name(node.name, known)
        known.values[node.name] = made_of("type")
        for statement in node.body if not self.body.is_function else ():
            if not isinstance(statement, FUNCTIONS + (ast.ClassDef,)):
                for part in ast.iter_child_nodes(statement):
                    if isinstance(part, ast.expr) and not isinstance(getattr(part, "ctx", None), ast.Store):
                        self.value(part, known.copy())
        return known

    def do_Return(self, node, known):
        if node.value is None or not self.value(node.value, known).is_impossible():
            after = self.through_finally(known)[0]
            self.trace.returns.append((node.value, known.copy()))
            self.trace.end = on_either_way(self.trace.end, after)

    def do_Raise(self, node, known):
        if node.exc is not None:
            self.value(node.exc, known)
        self.may_raise(known)

    def do_Assert(self, node, known):
        return self.ask(node.test, known, quiet=True)[0]

    def do_Delete(self, node, known):
        for target in node.targets:
            self.store(target, None, None, known)
        return known

    def do_Assign(self, node, known):
        value = self.value(node.value, known)
        if value.is_impossible():
            return None
        for target in node.targets:
            self.store(target, value, node.value, known)
        return known

    def do_AnnAssign(self, node, known):
        if node.value is None:
            return known
        value = self.value(node.value, known)
        if value.is_impossible():
            return None
        self.store(node.target, value, node.value, known)
        return known

    def do_AugAssign(self, node, known):
        first, second = self.value(as_read(node.target), known), self.value(node.value, known)
        self.store(node.target, self.combined(node.op, first, second), None, known)
        return known

    def do_If(self, node, known):
        yes, no = self.ask(node.test, known)
        return on_either_way(self.block(node.body, yes) if yes is not None else None, self.block(node.orelse, no) if no is not None else None)

    def loop(self, known, once, otherwise):
        """once(known) -> (what is known after the body, what is known when the loop ends by its condition)."""
        for turn in range(1, ROUNDS_OF_A_LOOP + 1):
            frame = ("loop", [], [])
            self.frames.append(frame)
            try:
                after, left = once(known.copy())
            finally:
                self.frames.pop()
            for one in frame[2]:
                after = on_either_way(after, one)
            head = on_either_way(known, after) if after is not None else known
            if turn >= 3:
                head = still_known(known, head)
            is_settled, known = head == known, head
            if is_settled:
                break
        else:
            self.trace.is_unfinished = True
        result = self.block(otherwise, left) if left is not None and otherwise else left
        for one in frame[1]:
            result = on_either_way(result, one)
        return result

    def do_While(self, node, known):
        def once(head):
            yes, no = self.ask(node.test, head)
            return self.block(node.body, yes) if yes is not None else None, no
        return self.loop(known, once, node.orelse)

    def do_For(self, node, known):
        rows = self.value(node.iter, known)
        if rows.is_impossible():
            return None
        item = self.item_of(node.iter, rows)
        if self.project.runs_when_read(self.body, node.iter):
            self.others_run(known)
            self.lose_contents(known)

        def once(head):
            left = head.copy()
            self.store(node.target, item, None, head)
            return self.block(node.body, head), left
        return self.loop(known, once, node.orelse)

    def do_AsyncFor(self, node, known):
        self.others_run(known)
        return self.do_For(node, known)

    def leave_loop(self, known, place):
        known, frame = self.through_finally(known, "loop")
        if known is not None and frame is not None:
            frame[place].append(known)

    def through_finally(self, known, kind=None):
        """(what is known after every finally on the way out, the frame of this kind that stops the way)."""
        frames = self.frames
        try:
            for index in range(len(frames) - 1, -1, -1):
                if frames[index][0] == kind:
                    return known, frames[index]
                if frames[index][0] in ("try", "finally") and frames[index][2]:
                    self.frames = frames[:index]
                    known = self.block(frames[index][2], known.copy())
                    if known is None:
                        return None, None
            return known, None
        finally:
            self.frames = frames

    def do_Break(self, _node, known):
        self.leave_loop(known, 1)

    def do_Continue(self, _node, known):
        self.leave_loop(known, 2)

    def do_With(self, node, known):
        may_swallow = False
        for item in node.items:
            value, text = self.value(item.context_expr, known), ast.unparse(item.context_expr)
            if LOCKED_CONTEXT.search(text):
                self.others_run(known)
            may_swallow = may_swallow or not RAISING_CONTEXT.match(text) or self.project.has_a_lock_of_its_own()
            if may_swallow:                                  # __enter__ and __exit__ may do anything
                self.others_run(known)
            if item.optional_vars is not None:
                self.store(item.optional_vars, value if text.startswith("open(") else ANYTHING, None, known)
        if not may_swallow:
            return self.block(node.body, known)
        frame = ("try", [known.copy()], [])
        self.frames.append(frame)
        try:
            after = self.block(node.body, known)
        finally:
            self.frames.pop()
        for one in frame[1]:
            self.may_raise(one)
            after = on_either_way(after, one)
        if after is not None:
            self.others_run(after)
        return after

    def do_AsyncWith(self, node, known):
        self.others_run(known)
        return self.do_With(node, known)

    def do_Try(self, node, known):
        frame = ("try", [known.copy()], node.finalbody)
        self.frames.append(frame)
        try:
            after = self.block(node.body, known)
        finally:
            self.frames.pop()
        raised = None
        for one in frame[1]:
            raised = on_either_way(raised, one)
        self.frames.append(("finally", [], node.finalbody))
        try:
            after = self._handled(node, after, raised)
        finally:
            self.frames.pop()
        if not any(handler.type is None or dotted(handler.type) in ("Exception", "BaseException") for handler in node.handlers):
            self.may_raise(raised)
        if not node.finalbody:
            return after
        end = self.block(node.finalbody, on_either_way(raised, after).copy())      # every way through finally, for its conditions
        return None if after is None or end is None else self.block(node.finalbody, after)

    do_TryStar = do_Try

    def _handled(self, node, after, raised):
        """What is known after else and after the handlers."""
        if after is not None and node.orelse:
            after = self.block(node.orelse, after)
        for handler in node.handlers:
            caught = raised.copy()
            if handler.type is not None:
                self.value(handler.type, caught)
            if handler.name:
                self.forget_name(handler.name, caught)
                caught.values[handler.name] = made_of("exception")
            after = on_either_way(after, self.block(handler.body, caught))
        return after

    def do_Match(self, node, known):
        self.value(node.subject, known)
        after, is_open = None, True
        for case in node.cases:
            here = known.copy()
            for part in ast.walk(case.pattern):
                for name in (getattr(part, "name", None), getattr(part, "rest", None)):
                    if isinstance(name, str):
                        self.forget_name(name, here)
            if case.guard is not None:
                here = self.ask(case.guard, here)[0]
                if here is None:
                    continue
            elif isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None:
                is_open = False
            after = on_either_way(after, self.block(case.body, here))
        return on_either_way(after, known) if is_open else after

    # ---- the text of an expression, and what takes a fact away

    def text_of(self, node, known):
        """The expression with every name replaced by what it stands for; None when a second reading may give another value."""
        try:
            text = self._text(node, known)
        except LookupError:
            return None
        return text if len(text) < LONGEST_TEXT else None

    def _text(self, node, known):
        if isinstance(node, ast.Name):
            if node.id in self.shared:
                raise LookupError
            text = known.stands.get(node.id)
            if text is not None:
                return "({})".format(text) if " " in text else text
            value = known.values.get(node.id)
            is_one = value is not None and value.constants is not None and len(value.constants) == 1 and not value.none
            return repr(next(iter(value.constants))) if is_one else node.id
        if isinstance(node, ast.Constant):
            return repr(node.value)
        if isinstance(node, ast.Attribute):
            return "{}.{}".format(self._text(node.value, known), node.attr)
        if isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Slice):
            return "{}[{}]".format(self._text(node.value, known), self._text(node.slice, known))
        if isinstance(node, ast.Call) and end_of(node.func) == "get" and not node.args and not node.keywords:
            raise LookupError                                # queue.get(): another one each time
        if isinstance(node, ast.Call) and end_of(node.func) in REPEATED_CALLS and isinstance(node.func, (ast.Name, ast.Attribute)) and len(node.args) + len(node.keywords) <= 4 and all(
                word.arg for word in node.keywords):
            given = [self._text(one, known) for one in node.args] + ["{}={}".format(word.arg, self._text(word.value, known)) for word in node.keywords]
            return "{}({})".format(self._text(node.func, known), ", ".join(given))
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in SIGNS:
            return "{} {} {}".format(self._text(node.left, known), SIGNS[type(node.ops[0])], self._text(node.comparators[0], known))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return "-" + self._text(node.operand, known)
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and len(node.elts) < 9:
            return "({},)".format(", ".join(self._text(one, known) for one in node.elts))
        raise LookupError

    @staticmethod
    def drop(known, is_gone):
        """Take away the texts for which is_gone(text); a name that stood for one keeps its own value."""
        for name, text in list(known.stands.items()):
            if is_gone(text):
                value = known.values.get(text)
                del known.stands[name]
                if value is not None:
                    known.values[name] = value
        for text in [text for text in known.values if is_gone(text)]:
            del known.values[text]

    def forget_name(self, name, known):
        known.stands.pop(name, None)
        known.values.pop(name, None)
        self.drop(known, lambda text: name in parts_of(text)[0])

    def kept_content(self, text, value):
        """What is known of a value that others hold too: a list may be filled by them."""
        if value.types is None or not value.types & CONTAINERS or value.true and value.false:
            return value
        return with_any_content(value) if (parts_of(text)[1] and end_of_text(text) or text) in self.body.handed_on else value

    @staticmethod
    def refill(known, names):
        """The containers with these names may have more or less in them now."""
        for text, value in known.values.items():
            if end_of_text(text) in names and value.types is None or end_of_text(text) in names and value.types & CONTAINERS:
                known.values[text] = with_any_content(value)

    def others_run(self, known):
        """Another thread, task or transaction had its turn: only plain local names keep their value."""
        self.drop(known, lambda text: any(parts_of(text)[1:]) and not text.startswith("request.user."))

    def store(self, target, value, source, known):
        """target = source; value None: del target; source None: the expression is not known."""
        if isinstance(target, ast.Starred):
            self.store(target.value, ANYTHING, None, known)
        elif isinstance(target, (ast.Tuple, ast.List)):
            is_pairwise = isinstance(source, (ast.Tuple, ast.List)) and len(source.elts) == len(target.elts) and not any(isinstance(one, ast.Starred) for one in target.elts + source.elts)
            values = [self.value(one, known) for one in source.elts] if is_pairwise else [ANYTHING] * len(target.elts)
            for one, part in zip(target.elts, values):
                self.store(one, part, None, known)
        elif isinstance(target, ast.Name):
            self._store_name(target.id, value, source, known)
        elif isinstance(target, ast.Attribute):
            self.value(target.value, known)
            text = self.text_of(as_read(target), known)
            self.drop(known, lambda one: self.project.reads_one_of(parts_of(one)[1], {target.attr}))
            if text is not None and value is not None and value != ANYTHING:
                known.values[text] = self.kept_content(text, value)
        elif isinstance(target, ast.Subscript):
            self._store_item(target, value, known)

    def _store_name(self, name, value, source, known):
        text = self.text_of(source, known) if source is not None and value is not None and self.is_a_place(source) else None
        more = {}
        if source is not None and text is None:
            call = source.value if isinstance(source, ast.Await) else source
            more = self.project.holds_of_result(self, call) if isinstance(call, ast.Call) else {}
        self.forget_name(name, known)
        if value is None or name in self.shared:
            return
        if text is not None and name not in parts_of(text)[0]:
            known.stands[name] = text
            if value != ANYTHING:
                known.values[text] = value
        elif value != ANYTHING:
            known.values[name] = self.kept_content(name, value)
        for one, part in more.items():
            known.values[one.replace("RESULT", name, 1)] = part

    def _store_item(self, target, value, known):
        self.value(target.value, known)
        if not isinstance(target.slice, ast.Slice):
            self.value(target.slice, known)
        container, text, whole = end_of(target.value), self.text_of(as_read(target), known), self.text_of(target.value, known)
        self.drop(known, lambda one: container in parts_of(one)[2])
        old = known.values.get(whole)
        if old is not None:
            known.values[whole] = Possible(old.none, True, True, old.types) if value is None else Possible(False, True, False, old.types)
        if text is not None and value is not None and value != ANYTHING:
            known.values[text] = value

    def is_a_place(self, node):
        """A second reading gives the same object: a path, a comparison, a question. Not a new object, a constant or a next()."""
        if isinstance(node, (ast.Attribute, ast.Subscript, ast.Compare)):
            return True
        if isinstance(node, ast.Name):
            return node.id in self.own
        return isinstance(node, ast.Call) and end_of(node.func) in SECOND_READING_CALLS

    # ---- expressions: what the value may be; IMPOSSIBLE when it is never ready

    def value(self, node, known):
        self.count()
        read = getattr(self, "of_" + type(node).__name__, None)
        if read is not None:
            found = read(node, known)
        else:
            for part in ast.iter_child_nodes(node):
                if isinstance(part, ast.expr):
                    self.value(part, known)
            found = ANYTHING
        if known.values and isinstance(node, (ast.Attribute, ast.Subscript)) and not found.is_impossible():
            text = self.text_of(node, known)
            if text in known.values:
                found = both(found, known.values[text])
        return found

    def of_Constant(self, node, _known):
        return NOTHING_BUT_NONE if node.value is None else made_of("ellipsis") if node.value is ... else constant(node.value)

    def of_Name(self, node, known):
        name = node.id
        if name in known.stands:
            return known.values.get(known.stands[name]) or known.values.get(name) or ANYTHING
        if name in known.values:
            return known.values[name]
        if name in self.own or name in self.shared or name in self.body.captured:
            return ANYTHING
        return self.project.value_of_name(self.body, node)

    def of_Subscript(self, node, known):
        self.value(node.value, known)
        if not isinstance(node.slice, ast.Slice):
            self.value(node.slice, known)
            return ANYTHING
        for part in (node.slice.lower, node.slice.upper, node.slice.step):
            if part is not None:
                self.value(part, known)
        return NOT_NONE

    def of_JoinedStr(self, node, known):
        for part in ast.walk(node):
            if isinstance(part, ast.FormattedValue):
                self.value(part.value, known)
        return made_of("str", false=not any(isinstance(part, ast.Constant) and part.value for part in node.values))

    def of_Dict(self, node, known):
        for part in node.keys + node.values:
            if part is not None:
                self.value(part, known)
        return made_of("dict", true=bool(node.keys), false=not any(key is not None for key in node.keys))

    def _collection(self, node, known):
        for part in node.elts:
            self.value(part, known)
        return made_of(type(node).__name__.lower(), true=bool(node.elts), false=all(isinstance(part, ast.Starred) for part in node.elts))

    of_List = of_Set = of_Tuple = _collection

    def of_Lambda(self, _node, _known):
        return made_of("function")

    def of_Await(self, node, known):
        found = self.value(node.value, known)
        self.others_run(known)
        return found

    def of_Yield(self, node, known):
        if node.value is not None:
            self.value(node.value, known)
        self.others_run(known)
        return ANYTHING

    of_YieldFrom = of_Yield

    def of_NamedExpr(self, node, known):
        found = self.value(node.value, known)
        self.store(node.target, found, node.value, known)
        return found

    @staticmethod
    def _go_on_with(known, new):
        if new is not None:
            known.values, known.stands = new.values, new.stands

    def of_IfExp(self, node, known):
        yes, no = self.ask(node.test, known)
        first = self.value(node.body, yes) if yes is not None else IMPOSSIBLE
        second = self.value(node.orelse, no) if no is not None else IMPOSSIBLE
        self._go_on_with(known, on_either_way(yes, no))
        return either(first, second)

    def of_BoolOp(self, node, known):
        found, here, after = IMPOSSIBLE, known.copy(), None
        is_and = isinstance(node.op, ast.And)
        for part in node.values[:-1]:
            value = self.value(part, here.copy())
            yes, no = self.ask(part, here)
            stop, here = (no, yes) if is_and else (yes, no)
            if stop is not None:
                found, after = either(found, value.when(not is_and)), on_either_way(after, stop)
            if here is None:
                break
        else:
            found = either(found, self.value(node.values[-1], here))
            after = on_either_way(after, here)
        self._go_on_with(known, after)
        return found

    def of_UnaryOp(self, node, known):
        value = self.value(node.operand, known)
        if isinstance(node.op, ast.Not):
            return constant(*[not one for one in value.answers()]) if value.answers() else IMPOSSIBLE
        if isinstance(node.op, ast.USub) and value.constants is not None and all(isinstance(one, (int, float)) for one in value.constants):
            return constant(*[-one for one in value.constants])
        return NOT_NONE

    def of_Compare(self, node, known):
        yes, no = self.ask(node, known, quiet=True)
        return constant(*[answer for answer, way in ((True, yes), (False, no)) if way is not None])

    def of_BinOp(self, node, known):
        return self.combined(node.op, self.value(node.left, known), self.value(node.right, known))

    @staticmethod
    def combined(operator, first, second):
        if first.types is None or second.types is None or first.none or second.none:
            return NOT_NONE
        types = first.types | second.types
        if types <= {"int", "bool"}:
            if first.constants and second.constants and len(first.constants) * len(second.constants) <= 8 and isinstance(operator, (ast.Add, ast.Sub, ast.Mult)):
                count = {ast.Add: lambda x, y: x + y, ast.Sub: lambda x, y: x - y, ast.Mult: lambda x, y: x * y}[type(operator)]
                return constant(*[count(x, y) for x in first.constants for y in second.constants])
            if isinstance(operator, ast.Add):
                low, high = first.low + second.low, first.high + second.high
                return Possible(False, True, low <= 0 <= high, frozenset({"int"}), None, low, high)
            return made_of("int", false=True) if not isinstance(operator, (ast.Div, ast.Pow)) else NOT_NONE
        if len(types) == 1 and isinstance(operator, ast.Add) and types <= {"str", "list", "tuple", "bytes"}:
            return Possible(False, True, first.false and second.false, types)
        return made_of("str", false=True) if first.types == {"str"} and isinstance(operator, ast.Mod) else NOT_NONE

    def _comprehension(self, node, known):
        here = known.copy()
        kind = {"ListComp": "list", "SetComp": "set", "DictComp": "dict"}.get(type(node).__name__, "generator")
        for one in node.generators:
            self.store(one.target, self.item_of(one.iter, self.value(one.iter, here)), None, here)
            for test in one.ifs:
                asked, here = here, self.ask(test, here)[0]
                if here is None:
                    self._go_on_with(known, on_either_way(known, asked))
                    return made_of(kind, false=True)
        for part in ("elt", "key", "value"):
            if getattr(node, part, None) is not None:
                self.value(getattr(node, part), here)
        self._go_on_with(known, on_either_way(known, here))
        return made_of(kind, false=kind != "generator")

    of_ListComp = of_SetComp = of_DictComp = of_GeneratorExp = _comprehension

    def item_of(self, node, rows):
        """What a loop over the expression gives."""
        if isinstance(node, ast.Call) and dotted(node.func) == "range":
            return number_from(0) if len(node.args) == 1 else made_of("int", false=True)
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts and all(isinstance(one, ast.Constant) for one in node.elts):
            found = IMPOSSIBLE
            for one in node.elts:
                found = either(found, self.of_Constant(one, None))
            return found
        is_query = rows.types == {"queryset"} and not any(isinstance(one, ast.Attribute) and one.attr in ("values", "values_list") for one in ast.walk(node))
        return made_of("row") if is_query else ANYTHING

    # ---- calls

    def of_Call(self, node, known):
        parts = [node.func.value] if isinstance(node.func, ast.Attribute) else [] if isinstance(node.func, ast.Name) else [node.func]
        for part in parts + [one.value if isinstance(one, ast.Starred) else one for one in node.args] + [word.value for word in node.keywords]:
            if self.value(part, known).is_impossible():
                return IMPOSSIBLE
        text = self.text_of(node, known)
        remembered = known.values.get(text) if text is not None else None
        if id(node) in self.watched:
            self.trace.at_calls.setdefault(id(node), []).append(known.copy())
        found = self.project.value_of_call(self, node, known)
        self.forget_changed(node, known)
        if found.is_impossible():
            return found
        for one, value in self.project.holds_after(self, node, known).items():
            known.values[one] = both(known.values[one], value) if one in known.values else value
        if remembered is not None:
            found = both(found, remembered)
            known.values.setdefault(text, remembered)
        return found

    @staticmethod
    def _may_forget(known):
        """Something is known that a call can change: more than None or not None of a plain name, or a plain number or text."""
        return any(any(parts_of(text)[1:]) or value.true != value.false and value.constants is None and (value.types is None or not value.types <= PLAIN_TYPES - CONTAINERS)
                   for text, value in known.values.items()) or any(any(parts_of(text)[1:]) for text in known.stands.values())

    def forget_changed(self, node, known):
        """Take away what the call may change."""
        name, is_method = name_of_function(node, self.own), isinstance(node.func, ast.Attribute)
        runs_a_given = name in SAFE_FUNCTIONS | READING_METHODS and self.project.gives_a_function(self.body, node)      # map(rows.append, more), sorted(rows, key=note)
        if not is_method and name in SAFE_FUNCTIONS and not runs_a_given:
            return
        if name in WAITING or name == "join" and not node.args:
            self.others_run(known)
        if not self._may_forget(known):
            return
        target = self.project.target(self.body, node)
        attributes, containers = self.project.changed_by_given(self.body, node)
        if attributes or containers:
            self.drop(known, lambda text: bool(self.project.reads_one_of(parts_of(text)[1], attributes) or parts_of(text)[2] & containers))
            self.refill(known, containers)
        if target == "new object" or target is None and is_method and name in READING_METHODS and not runs_a_given and not self.project.is_written_here(name):
            return
        attributes, containers, is_opaque = self.project.changed_by(target) if target is not None else (frozenset(), frozenset(), not self.project.changes_nothing(self.body, node) or runs_a_given)
        is_known = not is_opaque and ANY_ATTRIBUTE not in attributes
        may_fill = bool(containers) or not is_known
        if name in CONTAINER_CHANGES and is_method:
            containers = containers | {end_of(node.func.value)}

        def is_gone(text):
            _roots, read, looked_into, calls = parts_of(text)
            if self.project.reads_one_of(read, attributes) or looked_into & containers or looked_into and may_fill:
                return True
            if text.startswith("request.user") or text.startswith("request.method"):
                return calls or name in ("login", "logout", "authenticate")
            if any(map(self.project.is_restless, read)):
                return True
            return bool(read or looked_into or calls) and not is_known      # whoever holds the object may change it: a session, a form, a listener
        self.drop(known, is_gone)
        self.refill(known, containers)
        if may_fill:
            self.lose_contents(known)

    def lose_contents(self, known):
        """A list may grow or become empty in the hands of whoever else holds it."""
        for text, value in known.values.items():
            if text not in self.body.private and text not in ("self", "cls", "request") and (
                    value.types is None and not self.project.is_plain_object(self.body, text) or value.types is not None and self.project.may_be_emptied(value.types)):
                known.values[text] = with_any_content(value)

    # ---- conditions

    def ask(self, node, known, quiet=False):
        """(what is known when it is true, what is known when it is false); None for a way that is never taken."""
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            yes, no = self.ask(node.operand, known, quiet)
            return no, yes
        if isinstance(node, ast.BoolOp):
            is_and, here, out = isinstance(node.op, ast.And), known, None
            for part in node.values:
                yes, no = self.ask(part, here, quiet)
                stop, here = (no, yes) if is_and else (yes, no)
                out = on_either_way(out, stop)
                if here is None:
                    break
            return (here, out) if is_and else (out, here)
        if isinstance(node, ast.Call) and dotted(node.func) == "bool" and len(node.args) == 1:
            return self.ask(node.args[0], known, quiet)
        if isinstance(node, ast.NamedExpr):
            value = self.value(node.value, known)
            self.store(node.target, value, node.value, known)
            yes, no = self._split(as_read(node.target), value, known)
        elif isinstance(node, ast.Compare) and len(node.ops) == 1:
            yes, no = self._compared(node, known)
        elif isinstance(node, ast.Compare):
            for part in [node.left] + node.comparators:
                self.value(part, known)
            yes, no = known.copy(), known.copy()
        elif isinstance(node, ast.Call) and dotted(node.func) == "isinstance" and len(node.args) == 2:
            yes, no = self._is_instance(node, known)
        else:
            value = self.value(node, known)
            if value.is_impossible():
                return None, None
            yes, no = self._split(node, value, known)
        if not quiet:
            self.trace.answers.setdefault(node, set()).update(answer for answer, way in ((True, yes), (False, no)) if way is not None)
        return yes, no

    def _split(self, node, value, known):
        text, turned = self.text_of(node, known), False
        if text is not None and text.endswith(".is_anonymous"):
            text, turned = text[:-len("is_anonymous")] + "is_authenticated", True
        if text in known.values:
            value = constant(*[not one for one in known.values[text].answers()]) if turned else both(value, known.values[text])
        ways = []
        for answer in (True, False):
            part = value.when(answer)
            way = None if part.is_impossible() else known.copy()
            if way is not None and text is not None and not isinstance(node, ast.Constant):
                way.values[text] = constant(not answer) if turned else self.kept_content(text, part)
                if answer:
                    self._has_key(text, way)
            ways.append(way)
        return ways

    @staticmethod
    def _has_key(text, known):
        """d.get(k) is something -> k in d."""
        found = re.fullmatch(r"(.+)\.get\(([^,()]+)\)", text)
        if found:
            known.values["{} in {}".format(found.group(2), found.group(1))] = constant(True)

    def _is_instance(self, node, known):
        value, text, whole = self.value(node.args[0], known), self.text_of(node.args[0], known), self.text_of(node, known)
        kinds = [dotted(one) for one in (node.args[1].elts if isinstance(node.args[1], ast.Tuple) else [node.args[1]])]
        yes, no = known.copy(), known.copy()
        told = known.values.get(whole)
        if told is not None:
            return yes if told.true else None, no if told.false else None
        if all(kind in PLAIN_TYPES for kind in kinds):
            if value.types is not None and value.types <= PLAIN_TYPES and value.types.isdisjoint(kinds) and not ("bool" in value.types and "int" in kinds):
                yes = None
            elif value.types is not None and value.types <= set(kinds) and not value.none:
                no = None
        elif value == NOTHING_BUT_NONE:
            yes = None
        if whole is not None:
            for way, answer in ((yes, True), (no, False)):
                if way is not None:
                    way.values[whole] = constant(answer)
        if text is not None and yes is not None and value.none:
            yes.values[text] = value.without_none()
        return yes, no

    def _compared(self, node, known):
        left, right, operator = node.left, node.comparators[0], type(node.ops[0])
        first, second = self.value(left, known), self.value(right, known)
        if first.is_impossible() or second.is_impossible():
            return None, None
        is_turned, operator = operator in OPPOSITE, OPPOSITE.get(operator, operator)
        if operator in (ast.Eq, ast.Is) and isinstance(left, ast.Constant):
            left, right, first, second = right, left, second, first
        text, whole = self.text_of(left, known), self.text_of(ast.Compare(left, [operator()], [right]), known)
        when_yes, when_no = self._narrowed(operator, first, second, right)
        yes, no = (None if part.is_impossible() else known.copy() for part in (when_yes, when_no))
        for way, part in ((yes, when_yes), (no, when_no)):
            if way is not None and text is not None and part != ANYTHING and not isinstance(left, ast.Constant):
                way.values[text] = part
        if text is not None and second == NOTHING_BUT_NONE and operator is ast.Is and no is not None:
            self._has_key(text, no)
        if whole is not None:
            told = known.values.get(whole)
            yes, no = yes if told is None or told.true else None, no if told is None or told.false else None
            if second != NOTHING_BUT_NONE and operator is not ast.Is:
                for way, answer in ((yes, True), (no, False)):
                    if way is not None:
                        way.values[whole] = constant(answer)
                container = self.text_of(right, known) if operator is ast.In and isinstance(right, (ast.Name, ast.Attribute)) else None
                if yes is not None and container:
                    yes.values[container] = known.values.get(container, ANYTHING).when(True)
        return (no, yes) if is_turned else (yes, no)

    def _narrowed(self, operator, first, second, right):
        """What the left side may be when the comparison is true and when it is false."""
        only = next(iter(second.constants)) if second.constants is not None and len(second.constants) == 1 and not second.none else None
        if operator in (ast.Is, ast.Eq) and second == NOTHING_BUT_NONE:
            is_sure = operator is ast.Is or not (first.true or first.false) or first.types is not None      # x == None of an unknown class may be anything
            return first.only_none(), first.without_none() if is_sure else first
        if operator is ast.Is and isinstance(only, bool):
            return first.one_of((only,), True), first.one_of((only,), False) if first.types == {"bool"} else first
        if operator is ast.Eq and isinstance(only, (str, int, bytes)) and not isinstance(only, bool):
            return self._equal(first, (only,))
        if operator is ast.In and isinstance(right, (ast.Tuple, ast.List, ast.Set)) and right.elts and all(
                isinstance(one, ast.Constant) and isinstance(one.value, (str, int, type(None))) and not isinstance(one.value, bool) for one in right.elts):
            return self._equal(first, tuple(one.value for one in right.elts))
        if operator in ORDERING and isinstance(only, (int, float)) and not isinstance(only, bool):
            return tuple(first.without_none().between(SIGNS[operator], only, answer) for answer in (True, False))
        if operator is ast.In and second.types is not None and second.types <= {"list", "set", "dict", "tuple"} and not second.true:
            return IMPOSSIBLE, first
        return first, first

    @staticmethod
    def _equal(value, constants):
        """A value of an unknown type may be equal to a text (an enum of texts, a lazy text): then only the texts are remembered."""
        if value.types is not None and value.types <= {"str", "int", "bytes", "bool"}:
            return value.one_of(constants, True), value.one_of(constants, False)
        return value.one_of(constants, True), value.without_none() if None in constants else value
