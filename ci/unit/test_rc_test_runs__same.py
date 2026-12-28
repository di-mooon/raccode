"""Which changed lines do the same as before, and what matters more: without starting pytest, except one check from end to end."""
import ast
import unittest

import load_modules   # noqa: F401 the sources of this clone
from rc_test_projects import BASE, found, has_modules, project, run_tests_command

from raccode.test_runs import changes, matters, mutants, same_code
from raccode.test_runs.command import decides_only_about_a_log_line

OLD = '''def f(a: int, log):
    """doc"""
    # why
    if a > 1 and a < 9:
        log.info("start %s", a)
        text = "x"
        log.debug(f"{text} is here")
        print("the first words", a)
        parser.add_argument(a, help="the old words")
        raise ValueError("wrong value here", a)
    with lock:
        total = call(a, 1)
    return total
'''


def other_lines(new, old=OLD):
    now, before = ast.parse(new).body[0], ast.parse(old).body[0]
    return same_code.lines_that_do_other(now, before, set(range(now.body[0].lineno, now.end_lineno + 1)))


class SameCodeTest(unittest.TestCase):
    def test_layout_and_words(self):
        for name, pair in {
                "nothing": ("", ""), "line break": ("call(a, 1)", "call(\n            a,\n            1)"), "comment": ("# why", "# another why"),
                "log": ('log.info("start %s", a)', 'log.warning("begin %s", a)'), "only into the log": ('text = "x"', "text = str(a).upper()"),
                "explanation": ("the old words", "some new words"), "printed text": ("the first words", "the second words"),
                "text of an error": ("wrong value here", "this value is wrong"),
                "annotations": ("a: int, log)", "a, log: object) -> int"), "annotation of a name": ("total = call", "total: int = call"), "condition of the log": ("    with lock", "    if a:\n        log.info('x')\n    with lock")}.items():
            with self.subTest(name):
                self.assertEqual(other_lines(OLD.replace(*pair)), set())

    def test_what_does_something_else(self):
        for name, pair in {
                "limit": ("a > 1", "a >= 1"), "number": ("call(a, 1)", "call(a, 2)"), "code of an error": ('"wrong value here"', '"wrong"'),
                "kind of an error": ("ValueError", "KeyError"), "call in the log": ('"start %s", a', '"start %s", drop(a)'),
                "a read before the log": ('text = "x"', "text = remove(a)"), "under another condition": ("a < 9", "a < 9 and b"),
                "order": ("        print(\"the first words\", a)\n        parser.add_argument(a, help=\"the old words\")\n        raise ValueError(\"wrong value here\", a)\n    with",
                            "        raise ValueError(\"wrong value here\", a)\n        print(\"the first words\", a)\n    with"),
                "default": ("log)", "log=None)"), "removed": ("    with lock:\n        total = call(a, 1)\n", "")}.items():
            with self.subTest(name):
                self.assertNotEqual(other_lines(OLD.replace(*pair)), set())

    def test_in_doubt_it_is_something_else(self):
        for name, old, new in (
                ("kind of the except", "try:\n  go(a)\nexcept KeyError:\n  pass", "try:\n  go(a)\nexcept Exception:\n  pass"),
                ("a match branch", "if a:\n  pass", "if go(a):\n  pass"),
                ("moved out of with", "with atomic():\n  one(a)\n  two(a)", "with atomic():\n  one(a)\ntwo(a)"),
                ("moved into another with", "with x:\n  one(a)\nwith y:\n  two(a)", "with x:\n  one(a)\n  with y:\n    two(a)"),
                ("a record named log, not a logger", "go(a)", "log.delete()\ngo(a)"), ("setting of the logger", "log.setLevel(10)", "log.setLevel(50)"),
                ("printed value", "print(a)", "print(a * 2)"), ("waiting for a thread", "go(a)", "log.info('x %s', worker.join())\ngo(a)"),
                ("an iterator read to its end", "go(a)", "log.info('x %s', list(a))\ngo(a)"),
                ("a description in a query", "return Item.objects.filter(description='red box')", "return Item.objects.filter(description='blue box')"),
                ("an address in an error", "raise Redirect(f'/users/{a}')", "raise Redirect(f'/admins/{a}')"),
                ("condition of a branch", "match a:\n  case 1 if log:\n    pass", "match a:\n  case 1 if a:\n    pass"),
                ("can fail", "go(a)", "log.info('x %s', a.owner.name)\ngo(a)"), ("division", "go(a)", "log.info('x %s', a.b / a.c)\ngo(a)"),
                ("heading of a file", "print('id name', file=a)", "print('no name', file=a)"),
                ("check of a number", "return a", "n = int(a)\nlog.info('n %s', n)\nreturn a"),
                ("reading a key", "name = a['x']\nlog.info(name)", "name = a['y']\nlog.info(name)"),
                ("the name went into a template", "t = 'x'\nlog.info(t)\nreturn render(locals())", "t = 'y'\nlog.info(t)\nreturn render(locals())"),
                ("a field of a nested class", "class M(Base):\n  x: int = 1\nreturn M", "class M(Base):\n  x: str = 1\nreturn M"),
                ("a type in an address", "@app.get('/')\ndef view(x: int):\n  return x", "@app.get('/')\ndef view(x: str):\n  return x")):
            with self.subTest(name):
                now, before = ("def f(a, log):\n" + "".join("    " + line + "\n" for line in text.split("\n")) for text in (new, old))
                self.assertNotEqual(other_lines(now, before), set())
        head = "@route\ndef f(a: {}):\n    # {}\n    return a\n"
        now, before = (ast.parse(head.format(*words)).body[0] for words in (("str", "new"), ("int", "old")))
        self.assertEqual(same_code.lines_that_do_other(now, before, {3}), {3})

    def test_moved_under_a_condition(self):
        old, new = "def f(a):\n    go(a)\n", "def f(a):\n    if a:\n        go(a)\n"
        self.assertEqual(other_lines(new, old), {2, 3})

    def test_a_function_without_a_pair_keeps_its_lines(self):
        now, base = "def f():\n    return 1\n", "def g():\n    return 1\n"
        for before in (base, None, "class A:\n    @property\n    def f(self):\n        return 1\n"):
            functions = changes.functions_in("a.py", ast.parse(now), {2})
            self.assertEqual(changes.leave_out_the_same(functions, ast.parse(before) if before else None), (set(), functions))
        functions = changes.functions_in("a.py", ast.parse(now), {2})
        self.assertEqual(changes.leave_out_the_same(functions, ast.parse(now)), ({2}, []))


class LogOnlyTest(unittest.TestCase):
    def test_a_fault_that_decides_about_a_log_line(self):
        for body, wanted in (("log.info('x')", [True]), ("log.info(drop())", [False]), ("go()", [False]),
                             ("log.info('x')\n    else:\n        go()", [False]), ("log.info('x')\n    elif a > 2:\n        log.info('y')", [True, True]), ("print('x')", [False])):
            with self.subTest(body):
                text = "def f(a):\n    if a > 1:\n        {}\n    return a\n".format(body)
                function = changes.functions_in("a.py", ast.parse(text), set(range(1, 9)))[0]
                faults = mutants.mutants_of(function, mutants.Source(text), None, (mutants.BRANCH,))
                self.assertEqual([decides_only_about_a_log_line(fault) for fault in faults], wanted)


class MattersTest(unittest.TestCase):
    def test_signs(self):
        for text, wanted in (("raise PermissionDenied()", matters.ACCESS), ("if user.has_perm('x'): item.delete()", matters.ACCESS),
                             ("return Response(status=403)", matters.ACCESS), ("abort(403)", matters.ACCESS), ("raise HTTPException(403, 'x')", matters.ACCESS),
                             ("c.execute('DELETE FROM t')", matters.REMOVAL), ("c.execute(text(f'UPDATE t SET a={a}'))", matters.STATE), ("c.execute('SELECT 1')", ""), ("os.remove(path)", matters.REMOVAL), ("item.delete()", matters.REMOVAL),
                             ("return Decimal(a) * b", matters.MONEY), ("item.save()", matters.STATE), ("Item.objects.filter(a=1).update(b=2)", matters.STATE),
                             ("values.update(b=2)", ""), ("return a + 1", ""), ("return Response(status=200)", "")):
            with self.subTest(text):
                function = changes.functions_in("a.py", ast.parse("def f():\n    {}\n".format(text)), {2})[0]
                self.assertEqual(matters.what_hangs_on(function), wanted)
                self.assertEqual(matters.what_hangs_on(function, {9}), "")
        self.assertLess(matters.weight_of(matters.ACCESS), matters.weight_of(""))


@unittest.skipUnless(has_modules("pytest", "pytest_cov"), "no pytest and pytest-cov")
class CommandTest(unittest.TestCase):
    def test_what_only_prints_or_catches_is_named(self):
        old = "def show(a):\n    try:\n        a()\n    except KeyError:\n        pass\n    print(a)\n"
        with project({**BASE, "shop/a.py": old, "tests/test_a.py": "from shop import a\n\n\ndef test_a():\n    assert a\n"},
                     {"shop/a.py": old.replace("KeyError", "Exception").replace("print(a)", "print(a * 2)")}):
            code, answer = run_tests_command("--base", "main")
        self.assertEqual(code, 0, answer)
        self.assertIn("2 changed lines only log or print, or catch an error and do nothing; whether a test runs them was not asked: shop/a.py:4, shop/a.py:6", " ".join(answer["notes"]))

    def test_lines_left_out_beside_other_changes_are_counted(self):
        old = "def size(a):\n    # one\n    log = a\n    return a * 2\n"
        with project({**BASE, "shop/a.py": old, "tests/test_a.py": "from shop import a\n\n\ndef test_a():\n    assert a\n"},
                     {"shop/a.py": old.replace("log = a", "log = (\n        a)").replace("* 2", "* 3")}):
            code, answer = run_tests_command("--base", "main")
        self.assertEqual(code, 0, answer)
        self.assertIn("2 changed lines of functions with other changes do what they did before", " ".join(answer["notes"]))

    def test_what_matters_comes_first_and_the_same_is_named(self):
        old = "def size(a):\n    return a * 2\n\n\ndef same(a):\n    return a + 1\n"
        now = "def size(a):\n    return a * 3\n\n\ndef same(a):\n    return (\n        a + 1)\n\n\ndef drop(item):\n    item.delete()\n    return True\n"
        with project({**BASE, "shop/a.py": old, "tests/test_a.py": "from shop import a\n\n\ndef test_a():\n    assert a\n"}, {"shop/a.py": now}):
            code, answer = run_tests_command("--base", "main")
        self.assertEqual(code, 0, answer)
        self.assertEqual([line for _file, line, _message in found(answer, "CHANGE_NOT_RUN")], [10, 1])
        self.assertEqual([finding["hangs_on"] for finding in answer["findings"]], [matters.REMOVAL, ""])
        self.assertEqual(answer["changed_only_in_words"], ["shop/a.py:5 same()"])
        self.assertIn("only the layout, comments or the words of messages changed in 1 function: shop/a.py:5 same()", " ".join(answer["notes"]))

    def test_findings_about_a_whole_function_are_marked(self):
        old = "def none():\n    return 0\n\n\ndef part(a):\n    return 0\n\n\ndef empty(a):\n    return 0\n\n\ndef edge(a):\n    return 0\n"
        now = ("def none():\n    return 1\n\n\ndef part(a):\n    if a:\n        return 1\n    return 2\n\n\ndef empty(a):\n    return a + 1\n\n\n"
               "def edge(a):\n    if a > 3:\n        return 'much'\n    return 'little'\n")
        tests = ("from shop.a import edge, empty, part\n\n\ndef test_part():\n    assert part(0) == 2\n\n\ndef test_empty():\n    empty(1)\n\n\n"
                 "def test_edge():\n    assert (edge(9), edge(1)) == ('much', 'little')\n")
        with project({**BASE, "shop/a.py": old}, {"shop/a.py": now, "tests/test_a.py": tests}):
            code, answer = run_tests_command("--base", "main")
        self.assertEqual(code, 0, answer)
        self.assertEqual({(finding["code"], finding["line"]): finding["whole_function"] for finding in answer["findings"]},
                         {("CHANGE_NOT_RUN", 1): True, ("CHANGE_NOT_RUN", 7): False, ("CHANGE_NOT_CAUGHT", 11): True, ("CHANGE_NOT_CAUGHT", 16): False})

    def test_the_line_of_a_module_nobody_loads_is_no_whole_function(self):
        with project({**BASE, "shop/a.py": "A = 1\n"}, {"shop/b.py": "def f(a=1): return a + 1\n", "tests/test_a.py": "def test_a():\n    assert True\n"}):
            _code, answer = run_tests_command("--base", "main")
        self.assertEqual([(finding["message"].partition(":")[0], finding["whole_function"]) for finding in answer["findings"]],
                         [("outside of the functions", False)], answer)


if __name__ == "__main__":
    unittest.main()
