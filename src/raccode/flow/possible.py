"""What a value may be: None, true or false, of which types, which constants, between which numbers.

    either(NOTHING_BUT_NONE, made_of("str"))    None or a text that is not empty
    ANYTHING.when(True)                         what is left of a value after `if value:`

flow/ways.py goes through a function with these values. A value is never changed, every question gives a new one."""
import math

INFINITE = math.inf
LISTED_CONSTANTS = 8   # more than these are kept as their types and their interval
NUMBERS = {"int", "float", "bool"}


class Possible:
    """none: it may be None; true, false: it may be another value that counts as true or as false; types: names of its types, None for
    any; constants: all values it may have, None when they are not known; low, high: the interval of a number."""
    __slots__ = ("none", "true", "false", "types", "constants", "low", "high")

    def __init__(self, none=True, true=True, false=True, types=None, constants=None, low=-INFINITE, high=INFINITE):
        self.none, self.true, self.false, self.types, self.constants, self.low, self.high = none, true, false, types, constants, low, high

    def __eq__(self, other):
        return isinstance(other, Possible) and all(getattr(self, name) == getattr(other, name) for name in Possible.__slots__)

    __hash__ = None

    def __repr__(self):
        return "Possible({})".format(self.words())

    def words(self):
        """For a message: `None`, 'paid' or 'open', a value that is not None."""
        if self.is_impossible():
            return "nothing"
        if self.constants is not None:
            return " or ".join((["None"] if self.none else []) + sorted(map(repr, self.constants)))
        if not (self.true or self.false):
            return "None"
        kind = "a value" if self.types is None else " or ".join(sorted(self.types))
        if not self.false and not self.none:
            return kind + " that counts as true"
        if not self.true:
            return "an empty " + kind + (" or None" if self.none else "")
        return kind + (" or None" if self.none else " that is not None" if self.types is None else "")

    def is_impossible(self):
        return not (self.none or self.true or self.false)

    def without_none(self):
        return Possible(False, self.true, self.false, self.types, self.constants, self.low, self.high)

    def only_none(self):
        return NOTHING_BUT_NONE if self.none else IMPOSSIBLE

    def answers(self):
        """{True, False}: what `if value:` may do."""
        return ({True} if self.true else set()) | ({False} if self.false or self.none else set())

    def when(self, answer):
        """The part of the values for which bool(value) is the answer."""
        constants = None if self.constants is None else frozenset(one for one in self.constants if bool(one) == answer)
        true, false = (self.true, False) if answer else (False, self.false)
        if constants is not None and not constants:
            true = false = False
        low, high = self.low, self.high
        if not answer and false and self.types and self.types <= NUMBERS:
            low = high = 0
        if answer and low == 0 and self.types == {"int"}:
            low = 1
        return Possible(self.none and not answer, true, false, self.types if true or false else None, constants if true or false else None, low, high)

    def one_of(self, values, answer):
        """After `x in values` was true or false; None may be among the values."""
        real = [one for one in values if one is not None]
        if answer:
            kept = [one for one in real if (self.constants is None or one in self.constants) and (self.true if one else self.false)
                    and (not isinstance(one, (int, float)) or self.low <= one <= self.high)]
            return either(constant(*kept) if kept else IMPOSSIBLE, NOTHING_BUT_NONE if self.none and None in values else IMPOSSIBLE)
        constants = None if self.constants is None else frozenset(one for one in self.constants if one not in real)
        if constants is not None:
            return either(constant(*constants), NOTHING_BUT_NONE if self.none and None not in values else IMPOSSIBLE)
        true, false = self.true, self.false
        if self.types == {"str"} and "" in real or self.types == {"int"} and 0 in real:
            false = False
        return Possible(self.none and None not in values, true, false, self.types if true or false else None, None, self.low, self.high)

    def between(self, sign, number, answer):
        """After `x < number`; nothing is taken from a value that may be no number, and nan answers False to every comparison."""
        whole = self.types is not None and self.types <= {"int", "bool"}
        if not answer:
            if not whole:
                return self
            sign = {"<": ">=", "<=": ">", ">": "<=", ">=": "<"}[sign]
        low, high = self.low, self.high
        step = 1 if whole and isinstance(number, int) else 0
        if sign in ("<", "<="):
            high = min(high, number - step if sign == "<" else number)
        else:
            low = max(low, number + step if sign == ">" else number)
        if low > high:
            return IMPOSSIBLE
        constants = None if self.constants is None else frozenset(one for one in self.constants if isinstance(one, (int, float)) and low <= one <= high)
        if constants is not None and not constants:
            return IMPOSSIBLE
        false = self.false and low <= 0 <= high if self.types is not None and self.types <= NUMBERS else self.false
        return Possible(False, self.true, false, self.types, constants, low, high)


def constant(*values):
    """One of these values; None is not among them."""
    if not values:
        return IMPOSSIBLE
    values = frozenset(values)
    are_numbers = all(isinstance(one, (int, float)) for one in values)
    return Possible(False, any(values), any(not one for one in values), frozenset(type(one).__name__ for one in values), values,
                    min(values) if are_numbers else -INFINITE, max(values) if are_numbers else INFINITE)


def made_of(*types, true=True, false=False):
    """An object of one of the types, never None. false=True: it can also count as false, an empty text."""
    return Possible(False, true, false, frozenset(types))


def number_from(low):
    return Possible(False, True, low <= 0, frozenset({"int"}), None, low)


ANYTHING = Possible()
NOT_NONE = Possible(False)
IMPOSSIBLE = Possible(False, False, False)
NOTHING_BUT_NONE = Possible(True, False, False)
YES_OR_NO = constant(True, False)


def either(one, other):
    """What a value may be that comes from one way or from the other."""
    if one.is_impossible():
        return other
    if other.is_impossible():
        return one
    if (one.true or one.false) and (other.true or other.false):
        types = None if one.types is None or other.types is None else one.types | other.types
        constants = None if one.constants is None or other.constants is None else one.constants | other.constants
        if constants is not None and (len(constants) > LISTED_CONSTANTS or len(types & NUMBERS) > 1):   # True == 1 == 1.0 are one element of a set
            constants = None
        low, high = min(one.low, other.low), max(one.high, other.high)
    else:
        real = one if one.true or one.false else other
        types, constants, low, high = (real.types, real.constants, real.low, real.high) if real.true or real.false else (None, None, -INFINITE, INFINITE)
    return Possible(one.none or other.none, one.true or other.true, one.false or other.false, types, constants, low, high)


def both(one, other):
    """What a value may be when both are known of it."""
    true, false = one.true and other.true, one.false and other.false
    types = other.types if one.types is None else one.types if other.types is None else one.types & other.types or one.types
    constants = other.constants if one.constants is None else one.constants if other.constants is None else one.constants & other.constants
    if constants is not None:
        true, false = true and any(constants), false and any(not item for item in constants)
        if not (true or false):
            constants = types = None
    return Possible(one.none and other.none, true, false, types, constants, max(one.low, other.low), min(one.high, other.high))
