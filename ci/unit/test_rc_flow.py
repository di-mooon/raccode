"""Unit tests of src/raccode/flow/api.py: the execution graph, definitions, conditions, loops and values of
one function. Every function is a short text; the line of the question has the comment «# ?»."""
import ast
import textwrap
import unittest

from load_modules import load

flow = load("src/raccode/flow/api.py")


class Case:
    """A parsed text: the flow of the first function and the node on the marked line."""

    def __init__(self, code, function=0, hidden=True):
        self.source = textwrap.dedent(code).strip("\n") + "\n"
        self.module = flow.Module(ast.parse(self.source), "app/x.py", self.source)
        self.function = self.module.functions[function]
        self.flow = self.module.flow(self.function, hidden=hidden)

    def line(self, mark="# ?"):
        return [number for number, text in enumerate(self.source.split("\n"), 1) if mark in text][0]

    def node(self, text, mark="# ?"):
        """The largest node of the marked line with this text."""
        wanted = flow.key(ast.parse(text, mode="eval").body)
        line = self.line(mark)
        for node in ast.walk(self.module.tree):
            if isinstance(node, ast.expr) and node.lineno == line and flow.key(node) == wanted:
                return node
        raise AssertionError("no node " + text)

    def lines(self, text, mark="# ?"):
        return sorted(definition.line for definition in self.flow.definitions(self.node(text, mark)))

    def guards(self, text, mark="# ?"):
        return sorted(("" if guard.positive else "not ") + guard.key for guard in self.flow.guards(self.node(text, mark)))


class UnitsAfter(unittest.TestCase):
    def after(self, code, mark):
        """The lines that the execution reaches after the marked one."""
        case = Case(code)
        found = case.flow.units_after(case.flow.units_of(case.node("work()", mark)))
        self.assertIs(case.flow.units_after(case.flow.units_of(case.node("work()", mark))), found)
        return sorted({node.lineno for node in ast.walk(case.function) if isinstance(node, ast.Call)
                       and any(found[unit] for unit in case.flow.units_of(node))})

    def test_only_what_follows(self):
        code = """
            def f(a):
                if a:
                    work()  # one
                else:
                    work()  # two
                work()  # three
            """
        self.assertEqual(self.after(code, "# one"), [6])
        self.assertEqual(self.after(code, "# two"), [6])
        self.assertEqual(self.after(code, "# three"), [])

    def test_a_loop_leads_back(self):
        code = """
            def f(rows):
                work()  # before
                for row in rows:
                    work()  # inside
            """
        self.assertEqual(self.after(code, "# before"), [4])
        self.assertEqual(self.after(code, "# inside"), [4])


class Definitions(unittest.TestCase):
    def test_branches_join(self):
        case = Case("""
            def f(a):
                x = 1
                if a:
                    x = 2
                return x  # ?
        """)
        self.assertEqual(case.lines("x"), [2, 4])

    def test_early_return_is_not_joined(self):
        case = Case("""
            def f(a):
                x = 1
                if a:
                    x = 2
                    return 0
                return x  # ?
        """)
        self.assertEqual(case.lines("x"), [2])

    def test_loop_carries_the_last_turn(self):
        case = Case("""
            def f(items):
                last = None
                for item in items:
                    print(last)  # ?
                    last = item
        """)
        self.assertEqual(case.lines("last"), [2, 5])

    def test_else_of_a_loop_without_break_paths(self):
        case = Case("""
            def f(items):
                found = 1
                for item in items:
                    if item:
                        found = 2
                        break
                else:
                    print(found)  # ?
        """)
        self.assertEqual(case.lines("found"), [2])

    def test_while_true_ends_only_with_break(self):
        case = Case("""
            def f(q):
                x = 0
                while True:
                    x = 1
                    if q():
                        break
                return x  # ?
        """)
        self.assertEqual(case.lines("x"), [4])

    def test_exception_leaves_before_the_assignment(self):
        case = Case("""
            def f():
                x = 1
                try:
                    x = work()
                except ValueError:
                    print(x)  # ?
        """)
        self.assertEqual(case.lines("x"), [2])

    def test_exception_after_an_assignment_in_the_try(self):
        case = Case("""
            def f():
                x = 1
                try:
                    x = work()
                    more()
                except ValueError:
                    print(x)  # ?
        """)
        self.assertEqual(case.lines("x"), [2, 4])

    def test_finally_of_a_return_does_not_mix_with_the_end(self):
        case = Case("""
            def f(a):
                x = 1
                try:
                    if a:
                        x = 2
                        return x
                finally:
                    close()
                return x  # ?
        """)
        self.assertEqual(case.lines("x"), [2])

    def test_finally_sees_every_way(self):
        case = Case("""
            def f(a):
                x = 1
                try:
                    if a():
                        x = 2
                        return x
                    x = 3
                finally:
                    close(x)  # ?
        """)
        self.assertEqual(case.lines("x"), [2, 5, 7])

    def test_suppress_continues_after_the_block(self):
        case = Case("""
            def f():
                x = 1
                with contextlib.suppress(KeyError):
                    x = work()
                return x  # ?
        """)
        self.assertEqual(case.lines("x"), [2, 4])

    def test_match_with_and_without_a_default(self):
        code = """
            def f(kind):
                x = 1
                match kind:
                    case "a":
                        x = 2
                    case {}:
                        x = 3
                return x  # ?
        """
        self.assertEqual(Case(code.format("_")).lines("x"), [5, 7])
        self.assertEqual(Case(code.format("'b'")).lines("x"), [2, 5, 7])

    def test_match_binds_names(self):
        case = Case("""
            def f(value):
                match value:
                    case [first, *rest]:
                        return first  # ?
        """)
        self.assertEqual([one.kind for one in case.flow.definitions(case.node("first"))], ["case"])

    def test_sys_exit_and_a_function_that_only_raises(self):
        case = Case("""
            def f(a):
                x = 1
                if a:
                    x = 2
                    stop()
                if not a:
                    x = 3
                    sys.exit(1)
                return x  # ?


            def stop():
                raise SystemExit(2)
        """)
        self.assertEqual(case.lines("x"), [2])

    def test_kinds(self):
        case = Case("""
            def f(p, q=5):
                import os
                a, b = pair()
                c, d = 1, 2
                p += 1
                with open(q) as handle:
                    use(p, q, a, d, handle, os)  # ?
        """)
        found = {name: case.flow.definitions(case.node(name))[0] for name in ("p", "q", "a", "d", "handle", "os")}
        self.assertEqual({name: one.kind for name, one in found.items()}, {
            "p": "aug", "q": "param", "a": "unpack", "d": "assign", "handle": "with", "os": "import"})
        self.assertEqual((found["a"].index, found["d"].value.value, found["q"].value.value), (0, 2, 5))

    def test_walrus_inside_the_condition(self):
        case = Case("""
            def f(d):
                m = None
                if (m := d.get("a")) and m.x:  # ?
                    pass
        """)
        self.assertEqual([one.kind for one in case.flow.definitions(case.node("m.x").value)], ["walrus"])

    def test_comprehension_has_its_own_name(self):
        case = Case("""
            def f(x, rows):
                return [x.name for x in rows if x]  # ?
        """)
        self.assertEqual([one.kind for one in case.flow.definitions(case.node("x"))], ["comp"])

    def test_first_iterable_is_outside_the_comprehension(self):
        case = Case("""
            def f(x):
                return [x for x in x.rows]  # ?
        """)
        self.assertEqual([one.kind for one in case.flow.definitions(case.node("x.rows").value)], ["param"])

    def test_nested_function_reads_every_definition(self):
        case = Case("""
            def f():
                x = 1
                def inner():
                    return x  # ?
                x = 2
                return inner
        """)
        self.assertEqual(case.lines("x"), [2, 5])

    def test_module_level_name(self):
        case = Case("""
            LIMIT = 5


            def f():
                return LIMIT  # ?
        """)
        definition = case.flow.definitions(case.node("LIMIT"))[0]
        self.assertEqual((definition.kind, definition.value.value), ("global", 5))

    def test_async_function(self):
        case = Case("""
            async def f(rows):
                total = 0
                async for row in rows:
                    async with row.lock():
                        total = await row.count()
                return total  # ?
        """)
        self.assertEqual(case.lines("total"), [2, 5])

    def test_try_star(self):
        if not hasattr(ast, "TryStar"):
            self.skipTest("except* exists since Python 3.11")
        case = Case("""
            def f():
                x = 1
                try:
                    x = work()
                except* ValueError:
                    print(x)  # ?
        """)
        self.assertEqual(case.lines("x"), [2])


class Places(unittest.TestCase):
    def test_attribute_and_item(self):
        case = Case("""
            def f(row, d):
                row.state = 1
                d["k"] = 2
                use(row.state, d["k"])  # ?
        """)
        self.assertEqual((case.lines("row.state"), case.lines("d['k']")), ([2], [3]))

    def test_a_call_can_change_the_object(self):
        case = Case("""
            def f(row):
                row.state = 1
                change(row)
                use(row.state)  # ?
        """)
        self.assertEqual({one.kind for one in case.flow.definitions(case.node("row.state"))}, {"assign", "unknown"})

    def test_another_object_behind_the_name(self):
        case = Case("""
            def f(row):
                row.state = 1
                row = load()
                use(row.state)  # ?
        """)
        self.assertEqual([one.kind for one in case.flow.definitions(case.node("row.state"))], ["unknown"])


class Guards(unittest.TestCase):
    def test_early_exits(self):
        code = """
            def f(a, b, c):
                if not a:
                    return
                if b is None:
                    raise ValueError
                for x in c:
                    if x == 1:
                        continue
                    use(x)  # ?
        """
        # walking a foreign c runs foreign code: it can change the list a, but not the name b
        self.assertEqual(Case(code).guards("use(x)"), ["not b is None", "not x == i:1"])
        self.assertEqual(Case(code, hidden=False).guards("use(x)"), ["a", "not b is None", "not x == i:1"])

    def test_the_same_condition_twice_the_nearest_place_is_told(self):
        case = Case("""
            def f(rows, a):
                for row in rows:
                    if row.kind == a:
                        first(row)
                for row in rows:
                    if row.kind == a:
                        second(row)  # ?
        """)
        self.assertEqual([guard.test.lineno for guard in case.flow.guards(case.node("second"))], [6])

    def test_and_or_and_ternary_inside_an_expression(self):
        case = Case("""
            def f(a, b):
                return (a and one()) or (b.x if b else two())  # ?
        """)
        self.assertEqual(case.guards("one()"), ["a"])
        self.assertIn("b", case.guards("b.x"))
        self.assertIn("not b", case.guards("two()"))

    def test_comprehension_filter(self):
        case = Case("""
            def f(rows):
                return [use(row) for row in rows if row.ok]  # ?
        """)
        self.assertEqual(case.guards("use(row)"), ["row.ok"])

    def test_assert_and_isinstance(self):
        case = Case("""
            def f(a, b):
                assert a, "no"
                if not isinstance(b, str):
                    return
                use(b)  # ?
        """)
        self.assertEqual(case.guards("use(b)"), ["a", "b isinstance str"])

    def test_a_new_value_ends_the_guard(self):
        case = Case("""
            def f(a):
                if a:
                    a = load()
                    use(a)  # ?
        """)
        self.assertEqual(case.guards("use(a)"), [])

    def test_a_write_ends_the_guard_of_the_place(self):
        case = Case("""
            def f(d):
                if "k" not in d:
                    d["k"] = 1
                    use(d)  # ?
        """)
        self.assertEqual(case.guards("use(d)"), [])

    def test_both_branches_give_the_same_guard(self):
        case = Case("""
            def f(a, b):
                if b:
                    if not a:
                        return
                elif not a:
                    return
                use(a)  # ?
        """)
        self.assertEqual(case.guards("use(a)"), ["a"])

    def test_not_both_branches(self):
        case = Case("""
            def f(a, b):
                if b:
                    if not a:
                        return
                use(a)  # ?
        """)
        self.assertEqual(case.guards("use(a)"), [])

    def test_nullness(self):
        for body, expected in (
                ("x = None\n    if x is None:\n        x = 5", "not_none"),
                ("x = None\n    if a:\n        x = 5", "maybe"),
                ("x = None", "none"),
                ("x = load(a)", None),
                ("x = load(a)\n    if x is None:\n        return", "not_none"),
                ("x = load(a)\n    if not x:\n        x = []", "not_none")):
            with self.subTest(body):
                case = Case("def f(a):\n    " + body + "\n    use(x)  # ?\n")
                self.assertEqual(case.flow.nullness(case.node("x")), expected)

    def test_every_iterating_call_can_be_read_near_by(self):
        """The first call of a function is noted before anything else is known about its names."""
        for name in sorted(flow.ITERATING_CALLS | flow.LAZY_CALLS):
            source = "def f(rows, a):\n    a.x = None\n    {}(rows, a)\n    if a.x is None:\n        pass\n".format(name)
            for hidden in (True, "near", False):
                with self.subTest(name, hidden=hidden):
                    made = flow.Module(ast.parse(source), "a.py", source)
                    function = made.tree.body[0]
                    self.assertIn(made.flow(function, hidden=hidden).truth(function.body[2].test), (None, True))

    def test_truth(self):
        for body, test, expected in (
                ("d['k'] = a", "'k' not in d", False),
                ("d['k'] = a\n    change(d)", "'k' in d", None),
                ("d = 1\n    a.state = 'x'", "a.state != 'x'", False),
                ("if a:\n        return", "a", False),
                ("if a is None:\n        return", "a is None", False),
                ("if a == 'x':\n        return\n    d = 1", "a == 'x'", False),
                ("x = []", "x", False),
                ("d = []\n    for r in a:\n        d.append(r)", "d", None),
                ("d = {}\n    d['a'] = 1", "d", None),
                ("d = []\n    check(a, d)", "d", None),
                ("d = []\n    e = d\n    e.append(1)", "d", None),
                ("d = e = []\n    e += a", "d", None),
                ("a.x = None\n    a.load()", "a.x is None", None),
                ("if not a.ready:\n        a.prepare()", "a.ready", None),
                ("if a not in d:\n        d.fill(a)", "a in d", None),
                ("if not exists(a):\n        make(a)", "exists(a)", None),
                ("if not 0 < a:\n        return", "0 < a < 10", None),
                ("if a > 0:\n        return", "0 < a", False),
                ("if a > 10:\n        return", "a > 100", False),
                ("if a > 100:\n        return", "a > 10", None),
                ("if not a < 0:\n        return", "a > 100", False),
                ("if a < 0:\n        return", "a >= 0", None),            # a number that has no order
                ("if not a > 1:\n        return", "a < 2", None),
                ("if a <= d:\n        return", "d >= a", False),
                ("if a <= d:\n        return\n    d = 5", "d >= a", None),
                ("if a:\n        return", "a.startswith('x')", False),
                ("if a:\n        return", "a.startswith('')", None),
                ("if a:\n        return", "a > 0", False),
                ("if a:\n        return", "a >= 0", None),
                ("if not a:\n        return", "a == 0", False),
                ("if not a.startswith('xy'):\n        return", "a.startswith('x')", True),
                ("if not a.startswith('x'):\n        return", "a.startswith('xy')", None),
                ("if not a.startswith('x'):\n        return", "a.endswith('y')", None),
                ("if a == 0 or not a >= 0:\n        return", "a <= 0", False),
                ("if a == 0:\n        return\n    if a < 0:\n        return", "a <= 0", False),
                ("if a == 0:\n        return", "a <= 0", None),
                ("if a == 0:\n        return\n    if not a >= 0:\n        return", "a <= 0", False),
                ("d = 5", "d > 10", False),
                ("d = 5\n    d += a", "d > 10", None),
                ("d = 5\n    for r in a:\n        d = d + 1", "d > 10", None),
                ("d = 'ab'", "d.startswith('b')", False),
                ("d = -5", "d < 0", True),
                ("d = 5", "10 < d", False),
                ("d = 5", "d > a", None),
                ("d = 'ab'", "d > 5", None),
                ("d[a] = 0", "a in d", None),
                ("d = {}\n    d[a] = 0", "a in d", True),
                ("d['a'] = None\n    d[a] = 5", "d['a'] is None", None),
                ("a.x = None\n    b = a\n    b.x = 5", "a.x is None", None),
                ("d = 1", "d is True", False),
                ("d = 1", "d == True", True)):
            with self.subTest(body):
                case = Case("def f(a, d):\n    {}\n    if {}:  # ?\n        pass\n".format(body, test))
                self.assertIs(case.flow.truth(case.node(test)), expected)


class LoopsAndContext(unittest.TestCase):
    def test_loops(self):
        case = Case("""
            def f(rows):
                for row in load(rows):
                    while row:
                        use([x for x in cells(row)])  # ?
                else:
                    pass
        """)
        self.assertEqual([type(one).__name__ for one in case.flow.loops(case.node("cells(row)"))], ["While", "For"])


class NotProven(unittest.TestCase):
    """Answers that must not be given as certain: the value can come another way."""

    def test_definitions_over_other_ways(self):
        for name, code, expected in (
                ("not one turn of the loop", "x = 1\n    for x in rows:\n        pass\n    use(x)  # ?", [2, 3]),
                ("the case did not match", "x = 1\n    match rows:\n        case [x, _]:\n            return\n"
                                    "        case _:\n            use(x)  # ?", [2]),
                ("suppress of one error", "x = 1\n    try:\n        with suppress(KeyError):\n            x = 2\n"
                                          "            work()\n    except ValueError:\n        use(x)  # ?", [2, 5]),
                ("open after suppress", "x = 1\n    with suppress(OSError), open(rows) as x:\n        pass\n"
                                        "    use(x)  # ?", [2, 3]),
                ("walrus before the error", "x = 1\n    try:\n        work(x := rows)\n    except ValueError:\n"
                                     "        use(x)  # ?", [2, 4]),
                ("walrus in the condition of a ternary", "x = 1\n    use(x if (x := work()) else 0)  # ?", [3]),
                ("walrus behind and", "x = 1\n    use((rows and (x := work())) or x)  # ?", [2, 3])):
            with self.subTest(name):
                case = Case("def f(rows):\n    " + code + "\n")
                reads = [node for node in case.flow.reads_of("x") if node.lineno == case.line()]
                self.assertEqual(sorted(one.line for one in case.flow.definitions(reads[-1])), expected)

    def test_names_of_other_scopes(self):
        for name, code in (
                ("nonlocal in a nested function", "def f():\n    x = None\n    def g():\n        nonlocal x\n"
                                                  "        x = 1\n    run(g)\n    use(x)  # ?\n"),
                ("global", "x = None\ndef f():\n    global x\n    run()\n    use(x)  # ?\n"),
                ("a name of the class body", "def f():\n    x = None\n    class A:\n        x = 5\n        y = x  # ?\n")):
            with self.subTest(name):
                case = Case(code)
                node = [one for one in ast.walk(case.module.tree) if isinstance(one, ast.Name) and one.id == "x"
                        and one.lineno == case.line()][0]
                self.assertNotIn(case.flow.nullness(node), ("none", "not_none"))

    def test_guards_of_a_shadowed_or_late_name(self):
        for name, code in (("a parameter of a lambda", "if x:\n        use(key=lambda x: x)  # ?"),
                           ("a name of a generator", "if x:\n        use([x for x in rows])  # ?"),
                           ("a later lambda", "if x:\n        cb = lambda: use(x)  # ?\n        x = None\n        cb()")):
            with self.subTest(name):
                case = Case("def f(x, rows):\n    " + code + "\n")
                reads = [node for node in case.flow.reads_of("x") if node.lineno == case.line()]
                self.assertEqual(case.flow.guards(reads[0]), [])

    def test_walrus_ends_an_earlier_guard(self):
        case = Case("def f(x):\n    if x is None and (x := load()):\n        use(x)  # ?\n")
        self.assertEqual(case.flow.nullness(case.node("use(x)").args[0]), "not_none")
        self.assertEqual(case.guards("use(x)"), ["x"])

    def test_own_fail_returns(self):
        case = Case("""
            class A:
                def f(self):
                    x = 1
                    self.fail()
                    return x  # ?

                def fail(self):
                    self.failed = True
        """)
        self.assertEqual(case.lines("x"), [3])


class Proof(unittest.TestCase):
    """The proof mode: any foreign code changes foreign content, and "I do not know" is None or empty."""

    def test_content_of_others_after_foreign_code(self):
        for axis, asked, code in [
                ("a key of a parameter after a call", 'd["a"] is None', 'd["a"] = None\n    run()\n    if d["a"] is None:  # ?'),
                ("a call filled the list", "rows", "if not rows:\n        fill()\n        if rows:  # ?"),
                ("yield gives control away", 'd["a"] is None', 'd["a"] = None\n    yield 1\n    if d["a"] is None:  # ?'),
                ("the answer of a method", 'u.has_perm("x")', 'if not u.has_perm("x"):\n        run()\n        if u.has_perm("x"):  # ?'),
                ("the get method of a client", "api.error is None", 'api.error = None\n    api.get("/x")\n    if api.error is None:  # ?'),
                ("the add method changes the argument", "row.v is None", "row.v = None\n    repo.add(row)\n    if row.v is None:  # ?"),
                ("walking a foreign object", "u.a is None", "u.a = None\n    for m in rows:\n        pass\n    if u.a is None:  # ?"),
                ("sum walks a foreign object", "u.a is None", "u.a = None\n    n = sum(rows)\n    if u.a is None:  # ?"),
                ("leaving a with", "u.a is None", "with u.open():\n        u.a = None\n    if u.a is None:  # ?"),
                ("two names of one object", "u.a is None", "u.a = None\n    row.a = 1\n    if u.a is None:  # ?"),
                ("a[-1] and a[2]", "rows[2] is None", "rows[2] = None\n    rows[-1] = 5\n    if rows[2] is None:  # ?"),
                ("d[1] and d[True]", "d[1] is None", "d[1] = None\n    d[True] = 5\n    if d[1] is None:  # ?"),
                ("+= under another name", "rows", "y = rows\n    if not rows:\n        y += [1]\n        if rows:  # ?"),
                ("the constructor kept the object", "j.a is None", "j = Job()\n    j.a = None\n    run()\n    if j.a is None:  # ?")]:
            with self.subTest(axis):
                case = Case("def f(d, rows, u, api, repo, row):\n    " + code + "\n            return 1\n")
                self.assertIsNone(case.flow.truth(case.node(asked)))

    def test_contexts_that_swallow(self):
        quiet = "@contextmanager\ndef quiet(fatal=False):\n    {}\n\n"
        for axis, before, context in [
                ("suppress in a variable", "guard = suppress(ValueError)\n\n", "guard"),
                ("a subclass of suppress", "class quiet(suppress):\n    pass\n\n", "quiet(ValueError)"),
                ("a wrapper of suppress", quiet.format("with suppress(E):\n        yield"), "quiet()"),
                ("raise under a condition", quiet.format("try:\n        yield\n    except E:\n        if fatal:\n            raise"), "quiet()"),
                ("return in finally", quiet.format("try:\n        yield\n    finally:\n        return"), "quiet()")]:
            with self.subTest(axis):
                code = before + "def f():\n    x = None\n    with " + context + ":\n        x = int(load())\n    return x  # ?\n"
                case = Case(code, function=code.count("def ") - 1)
                self.assertEqual(case.flow.nullness(case.node("x")), "maybe")
        case = Case("def f():\n    x = None\n    with atomic():\n        x = int(load())\n    return x  # ?\n")
        self.assertEqual(case.flow.nullness(case.node("x")), "not_none")

    def test_code_that_runs_without_a_call(self):
        for axis, asked, code in [
                ("a thread is awaited without an answer", "self.a is None", "self.a = None\n    self.t.join()\n    if self.a is None:  # ?"),
                ("a thread is awaited with a limit", "self.a is None", "self.a = None\n    self.t.join(0.02)\n    if self.a is None:  # ?"),
                ("a decorator without brackets", "self.a is None",
                 "self.a = None\n    @reg\n    def g():\n        pass\n    if self.a is None:  # ?"),
                ("a class with a base", "self.a is None", "self.a = None\n    class K(Base):\n        pass\n    if self.a is None:  # ?"),
                ("user and user_id", "b.user_id is None", "b.user_id = None\n    b.user = x\n    if b.user_id is None:  # ?"),
                ("+= on a field", "self.a is None", "self.a = None\n    self.rows += it\n    if self.a is None:  # ?"),
                ("a slice", "self.a is None", "self.a = None\n    self.rows[:] = it\n    if self.a is None:  # ?"),
                ("__dict__", "self.a is None", 'self.a = None\n    self.__dict__["a"] = 1\n    if self.a is None:  # ?'),
                ("locals()", "x", "x = []\n    fill(locals())\n    if x:  # ?"),
                ("eval", "x", "x = []\n    eval('x.append(1)')\n    if x:  # ?"),
                ("one of two", "x", "x = []\n    y = min(x, it)\n    y.append(1)\n    if x:  # ?")]:
            with self.subTest(axis):
                case = Case("def f(self, b, x, it, reg, fill):\n    " + code + "\n        return 1\n")
                self.assertIsNone(case.flow.truth(case.node(asked)))
        own = "def escape(o):\n    o.a = 1\n\n\ndef f(o):\n    o.a = None\n    escape(o)\n    if o.a is None:  # ?\n        return 1\n"
        case = Case(own, function=1)
        self.assertIsNone(case.flow.truth(case.node("o.a is None")))
        case = Case('def f(o, parts):\n    o.a = None\n    n = ", ".join(["a", "b"])\n    if o.a is None:  # ?\n        return n\n')
        self.assertIs(case.flow.truth(case.node("o.a is None")), True)

    def test_more_contexts_that_swallow(self):
        for axis, before, context in [
                ("a function returns suppress", "def quiet():\n    return suppress(E)\n\n\n", "quiet()"),
                ("by a condition", "", "suppress(E) if c else nullcontext()"),
                ("ExitStack", "", "ExitStack() as stack"),
                ("a walrus", "", "(cm := suppress(E))"),
                ("__exit__ = lambda", "class Quiet:\n    __exit__ = lambda s, *e: True\n\n\n", "Quiet()")]:
            with self.subTest(axis):
                code = before + "def f(c):\n    x = None\n    with " + context + ":\n        x = int(load())\n    return x  # ?\n"
                case = Case(code, function=code.count("def ") - 1)
                self.assertEqual(case.flow.nullness(case.node("x")), "maybe")

    def test_calls_that_can_come_back(self):
        for axis, head, call in [("fail of a foreign class", "class J(Base):\n    def f(self, bad, abort):", "self.fail('x')"),
                                 ("the parameter abort", "class J:\n    def f(self, bad, abort):", "abort()")]:
            with self.subTest(axis):
                code = head + "\n        x = 1\n        if bad:\n            x = None\n            " + call + "\n        return x  # ?\n"
                case = Case(code)
                self.assertNotEqual(case.flow.nullness(case.node("x")), "not_none")
        code = "class J(TestCase):\n    def f(self, bad):\n        x = 1\n        if bad:\n            x = None\n" \
               "            self.fail('x')\n        return x  # ?\n"
        case = Case(code)
        self.assertEqual(case.flow.nullness(case.node("x")), "not_none")


class ChangedBehindTheBack(unittest.TestCase):
    """Who can change an object between the check and the read. The answer "not proven" is None, an empty list or unknown."""

    def truths(self, forms, expected=None):
        for axis, text, code in forms:
            with self.subTest(axis):
                case = Case(code)
                self.assertEqual(case.flow.truth(case.node(text)), expected)

    def test_condition_is_open_again(self):
        self.truths([
            ("a call inside the condition itself", "self.token", """
                def f(self):
                    if not self.user and self.login():
                        return self.token and 1
                    return self.user or (self.login() and
                                         self.token)  # ?
             """),
            ("another name of the same list", "x", """
                def f(x):
                    y = x
                    if not x:
                        y.append(1)
                    if x:  # ?
                        return 1
             """),
            ("another name of the same object", "self.a is None", """
                def f(self):
                    o = self
                    if self.a is None:
                        o.a = 1
                    if self.a is None:  # ?
                        return 1
             """),
            ("the method is taken into a variable", "x", """
                def f(x):
                    add = x.append
                    if not x:
                        add(1)
                    if x:  # ?
                        return 1
             """),
            ("the method is given to map", "x", """
                def f(ys):
                    x = []
                    list(map(x.append, ys))
                    if x:  # ?
                        return 1
             """),
            ("a nested function", "self.a is None", """
                def f(self):
                    def load():
                        self.a = 1
                    if self.a is None:
                        load()
                    if self.a is None:  # ?
                        return 1
             """),
            ("a function of the module changes a shared dict", "CACHE", """
                def f():
                    if not CACHE:
                        fill()
                    if CACHE:  # ?
                        return 1
             """),
            ("a lambda is given to a call", "self.a is None", """
                def f(self):
                    if self.a is None:
                        run(lambda: self.set(1))
                    if self.a is None:  # ?
                        return 1
             """),
            ("hasattr and a write of this attribute", 'hasattr(o, "x")', """
                def f(o):
                    if not hasattr(o, "x"):
                        o.x = 1
                    if hasattr(o, "x"):  # ?
                        return 1
             """),
            ("a nested get and a write", 'd.get("a", {}).get("b")', """
                def f(d):
                    if not d.get("a", {}).get("b"):
                        d["a"]["b"] = 1
                    if d.get("a", {}).get("b"):  # ?
                        return 1
             """),
            ("a comparison of whole objects", "a == b", """
                def f(a, b):
                    if a == b:
                        a.x = 5
                    if a == b:  # ?
                        return 1
             """),
            ("the reading of a text goes on", 'self.match("-")', """
                def f(self):
                    if self.match("-"):
                        if self.match("-"):  # ?
                            return 1
             """),
            ("the generator is already read", "any(rows)", """
                def f(rows):
                    if any(rows):
                        if any(rows):  # ?
                            return 1
             """),
            ("a number and a name with a similar key", "x == i1", """
                def f(x, i1):
                    if x == 1:
                        if x == i1:  # ?
                            return 1
             """),
            ("a loop changes the items of the list", 'rows[0]["x"] is None', """
                def f(rows):
                    rows[0]["x"] = None
                    for row in rows:
                        row["x"] = 1
                    if rows[0]["x"] is None:  # ?
                        return 1
             """),
            ("a slice is given to a call", 'rows[0]["x"] is None', """
                def f(rows):
                    rows[0]["x"] = None
                    fix(rows[:5])
                    if rows[0]["x"] is None:  # ?
                        return 1
             """),
            ("a deletion shifts the list", "a[1] is None", """
                def f(a):
                    a[1] = None
                    del a[0]
                    if a[1] is None:  # ?
                        return 1
             """),
            ("the number of the place grew", "self.buffer[self.place] is None", """
                def f(self):
                    self.buffer[self.place] = None
                    self.place += 1
                    if self.buffer[self.place] is None:  # ?
                        return 1
             """),
            ("a with block changes the object on leaving", "self.a is None", """
                def f(self):
                    self.a = None
                    with self.batch():
                        pass
                    if self.a is None:  # ?
                        return 1
             """),
            ("another task while this one waited", "self.a is None", """
                async def f(self):
                    self.a = None
                    await sleep(1)
                    if self.a is None:  # ?
                        return 1
             """),
            ("the check is repeated under a lock", "self.stop", """
                def f(self):
                    while not self.stop:
                        with self.lock:
                            if self.stop:  # ?
                                return 1
             """),
        ])

    def test_condition_still_holds(self):
        self.truths([
            ("another attribute", "self.a is None", """
                def f(self):
                    self.a = None
                    self.b = 1
                    if self.a is None:  # ?
                        return 1
             """),
            ("another key", 'd["a"] is None', """
                def f(d):
                    d["a"] = None
                    d["b"] = 1
                    if d["a"] is None:  # ?
                        return 1
             """),
            ("the call changes nothing", "self.a is None", """
                def f(self, rows):
                    self.a = None
                    print(len(rows))
                    if self.a is None:  # ?
                        return 1
             """),
            ("an own dict that nobody else gets", 'box["a"] is None', """
                def f():
                    box = {}
                    box["a"] = None
                    run()
                    if box["a"] is None:  # ?
                        return 1
             """),
        ], True)

    def test_hidden_sharing_is_a_choice(self):
        code = """
            def f(group):
                group.public = False
                check(1)
                if group.public:  # ?
                    return 1
        """
        case = Case(code)
        self.assertIsNone(case.flow.truth(case.node("group.public")))
        trusting = case.module.flow(case.function, hidden=False)
        self.assertIs(trusting.truth(case.node("group.public")), False)
        given = Case(code.replace("check(1)", "check(group)"))
        self.assertIsNone(given.module.flow(given.function, hidden=False).truth(given.node("group.public")))

    def test_not_none_stays_when_the_items_change(self):
        case = Case("""
            def f(x):
                if x:
                    x.clear()
                    return x  # ?
        """)
        self.assertEqual((case.flow.nullness(case.node("x")), case.guards("x")), ("not_none", []))

    def test_late_code(self):
        case = Case("""
            def f(self, ys):
                x = None
                if self.x is not None:
                    call = lambda: self.x  # a
                    self.x = None
                rows = (x for _ in ys)  # b
                x = 1
                return list(rows), call
        """)
        self.assertIsNone(case.flow.nullness(case.node("self.x", "# a")))
        self.assertEqual(case.flow.nullness(case.node("x", "# b")), "maybe")

    def test_order_inside_an_expression(self):
        case = Case("""
            def f(values):
                last = None
                pairs = [(last, (last := value)) for value in values]  # a
                x = None
                return {"a": (x := 1), x: pairs}  # b
        """)
        self.assertEqual(case.flow.nullness(case.node("last", "# a")), "maybe")
        self.assertEqual(case.flow.nullness(case.node("x", "# b")), "not_none")

    def test_block_that_swallows_errors(self):
        case = Case("""
            from contextlib import suppress as quiet

            class Ignore:
                def __exit__(self, kind, error, trace):
                    return True

            def f():
                x = 1
                with quiet(ValueError):
                    x = load()
                y = 1
                with Ignore():
                    y = load()
                return x, y  # ?
        """, function=1)
        self.assertEqual((case.lines("x"), case.lines("y")), ([8, 10], [11, 13]))


class Values(unittest.TestCase):
    def test_possible_values(self):
        case = Case("""
            def f(a, b):
                x = "one" if a else "two"
                y = x or b
                use(y)  # ?
        """)
        values = case.flow.possible_values(case.node("y"))
        self.assertEqual([(one.kind, getattr(one.node, "value", None)) for one in values],
                         [("expression", "one"), ("expression", "two"), ("param", None)])


if __name__ == "__main__":
    unittest.main()
