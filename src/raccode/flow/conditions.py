"""Conditions over a few values: always true, always false, covered by an earlier branch.

    verdict(test)                           True: the condition holds for every value; False: for none; None: it depends
    verdict(test, given=[(other, False)])   the same when `other` is known to be false at this place

Every value that is asked about gets the few values that matter: None, the constants it is compared with, numbers between
them, one more true and one more false value. Then every combination is tried. A part that cannot be read this way (a call
of project code, a comparison of two variables) is a value of its own that can be true or false."""
import ast
import itertools
import math

from raccode.flow import api as flow_module
from raccode.flow.api import key

MAX_COMBINATIONS = 4096
_NUMBERS = (int, float)


class _Other:
    """Some value that is none of the constants: only its truth is known."""

    def __init__(self, truth):
        self.truth = truth

    def __bool__(self):
        return self.truth


OTHER_TRUE, OTHER_FALSE = _Other(True), _Other(False)


class _Facts:
    """Collects the values the conditions ask about and turns every condition into a function of them."""

    def __init__(self, constant=None):
        self.constants, self.free, self.numbers = {}, 0, set()
        self.constant = constant or constant_of

    def subject(self, node, *constants, ordered=False):
        name = key(node)
        self.constants.setdefault(name, []).extend(constants)
        if ordered:
            self.numbers.add(name)
        return name

    def unknown(self, name=None):
        """A part that is true or false; the same name is the same part."""
        if name is None:
            self.free += 1
            name = "?{}".format(self.free)
        self.constants.setdefault(name, [])
        return lambda values: bool(values[name])

    def read(self, test):
        if isinstance(test, ast.Constant):
            return lambda values: bool(test.value)
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            inner = self.read(test.operand)
            return lambda values: not inner(values)
        if isinstance(test, ast.BoolOp):
            parts, joined = [self.read(value) for value in test.values], all if isinstance(test.op, ast.And) else any
            return lambda values: joined(part(values) for part in parts)
        if isinstance(test, ast.Compare):
            return self.comparison(test)
        if isinstance(test, ast.Call) and flow_module.dotted(test.func) == "bool" and len(test.args) == 1:
            return self.read(test.args[0])
        return self.truth(test)

    def truth(self, node):
        if not _is_repeatable(node):
            return self.unknown()
        name = self.subject(node)
        return lambda values: bool(values[name])

    def comparison(self, test):
        found, left = [], test.left
        for operator, right in zip(test.ops, test.comparators):
            found.append(self.one_comparison(operator, left, right))
            left = right
        return found[0] if len(found) == 1 else lambda values: all(part(values) for part in found)

    def one_comparison(self, operator, left, right):
        if self.constant(left) is not None and self.constant(right) is None:
            turned = {ast.Lt: ast.Gt(), ast.LtE: ast.GtE(), ast.Gt: ast.Lt(), ast.GtE: ast.LtE(), ast.Eq: ast.Eq(),
                      ast.NotEq: ast.NotEq()}.get(type(operator))
            if turned is None:
                return self.pair(operator, left, right)
            left, right, operator = right, left, turned
        if not _is_repeatable(left):
            return self.unknown()
        if isinstance(operator, (ast.In, ast.NotIn)) and isinstance(right, (ast.Tuple, ast.List, ast.Set)) and all(
                self.constant(one) is not None for one in right.elts):
            options = [self.constant(one)[0] for one in right.elts]
            name = self.subject(left, *options)
            wanted = isinstance(operator, ast.In)
            return lambda values: any(_equal(values[name], one) for one in options) is wanted
        known = self.constant(right)
        if known is None:
            return self.pair(operator, left, right)
        value = known[0]
        if isinstance(operator, (ast.Is, ast.Eq, ast.IsNot, ast.NotEq)):
            name = self.subject(left, value)
            wanted = isinstance(operator, (ast.Is, ast.Eq))
            same = _identical if isinstance(operator, (ast.Is, ast.IsNot)) else _equal
            return lambda values: same(values[name], value) is wanted
        if isinstance(value, _NUMBERS) and not isinstance(value, bool) and isinstance(operator, (
                ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
            name = self.subject(left, value, ordered=True)
            ask = {ast.Lt: lambda one: one < value, ast.LtE: lambda one: one <= value, ast.Gt: lambda one: one > value,
                   ast.GtE: lambda one: one >= value}[type(operator)]
            return lambda values: isinstance(values[name], _NUMBERS) and ask(values[name])
        return self.pair(operator, left, right)

    def pair(self, operator, left, right):
        """Two values that are both not constant: `a == b` is one part, and `a != b` is its opposite."""
        if not _is_repeatable(left) or not _is_repeatable(right):
            return self.unknown()
        opposite = {ast.NotEq: "Eq", ast.IsNot: "Is", ast.NotIn: "In"}.get(type(operator))
        sign = opposite or type(operator).__name__
        names = sorted([key(left), key(right)]) if sign in ("Eq", "Is") else [key(left), key(right)]
        part = self.unknown("{} {} {}".format(names[0], sign, names[1]))
        return (lambda values: not part(values)) if opposite else part

    def combinations(self):
        """Every combination of the values that matter; None when there are too many."""
        choices, count = {}, 1
        for name, constants in self.constants.items():
            choices[name] = _values_of(constants, name in self.numbers)
            count *= len(choices[name])
            if count > MAX_COMBINATIONS:
                return None
        names = list(choices)
        return (dict(zip(names, values)) for values in itertools.product(*(choices[name] for name in names)))


def constant_of(node):
    """(value,) of a constant, also of -1; None for anything else. A caller that knows the project gives its own function:
    one that also knows named constants and the members of enums."""
    if isinstance(node, ast.Constant):
        return (node.value,)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant) and \
            isinstance(node.operand.value, _NUMBERS):
        return (-node.operand.value,)
    return None


def _is_repeatable(node):
    return flow_module.is_stable(flow_module.Guard("truthy", node, None, True, node))


def _identical(one, other):
    return one is other if other is None or isinstance(other, bool) else _equal(one, other)


def _equal(one, other):
    return not isinstance(one, _Other) and one == other and (one is None) == (other is None)


_EXACT = 2 ** 53       # above it a float does not hold every whole number


def _point(value):
    return value if isinstance(value, int) and abs(value) > _EXACT else float(value)


def _above(value):
    return value + 1 if isinstance(value, int) or abs(value) < _EXACT else math.nextafter(value, math.inf)


def _below(value):
    return -_above(-value)


def _between(left, right):
    """A number between the two; one of them when there is none."""
    if isinstance(right, int) or right == math.inf:
        return max(left, _below(right)) if isinstance(right, int) else _above(left)
    if isinstance(left, int) or left == -math.inf:
        return min(right, _above(left)) if isinstance(left, int) else _below(right)
    return left / 2 + right / 2


def _values_of(constants, ordered):
    found = [None, OTHER_TRUE, OTHER_FALSE]
    for value in constants:
        if value is not None and not any(value is one or type(value) is type(one) and value == one for one in found):
            found.append(value)
    if ordered:             # numbers below, between and above the ones in the comparisons
        points = sorted({_point(value) for value in constants if isinstance(value, _NUMBERS)} | {0.0})
        edges = [_below(points[0])] + [_between(left, right) for left, right in zip(points, points[1:])] + [_above(points[-1])]
        found += [value for value in points + edges if value not in found]
        found = [value for value in found if not isinstance(value, _Other)]     # a value that is ordered is a number or None
    return found


def verdict(test, given=(), constant=None):
    facts = _Facts(constant)
    asked = facts.read(test)
    known = [(facts.read(other), answer) for other, answer in given]
    combinations = facts.combinations()
    if combinations is None:
        return None
    answers = set()
    for values in combinations:
        if all(part(values) is answer for part, answer in known):
            answers.add(asked(values))
            if len(answers) == 2:
                return None
    return answers.pop() if answers else None       # nothing fits: the place is never reached, or a fact is wrong


def as_test(guard):
    if guard.op == "truthy":
        return guard.left
    if guard.op == "isinstance":
        return guard.test if isinstance(guard.test, ast.Call) else None
    operator = {"is": ast.Is, "==": ast.Eq, "in": ast.In, "<": ast.Lt, "<=": ast.LtE, ">": ast.Gt, ">=": ast.GtE}[guard.op]
    return ast.Compare(left=guard.left, ops=[operator()], comparators=[guard.right])
