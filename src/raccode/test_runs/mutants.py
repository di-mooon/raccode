"""Small faults put into the code. A test that stays green with one of them does not check that place.

A fault never moves a line: what coverage told about a line holds for the changed text too."""
import ast
import copy
import functools
import re
import sys

SWAPPED = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.In: ast.NotIn,
           ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
REVERSED = {ast.Lt: ast.GtE, ast.LtE: ast.Gt, ast.Gt: ast.LtE, ast.GtE: ast.Lt}
CLOCK = re.compile(r"(?:\w+\.)*(?:now|utcnow|time\.time|monotonic|perf_counter)$")
SWAPPED_ARITHMETIC = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Add, ast.Div: ast.Mult, ast.FloorDiv: ast.Mult, ast.Mod: ast.Mult}
BODY, BRANCH, VALUE = "body", "branch", "value"   # value: a constant or a sum; only a proof that two tests differ, never told as a gap
SHOWN = 60


class Mutant:
    """kind: BODY, BRANCH or VALUE. first, last: the lines a test must run to meet it."""

    def __init__(self, function, kind, nodes, what, source, replacement):
        self.function, self.file, self.kind, self.what = function, function.file, kind, what
        self.first, self.last = nodes[0].lineno, nodes[1].end_lineno
        self._nodes, self._source, self._replacement = nodes, source, replacement

    @property
    def node(self):
        return self._nodes[0]

    def lines_it_decides(self):
        """Its own lines and those of the statements under its condition."""
        parts = [self.node, *(statement for half in self.guarded() for statement in half)]
        return {line for part in parts for line in range(part.lineno, part.end_lineno + 1)}

    def guarded(self):
        """The statements that run only because of the condition the fault stands in: those of `if`, and those of `else`."""
        node = self._nodes[0]
        for block in ast.walk(self.function.node):
            if isinstance(block, (ast.If, ast.While)) and any(part is node for part in ast.walk(block.test)):
                return [block.body, block.orelse] if block.orelse else [block.body]
        return []

    @functools.cached_property
    def text(self):
        """The whole changed module, None when it is no Python any more."""
        return self._source.replaced(*self._nodes, self._replacement)

    @property
    def key(self):
        return self.file, self._nodes[0].lineno, self._nodes[0].col_offset, self.kind, self.what


def shown(node):
    text = " ".join(ast.unparse(node).split())
    return text if len(text) <= SHOWN else text[:SHOWN - 3] + "..."


def first_line_of(node):
    return min([node.lineno, *(decorator.lineno for decorator in getattr(node, "decorator_list", ()))])


class Source:
    """The text of a module and the places of the nodes in it: ast counts in bytes of UTF-8."""

    def __init__(self, text):
        self.lines = [line.encode("utf-8") for line in text.split("\n")]

    def replaced(self, first, last, replacement):
        """The text from the start of the node first to the end of the node last is replaced; the lines keep their numbers."""
        start, end = first_line_of(first) - 1, last.end_lineno - 1
        head, tail = self.lines[start][:first.col_offset], self.lines[end][last.end_col_offset:]
        gone, new = b"\n" * (end - start), replacement.encode("utf-8")
        new = new[:-1] + gone + b")" + tail if new.endswith(b")") else new + tail + gone   # an expression ends in its own bracket
        text = b"\n".join(self.lines[:start] + [head + new] + self.lines[end + 1:]).decode("utf-8")
        try:
            compile(text, "<mutant>", "exec", dont_inherit=True)
        except (SyntaxError, ValueError):
            return None
        return text


def left_alone(function):
    """Nodes whose value nobody checks: annotations, the text of a log line, defaults of the def, parts of an f-string, slices of types."""
    skipped = set()
    for node in ast.walk(function.node):
        parts = []
        if isinstance(node, ast.AnnAssign):
            parts = [node.annotation]
        elif isinstance(node, ast.arg):
            parts = [node.annotation] if node.annotation else []
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            parts = [node.returns] if node.returns else []
            if ast.get_docstring(node, clean=False) is not None:
                parts.append(node.body[0])
        elif isinstance(node, ast.JoinedStr) and sys.version_info < (3, 12):   # the places of its parts are not known
            parts = [node]
        elif isinstance(node, ast.JoinedStr):
            parts = [value for value in node.values if isinstance(value, ast.Constant)] + [
                value.format_spec for value in node.values if isinstance(value, ast.FormattedValue) and value.format_spec]
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") in ("debug", "info", "warning", "error", "exception", "critical", "log"):
            parts = node.args
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            parts = [node]
        elif type(node).__name__ in ("MatchValue", "MatchSingleton"):
            parts = [node]
        for part in parts:
            skipped.update(id(inner) for inner in ast.walk(part))
    return skipped


def changed_nodes(function):
    """[(node to replace, its new text, kind, words)]"""
    skipped = left_alone(function)
    for node in ast.walk(function.node):
        if id(node) in skipped or getattr(node, "lineno", 0) < function.first or has_format(node):
            continue
        other, kind = None, BRANCH
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in SWAPPED:
            other = copy.copy(node)
            other.ops = [swapped(node, 0)()]
        elif isinstance(node, ast.Compare):   # 1 <= value <= 100: each limit
            for position, operator in enumerate(node.ops):
                if type(operator) in SWAPPED:
                    other = copy.copy(node)
                    other.ops = [*node.ops[:position], swapped(node, position)(), *node.ops[position + 1:]]
                    yield node, "({})".format(ast.unparse(other)), BRANCH, "`{}` is turned into `{}`".format(shown(node), shown(other))
            continue
        elif isinstance(node, ast.BoolOp):
            other = copy.copy(node)
            other.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            other = node.operand
        elif isinstance(node, (ast.If, ast.IfExp, ast.While)) and not isinstance(node.test, (ast.Constant, ast.Compare, ast.BoolOp, ast.UnaryOp)):
            yield node.test, "(not ({}))".format(ast.unparse(node.test)), BRANCH, "`{}` is turned into `not {}`".format(shown(node.test), shown(node.test))
            continue
        elif isinstance(node, ast.Raise):
            yield node, "pass", BRANCH, "`{}` is removed".format(shown(node))
            continue
        elif isinstance(node, ast.BinOp) and type(node.op) in SWAPPED_ARITHMETIC and not is_text(node):
            other, kind = copy.copy(node), VALUE
            other.op = SWAPPED_ARITHMETIC[type(node.op)]()
        elif isinstance(node, ast.Constant):
            other, kind = other_constant(node), VALUE
        if other is not None:
            yield node, "({})".format(ast.unparse(other)), kind, "`{}` is turned into `{}`".format(shown(node), shown(other))


def swapped(node, position):
    """`end < now()`: no test meets the very same moment, `<=` could not be noticed, so the comparison is reversed there. A date has no such trouble."""
    operator, sides = type(node.ops[position]), [node.left, *node.comparators][position:position + 2]
    return REVERSED.get(operator, SWAPPED[operator]) if any(map(is_this_moment, sides)) else SWAPPED[operator]


def is_this_moment(node):
    """now(), timezone.now() - delta"""
    if isinstance(node, ast.BinOp):
        return is_this_moment(node.left) or is_this_moment(node.right)
    return isinstance(node, ast.Call) and CLOCK.match(ast.unparse(node.func)) is not None


def has_format(node):
    """ast.unparse may write an f-string that an older Python of the project cannot read; a block is not written anew, only its test."""
    written = node.test if isinstance(node, (ast.If, ast.While)) else node if isinstance(node, ast.expr) else None
    return written is not None and any(isinstance(inner, ast.JoinedStr) for inner in ast.walk(written))


def is_text(node):
    return any(isinstance(side, ast.JoinedStr) or isinstance(side, ast.Constant) and isinstance(side.value, (str, bytes)) for side in (node.left, node.right))


def other_constant(node):
    value = node.value
    if isinstance(value, bool):
        return ast.Constant(not value)
    if isinstance(value, (int, float)):
        return ast.Constant(value + 1)
    if isinstance(value, (str, bytes)) and value:
        return ast.Constant(value + type(value)(value[:1]) * 2)
    return None


def mutants_of(function, source, lines=None, kinds=(BODY, BRANCH, VALUE)):
    """The faults of a function in the order of its lines. lines: only faults that stand on one of them (BODY is always there)."""
    found, places = [], set()
    if BODY in kinds and function.does_something:
        empty = ("return; yield", "it yields nothing") if is_generator(function.node) else ("return None", "its whole body is replaced by `return None`")
        found.append(Mutant(function, BODY, (function.body[0], function.body[-1]), empty[1], source, empty[0]))
    for node, replacement, kind, what in sorted(changed_nodes(function), key=lambda item: (item[0].lineno, item[0].col_offset)):
        place = node.lineno, node.col_offset, node.end_lineno, node.end_col_offset, replacement
        if kind in kinds and (lines is None or node.lineno in lines) and place not in places:
            places.add(place)
            found.append(Mutant(function, kind, (node, node), what, source, replacement))
    return found


def is_generator(node):
    """`return None` alone would make another kind of function of it: every use breaks, that says nothing about the tests."""
    pending = list(node.body)
    while pending:
        inner = pending.pop()
        if isinstance(inner, (ast.Yield, ast.YieldFrom)):
            return True
        if not isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            pending += ast.iter_child_nodes(inner)
    return False
