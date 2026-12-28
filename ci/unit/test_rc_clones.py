"""Unit tests of src/raccode/clones/*.py: the normal form (the same thing written in different ways), the graph of
values, the common pattern, candidates and the cache, groups, classes, findings of a branch and exceptions."""
import ast
import contextlib
import io
import os
import random
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock
from pathlib import Path

from load_modules import load

rc_clones = load("src/raccode/clones/api.py")
rc_clones_index = load("src/raccode/clones/index.py")
from raccode import core
from raccode.clones import intent, match, python, report
from raccode.clones.graph import ValueGraph, depth_of, graph_features
from raccode.clones.match import Match
from raccode.clones.python import units_of
from raccode.clones.report import CORE


def unit(source):
    return units_of(ast.parse(textwrap.dedent(source)), "a.py")[0]


def compared(own, other):
    own, other = unit(own), unit(other)
    features = [set(graph_features(ValueGraph(item.parameters, item.steps))[0]) for item in (own, other)]
    return Match(own.steps, other.steps), len(features[0] & features[1]) / (len(features[0] | features[1]) or 1)


# One work, two ways to write it: the normal forms are equal.
SAME_WORK = {
    "names": ("def f(a, b):\n    total = a.size * b\n    log(total)\n    return total",
              "def g(x, y):\n    n = x.size * y\n    log(n)\n    return n"),
    "guard clause": ("def f(a):\n    if not a.ok:\n        return None\n    send(a)\n    close(a)",
                     "def f(a):\n    if a.ok:\n        send(a)\n        close(a)"),
    "guard with an error": ("def f(a):\n    if a.bad:\n        raise Wrong(a)\n    send(a)\n    return a.id",
                            "def f(a):\n    if not a.bad:\n        send(a)\n        return a.id\n    raise Wrong(a)"),
    "else after an exit": ("def f(a):\n    if a.x:\n        return one(a)\n    else:\n        return two(a)",
                           "def f(a):\n    if not a.x:\n        return two(a)\n    return one(a)"),
    "conditional expression": ("def f(a):\n    if a.x:\n        n = one(a)\n    else:\n        n = two(a)\n    log(n)\n    use(n)",
                               "def f(a):\n    n = two(a) if not a.x else one(a)\n    log(n)\n    use(n)"),
    "default first": ("def f(a):\n    n = 10\n    if a.big:\n        n = 20\n    log(n)\n    use(n)",
                      "def f(a):\n    n = 20 if a.big else 10\n    log(n)\n    use(n)"),
    "returned choice": ("def f(a):\n    return one(a) if a.x else two(a)",
                        "def f(a):\n    if a.x:\n        return one(a)\n    return two(a)"),
    "true or false": ("def f(a):\n    if a.x == 3:\n        return True\n    return False", "def f(a):\n    return a.x == 3"),
    "comprehension": ("def f(rows):\n    out = []\n    for r in rows:\n        if r.ok:\n            out.append(r.id)\n    return out",
                      "def f(rows):\n    return [r.id for r in rows if r.ok]"),
    "adds to a list": ("def f(rows, out):\n    log(out)\n    for r in rows:\n        if r.ok:\n            out.append(r.id)\n    log(out)",
                       "def f(rows, out):\n    log(out)\n    out += [r.id for r in rows if r.ok]\n    log(out)"),
    "skip in a loop": ("def f(rows):\n    out = []\n    for r in rows:\n        if not r.ok:\n            continue\n"
                       "        out.append(r.id)\n    return out", "def f(rows):\n    return [r.id for r in rows if r.ok]"),
    "dict in a loop": ("def f(rows):\n    out = {}\n    for r in rows:\n        out[r.id] = r.name\n    return out",
                       "def f(rows):\n    return {r.id: r.name for r in rows}"),
    "set in a loop": ("def f(rows):\n    out = set()\n    for r in rows:\n        out.add(r.id)\n    return out",
                      "def f(rows):\n    return {r.id for r in rows}"),
    "sum in a loop": ("def f(rows):\n    n = 0\n    for r in rows:\n        n += r.size\n    return n",
                      "def f(rows):\n    return sum(r.size for r in rows)"),
    "any": ("def f(rows):\n    for r in rows:\n        if r.ok:\n            return True\n    return False",
            "def f(rows):\n    return any(r.ok for r in rows)"),
    "all": ("def f(rows):\n    for r in rows:\n        if not r.ok:\n            return False\n    return True",
            "def f(rows):\n    return all(r.ok for r in rows)"),
    "first one": ("def f(rows):\n    for r in rows:\n        if r.ok:\n            return r\n    return None",
                  "def f(rows):\n    return next((r for r in rows if r.ok), None)"),
    "temporary names": ("def f(a):\n    path = a.path\n    data = load(path, 3)\n    return parse(data)",
                        "def f(a):\n    return parse(load(a.path, 3))"),
    "named expression": ("def f(a):\n    if (m := find(a)):\n        use(m)\n        log(m)",
                         "def f(a):\n    m = find(a)\n    if m:\n        use(m)\n        log(m)"),
    "nested tests": ("def f(a):\n    if a.x:\n        if a.y > 2:\n            use(a)\n            log(a)",
                     "def f(a):\n    if a.x and 2 < a.y:\n        use(a)\n        log(a)"),
    "chained comparison": ("def f(a):\n    if 0 < a.x <= 9:\n        use(a)", "def f(a):\n    if a.x > 0 and a.x <= 9:\n        use(a)"),
    "chained or": ("def f(a):\n    return a.x or (a.y or a.z)", "def f(a):\n    return (a.x or a.y) or a.z"),
    "de Morgan": ("def f(a):\n    if not (a.x and a.y == 1):\n        use(a)", "def f(a):\n    if not a.x or a.y != 1:\n        use(a)"),
    "texts": ("def f(a):\n    log(f'{a.x} of {a.y}!')", "def f(a):\n    log('{} of {}!'.format(a.x, a.y))"),
    "percent text": ("def f(a):\n    log('%s of %s!' % (a.x, a.y))", "def f(a):\n    log(f'{a.x} of {a.y}!')"),
    "added text": ("def f(a):\n    log(str(a.x) + ' of ' + a.y + '!')", "def f(a):\n    log(f'{a.x} of {a.y}!')"),
    "dict call": ("def f(a):\n    use(dict(x=a.x, y=1))", "def f(a):\n    use({'x': a.x, 'y': 1})"),
    "none as default": ("def f(a):\n    return a.get('x', None)", "def f(a):\n    return a.get('x')"),
    "augmented": ("def f(a):\n    n = a.x\n    n = n + 2\n    log(n)\n    use(n)", "def f(a):\n    n = a.x\n    n += 2\n    log(n)\n    use(n)"),
    "name used again": ("def f(a):\n    rows = load(a.x, 1)\n    rows = sorted(rows, key=len)\n    return rows[0]",
                        "def f(a):\n    rows = load(a.x, 1)\n    return sorted(rows, key=len)[0]"),
    "tuple assignment": ("def f(a):\n    x, y = a.x, a.y\n    log(x, y)\n    use(y, x)",
                         "def f(a):\n    x = a.x\n    y = a.y\n    log(x, y)\n    use(y, x)"),
    "match values": ("def f(a):\n    match a.kind:\n        case 'x':\n            return one(a)\n        case 'y' | 'z':\n"
                     "            return two(a)\n        case _:\n            return None",
                     "def f(a):\n    if a.kind == 'x':\n        return one(a)\n    elif a.kind in ('y', 'z'):\n        return two(a)\n"
                     "    else:\n        return None"),
    "match class": ("def f(a):\n    match a:\n        case Point(x=0) if a.ok:\n            use(a)\n            log(a)",
                    "def f(a):\n    if isinstance(a, Point) and a.x == 0 and a.ok:\n        use(a)\n        log(a)"),
    "annotations and docstring": ("def f(a: int) -> int:\n    '''Text.'''\n    n: int = one(a)\n    log(n)\n    return n",
                                  "def f(a):\n    n = one(a)\n    log(n)\n    return n"),
    "last return": ("def f(a):\n    use(a)\n    return", "def f(a):\n    use(a)\n    return None"),
}
OTHER_WORK = {
    "condition turned round": ("def f(a):\n    if a.ok:\n        send(a)", "def f(a):\n    if not a.ok:\n        send(a)"),
    "after the condition": ("def f(a):\n    if a.ok:\n        send(a)\n        close(a)",
                            "def f(a):\n    if a.ok:\n        send(a)\n    close(a)"),
    "swapped arguments": ("def f(a, b):\n    log(a, b)\n    copy(a, b)", "def f(a, b):\n    log(a, b)\n    copy(b, a)"),
    "boundary": ("def f(a):\n    return a.n < 3", "def f(a):\n    return a.n <= 3"),
    "return in the middle": ("def f(a):\n    if a.x:\n        if a.y:\n            return\n        use(a)\n    log(a)",
                             "def f(a):\n    if a.x:\n        if not a.y:\n            use(a)\n    log(a)"),
    "loop that keeps the last": ("def f(rows):\n    n = None\n    for r in rows:\n        n = r.id\n    return n",
                                 "def f(rows):\n    n = []\n    for r in rows:\n        n.append(r.id)\n    return n"),
}
ALL_SYNTAX = """
async def f(a, *b, c=1, **d):
    global shared
    pick = lambda x, *y: x
    try:
        async with a.open() as h, b[0]:
            async for i, (j, *k) in h:
                del i
                yield j, k[1:2], k[::3], {**d}, [*b], -1, ~c, not c
    except (A, B) as error:
        raise C from error
    finally:
        assert a, "text"
    return None

def g(a):
    while a.next():
        break
    else:
        a.x = a.y[0] = 1
    class Inner(Base):
        size: int
        kind = 1
    @cached
    def h(b):
        return b @ a
    for x in a:
        pass
    with open(a):
        pass
    match a:
        case [1, x, *rest]:
            use(x, rest)
        case {"k": v, **others}:
            use(v, others)
        case None:
            pass
        case Point(1, y=2) | Other() as p:
            use(p)
    say("%d %s" % a, "{!r} {x:>3}".format(a, x=1), "{} {}".format(*a), "{".format(a), "{5}".format(a), "{z}".format(a))
    print(f"{a!r:>{a.width}}", "%(x)s" % a, list(x for x in a), set([x for x in a]), tuple())
    return (yield from h(a))
"""


def hole_texts(match):
    return [tuple(node and (node.kind, node.value) for node in (hole.own, hole.other)) for hole in match.holes]


class NormalForms(unittest.TestCase):
    def test_same_work_written_two_ways(self):
        for name, (own, other) in SAME_WORK.items():
            with self.subTest(name):
                match, score = compared(own, other)
                self.assertEqual((hole_texts(match), match.coverage, score), ([], 1, 1))

    def test_other_work_has_a_place_that_differs(self):
        for name, (own, other) in OTHER_WORK.items():
            with self.subTest(name):
                self.assertTrue(compared(own, other)[0].holes)

    def test_every_statement_and_expression_is_read(self):
        units = units_of(ast.parse(ALL_SYNTAX), "a.py")
        self.assertEqual([(item.name, item.kind, item.is_nested) for item in units],
                         [("f", "function", False), ("g", "function", False), ("g.h", "function", True)])
        for item in units:
            self.assertTrue(graph_features(ValueGraph(item.parameters, item.steps))[0])
            self.assertEqual(Match(item.steps, item.steps).coverage, 1)


LOOP_AND_CALL = {
    "annotated empty list": ("out: list[str] = []\nfor r in rows:\n    if r.b:\n        out.append(r.a)\nuse(out)", "out = [r.a for r in rows if r.b]\nuse(out)"),
    "one of two values": ("out = []\nfor r in rows:\n    if r.b:\n        out.append(r.a)\n    else:\n        out.append(r.c)\nreturn out", "return [r.a if r.b else r.c for r in rows]"),
    "plus a list of one": ("out = []\nfor r in rows:\n    if r.b:\n        out += [r.a]\nreturn out", "return [r.a for r in rows if r.b]"),
    "work before the loop": ("out = []\nlog(limit)\nfor r in rows:\n    out.append(r.a)\nreturn out", "log(limit)\nreturn [r.a for r in rows]"),
    "set": ("out = set()\nfor r in rows:\n    if r.b:\n        out.add(r.a)\nuse(out)", "out = {r.a for r in rows if r.b}\nuse(out)"),
    "dict of pairs": ("out = {}\nfor r in rows:\n    out[r.a] = r.b\nreturn out", "return dict((r.a, r.b) for r in rows)"),
    "tuple": ("out = []\nfor r in rows:\n    if r.b:\n        out.append(r.a)\nreturn tuple(out)", "return tuple(r.a for r in rows if r.b)"),
    "sorted": ("out = []\nfor r in rows:\n    if r.b:\n        out.append(r.a)\nreturn sorted(out)", "return sorted(r.a for r in rows if r.b)"),
    "join": ("out = []\nfor r in rows:\n    if r.b:\n        out.append(r.a)\nreturn ','.join(out)", "return ','.join(r.a for r in rows if r.b)"),
    "any with a flag": ("ok = False\nfor r in rows:\n    if r.a == limit:\n        ok = True\n        break\nuse(ok)", "ok = any(r.a == limit for r in rows)\nuse(ok)"),
    "any without a break": ("ok = False\nfor r in rows:\n    if r.a == limit:\n        ok = True\nuse(ok)", "ok = any(r.a == limit for r in rows)\nuse(ok)"),
    "all with a flag": ("ok = True\nfor r in rows:\n    if r.a != limit:\n        ok = False\n        break\nuse(ok)", "ok = all(r.a == limit for r in rows)\nuse(ok)"),
    "any of some": ("for r in rows:\n    if r.b and r.a == limit:\n        return True\nreturn False", "return any(r.a == limit for r in rows if r.b)"),
}
LOOP_AND_CALL_WIDE = {
    "a value read twice": ("out = []\nfor r in rows:\n    v = work(r.a)\n    if v > limit:\n        out.append((v, r.b))\nreturn out", "return [(work(r.a), r.b) for r in rows if work(r.a) > limit]"),
    "two guards": ("out = []\nfor r in rows:\n    if not r.b:\n        continue\n    if r.a == limit:\n        continue\n    out.append(r.a)\nreturn out", "return [r.a for r in rows if r.b and r.a != limit]"),
    "loop in a loop": ("out = []\nfor r in rows:\n    for c in r.cells:\n        if c.x:\n            out.append(c.x)\nreturn out", "return [c.x for r in rows for c in r.cells if c.x]"),
    "inside with": ("out = []\nwith lock():\n    for r in rows:\n        out.append(r.a)\nreturn out", "with lock():\n    return [r.a for r in rows]"),
    "sorted in place": ("out = []\nfor r in rows:\n    out.append(r.a)\nout.sort(reverse=True)\nreturn out", "return sorted([r.a for r in rows], reverse=True)"),
}
OTHER_LOOPS = {
    "a value of the last one": ("out = []\nv = 0\nfor r in rows:\n    if v > limit:\n        out.append(v)\n    v = r.a\nreturn out", "return [r.a for r in rows if r.a > limit]"),
    "read after with": ("out = [limit]\nwith lock():\n    for r in rows:\n        out.append(r.a)\nreturn out", "with lock():\n    return [r.a for r in rows]"),
    "sorted by itself": ("out = [r.a for r in rows]\nout.sort(key=out.index)\nreturn out", "return sorted([r.a for r in rows], key=rows.index)"),
    "one of two guards turned": ("out = []\nfor r in rows:\n    if not r.b:\n        continue\n    if r.a == limit:\n        continue\n    out.append(r.a)\nreturn out", "return [r.a for r in rows if r.b and r.a == limit]"),
    "a list that has something": ("out = [limit]\nfor r in rows:\n    out.append(r.a)\nreturn out", "return [r.a for r in rows]"),
    "read before the loop": ("out = []\nlimit.use(out)\nfor r in rows:\n    out.append(r.a)\nreturn out", "limit.use([])\nreturn [r.a for r in rows]"),
    "two lists": ("out = []\nfor r in rows:\n    if r.b:\n        out.append(r.a)\n    else:\n        limit.append(r.c)\nreturn out", "return [r.a if r.b else r.c for r in rows]"),
    "the flag is read in the loop": ("ok = False\nfor r in rows:\n    if r.a == limit and not ok:\n        ok = True\nuse(ok)", "ok = any(r.a == limit for r in rows)\nuse(ok)"),
    "a flag of the last one": ("ok = False\nfor r in rows:\n    if r.a == limit:\n        ok = True\n    else:\n        ok = False\nuse(ok)", "ok = any(r.a == limit for r in rows)\nuse(ok)"),
    "all of some": ("for r in rows:\n    if r.b and r.a != limit:\n        return False\nreturn True", "return any(r.a == limit for r in rows if r.b)"),
}


class LoopsAsCalls(unittest.TestCase):
    @staticmethod
    def keys(body):
        return [step.key for step in unit("def f(rows, limit):\n" + textwrap.indent(body, "    ")).steps]

    def test_the_same_work(self):
        for name, (loop, call) in LOOP_AND_CALL.items():
            with self.subTest(name):
                self.assertEqual(self.keys(loop), self.keys(call))

    @staticmethod
    def wide_keys(body):
        function = ast.parse("def f(rows, limit):\n" + textwrap.indent(body, "    ")).body[0]
        return python.tree_numbers(python.FunctionForm(function, is_wide=True).steps)[2]

    def test_the_same_work_for_two_whole_functions(self):
        """The wide form knows all the usual one does and more; a part of a function is still found by its own statements."""
        for name, (loop, call) in {**LOOP_AND_CALL, **LOOP_AND_CALL_WIDE}.items():
            with self.subTest(name):
                self.assertEqual(self.wide_keys(loop), self.wide_keys(call))
                if name in LOOP_AND_CALL_WIDE:
                    self.assertNotEqual(self.keys(loop), self.keys(call))

    def test_other_work(self):
        for name, (loop, call) in OTHER_LOOPS.items():
            with self.subTest(name):
                self.assertNotEqual(self.keys(loop), self.keys(call))
                self.assertNotEqual(self.wide_keys(loop), self.wide_keys(call))

    def test_the_same_work_says_the_same_result(self):
        """The pairs of the table are run: none of them is made equal by a wrong rewriting."""
        class Row:
            def __init__(self, a, b, c, cells=()):
                self.a, self.b, self.c, self.x, self.cells = a, b, c, a, cells
        class Here:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return None
        rows = [Row("1", 1, "5", [Row("7", 1, "0")]), Row("3", 0, "6", [Row("", 0, "2"), Row("4", 1, "1")]), Row("2", 2, "8")]
        for name, sides in {**LOOP_AND_CALL, **LOOP_AND_CALL_WIDE}.items():
            answers = []
            for body in sides:
                told = []
                for limit in ("1", "3", "9"):
                    space = {"use": told.append, "log": told.append, "lock": Here, "work": lambda text: text + "."}
                    exec("def f(rows, limit):\n" + textwrap.indent(body, "    "), space)
                    told.append(space["f"](rows, limit))
                answers.append(told)
            with self.subTest(name):
                self.assertEqual(*answers)


class Templates(unittest.TestCase):
    def test_places_that_differ(self):
        match, _ = compared(
            "def f(q, pk):\n    row = Fields.get(pk)\n    check(q, row)\n    return FieldSchema().dump(row, many=False)",
            "def f(q, pk):\n    row = Gifts.get(pk)\n    check(q, row)\n    return GiftSchema().dump(row, many=False)")
        self.assertEqual(hole_texts(match), [(("global", "Fields"), ("global", "Gifts")),
                                             (("global", "FieldSchema"), ("global", "GiftSchema"))])

    def test_keyword_for_a_plain_argument(self):
        match, score = compared("def f(a, b):\n    return make(a, size=b, kind=1)",
                                "def f(a, b):\n    return make(a, b, kind=1)")
        self.assertEqual(match.holes, [])
        self.assertGreater(match.coverage, 0.9)
        self.assertGreater(score, 0.6)

    def test_order_of_independent_statements(self):
        match, score = compared(
            "def f(a):\n    x = load(a.path, 1)\n    y = read(a.name, 2)\n    log(x, x)\n    use(y, y)",
            "def f(a):\n    y = read(a.name, 2)\n    x = load(a.path, 1)\n    log(x, x)\n    use(y, y)")
        self.assertEqual((match.coverage, score, match.holes), (1, 1, []))

    def test_name_stands_for_its_value(self):
        match, _ = compared(
            "def f(a):\n    n = len(a.rows)\n    log(n)\n    use(n)\n    return n",
            "def f(a):\n    log(len(a.rows))\n    use(len(a.rows))\n    return len(a.rows)")
        self.assertEqual((match.holes, match.coverage), ([], 1))

    def test_name_used_again(self):
        """x = a, x = b against x = a, y = b: equal when each line reads what the same line wrote on both sides."""
        work = "def f(a, b):\n    x = clean(a, 1)\n    send(x, a)\n    log(x)\n    {0} = clean(b, 1)\n    send({1}, b)\n    log({1})"
        match, _ = compared(work.format("x", "x"), work.format("y", "y"))
        self.assertEqual((match.holes, match.coverage), ([], 1))
        for name, own in (("the old value", work.format("y", "x")), ("a parameter", work.format("a", "x"))):
            with self.subTest(name):
                match, _ = compared(own, work.format("x", "x"))
                self.assertIn(("written", "x", 6), [(hole.own.kind, hole.own.value, hole.own.line) for hole in match.holes])

    def test_two_parameters_are_not_one(self):
        two = "def f(a, b, rows):\n    log(a, 1)\n    log(b, 2)\n    send(b if a.size else rows)"
        match, _ = compared(two, "def f(a, b):\n    log(b, 1)\n    log(a, 2)\n    send(a if b.size else a)")
        self.assertEqual([(hole.own.value, hole.other.value) for hole in match.holes], [("rows", "a")])
        match, _ = compared(two, "def f(b, a, x):\n    log(b, 1)\n    log(a, 2)\n    send(a if b.size else x)")
        self.assertEqual((match.holes, match.coverage), ([], 1))

    def test_value_that_only_one_side_goes_on_with(self):
        """total = fee in one copy, other = fee in the next: the lines after it count with different numbers."""
        work = """def f(rows, rate, fee):
    x = rows[0].price * rate
    log(x, rows)
    {0}
    z = x * 2 + rate
    store(z, rows, fee)
    return z - fee"""
        for one, two in (("x = fee", "y = fee"), ("if rate:\n        x = fee", "if rate:\n        y = fee"),
                         ("for x in rows:\n        log(x)", "for y in rows:\n        log(y)"),
                         ("rate = fee", "part = fee"), ("with open(fee) as x:\n        log(fee)", "with open(fee) as y:\n        log(fee)")):
            with self.subTest(one):
                self.assertTrue(compared(work.format(one), work.format(two))[0].holes)
                self.assertEqual(compared(work.format(one), work.format(one))[0].holes, [])

    def test_parameter_written_again_does_not_stand_for_its_value(self):
        again = "def f(rows, a):\n    rows = rows.join(a).only(1)\n    send(rows)\n    return rows.join(a).only(1)"
        match, _ = compared(again, "def f(rows, a):\n    rows = rows.join(a).only(1)\n    send(rows)\n    return rows")
        self.assertTrue(match.holes)
        match, _ = compared("def f(a, b):\n    a = clean(b, 1)\n    send(a)\n    b = clean(a, 1)\n    send(b)\n    use(a, b)",
                            "def f(a, b):\n    b = clean(a, 1)\n    send(b)\n    a = clean(b, 1)\n    send(a)\n    use(b, clean(a))")
        self.assertGreater(match.coverage, 0.5)

    def test_list_made_in_a_branch(self):
        loop = "for r in rows:\n{0}    out.append(Row(r.get('first'), r.get('last'), r.name.replace('_', ' ')))\n"
        match, _ = compared("def f(rows):\n    out = []\n    " + loop.format("    ") + "    return out",
                            "def f(rows):\n    out = []\n    if isinstance(rows, list):\n        " + loop.format("        ")
                            + "    return out")
        self.assertGreaterEqual(match.region.saved, 20)
        self.assertEqual(match.region.holes, [])

    def test_region_is_the_part_in_common(self):
        shared = ("    if not user.active or user.limit < order.total:\n        raise Denied(user.id)\n"
                  "    order.owner = user.name\n    order.save(force=True)\n    audit(user, order, 'made')\n")
        match, _ = compared("def f(user, order, x):\n    one(x)\n    two(x, 1)\n    three(x, 2, 3)\n" + shared,
                            "def g(user, order, p):\n" + shared + "    k = other(p.a, 4)\n    say(k, k)\n    end(p.b)\n")
        self.assertEqual((match.region.own_lines, match.region.other_lines, match.region.holes), ((5, 9), (2, 6), []))


EXPORT = """
def export_{0}(request, account_id):
    account = load_account(account_id, active=True)
    if account.owner_id != request.user.id:
        raise PermissionError("not your account")
    rows = {1}.objects.filter(account=account, hidden=False).order_by("created_at")
    writer = open_writer(account.folder, "{0}.csv")
    for row in rows:
        writer.write([row.id, row.title, row.created_at.isoformat()])
    writer.close()
    return writer.path
"""
SAME_EXPORT = EXPORT.replace("{1}", "Award").replace("{0}.csv", "rows.csv").replace(
    "    writer.close()", "    writer.write([rows.count()])\n    writer.close()")   # a sure copy: only the name of the function differs
BILL = """
def {0}(order, user):
    lines = order.lines.filter(cancelled=False).order_by("position")
{1}    total = sum(line.price * line.amount for line in lines)
{1}    order.invoice = open_invoice(user.account, total, currency=order.currency)
{1}    order.save(update_fields=["invoice"])
{1}    return order.invoice
"""
OTHER = """
def rotate(points, angle, center=None):
    result = []
    for x, y in points:
        dx, dy = x - center[0], y - center[1]
        result.append((dx * cos(angle) - dy * sin(angle), dx * sin(angle) + dy * cos(angle)))
    return result


def read_limits(path):
    with open(path) as handle:
        return {line.split("=")[0]: int(line.split("=")[1]) for line in handle if "=" in line}


def next_delay(attempt, base=2, most=60):
    if attempt <= 0:
        return 0
    return min(most, base ** attempt)
"""


class RandomCode:
    """Functions of random statements, and the same function with some of them changed."""

    def __init__(self, seed):
        self.random = random.Random(seed)

    def value(self, depth=0):
        kind = self.random.choice(("name", "name", "number", "attr") if depth > 2 else ("name", "number", "attr", "call", "call", "eq", "and", "or", "dict", "set", "list", "item"))
        one, two = (self.value(depth + 1), self.value(depth + 1)) if depth <= 2 else ("a", "b")
        name, word = self.random.choice("abcxy"), self.random.choice(("size", "load", "send"))
        return {"name": name, "number": str(self.random.randrange(3)), "attr": "{}.{}".format(name, word), "eq": "({} == {})".format(one, two),
                "call": "{}({})".format(self.random.choice((word, "a." + word)), self.random.choice(("", one, one + ", " + two, one + ", key=" + two, "key={}, row={}".format(one, two)))),
                "and": "({} and {})".format(one, two), "or": "({} or {} or c)".format(one, two), "dict": "{{'k': {}, 1: {}}}".format(one, two),
                "set": "{{{}, {}}}".format(one, two), "list": "[{}]".format(one), "item": "{}[{}]".format(name, one)}[kind]

    def statement(self):
        shape = self.random.choice(("{0} = {1}", "{0} = {1}", "{0} += {1}", "log({1})", "if {1}:\n        {0} = {2}", "for {0} in {1}:\n        log({2})", "return {1}", "raise Wrong({1})"))
        return "    " + shape.format(self.random.choice("xyz"), self.value(), self.value())

    def pair(self):
        own = [self.statement() for _ in range(self.random.randrange(1, 7))]
        other = [self.statement() if self.random.random() < 0.4 else one for one in own if self.random.random() < 0.9]
        self.random.shuffle(other) if self.random.random() < 0.2 else None
        return [unit("def f(a, b, c):\n" + "\n".join(lines or ["    log(a)"])).steps for lines in (own, other + [self.statement()] * self.random.randrange(2))]


class Bounds(unittest.TestCase):
    """What lets the comparison be left out is never less than what the comparison finds."""

    def test_random_pairs(self):
        code, asked, near = RandomCode(7), 0, 0
        for _ in range(400):
            steps, other_steps = code.pair()
            real = []

            class Watched(Match):
                def gain(self, own, other):
                    gain = super().gain(own, other)
                    real.append((self.most_gain(own, other), gain))
                    return gain
            found = Watched(steps, other_steps)
            for own in found.own_heads:
                for other in found.other_heads:
                    found.gain(own.node, other.node)
            self.assertTrue(all(most >= gain for most, gain in real))
            asked, near = asked + len(real), near + sum(most <= 0 for most, _ in real)
            own_most, other_most = match.most_shared(steps, other_steps)
            for region in (found.whole, found.region):
                if region is not None:
                    self.assertGreaterEqual(own_most + 1e-9, region.own_share * found.own_size)
                    self.assertGreaterEqual(other_most + 1e-9, region.other_share * found.other_size)
                    self.assertGreaterEqual(min(own_most, other_most), region.saved)
            self.assertGreaterEqual(match.most_coverage(steps, other_steps) + 1e-9, found.coverage)
        self.assertGreater(near, asked / 4)          # the bound is worth its time

    def test_value_written_out_with_a_named_argument(self):
        """The name of the argument stands on one side only, and yet the whole value is in common."""
        steps = unit("def f(a, b, c):\n    for x in a:\n        if x in b.names(c):\n            log(x)\n    return b").steps
        other_steps = unit("def f(a, b, c):\n    known = b.names(size=c)\n    for x in a:\n        if x in known:\n            log(x)\n    return b").steps
        for own, other in ((steps, other_steps), (other_steps, steps)):
            found, most = Match(own, other), match.most_shared(own, other)
            self.assertEqual((found.own_share, found.other_share), (1, 1))
            self.assertEqual(most, [found.own_size, found.other_size])

    def test_one_statement_against_many(self):
        """The short way gives the pairs the whole table gives."""
        code = RandomCode(11)
        for _ in range(300):
            steps, other_steps = code.pair()
            found = Match(steps, other_steps)
            node, many = found.own_heads[0].node, [head.node for head in found.other_heads]
            gains = [found.gain(node, other) if node.kind == other.kind or match.is_result(node) and match.is_result(other) else 0 for other in many]
            best = max(gains)
            self.assertEqual(found.best_alignment([node], many), {0: gains.index(best)} if best > 0 else {})
            back = Match(other_steps, steps)
            gains = [back.gain(other, node) if node.kind == other.kind or match.is_result(node) and match.is_result(other) else 0 for other in many]
            self.assertEqual(back.best_alignment(many, [node]), {gains.index(max(gains)): 0} if max(gains) > 0 else {})

    @staticmethod
    def plain_alignment(found, first, second):
        """The whole table, every cell of it, with nothing left out and nothing kept."""
        rows, columns = len(first), len(second)
        best, value = [[0] * (columns + 1) for _ in range(rows + 1)], {}
        for row in range(rows - 1, -1, -1):
            for column in range(columns - 1, -1, -1):
                node, other = first[row], second[column]
                most = max(best[row + 1][column], best[row][column + 1])
                if node.kind == other.kind or match.is_result(node) and match.is_result(other):
                    gain = found.gain(node, other)
                    if gain > 0:
                        value[row, column] = gain
                        most = max(most, gain + best[row + 1][column + 1])
                best[row][column] = most
        pairs, row, column = {}, 0, 0
        while row < rows and column < columns:
            if (row, column) in value and best[row][column] == value[row, column] + best[row + 1][column + 1]:
                pairs[row] = column
                row, column = row + 1, column + 1
            elif best[row][column] == best[row + 1][column]:
                row += 1
            else:
                column += 1
        return pairs

    def test_the_table_with_places_left_out_is_the_whole_table(self):
        """Also with the gains kept from the pairs of functions before."""
        code = RandomCode(23)
        match.forget()
        for _ in range(600):
            steps, other_steps = code.pair()
            found = Match(steps, other_steps)
            first, second = ([head.node for head in heads] for heads in (found.own_heads, found.other_heads))
            for own, other, marks in ((first, second, (found.own_marks, found.other_marks)), (first, second, None), (first[::-1], second, None)):
                self.assertEqual(found.best_alignment(own, other, marks), self.plain_alignment(found, own, other))

    def test_kept_gains_have_a_limit(self):
        code = RandomCode(5)
        with unittest.mock.patch.object(match, "GAINS_KEPT", 50):
            for _ in range(60):
                Match(*code.pair())
                self.assertEqual(match._gain_count[0], sum(map(len, match._gains.values())))
                self.assertLess(match._gain_count[0], 500)
        match.forget()
        self.assertEqual((len(match._gains), len(match._sides), match._gain_count[0]), (0, 0, 0))

    def test_what_is_left_out_can_not_be_told(self):
        pair = unittest.mock.Mock()
        for saved, holes, share, expected in ((30, 9, 0.1, True), (24, 1, 0.1, True), (20, 4, 0.8, True), (12, 0, 0.1, True), (23, 5, 0.1, False), (11, 0, 1, False)):
            pair.match.region = unittest.mock.Mock(saved=saved, holes=[None] * holes, own_share=share, other_share=share)
            with unittest.mock.patch.object(rc_clones, "have_same_body", return_value=False), unittest.mock.patch.object(rc_clones, "has_equal_run", return_value=False):
                self.assertEqual(rc_clones.can_be_told(pair), expected, (saved, holes, share))
            with unittest.mock.patch.object(rc_clones, "have_same_body", return_value=False), unittest.mock.patch.object(rc_clones, "has_equal_run", return_value=True):
                self.assertTrue(rc_clones.can_be_told(pair))


class Projects(unittest.TestCase):
    """A project in a temporary git repository."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.git("init", "-q")
        self.write({"lib/other.py": OTHER})

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", *arguments], check=True, capture_output=True)

    def write(self, files):
        for path, source in files.items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(textwrap.dedent(source), encoding="utf-8")

    def commit(self, files):
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-qm", "x", "--allow-empty")

    def index(self, cache_path=None):
        for module in CORE.modules:   # the checks keep files of one project per run
            for item in vars(module).values():
                if hasattr(item, "cache_clear"):
                    item.cache_clear()
        files = [path for path in CORE.list_repository_code_files() if path.endswith(".py")]
        return rc_clones_index.Index(files, rc_clones.PythonFiles, cache_path)

    def find(self, files=None, base=None):
        """Every copy, those too that are seldom worth one function and stay out of the report (WorthOneFunction)."""
        self.write(files or {})
        index = self.index()
        found = rc_clones.find_copies(index, base)[0]
        return found + index.doubted + [finding for finding in index.weak if rc_clones.FEW_EQUAL in finding.note]

    def reported(self, files=None, base=None):
        """The sure copies of the report with what is left to decide."""
        self.write(files or {})
        return [finding for finding in rc_clones.find_copies(self.index(), base)[0] if finding.level > rc_clones.LIKELY]

    def rules(self, files=None, base=None):
        return [(finding.code, finding.sub_rule, finding.pair.own.name, finding.pair.other.name)
                for finding in self.find(files, base)]


# Pairs with the same steps and other names: found by the shape without names and values.
SAME_STEPS = {
    "sum over a field": ("""
        class Basket:
            def whole_price(self):
                amount = 0
                for position in self.positions:
                    amount += position.price * position.pieces
                return amount
        """, """
        class Bill:
            def sum_up(self):
                result = 0
                for entry in self.entries:
                    result += entry.cost * entry.number
                return result
        """, "Bill.sum_up", "Basket.whole_price"),
    "await and a check": ("""
        async def load_reader(client, reader_id):
            answer = await client.get(f"/readers/{reader_id}")
            if answer.status == 404:
                raise ReaderMissing(reader_id)
            return answer.json()["reader"]
        """, """
        async def load_book(client, book_id):
            answer = await client.get(f"/books/{book_id}")
            if answer.status == 410:
                raise BookGone(book_id)
            return answer.json()["book"]
        """, "load_book", "load_reader"),
    "list of errors": ("""
        def check_reader(form):
            errors = []
            if not form.get("email"):
                errors.append("email is missing")
            if len(form.get("name", "")) < 2:
                errors.append("name is short")
            if form.get("age", 0) < 14:
                errors.append("too young")
            return errors
        """, """
        def check_book(record):
            problems = []
            if not record.get("isbn"):
                problems.append("no isbn")
            if len(record.get("title", "")) < 1:
                problems.append("no title")
            if record.get("pages", 0) < 5:
                problems.append("too thin")
            return problems
        """, "check_book", "check_reader"),
    "nested loops": ("""
        def mark_rows(table):
            for row in table.rows:
                for cell in row.cells:
                    if cell.is_empty:
                        cell.color = "red"
                        table.marked += 1
        """, """
        def close_shelves(hall):
            for shelf in hall.shelves:
                for box in shelf.boxes:
                    if box.is_full:
                        box.state = "closed"
                        hall.closed += 1
        """, "close_shelves", "mark_rows"),
    "kept result": ("""
        def cached_page(address, pages):
            if address in pages:
                return pages[address]
            content = download(address)
            pages[address] = content
            return content
        """, """
        def cached_rate(currency, rates, ask):
            if currency in rates:
                return rates[currency]
            rate = ask(currency)
            rates[currency] = rate
            return rate
        """, "cached_rate", "cached_page"),
    "steps of a pipeline": ("""
        class Importer:
            def start(self):
                self.rows = self.read(self.source)
                self.rows = self.clean(self.rows)
                self.save(self.rows)
                self.is_done = True
        """, """
        class Publisher:
            def go(self):
                self.pages = self.collect(self.site)
                self.pages = self.render(self.pages)
                self.upload(self.pages)
                self.finished = True
        """, "Publisher.go", "Importer.start"),
}


class SameWorkInOtherWords(Projects):
    def test_same_steps_with_other_names_are_compared(self):
        for name, (own, other, own_name, other_name) in SAME_STEPS.items():
            with self.subTest(name):
                self.write({"app/a.py": own, "app/b.py": other})
                index = self.index()
                for probes in (index.entries, index.entries_by_file["app/b.py"]):   # by an index and one by one
                    self.assertIn((own_name, other_name), [(pair.own.name, pair.other.name)
                                                           for pair in rc_clones.compared_pairs(index, probes, True)])


class MovedCode(Projects):
    """What the branch only moved, and the old and the new one of a pair."""
    READ = """
        rows = []
        for line in stream.read().splitlines():
            cells = [cell.strip() for cell in line.split(";")]
            if len(cells) != len(COLUMNS) or not cells[0]:
                raise ImportFailed("wrong line", line=line, columns=COLUMNS)
            rows.append(dict(zip(COLUMNS, cells)))
    """
    PREVIEW = """
    def preview(stream, user, limit):
        audit.write("preview", user=user.pk, at=now())
{0}
        shown = sorted(rows, key=lambda row: row["price"], reverse=True)[:limit]
        template = load_template("preview.html", theme=user.theme, language=user.language)
        return template.render(rows=shown, more=len(rows) - len(shown), title=user.shop.name.upper())
    """
    IMPORT = """
    def import_orders(stream, shop):
{0}
        known = {{order.number: order for order in shop.orders.filter(is_open=True)}}
        for row in rows:
            order = known.get(row["number"]) or shop.orders.create(number=row["number"], price=row["price"])
            order.lines.create(name=row["name"], amount=int(row["amount"]), tax=shop.tax_of(row["name"]))
        return len(rows)
    """

    def test_a_helper_made_of_one_copy(self):
        """The branch takes the lines of one copy into a function: the other copy can call it, no third one is needed."""
        body = self.READ.strip("\n").rstrip()
        self.commit({"app/a.py": self.IMPORT.format(body), "app/b.py": self.PREVIEW.format(body)})
        helper = "\n    def read_rows(stream):\n" + body + "\n        return rows\n"
        found = self.find({"app/a.py": helper + self.IMPORT.format("        rows = read_rows(stream)")}, "HEAD")
        self.assertEqual([(finding.code, finding.sub_rule, finding.fix, finding.pair.own.name) for finding in found],
                         [("DUPLICATE_BLOCK", "existing-helper", "call read_rows in preview for its lines", "read_rows")])

    def test_a_renamed_file(self):
        """A function changed so much that its text does not say which one it was: the file does."""
        body = self.READ.strip("\n").rstrip()
        self.commit({"app/a.py": self.IMPORT.format(body), "app/b.py": self.PREVIEW.format(body)})
        self.git("mv", "app/b.py", "app/show.py")
        first_lines = self.PREVIEW.format(body).split(body)[0]
        self.write({"app/show.py": first_lines.replace("audit.write(\"preview\", user=user.pk, at=now())", "limit = limit or 9")
                    + body + "\n        return Page(\"preview\", [Row(*row.values()) for row in rows if row[\"price\"]], limit)\n"})
        self.assertEqual(self.rules(base="HEAD"), [])
        self.write({"app/show.py": EXPORT.format("awards", "Award") + textwrap.dedent(Path("app/show.py").read_text())})
        self.assertEqual(self.rules(base="HEAD"), [])   # and when the file is too different for git to call it a rename

    def test_a_function_moved_to_a_file_git_does_not_know_yet(self):
        body = self.READ.strip("\n").rstrip()
        self.commit({"app/a.py": self.IMPORT.format(body), "app/b.py": self.PREVIEW.format(body)})
        self.write({"app/a.py": "from app.orders import import_orders\n\nprint(import_orders)\n", "app/orders.py": self.IMPORT.format(body)})
        self.assertEqual(self.rules(base="HEAD"), [])
        self.git("add", "-A")
        self.assertEqual(self.rules(base="HEAD"), [])

    def test_one_function_that_became_two(self):
        """The old place is gone, two new files have the function: it is a copy of this branch. Two equal files that moved were copies before."""
        body = textwrap.dedent(self.IMPORT.format(self.READ.strip("\n").rstrip()))
        padding = "\n".join("A{0} = {0}".format(number) for number in range(90))
        for count, told in ((1, 1), (2, 0)):
            with self.subTest(count):
                old = ["old/a{}.py".format(number) for number in range(count)]
                self.commit(dict.fromkeys(old, "x = 1\n" + body))
                for path in old:
                    Path(path).unlink()
                self.write({"app/one.py": "import csv\n" + padding + body, "app/two.py": padding.replace("A", "B") + body})
                for _ in range(2):
                    self.assertEqual(len(self.rules(base="HEAD")), told)
                    self.git("add", "-A")
                self.git("rm", "-rqf", "app")

    def test_a_folder_moved_with_its_copies(self):
        """Both copies stood in a folder that is gone, with the same file in many places: they were copies before the branch. Two processes read
        all the old files, and in memory stay only the functions that may be an old version."""
        body = self.READ.strip("\n").rstrip()
        first, second = self.IMPORT.format(body), self.PREVIEW.format(body)
        old = {"old/{}/a.py".format(number): first for number in range(30)}
        if sys.platform == "linux":   # a name that is no UTF-8: git says it, nobody can ask for it
            Path("old").mkdir()
            with open(b"old/\xff.py", "w", encoding="utf-8") as target:
                target.write(textwrap.dedent(first))
        self.commit({**old, "old/b.py": second, "old/short.py": "def tiny():\n    return 1\n", "old/broken.py": "def (:\n"})
        for path in [*old, "old/b.py", "old/short.py", "old/broken.py"]:
            Path(path).unlink()
        shutil.rmtree("old")
        padding = "# " + "x" * 9000 + "\n"
        self.write({"app/one.py": padding + textwrap.dedent(first), "app/two.py": padding + textwrap.dedent(second)})
        self.git("add", "-A")
        for portion in (core.PORTION_BYTES, 1):
            with self.subTest(portion=portion), unittest.mock.patch.object(core, "PORTION_BYTES", portion):
                index = self.index()
                before = rc_clones.Before(index, "HEAD")
                found = {entry.name: before.unit(entry) for entry in index.entries if entry.file.startswith("app/")}
                self.assertEqual({name: (unit.file, unit.name) for name, unit in found.items()},
                                 {"import_orders": ("old/0/a.py", "import_orders"), "preview": ("old/b.py", "preview")})
                self.assertEqual([old.file for old in before.gone], ["old/0/a.py", "old/b.py"])
        self.assertEqual(self.rules(base="HEAD"), [])

    def test_the_new_one_is_the_copy(self):
        """Told at the existing function when only that one may be told: the new one is to call it."""
        self.commit({"app/a.py": EXPORT.format("awards", "Award")})
        self.write({"app/a.py": EXPORT.format("awards", "Award").replace("account_id", "account"),
                    "app/b.py": EXPORT.format("fields", "Field").replace("account_id", "account")})
        index = self.index()
        found = rc_clones.find_copies(index, "HEAD", {"app/a.py"})[0]
        self.assertEqual([(finding.pair.own.name, finding.fix) for finding in found],
                         [("export_awards", "give export_awards a parameter for what differs and call it")])
        self.assertIn("app/b.py:2, which this branch adds,", found[0].message)


class NamesOfTheModule(Projects):
    """The same text does different work when a name in it stands for something else in each module."""
    LOAD = """
    {top}

    def load_{name}(account, limit):
        rows = []
        with open_table({value}, account.region) as table:
            for row in table.read(limit=limit, order="created"):
                if row.is_deleted or row.amount <= 0:
                    continue
                rows.append((row.number, row.amount * account.rate, row.created.isoformat()))
        audit.info("loaded %s of %s", len(rows), account.pk)
        return sorted(rows, key=lambda item: item[2], reverse=True)
    """

    def told(self, first, second, value, paths=("app/orders.py", "app/bills.py"), more=()):
        """(places that differ, advice) of the pair; first, second: the top of each module."""
        for path in Path(".").glob("**/*.py"):   # the case before
            path.unlink()
        self.write({paths[0]: self.LOAD.format(top=first, name="orders", value=value),
                    paths[1]: self.LOAD.format(top=second, name="orders", value=value), **dict(more)})
        found = [finding for finding in self.find()
                 if finding.pair.own.short_name == finding.pair.other.short_name == "load_orders"]
        self.assertEqual(len(found), 1)
        return [rc_clones.shown_places([hole]).split(": ", 1)[1] for hole in found[0].pair.match.region.holes], found[0].fix

    def assert_differs(self, text, *arguments, **options):
        places, fix = self.told(*arguments, **options)
        self.assertEqual(places, [text])
        self.assertIn("a parameter for what differs", fix)

    def assert_same(self, *arguments, **options):
        places, fix = self.told(*arguments, **options)
        self.assertEqual(places, [])
        self.assertIn("instead of keeping a copy", fix)

    def test_a_constant_of_each_module(self):
        self.assert_differs("TABLE = 'orders' -> TABLE = 'bills'", "TABLE = 'bills'", "TABLE = 'orders'", "TABLE")
        self.assert_same("TABLE = 'rows'", "TABLE = 'rows'", "TABLE")

    def test_a_value_made_of_another_one(self):
        self.assert_differs("each module has its own TABLE", "KIND = 'a'\n    TABLE = KIND + '_rows'",
                            "KIND = 'b'\n    TABLE = KIND + '_rows'", "TABLE")

    def test_the_file_itself(self):
        paths = ("app/orders/load.py", "app/bills/load.py")
        self.assert_differs("each module has its own __file__", "import os", "import os",
                            "os.path.join(os.path.dirname(__file__), 'rows.db')", paths=paths)
        self.assert_differs("each module has its own FOLDER", "FOLDER = Path(__file__).parent", "FOLDER = Path(__file__).parent",
                            "FOLDER / 'rows.db'", paths=paths)
        self.assert_differs("each module has its own __name__", "", "", "__name__", paths=paths)
        self.assert_differs("each module has its own globals", "", "", "globals()['rows']", paths=paths)
        self.assert_same("import os", "import os", "os.path.join(os.path.dirname(__file__), 'rows.db')",
                         paths=("app/orders/load.py", "app/orders/again.py"))   # one folder

    def test_a_logger(self):
        """A shared function logs under the name of its own module: that is what the name is for."""
        self.assert_same("audit = logging.getLogger(__name__)", "audit = logging.getLogger(__name__)", "'rows'")
        self.assert_differs("each module has its own audit", "audit = logging.getLogger('bills')",
                            "audit = logging.getLogger('orders')", "'rows'")

    def test_an_import_from_the_package_around(self):
        paths = ("app/orders/load.py", "app/bills/load.py")
        self.assert_differs("each module has its own TABLE", "from .settings import TABLE", "from .settings import TABLE", "TABLE",
                            paths=paths)
        self.assert_differs("each module has its own TABLE", "from . import TABLE", "from . import TABLE", "TABLE", paths=paths)
        self.assert_same("from ..settings import TABLE", "from app.settings import TABLE", "TABLE", paths=paths)
        self.assert_same("from app.settings import TABLE", "from app import TABLE", "TABLE", paths=paths)   # handed on

    def test_a_script_imports_the_file_next_to_it(self):
        self.assert_differs("each module has its own TABLE", "from settings import TABLE", "from settings import TABLE", "TABLE",
                            paths=("orders/load.py", "bills/load.py"),
                            more={"orders/settings.py": "TABLE = 1\n", "bills/settings.py": "TABLE = 2\n"})

    def test_a_helper_of_each_module(self):
        helper = "def table_of():\n        return {}\n"
        self.assert_differs("each module has its own table_of", helper.format("'bills'"), helper.format("'orders'"), "table_of()")
        self.assert_same(helper.format("'rows'"), helper.format("'rows'"), "table_of()")
        reads = "KIND = '{}'\n    " + helper.format("KIND + 's'")
        self.assert_differs("each module has its own table_of", reads.format("bill"), reads.format("order"), "table_of()")
        self.assert_same(helper.format("'rows'"), "from app.orders import table_of", "table_of()", paths=("app/orders.py", "app/bills.py"))

    def test_state_each_module_keeps(self):
        keeps = "OPEN = {}\n    def remember(key, table):\n        OPEN[key] = table\n"
        self.assert_differs("each module has its own OPEN", keeps, keeps, "OPEN['rows']")
        self.assert_same("OPEN = {'rows': 1}", "OPEN = {'rows': 1}", "OPEN['rows']")

    def test_what_cannot_be_told_apart(self):
        self.assert_same("from app.names import *", "from app.other import *", "TABLE")
        self.assert_same("for TABLE in tables(): pass", "TABLE = 'rows'", "TABLE")

    def test_a_method_that_repeats_its_base(self):
        """"delete the method" would make it read the constant of the other module."""
        method = """
    RATE = {}

    class {}:
        def total(self, order):
            lines = [line for line in order.lines if not line.is_free]
            price = sum(line.price * line.amount for line in lines) * RATE
            return round(price - order.discount_of(self.customer), 2)
        """
        self.write({"app/base.py": method.format(2, "Total"), "app/own.py": "from app.base import Total\n" + textwrap.dedent(
            method.format(3, "OwnTotal(Total)"))})
        self.assertNotIn("delete the method: the class inherits it",
                         [finding.fix for finding in rc_clones.find_copies(self.index())[0]])


class NothingUnsaid(Projects):
    """Every statement in the lines of a finding is the same in the other lines, or is named as a difference."""
    ROUTES = """
        def find_{0}(uri, source):
            match uri.split(":"):
                case "urn", "uuid", uuid:
                    {1}
                case scheme, *_ if scheme in ["https", "http"]:
                    {2}
                case _:
                    return None
        """
    CACHE = """
        def {0}(self, key, category=None):
            cache_key = "%s-%s" % (key, category) if key else category
            entry = self.cache.get(cache_key, None) if self.is_on else None
            if entry and (not hasattr(entry, "pk") or entry.pk is None):
                entry = None
                del self.cache[cache_key]
            if entry:
                return [entry]
            else:
                query = {{"key": key.lower(), "model": self.model, "kind": self.kind, "category": category}}
                {1}
                if found and self.is_on:
                    self.cache[cache_key] = found
                return found
        """

    def test_cases_with_other_bodies(self):
        self.assertEqual(self.rules({
            "app/a.py": self.ROUTES.format("case", "return Case.objects.filter(uuid=uuid).first()",
                                           "return Case.objects.filter(uuid=uri.rstrip('/').split('/')[-1]).first()"),
            "app/b.py": self.ROUTES.format("address", "return source.address(Case.objects.get(uuid=uuid))", "return uri")}), [])

    def test_a_statement_below_a_common_condition(self):
        more = ("rows = Tag.objects.filter(**query).order_by('id').select_related('owner')\n                "
                "found = [row for row in rows if row.owner and row.owner.is_active]")
        found = self.find({"app/a.py": self.CACHE.format("cached_tag", more),
                           "app/b.py": self.CACHE.format("cached_note", "found = self.search(query)")})
        self.assertEqual(len(found), 1)
        self.assertIn("rows", " ".join(self.places(found[0])), found[0].message)

    def places(self, finding):
        """The texts of all differences, also those the message has no room for, with the source of whole lines."""
        texts = []
        for hole in finding.pair.match.region.holes:
            for node, entry in ((hole.own, finding.pair.own), (hole.other, finding.pair.other)):
                if node is not None and getattr(node, "end_line", 0):
                    with open(entry.file, encoding="utf-8") as source:
                        texts.append("".join(source.readlines()[node.line - 1:node.end_line]))
        return texts

    def test_lines_are_whole_statements(self):
        body = textwrap.dedent("""
            def {}(folder, limit):
                names, files = storage.listdir(os.path.join(settings.MEDIA_ROOT, folder))
                known = Attachment.objects.filter(folder=folder, is_active=True).values_list("name", flat=True)
                for name in sorted(files, key=str.lower):
                    if name.startswith(".") or name in known:
                        {}
            """)
        found = self.find({"app/a.py": body.format("clean", """continue
        storage.delete(os.path.join(folder, name), force=limit > 3)
        logger.warning("removed %s of %s", name, folder)
    save(names, reason="clean", moment=now(), owner=folder.owner)"""), "app/b.py": body.format("count", """limit -= 1
    sizes = {size: number for size, number in Counter(map(len, names)).items() if number > 1}
    return Report(title="Files", total=limit, by_size=sizes, folders=[str(name).title() for name in names])""")})
        self.assertEqual(len(found), 1)
        for entry, (first, last) in ((found[0].pair.own, found[0].lines), (found[0].pair.other, found[0].other_lines)):
            with open(entry.file, encoding="utf-8") as source:
                ast.parse(textwrap.dedent("".join(source.readlines()[first - 1:last])))   # an if without its body is no code

    def test_a_method_of_a_class_with_one_more_statement(self):
        rest = """
            class {0}(Command):
                def access(self, caller):
                    return caller.is_packing() and caller.has_place(self.key)

                def lines(self, caller):
                    return [self.key, caller.name, caller.boxes, caller.max_boxes]

                def func(self):
                    if self.caller.is_packing():
                        self.caller.send("Not while packing.", kind="error")
                        return
                    self.caller.boxes = self.caller.max_boxes
                    {1}self.caller.place.send_to_all("{{}} waits.".format(self.caller), sender=self.caller)
            """
        found = self.find({"app/a.py": rest.format("Wait", ""), "app/b.py": rest.format(
            "WaitAll", "self.caller.bags = self.caller.max_bags\n                    ")})
        self.assertEqual([finding.code for finding in found], ["DUPLICATE_CLASS"])
        self.assertIn("1 place differs: only here line 14" if found[0].pair.own.file == "app/b.py" else
                      "1 place differs: only there line 14", found[0].message)

    def test_another_default(self):
        base = EXPORT.format("awards", "Award")
        first = base.split("(", 1)[1].split(")", 1)[0]
        files = {"app/a.py": base.replace(first, first + ", kind='read'", 1), "app/b.py": EXPORT.format("awards", "Award").replace(
            first, first + ", kind='listen'", 1)}
        found = self.find(files)
        self.assertEqual(len(found), 1)
        self.assertIn("1 place differs: kind='", found[0].message)
        self.assertNotIn("instead of keeping a copy", found[0].fix)

    def test_an_override_with_another_decorator(self):
        method = """
            @{}
            def usage(self):
                rows = self.owner.accounts.filter(is_active=True, kind=self.kind)
                return sum(row.size for row in rows if row.size and not row.is_hidden)
        """
        base = "class Base:\n" + textwrap.indent(textwrap.dedent(method.format("property")), "    ")
        for name, rules in (("cached_property", 0), ("property", 1)):
            own = "from app.base import Base\n\n\nclass Own(Base):\n" + textwrap.indent(textwrap.dedent(method.format(name)), "    ")
            self.assertEqual(sum(finding.sub_rule == "override" for finding in self.find({**USERS_OF_THE_CLASSES, "app/base.py": base, "app/own.py": own})), rules)


class Versions(unittest.TestCase):
    def test_paths(self):
        for own, other, are_versions in (
                ("shop/views/v0/orders.py", "shop/views/legacy/orders.py", True), ("api/v1/a.py", "api/v2/b.py", True),
                ("shop/serializers/v0/__init__.py", "shop/serializers/__init__.py", True), ("api/v1/a.py", "api/b.py", False),
                ("shop/legacy/x.py", "shop/x.py", True), ("shop/legacy/x.py", "shop/new/x.py", False),
                ("shop/2020/x.py", "shop/x.py", False), ("shop/v2ray/x.py", "shop/x.py", False), ("a.py", "b.py", False)):
            for paths in ((own, other), (other, own)):
                self.assertEqual(report.are_versions(*paths), are_versions, paths)


class LongFunctions(Projects):
    def test_the_same_places_as_without_a_limit(self):
        lines = ["    total_{0} = add_{1}(a, {2})".format(number, number % 90, number * 7) for number in range(260)]
        texts = ["def f(a):\n" + "\n".join(lines),
                 "def f(a):\n" + "\n".join([*lines[:90], "    y = other(a)", *lines[90:180], *lines[200:]])]
        steps = [rc_clones.PythonFiles.read_text(text, "a.py")[0][0].steps for text in texts]
        whole = rc_clones.Match(*steps)
        with unittest.mock.patch.object(match, "MAXIMUM_CELLS", 2000):
            short = rc_clones.Match(*steps)
        self.assertEqual(short.pairs, whole.pairs)
        self.assertEqual((short.region.saved, len(short.region.holes), short.is_cut), (whole.region.saved, 2, False))


class Budget(Projects):
    def test_what_is_left_out_is_told(self):
        files = {"app/{}.py".format(name): EXPORT.format(name, name.title()) for name in ("awards", "fields", "parts")}
        self.write(files)
        with unittest.mock.patch.object(rc_clones, "FILES_BUDGET", 10):
            self.assertEqual(rc_clones.review_findings(None)[0], [])
            self.assertIn("not checked for copies: 3 pairs of functions, 1 of them between app/", rc_clones.review_findings(None)[1][0])
        self.assertEqual(len(rc_clones.review_findings(None)[0]), 1)


class KeptApart(Projects):
    def test_a_deprecated_function(self):
        old = textwrap.dedent(EXPORT.format("awards", "Award"))
        first, body = old.split("\n", 2)[1:]
        for note in ('    """Deprecated: use export_fields."""', "    warnings.warn('use export_fields', DeprecationWarning)"):
            files = {"app/a.py": "\n".join([first, note, body]), "app/b.py": EXPORT.format("fields", "Field")}
            self.assertEqual(self.rules(files), [], note)


BASE_FORM = """
class BaseForm:
    def clean(self, data):
        value = data.get("size")
        if value is None or value < self.least:
            raise ValueError("too small")
        return self.store(value, data["name"])

    def notes(self):
        raise NotImplementedError
"""


class ToldAtTheOther(Projects):
    def test_a_worse_template_the_other_way_round(self):
        """The search of a common template is not symmetric: the pair stays as it was found."""
        self.write({"app/a.py": BILL.format("bill", ""), "app/b.py": BILL.format("charge", "")})
        index = self.index()
        pair, = [pair for pair in rc_clones.compared_pairs(index, index.entries) if rc_clones.is_reported(pair)]
        self.assertIs(rc_clones.turned(index, pair).own, pair.other)
        with unittest.mock.patch.object(rc_clones, "Match", return_value=unittest.mock.Mock(region=None)):
            self.assertIs(rc_clones.turned(index, pair), pair)


class Candidates(unittest.TestCase):
    def test_long_functions_share_names_by_chance(self):
        """The longer the two, the more rare expressions, not only names, are to be in both."""
        for nodes, rare, deep, expected in ((60, 14, 0.1, True), (60, 12, 12, False), (600, 14, 3, False), (600, 14, 4, True),
                                            (3000, 180, 7, False), (3000, 20, 9, True)):
            own, other = unittest.mock.Mock(nodes=nodes), unittest.mock.Mock(nodes=nodes)
            pair = rc_clones_index.Pair(own, other, (5, 5), rare, deep, (100, 100), (100, 100))
            self.assertEqual(pair.is_candidate(rc_clones.THRESHOLDS), expected, (nodes, rare, deep))

    def test_a_feature_keeps_its_depth(self):
        unit, = units_of(ast.parse("def f(a):\n    return a.b(c) + a.b(c) + d.e(a.b(c).size)\n"), "x.py")
        named, bare = graph_features(ValueGraph(unit.parameters, unit.steps))
        self.assertEqual({depth_of(feature) for feature in named}, {0, 1, 2, 3})
        self.assertEqual({depth_of(feature) for feature in bare}, {2, 3})

    def test_only_the_functions_asked_for_are_read(self):
        units = units_of(ast.parse("def f(a):\n    return a\n\n\ndef g(a):\n    return -a\n"), "x.py")
        with unittest.mock.patch.object(python, "FunctionForm", wraps=python.FunctionForm) as form:
            self.assertEqual((units[1].parameters, len(units[1].steps), units[1].name), (("a",), 1, "g"))
        self.assertEqual(form.call_count, 1)


FILLED = """\
class {}:
    def __init__(self, branch, machine, account, options, logger, client, storage, host, report):
        super().__init__(branch)
{}


"""
FIELDS = ["client = options.get('client')", "host = host", "machine = None", "stage = options['stage']", "report = report", "branch = branch",
          "realm = settings.REALM", "storage = storage", "logger = options.get('logger')", "options = options"]


class ScatteredStatements(Projects):
    @staticmethod
    def filled(name, fields):
        return FILLED.format(name, "\n".join("        self." + field for field in fields))

    def test_fields_in_another_order_are_no_block(self):
        """Ten fields both classes fill, one here and one there among fields of its own."""
        moved = [FIELDS[place] for place in (4, 0, 2, 1, 3, 5, 7, 6, 8, 9)]
        for place in (0, 2, 5, 8, 10, 13):
            moved.insert(place, "extra{0} = read{0}(branch)".format(place))
        self.assertEqual(self.find({"app/a.py": self.filled("Cards", moved), "app/b.py": self.filled("Desks", FIELDS)}), [])

    def test_the_same_order_is_told(self):
        """More lines on one side say nothing: they can be the writing alone."""
        finding, = self.find({"app/a.py": self.filled("Cards", [field.replace("options.get(", "options.get(\n            ") for field in FIELDS]),
                              "app/b.py": self.filled("Desks", FIELDS)})
        self.assertIn("Desks.__init__ is the same code as Cards.__init__", finding.message)

    def test_statements_in_a_row(self):
        calls = "one(a)|two(a.x)|three(a, 1)|four(a.y)|five(a, 2)|six(a.z)".split("|")
        gaps = "for row in a.rows:|    read(row)|with a.lock:|    write(a)|while a.busy:|    wait()|if a.bad:|    raise Wrong(a)|try:|    stop(a)|finally:|    close(a)".split("|")
        own = unit("def f(a):\n    " + "\n    ".join(calls))
        for places, expected in (((1, 2, 3, 4, 5), True), ((2, 4), False), ((1, 5), False), ((), False)):   # after which of them other work stands
            lines, others = [], iter(zip(gaps[:8:2], gaps[1:8:2]))
            for number, call in enumerate(calls, 1):
                lines.append(call)
                if number in places:
                    lines.extend(next(others, ("log(a.w[{}])".format(number), "a.count = a.w[{}] + 1".format(number))))
            found = Match(own.steps, unit("def f(a):\n    " + "\n    ".join(lines)).steps)
            self.assertEqual(len(found.pairs), 6)
            self.assertEqual(rc_clones.is_scattered(found, found.whole), expected, places)


OWNED = """\
        branch = Branch.objects.filter(id=branch_id, owner=request.user).first()
        if branch is None:
            raise NotFound("branch")
"""
ASKED = """\
    def {0}(self, machine):
        self.logger.info("asking %s for {0}", machine.name)
        answer = self.session.get(self.url("{0}", machine), timeout=self.timeout)
        if answer.status_code == 404:
            raise MachineNotFound(machine.uuid)
        if answer.status_code >= 500:
            self.logger.warning("platform is down: %s", answer.status_code)
            raise PlatformDown(answer.text)
        for row in answer.json().get("rows") or []:
            if row["uuid"] == machine.uuid:
                return row["{0}"]
        self.logger.info("no {0} for %s", machine.name)
        return None

"""
SHORT = """\
    def close(self):
        self.session.close()
        self.session = None

    def rows(self, machine):
        found = self.ask(machine)
        return Response({0}Rows(found.{1}, many=True).data)

    def {1}_only(self, row):
        return row.{1}.first(self.{1})
"""


class EveryCopyIsCounted(Projects):
    def helper_and_places(self, count):
        """A helper in two classes and its lines written out in others, where one line stands between nothing and work of their own."""
        views = ["class {0}View(View):\n    def get_branch(self, request, branch_id):\n{1}        return branch\n".format(name, OWNED) for name in ("Desk", "Card")]
        views += ["class {0}View(View):\n    def work{1}(self, request, branch_id):\n{2}        rows = {0}.objects.filter(branch=branch).order_by('{0}')\n"
                  "        return Response({0}Serializer(rows, many=True).data, status={1})\n".format("Place" + "abcdefgh"[number], number, OWNED) for number in range(count)]
        views.append("class Other(View):\n    def get(self, request, branch_id):\n        branch = Branch.objects.filter(id=branch_id, owner=request.user).first()\n"
                     "        return Response(branch)\n")
        return "\n\n".join(views)

    def test_a_helper_written_out_elsewhere(self):
        source = self.helper_and_places(6)
        finding, = self.find({"app/views.py": source})
        self.assertEqual((len(finding.copies), len(finding.further)), (0, 6))
        self.assertIn("; 6 more copies: PlaceaView.work0 (app/views.py:", finding.message)
        self.assertTrue(finding.message.endswith(" ...."), finding.message)
        self.assertEqual(finding.message.count("View.work"), 3)
        self.assertEqual(finding.full_message().count("View.work"), 6)
        rows = source.splitlines()
        self.assertTrue(all("Branch.objects.filter" in rows[line - 1] for _, line in finding.further))

    def test_the_command_names_all(self):
        self.write({"app/views.py": self.helper_and_places(5)})
        with contextlib.redirect_stdout(io.StringIO()) as printed, unittest.mock.patch.object(sys, "argv", ["clones", ".", "--no-cache"]):
            rc_clones.main()
        self.assertEqual(printed.getvalue().count("View.work"), 5)

    def test_a_longer_function_with_the_same_lines(self):
        """The third constructor has fields of its own: the finding about the other two counts it."""
        same = "".join("        self.{0} = {0}\n".format(name) for name in ("branch", "machine", "account", "options")) \
            + "        self.client = Client(branch.address, options.timeout)\n        self.logger = get_logger(branch.name)\n"
        source = "class {0}({0}Base):\n    def __init__(self, branch, machine, account, options):\n{1}{2}"
        findings = self.find({"app/a.py": source.format("Auth", same, ""), "app/b.py": source.format("Card", same, ""), "app/c.py": source.format(
            "Booking", same, "        self.slots = plan(branch, 5)\n        self.errors = collect(options.rows)\n        self.dates = days(branch.realm)\n")})
        self.assertTrue(findings)
        for finding in findings:
            self.assertIn("; 1 more copy: ", finding.message)

    def test_every_method_of_a_class(self):
        """Two long methods make it sure, the short ones of the same name are counted with them."""
        source = "class {0}Client:\n" + ASKED.format("power") + ASKED.format("network") + SHORT
        found = self.find({"app/a.py": source.format("Desk", "desks"), "app/b.py": source.format("Card", "cards")})
        finding, = [finding for finding in found if finding.level == rc_clones.SURE]
        self.assertIn(": 4 of 5 methods (power, network, close ...)", finding.message)

    def test_classes_keep_their_list(self):
        source = "class {0}Client:\n" + ASKED.format("power") + ASKED.format("network") + SHORT
        finding = self.find({"app/{}.py".format(name): source.format(name.title(), name + "s") for name in ("desk", "card", "mail", "file", "shop", "room")})[0]
        self.assertIn("; 4 more copies: ", finding.message)
        self.assertEqual((finding.message.count("Client ("), finding.full_message().count("Client (")), (3, 4))


PARCEL = """\
        if self.pages and name.lower().endswith(".pdf"):
            entry["pages"] = self.pages
        answer = self.ask("POST", "{}", json=dict(files=[entry], tier=self.tier, mode="scan" if self.scan else "auto")).json()
"""
SHARED = ["watch(self.owner, name, entry, kind=self.kind, at=now(), size=measure(self.path, 5))",
          "self.until = first_of(self.timeout, self.owner.timeout, now() + self.pause * self.tries)",
          "self.told[name] = describe(entry, self.path, self.tier, self.kind.title(), limit=self.limit)",
          "send(self.owner.mail, subject=name, text=self.text.format(name, self.tier), kind=self.kind)",
          "self.sums.append(count(entry, self.rows, self.kind) + count(entry, self.more, self.tier))"]
WORK_BETWEEN = {"jobs": ["first = start(a.one)", "spent(1)", "for row in a.rows:\n            self.turn(row, 7)", "close(first)", "self.kept = a.kept[1:]", "return pack(first)"],
              "tasks": ["held = a.wide[3:]", "held.extend(a.more)", "while a.busy():\n            rest(2)", "with a.lock:\n            a.free()", "del a.kept", "return a.last"]}


class PartsOfAScatteredPair(Projects):
    @staticmethod
    def loader(word, parcel):
        """The shared statements one by one between other work, these lines between two of them, then more other work."""
        lines = ["        " + line for both in zip(WORK_BETWEEN[word], SHARED) for line in both]
        lines[4:4] = ["        " + WORK_BETWEEN[word][-2]] + parcel.splitlines()
        more = ["        self.{0}{1} = {0}(a.{0}{1}, {1}) + {1} * a.{0}".format(word, number) for number in range(6)] if word == "jobs" else [
            "        with a.{0}{1} as {0}{1}:\n            {0}(a, {0}{1}.rows[{1}:], {0}{1})".format(word, number) for number in range(6)]
        return "    def load_{}(self, a, name, entry):\n{}\n".format(word, "\n".join([*lines, *more, "        " + WORK_BETWEEN[word][-1]]))

    def test_the_connected_part_is_told(self):
        """Two long functions share statements here and there, too many places differ for one function: three in the middle are
        one work."""
        self.write({"app/reader.py": "class Reader:\n" + self.loader("jobs", PARCEL.format("/jobs")) + "\n" + self.loader("tasks", PARCEL.format("/tasks"))})
        with unittest.mock.patch.object(rc_clones, "connected_part", return_value=None):
            self.assertEqual(self.find(), [])
        finding, = self.find()
        rows = Path("app/reader.py").read_text(encoding="utf-8").splitlines()
        self.assertEqual("\n".join(rows[finding.lines[0] - 1:finding.lines[1]]) + "\n", PARCEL.format("/tasks"))
        self.assertIn("1 place differs: '/jobs' -> '/tasks'", finding.message)

    def test_the_clear_pair_wins(self):
        """One saves more nodes with twelve places that differ, around or on the lines of one that is clear."""
        def finding(lines, saved, holes, statements):
            region = unittest.mock.Mock(saved=saved, holes=[None] * holes, statements=statements, own_lines=lines, other_lines=lines)
            made = unittest.mock.Mock(code="DUPLICATE_BLOCK", lines=lines, covered=[lines])
            made.pair.own.file, made.pair.match.region = "app/a.py", region
            return made
        wide, clear = finding((681, 714), 34, 12, 14), finding((696, 702), 24, 1, 3)
        self.assertEqual(rc_clones.without_overlap([wide, clear]), [clear, wide])
        self.assertEqual(rc_clones.without_overlap([finding((694, 706), 34, 12, 14), clear]), [clear])
        larger = finding((681, 714), 80, 2, 14)
        self.assertEqual(rc_clones.without_overlap([clear, larger]), [larger])


class LineOfTheDef(Projects):
    def test_a_decorator_is_not_the_place(self):
        body = EXPORT.format("{0}", "{1}")
        self.write({"app/a.py": "import functools\n\n\n@functools.cache\n" + body.format("awards", "Award").lstrip(),
                    "app/b.py": "@functools.cache\n@functools.wraps(print)\n" + body.format("fields", "Field").lstrip()})
        finding, = self.find()
        rows = {path: Path(path).read_text(encoding="utf-8").splitlines() for path in ("app/a.py", "app/b.py")}
        record = finding.record()
        for file, line in ((record["file"], record["line"]), (record["other_file"], record["other_line"])):
            self.assertTrue(rows[file][line - 1].startswith("def "), rows[file][line - 1])
        self.assertIn("in {}:{}".format(record["other_file"], record["other_line"]), finding.message)
        self.assertTrue(finding.text().startswith("{}:{} ".format(record["file"], record["line"])))

    def test_a_changed_decorator_changes_the_function(self):
        self.commit({"app/a.py": "@one\ndef work(a):\n    return a.size\n"})
        self.write({"app/a.py": "@two\ndef work(a):\n    return a.size\n"})
        self.assertEqual([entry.name for entry in rc_clones.changed_entries(self.index(), "HEAD")], ["work"])


OVERDUE_LOOP = '''def overdue_rows(orders, today, limit):
    rows = []
    for order in orders:
        days = (today - order.created_at.date()).days
        if {test}:
            {then}
    rows.sort(key=lambda row: row["days"], reverse=True)
    return rows
'''
OVERDUE_ROW = 'rows.append({"customer": order.customer.name, "email": order.customer.email, "days": days})'
OVERDUE_CALL = '''def late_customers(orders, today, limit):
    rows = [
        {"customer": order.customer.name, "email": order.customer.email, "days": (today - order.created_at.date()).days}
        for order in orders if (today - order.created_at.date()).days > limit]
    rows.sort(key=lambda row: row["days"], reverse=True)
    return rows
'''


class RewrittenFunctions(Projects):
    """Two whole functions that are equal after the rewritings are as sure as equal text."""
    LOOP = OVERDUE_LOOP.replace("{test}", "days > limit").replace("{then}", OVERDUE_ROW)
    TURNED = OVERDUE_LOOP.replace("{test}", "days <= limit").replace("{then}", "continue\n        " + OVERDUE_ROW)

    def rules_in_a_branch(self, old, new):
        self.commit({"app/billing.py": old})
        self.write({"app/reports.py": new})
        return [(finding.rule_id.split("/")[1], finding.pair.own.file, len(finding.pair.match.region.holes)) for finding in self.find(base="HEAD")]

    def test_both_directions(self):
        for loop in (self.LOOP, self.TURNED):
            for old, new in ((loop, OVERDUE_CALL), (OVERDUE_CALL, loop)):
                self.assertEqual(self.rules_in_a_branch(old, new), [("possible-copy", "app/reports.py", 0)])

    def test_a_place_that_differs_is_no_sure_copy(self):
        for old, new in (("> limit]", ">= limit]"), ("customer.email", "customer.phone")):
            found = self.rules_in_a_branch(self.LOOP, OVERDUE_CALL.replace(old, new))
            self.assertFalse({"function-copy", "possible-copy"} & {rule for rule, _, _ in found})

    def test_a_short_one_is_a_whole_copy(self):
        loop = "def tags(path):\n    found = []\n    with open(path, encoding=\"utf-8\") as lines:\n        for line in lines:\n" \
            "            if not line.startswith(\"#\"):\n                found.append(line.split(\":\", 1)[0])\n    return found\n"
        call = "def names(path):\n    with open(path, encoding=\"utf-8\") as lines:\n" \
            "        return [line.split(\":\", 1)[0] for line in lines if not line.startswith(\"#\")]\n"
        self.assertEqual(self.rules_in_a_branch(loop, call), [("possible-copy", "app/reports.py", 0)])

    def test_an_old_pair_is_not_told_again(self):
        self.commit({"app/billing.py": self.LOOP, "app/reports.py": OVERDUE_CALL})
        self.write({"app/reports.py": "import json\n\n\n" + OVERDUE_CALL.replace("order", "item")})
        self.assertEqual(self.find(base="HEAD"), [])


class VersionsOfAnInterface(Projects):
    def test_what_is_two_versions(self):
        for own, other, expected in (
                ("shop/v1/orders.py", "shop/v2/orders.py", True), ("shop/v2/orders.py", "shop/v2beta1/orders.py", True), ("shop/api_v1/a.py", "shop/api_v2/a.py", True),
                ("shop/orders_v1.py", "shop/orders_v2.py", True), ("shop/v1.py", "shop/v2.py", True), ("shop/orders_v1.py", "shop/rows_v2.py", False),
                ("shop/v1/orders.py", "shop/v2/rows.py", False), ("shop/v1/orders.py", "shop/orders.py", False), ("shop/2024/a.py", "shop/2025/a.py", False),
                ("shop/v1/a.py", "shop/v1/a.py", False), ("dev1/a.py", "dev2/a.py", False), ("shop/a/v1.py", "shop/b/v1.py", False)):
            self.assertEqual(report.are_two_versions(own, other), expected, (own, other))

    def test_a_new_version_of_old_code(self):
        source = EXPORT.format("awards", "Award")
        self.commit({"shop/v1/orders.py": source})
        for path, expected in (("shop/v2/orders.py", 0), ("shop/rows/orders.py", 1)):
            self.write({path: source})
            self.assertEqual(len(self.find(base="HEAD")), expected, path)
            os.remove(path)


class CandidatesOfAProject(Projects):
    def test_both_ways_to_search_find_every_candidate(self):
        code = RandomCode(3)
        bodies = []
        for number in range(90):
            old = code.random.choice(bodies) if bodies and code.random.random() < 0.6 else []
            bodies.append([line for line in old if code.random.random() < 0.8] + [code.statement() for _ in range(code.random.randrange(1, 6))])
        self.write({"app/part{}.py".format(part): "\n\n".join("def work_{}_{}(a, b, c):\n{}".format(part, number, "\n".join(body))
                                                           for number, body in enumerate(bodies[part::9])) + "\n" for part in range(9)})
        index, limits, least = self.index(), rc_clones.THRESHOLDS, 10
        entries = index.entries
        probes = [entry for entry in entries if entry.nodes >= least]
        near = [pair for place, own in enumerate(probes) for other in probes[:place]
                if (pair := rc_clones_index.compare(index, own, other)).is_candidate(limits)]

        def names(pairs):
            return {frozenset((pair.own.name, pair.other.name)) for pair in pairs}
        self.assertGreater(len(near), 50)
        self.assertLess(len(near), len(probes) * (len(probes) - 1) / 4)
        for few_probes in (0, 1):
            with unittest.mock.patch.object(rc_clones_index, "FEW_PROBES", few_probes):
                pairs = list(rc_clones_index.candidate_pairs(index, probes, limits, least))
            self.assertEqual((len(pairs), names(pairs)), (len(near), names(near)))
        # some of them are near only because one is a part of the other
        self.assertTrue([pair for pair in near if pair.score < limits["candidate_score"] and pair.bare_score < limits["candidate_bare_score"]
                         and pair.rare < limits["candidate_rare"]])


class Intent(Projects):
    """Likely copies that share the frame only (clones/intent.py)."""
    MEMBERS = """
class {0}Api:
    def {1}(self, group, user):
        members = self.cache.get(self.key_of(group), default=set())
        {2}
        self.cache.set(self.key_of(group), members, timeout=self.timeout)
        {3}
"""
    LISTS = """
class {0}:
    def parameters(self, view):
        return {3}[
            dict(name="{1}", required=False, location="query", schema=text("{2}")),
            dict(name="{1}_id", required=False, location="query", schema=number("{2}")),
            dict(name="{1}_all", required=False, location="query", schema=flag("{2}")),
        ]
"""

    def test_opposite_operations(self):
        opposite = {"app/a.py": self.MEMBERS.format("Add", "add_member", "members.add(user)", "return True"),
                    "app/b.py": self.MEMBERS.format("Drop", "remove_member", "members.remove(user)", "return user in members")}
        self.assertEqual([finding.message for finding in self.find(opposite)], [])
        same = {path: text.replace("add_member", "keep").replace("remove_member", "hold").replace("members.add", "members.first")
                .replace("members.remove", "members.last") for path, text in opposite.items()}
        self.assertEqual([finding.level for finding in self.find(same)], [0])   # the same frame, no opposite words

    def test_opposite_operations_with_much_in_common(self):
        """One place differs in many equal nodes: one function with an argument, whatever the names say."""
        body = self.MEMBERS.replace("return", "self.log(group, user, self.timeout, self.key_of(group), len(members))\n        return")
        found = self.find({"app/a.py": body.format("Add", "add_member", "members.update_of(user, True)", "return members"),
                           "app/b.py": body.format("Drop", "remove_member", "members.update_of(user, False)", "return members")})
        self.assertEqual([finding.code for finding in found], ["DUPLICATE_FUNCTION"])

    def test_declarations(self):
        for start in ("", "self.common(view) + "):
            self.assertEqual(self.find({
                "app/a.py": self.LISTS.format("Chapter", "chapter", "Chapter of the book", start),
                "app/b.py": self.LISTS.format("Theme", "theme", "Theme of the book", start)}), [], start)

    def test_work_that_looks_like_a_declaration(self):
        for line in ('session.execute("delete {0} where owner = %s", (user.pk, team.pk))',
                     'client.post("/{0}/create", dict(user=user.pk, team=team.pk))'):
            first, second = ("def send_{0}(session, client, user, team):\n".format(names[0]) + "".join(
                "    " + line.format(name) + "\n" for name in names) for names in (("users", "teams", "rights"), ("items", "teams", "rights")))
            self.assertEqual(len(self.find({"app/a.py": first, "app/b.py": second})), 1, line)

    def test_work_before_the_declared_list(self):
        body = """
def rows_{0}(order, user, rank):
    return total_rows(order, user, order.owner.plan) + sorted(order.lines, key=user.rank) + [dict(name="{0}", rank=1, wide=True)]
"""
        self.assertEqual(len(self.find({"app/a.py": body.format("city"), "app/b.py": body.format("street")})), 1)

    def test_opposite_classes(self):
        """class AddFile and class RemoveFile with a run() each, and with two methods that are alike."""
        run = """
    def run(self, request, pk):
        item = self.items.get(pk=pk, team=request.team)
        self.log(request.user, "{0}", item.pk)
        item.{0}(request.user)
        return self.answer(item, "{0}")
"""
        undo = """
    def undo(self, days):
        for row in self.history(days):
            if row.is_done and row.kind == "{0}":
                row.{0}_back(self.clock.now(), days)
                self.count += row.size
"""
        for names, body in (("run", run), ("run and undo", run + undo)):
            texts = ["class {}File:\n".format(name) + body.format(word) for name, word in (("Add", "add"), ("Remove", "remove"))]
            opposite = {"app/a.py": texts[0], "app/b.py": texts[1]}
            self.assertEqual([finding.message for finding in self.find(opposite)], [], names)
            plain = {path: text.replace("AddFile", "RedFile").replace("RemoveFile", "BlueFile") for path, text in opposite.items()}
            self.assertEqual(len(self.find(plain)), 1, names)

    def test_opposite_calls_say_nothing_of_the_function(self):
        body = """
def report_{0}(report, day, rows):
    lines = [row.title.strip() for row in rows if row.day == day and row.title]
    report.{1}(day)
    report.write("{0}", "\\n".join(lines), day.isoformat())
    return len(lines)
"""
        self.assertEqual(len(self.find({"app/a.py": body.format("users", "set_status"),
                                        "app/b.py": body.format("items", "clear_cache")})), 1)

    def test_a_change_in_one_of_two_opposite_functions(self):
        body = """
def {0}(request, pk):
    item = get_object_or_404(Item, pk=pk, team=request.team)
    if not item.is_ready{2}:
        raise NotReady(item.pk)
    {1}
    return redirect("items", item.pk)
"""
        self.commit({"app/a.py": body.format("archive", "item.archive(request.user)", ""),
                     "app/b.py": body.format("unarchive", "item.unarchive(request.user, now())", "")})
        changed = body.format("archive", "item.archive(request.user)", " or item.lock_of(request.user, item.pk)")
        self.assertEqual([finding.sub_rule for finding in self.find({"app/a.py": changed}, base="HEAD")], ["copy-not-changed"])

    def test_names(self):
        for name, other, expected in (("archive", "unarchive", True), ("AddFile", "RemoveFile", True), ("add_user", "add_group", False),
                                      ("address", "remove", False), ("put_card", "get_card", False)):
            self.assertEqual(intent.are_opposite_names(name, other), expected, (name, other))


class ChangedLines(Projects):
    def test_lines_and_gaps(self):
        name = 'app/a "b" c.py'
        self.commit({name: "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\n", "app/other.py": "x = 1\n"})
        self.write({name: "a = 1\nb = 9\nc = 3\ne = 5\n++ f\n", "app/other.py": "x = 1\n\n\ny = 2\n"})
        self.assertEqual(dict(rc_clones.changed_lines("HEAD")), {name: {2, 3, 5}, "app/other.py": {2, 3, 4}})


USERS_OF_THE_CLASSES = {"app/pages.py": "from app import base, own\n\nUSED = base.Base, base.BaseForm, own.Own\n"}   # a class nobody uses is told another way


class Overrides(Projects):
    def setUp(self):
        super().setUp()
        self.write(USERS_OF_THE_CLASSES)

    def test_override_without_a_difference(self):
        body = BASE_FORM.split("    def notes")[0].replace("class BaseForm:", "class Own(BaseForm):")
        found = self.find({"app/base.py": BASE_FORM, "app/own.py": "from app.base import BaseForm\n" + body})
        self.assertEqual([finding.text() for finding in found], [
            "app/own.py:4 [DUPLICATE_FUNCTION] Own.clean repeats BaseForm.clean in app/base.py:3, which it overrides, without "
            "a difference. Fix: delete the method: the class inherits it. Rule: DUPLICATE_FUNCTION/override."])

    def test_override_with_the_opposite_condition_in_a_long_method(self):
        lines = "".join("        if parser.get('images', {0!r}, '') == '':\n            return False\n".format(name) for name in ("kernel", "initrd", "boot", "root", "disk", "cd", "live", "net"))
        body = "    def finds(self, url):\n        parser = self.parser_of(url)\n" + lines + "        if parser.get('general', 'arch', ''){} in ['arm', 'armhfp']:\n            return False\n        return parser\n"
        found = self.find({"app/base.py": "class Base:\n" + body.format(""), "app/own.py": "from app.base import Base\n\n\nclass Own(Base):\n" + body.format(" not")})
        self.assertEqual([finding.sub_rule for finding in found], ["override"])
        self.assertIn("differ", found[0].message)
        self.assertNotIn("delete", found[0].fix)

    def test_override_that_is_called_or_works_another_way(self):
        """The same statements, but the method cannot be deleted: another order of calls, async, other parameters."""
        body = "    def close(self, order, limit=10):\n        rows = []\n        for row in order.rows:\n            if row.size > limit:\n                rows.append(row.name)\n        self.lock(rows)\n        self.send(order, rows)\n        return rows\n"
        calls = "        self.lock(rows)\n        self.send(order, rows)\n"
        for new, note in ((body.replace(calls, "        self.send(order, rows)\n        self.lock(rows)\n"), "the statements stand in another order"),
                          (body.replace("def", "async def"), "only one of the two is async def"),
                          (body.replace("limit=10", "limit=10, *rest"), "the parameters differ"),
                          (body.replace("order", "bill"), "the parameters differ")):
            with self.subTest(note):
                found = self.find({"app/base.py": "class Base:\n" + body, "app/own.py": "from app.base import Base\n\n\nclass Own(Base):\n" + new})
                self.assertEqual([finding.sub_rule for finding in found], ["override"])
                self.assertIn(", " + note, found[0].message)
                self.assertEqual(found[0].fix, "delete the method when what differs is not meant; else say why it is there")
        added = "    def close(self, order, limit=10):\n        self.count += 1\n        self.seen.append(order)\n" + body.partition("\n")[2].replace(calls, "        self.send(order, rows)\n        self.lock(rows)\n")
        found = self.find({"app/base.py": "class Base:\n" + body, "app/own.py": "from app.base import Base\n\n\nclass Own(Base):\n" + added})
        self.assertFalse([finding.fix for finding in found if "super()" in finding.fix])

    def test_the_order_is_told_only_where_it_can_be_seen(self):
        first = "def load(url, db):\n    rows = []\n    total = 0\n    for item in db.items(url):\n        if item.size > 10 and item.is_open:\n            rows.append(item.name)\n            total += item.size\n    db.lock(url)\n    db.send(rows, total)\n    return rows\n"
        for second, is_told in ((first.replace("    rows = []\n    total = 0\n", "    total = 0\n    rows = []\n"), False),
                                (first.replace("    db.lock(url)\n    db.send(rows, total)\n", "    db.send(rows, total)\n    db.lock(url)\n"), True)):
            with self.subTest(is_told):
                found = self.find({"app/one.py": first, "app/two.py": second})
                self.assertEqual([", the statements stand in another order" in finding.message for finding in found], [is_told])

    def test_a_module_copy_says_what_is_not_equal(self):
        plain = "\n\n".join("def {0}(url, db):\n    rows = db.{0}(url)\n    for row in rows:\n        if row.is_{0}:\n            db.keep(row, url)\n            db.count(row, '{0}')\n    db.done(url, '{0}')\n    return rows.total\n".format(name) for name in ("paid", "sent", "lost"))
        method = "    def {0}(self, order):\n        for row in order.rows:\n            if row.is_{0}:\n                self.keep(row, order)\n                self.count(row, '{0}')\n        self.done(order, '{0}')\n        return order.total\n"
        text = plain + "\n\nclass Orders:\n" + "\n".join(method.format(name) for name in ("first", "second", "third"))
        for new, unlike, fix in ((text, "", "import them from app/one.py instead of keeping copies"),
                                 (text.replace("'third'", "'other'"), "; not equal: Orders", "keep the shared code in one module and import it in both"),
                                 (text + "\n    def more(self):\n        return self.rows\n", "; not equal: Orders", "keep the shared code in one module and import it in both"),
                                 ("from app.one import lines\n\n\n" + text.replace("'third'", "'other'"), "; not equal: Orders",
                                  "app/two.py already imports app/one.py: take the shared code from there")):
            with self.subTest(unlike):
                found = [finding for finding in self.find({"app/one.py": text, "app/two.py": new}) if finding.sub_rule == "module-copy"]
                self.assertEqual([finding.fix for finding in found], [fix])
                self.assertEqual("; not equal: Orders." in found[0].message, bool(unlike))

    def test_a_module_whose_functions_all_differ(self):
        """The mixed case is above: it says repeat and names the ones that are not equal."""
        one = "\n\n".join("def {0}(url, db):\n    rows = db.{0}(url)\n    for row in rows:\n        if row.is_{0}:\n            db.keep(row, url)\n            db.count(row, '{0}')\n    db.done(url, '{0}')\n    return rows.total\n".format(name) for name in ("paid", "sent", "lost"))
        (message,) = [finding.message for finding in self.find({"app/one.py": one, "app/two.py": one.replace("db.done", "db.close")}) if finding.sub_rule == "module-copy"]
        self.assertTrue(message.startswith("3 functions of this file are similar to app/one.py: "), message)
        self.assertTrue(message.endswith("; none of them is equal."), message)

    def test_the_base_an_import_names(self):
        """A class of the project with the same name is not the base when the import leads to a library or to a module without it."""
        body = BASE_FORM.split("    def notes")[0].replace("class BaseForm:", "class Own({}):")
        other = "class BaseForm:\n    size = 2\n\n\n"
        for name, files, start, base, is_base in (
                ("the module itself", {}, "from app.old.forms import BaseForm\n\n\n", "BaseForm", True),
                ("a library", {}, "from somelib.forms import BaseForm\n\n\n", "BaseForm", False),
                ("a module without it", {"app/forms.py": "SIZE = 1\n"}, "from app import forms\n\n\n" + other, "forms.BaseForm", False),
                ("a module that hands it on", {"app/forms.py": "from app.old.forms import BaseForm\n"}, "from app import forms\n\n\n" + other, "forms.BaseForm", True),
                ("a package that hands it on", {"app/old/__init__.py": "from .forms import BaseForm\n"}, "from app.old import BaseForm\n\n\n", "BaseForm", True),
                ("a relative import", {}, "from .old import forms\n\n\n" + other, "forms.BaseForm", True)):
            with self.subTest(name):
                found = self.find({"app/forms.py": "", "app/old/__init__.py": "", "app/old/forms.py": BASE_FORM, **files, "app/own.py": start + body.format(base)})
                self.assertEqual("override" in [finding.sub_rule for finding in found if finding.pair.own.name == "Own.clean"], is_base)

    def test_override_that_adds_to_a_copy(self):
        body = BASE_FORM.split("    def notes")[0].replace("class BaseForm:", "class Own(BaseForm):").replace(
            "        value = data", "        self.log(data, 'own')\n        self.count += 1\n        value = data")
        found = self.find({"app/base.py": BASE_FORM, "app/own.py": "from app.base import BaseForm\n" + body})
        self.assertEqual([(finding.sub_rule, finding.fix) for finding in found],
                         [("override", "call super().clean() and keep only what is added")])
        self.assertIn("lines 7-10 of Own.clean repeat BaseForm.clean", found[0].message)

    def test_override_with_a_place_that_differs(self):
        body = BASE_FORM.split("    def notes")[0].replace("class BaseForm:", "class Own(BaseForm):").replace("self.least", "self.lowest")
        self.assertNotIn("self.least", body)
        found = self.find({"app/base.py": BASE_FORM, "app/own.py": "from app.base import BaseForm\n" + body})
        self.assertEqual([(finding.sub_rule, finding.pair.own.name, finding.fix) for finding in found],
                         [("override", "Own.clean", "give what differs a method of its own and override only that one")])

    def test_call_of_super_is_silent(self):
        self.assertEqual(self.rules({"app/base.py": BASE_FORM, "app/own.py": """
            from app.base import BaseForm
            class Own(BaseForm):
                def clean(self, data):
                    self.log(data)
                    return super().clean(data)
            """}), [])


CLIENT = """
class {0}Client:
    timeout = 30
    retries = 3
    address = "{1}"

    def __init__(self, session, token):
        self.session = session
        self.token = token

    def headers(self):
        return {{"Authorization": "Bearer " + self.token, "Accept": "application/json"}}

    def fetch(self, path, **query):
        answer = self.session.get(self.address + path, params=query, headers=self.headers(), timeout=self.timeout)
        answer.raise_for_status()
        return answer.json()["data"]

    def pages(self, path):
        page = 1
        while True:
            rows = self.fetch(path, page=page)
            if not rows:
                return
            yield from rows
            page += 1
"""


class Classes(Projects):
    def test_class_that_repeats_another_one(self):
        found = self.find({"app/a.py": CLIENT.format("Jira", "https://jira"), "app/b.py": CLIENT.format("Git", "https://git")})
        self.assertEqual([(finding.code, finding.sub_rule) for finding in found], [("DUPLICATE_CLASS", "class-copy")])
        self.assertIn("class GitClient repeats class JiraClient in app/a.py: 4 of 4 methods (__init__, headers, fetch ...)"
                      " and the fields, 1 place differs: 'https://jira' -> 'https://git'", found[0].message)

    def test_class_inside_a_function_or_a_block(self):
        """Such a class is not in the list of classes of its file: the lines of its methods stand for it."""
        for name, head in (("function", "def make_client():\n"), ("with", "with open_session() as opened:\n")):
            with self.subTest(name):
                inner = head + textwrap.indent(CLIENT.format("Git", "https://git"), "    ")
                found = self.find({"app/a.py": CLIENT.format("Jira", "https://jira"), "app/b.py": inner})
                copy, = [finding for finding in found if finding.sub_rule == "class-copy"]   # of the function around the class more may be told
                first = inner[:inner.index("def __init__")].count("\n") + 1
                self.assertEqual(copy.lines, (first, inner.rstrip().count("\n") + 1))

    def test_shared_methods_of_two_classes(self):
        more = "\n    def report(self, rows):\n" + "".join(
            "        self.session.put(self.address + 'r{0}', json=rows[{0}:], proxies=load_{0}(rows))\n".format(n) for n in range(9))
        found = self.find({"app/a.py": CLIENT.format("Jira", "https://jira") + more.replace("report", "one").replace("put", "x"),
                           "app/b.py": CLIENT.format("Git", "https://git")})
        self.assertEqual([finding.sub_rule for finding in found], ["class-copy"])

    def test_one_class_or_a_shared_base(self):
        """One of the classes can go only when it has nothing of its own: no other base, no other method."""
        first, second = CLIENT.format("Jira", "https://jira"), CLIENT.format("Git", "https://git")
        shared = "move the shared methods and fields to a base class or mixin of both"
        for name, other, fix in (
                ("same", second, "keep one class, what differs is an argument or a field of a subclass"),
                ("other base", second.replace("GitClient", "GitClient(Paged)"), shared),
                ("one method more", second + "\n    def close(self):\n        self.session.close(self.address, force=True)\n",
                 shared)):
            with self.subTest(name):
                self.assertEqual([finding.fix for finding in self.find({"app/a.py": first, "app/b.py": other})], [fix])

    def test_a_class_that_waits_and_one_that_does_not(self):
        first = CLIENT.format("Jira", "https://jira")
        found = self.find({"app/a.py": first, "app/b.py": CLIENT.format("Git", "https://git").replace("    def ", "    async def ").replace("async def __init__", "def __init__")})
        copy, = [finding for finding in found if finding.sub_rule == "class-copy"]
        self.assertIn(", only one of the two is async def", copy.message)
        self.assertEqual(copy.fix, "move the rule itself, without the waiting, to one function and call it in both classes")

    def test_a_pair_of_methods_with_two_names_shows_both(self):
        """Only the name of this class was told: the reader looked for a method of that name in the other one and found none."""
        first = CLIENT.format("Jira", "https://jira")
        for new_name, shown in (("fetch", "fetch"), ("loaded", "loaded = fetch")):
            with self.subTest(new_name):
                found = self.find({"app/a.py": first, "app/b.py": CLIENT.format("Git", "https://git").replace("def fetch(", "def {}(".format(new_name))})
                copy, = [finding for finding in found if finding.sub_rule == "class-copy"]
                self.assertIn(" (__init__, headers, {} ...)".format(shown), copy.message)

    def test_lines_that_end_a_loop_around_them(self):
        """A continue cannot be moved out of its loop: the function of the lines says whether to go on."""
        lines = """            low = (out or "").lower().strip().replace(limit, "")
            size = len(low) + tries * 3 - limit_of(low, out)
            if code != 0 or "429" in low or "rate limit" in low or size > 90:
                if tries < limit:
                    wait(tries * 2, low, size)
                    tries += 1
                    {}
            send(low, size, tries)
"""
        for end, note in (("continue", "; it returns whether the loop goes on, the break or continue stays in the loop"), ("size += 1", "")):
            with self.subTest(end):
                own = "def ask(rows, limit, tries):\n    for part in rows:\n        for out, code in part.items():\n" + lines.format(end) + "    return tries\n"
                other = "def send_all(client, rows, limit):\n    tries = client.first(rows)\n    with client.open(limit) as sent:\n        while sent.is_open:\n            out, code = sent.read(7)\n" \
                    + lines.format(end) + "            keep_all(rows, low, 7)\n        client.report(sent, 'x')\n    client.done([row.name for row in rows if row.is_new])\n    return client.total(rows)\n"
                found = self.find({"app/a.py": own, "app/b.py": other})
                self.assertEqual({finding.fix.partition("both places")[2] for finding in found if finding.fix.startswith("move these lines")}, {note})

    def test_assignment(self):
        self.assertEqual(rc_clones.best_assignment([[1, 9, 2], [9, 8, 1]]), {0: 1, 1: 0})
        self.assertEqual(rc_clones.best_assignment([[1, 9], [9, 8], [3, 3]]), {0: 1, 1: 0})
        self.assertEqual(rc_clones.best_assignment([]), {})


class Parts(Projects):
    HELPER = """
    def due_rows(account, today):
        rows = Invoice.objects.filter(account=account, paid=False, due__lt=today).select_related("customer")
        late = [row for row in rows if (today - row.due).days > account.grace and not row.customer.is_blocked]
        return sorted(late, key=lambda row: row.due)
    """

    def test_function_that_has_the_work_of_a_helper(self):
        found = self.find({"app/a.py": self.HELPER, "app/b.py": """
            def send_reminders(shop, now, mailer):
                if not shop.is_open or mailer.is_paused(shop.id):
                    return 0
                shop.last_run = now
                shop.save(update_fields=["last_run"])
                items = Invoice.objects.filter(account=shop, paid=False, due__lt=now).select_related("customer")
                late = [i for i in items if (now - i.due).days > shop.grace and not i.customer.is_blocked]
                late = sorted(late, key=lambda i: i.due)
                for item in late:
                    mailer.send(item.customer.email, "late.txt", {"number": item.number, "sum": item.total})
                mailer.close()
                return len(late)
            """})
        self.assertEqual([(finding.code, finding.sub_rule, finding.lines, finding.fix.split(" with")[0].rstrip(","))
                          for finding in found],
                         [("DUPLICATE_BLOCK", "existing-helper", (7, 9), "call due_rows for these lines")])

    def test_guard_of_a_helper_belongs_to_the_lines(self):
        found = self.find({"app/a.py": """
            def charge(user, prices):
                if user.is_blocked or user.balance < prices.minimum:
                    raise PaymentRequired("account", user.id, user.balance)
                user.balance -= prices.price_of("import")
                user.save(update_fields=["balance"])
            """, "app/b.py": """
            def import_rows(user, prices, rows):
                log.info("import of %s rows", len(rows))
                if not prices.uploads_enabled:
                    raise PermissionDenied("imports are off")
                if user.is_blocked or user.balance < prices.minimum:
                    raise PaymentRequired("account", user.id, user.balance)
                user.balance -= prices.price_of("import")
                user.save(update_fields=["balance"])
                created = Row.objects.bulk_create([Row(owner=user, **row) for row in rows], batch_size=500)
                return {"created": len(created), "balance": user.balance}
            """})
        self.assertEqual([(finding.sub_rule, finding.lines, finding.fix) for finding in found],
                         [("existing-helper", (6, 9), "call charge for these lines")])

    def test_no_call_can_replace_lines_with_others_between(self):
        found = self.find({"app/a.py": self.HELPER, "app/b.py": """
            def send_reminders(shop, now, mailer):
                if not shop.is_open or mailer.is_paused(shop.id):
                    return 0
                items = Invoice.objects.filter(account=shop, paid=False, due__lt=now).select_related("customer")
                mailer.prepare(shop.language, items.count())
                shop.save(update_fields=["last_run"])
                late = [i for i in items if (now - i.due).days > shop.grace and not i.customer.is_blocked]
                late = sorted(late, key=lambda i: i.due)
                for item in late:
                    mailer.send(item.customer.email, "late.txt", {"number": item.number, "sum": item.total})
                mailer.close()
                return len(late)
            """})
        self.assertEqual(len(found), 1)
        self.assertNotIn("call due_rows", found[0].fix)

    def test_short_helper_inside(self):
        helper = """
            def load_once(path):
                with lock:
                    if path not in loaded:
                        loaded[path] = read_file(path)
            {}"""
        user = """
            {}
            def names_of(path, prefix):
                with lock:
                    if path not in loaded:
                        loaded[path] = read_file(path)
                return sorted(name for name in loaded[path].names if name.startswith(prefix))
            """
        for name, files in {"helper first": {"app/a.py": helper.format(""), "app/b.py": user.format("")},
                            "helper last": {"app/b.py": helper.format(""), "app/a.py": user.format("")}}.items():
            with self.subTest(name):
                found = self.find(files)
                self.assertEqual([(finding.sub_rule, finding.pair.own.name, finding.fix) for finding in found],
                                 [("existing-helper", "names_of", "call load_once for these lines")])
        # nobody can call it: it stands behind a check, or its module imports this one
        self.assertEqual(self.rules({"app/a.py": user.format(""), "app/b.py": helper.format("").replace("def", "@task\ndef")}), [])
        self.assertEqual(self.rules({"app/a.py": user.format(""), "app/b.py": "from app.a import names_of" + helper.format("")}), [])

    def test_piece_of_two_long_functions(self):
        """The rest is other work: neither the names nor the shape of the whole functions are close."""
        rest = ["left_{0} = load_{0}(left.part_{0}, {0})".format(number) for number in range(14)] + [
            "if right.is_open_{0}:\n        right.total_{0} -= max(right.costs[{0}:])".format(number) for number in range(14)]
        long = "\ndef {}({}, account, today):\n    {}\n{}    {}\n"
        piece = textwrap.indent(textwrap.dedent(self.HELPER).split("today):\n")[1], "").replace("return", "late =")
        files = {"app/a.py": long.format("left_report", "left", "\n    ".join(rest[:7]), piece, "\n    ".join(rest[7:14])),
                 "app/b.py": long.format("right_report", "right", "\n    ".join(rest[14:21]), piece, "\n    ".join(rest[21:]))}
        found = self.find(files)
        self.assertEqual([(finding.sub_rule, finding.lines, finding.other_lines) for finding in found],
                         [("block-copy", (17, 19), (10, 12))])


if __name__ == "__main__":
    unittest.main()
