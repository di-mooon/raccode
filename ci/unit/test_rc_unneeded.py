"""Unit tests of rules/unneeded.py: a parameter that nobody passes and a result that nobody reads."""
import sys
import tempfile
import unittest

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode.rules.unneeded import Unneeded, lost_arguments, what_never_runs  # noqa: E402
from raccode.syntax import ast  # noqa: E402

from test_rc_already_there import knowledge, project_of  # noqa: E402

CALLS = '''=== app/b.py
from app.a import Box, save, send


def run(rows):
    box = Box(rows)
    for row in rows:
        save(row, True)
    send(rows)
    return box.size
'''
OFFERS = '''=== app/a.py
class Box:
    def __init__(self, rows, bell=False):
        self.size = len(rows)
        if bell:
            print("bell")


def save(row, now, zone="utc", site=None):
    row.save(now, zone, site or "main")
    return True


def send(rows, *, limit=None):
    return len(rows[:limit]) if limit else len(rows)
'''


class UnneededTest(unittest.TestCase):
    def found(self, text, before=None, lost=frozenset()):
        with tempfile.TemporaryDirectory() as folder:
            unneeded = Unneeded(knowledge(folder, project_of(text, folder)))
            return ({(one.name, one.kind, bool(one.tests)) for one in unneeded.parameters("app/a.py", before, lost)},
                    {one.name for one in unneeded.returns("app/a.py")})

    def test_nobody_passes_it(self):
        self.assertEqual(self.found(OFFERS + CALLS), ({("bell", "switch", False), ("site", "switch", False), ("limit", "switch", False)}, {"save"}))

    def test_no_code_waits_for_another_value(self):
        text = "=== app/a.py\ndef send(rows, site=None):\n    %s\n\n\ndef run(rows):\n    return send(rows)\n\n\nprint(run([]))\n"
        row = "\n\ndef drop(rows, site=None):\n    return rows, site\n\n\nprint(drop([], site=1))\n"
        for body, alone, with_a_neighbour in (
                ("return rows.save(site)", False, False), ("return rows[:site]", False, False), ("if site is None:\n        site = rows.site\n    return site", False, False),
                ("return site or rows.site", True, False), ("return rows.site if site is None else site", True, False), ("if site:\n        rows.move(site)\n    return rows", True, True)):
            with self.subTest(body):
                self.assertEqual([bool(self.found(text % body + more)[0]) for more in ("", row)], [alone, with_a_neighbour])

    def test_what_never_runs(self):
        for text, expected in (("(site=None):\n    if site is None:\n        return 1\n    return site.id", {"branch"}), ("(site=None):\n    site = (\n        site or SITE)\n    return 2 if site else 1", {"value"}),
                               ("(site=None):\n    site = SITE\n    if site:\n        run()", set()), ("(on=True):\n    if on and ready:\n        run()", set()),
                               ("(on=True):\n    if on:\n        run()\n    else:\n        stop()", {"branch"}), ("(on=False):\n    return ready and on and run()", set()),
                               ("(on=False):\n    return on and run()", {"branch"})):
            with self.subTest(text):
                function = ast.parse("def send" + text).body[0]
                self.assertEqual(what_never_runs(function, function.args.args[0].arg, function.args.defaults[0].value), expected)

    def test_super_of_another_class(self):
        other = "=== app/c.py\nfrom library import Base\n\n\nclass Other(Base):\n    def __init__(self):\n        super().__init__()\n"
        self.assertIn(("bell", "switch", False), self.found(OFFERS + CALLS + other)[0])
        below = "=== app/c.py\nfrom app.a import Box\n\n\nclass Other(Box):\n    def __init__(self):\n        super().__init__([], bell=True)\n"
        self.assertNotIn(("bell", "switch", False), self.found(OFFERS + CALLS + below)[0])

    def test_a_test_passes_it(self):
        test = "=== tests/test_a.py\nfrom app.a import send\n\n\ndef test_send():\n    assert send([1], limit=0) == 0\n"
        parameters, results = self.found(OFFERS + CALLS + test)
        self.assertNotIn("limit", {one[0] for one in parameters})
        self.assertEqual(results, {"save"})

    def test_a_text_or_a_library_calls_it(self):
        text = "=== app/a.py\nfrom library import Base\n\n\nclass Box:\n    def full(self, now=None):\n        return now or 1\n\n\nclass Page(Base):\n    def shown(self, at=None):\n        return at or 1\n\n\nBox().full()\nPage().shown()\n"
        self.assertEqual(self.found(text)[0], {("now", "switch", False)})
        self.assertEqual(self.found(text + "=== app/d.py\nCOLUMNS = ['id', 'full']\n")[0], set())

    def test_it_was_there_before(self):
        before = ast.parse(OFFERS.partition("\n")[2])
        self.assertEqual(self.found(OFFERS + CALLS, before)[0], set())
        self.assertEqual(self.found(OFFERS + CALLS, before, {("Box", "bell")})[0], {("bell", "switch", False)})
        self.assertEqual(self.found(OFFERS + CALLS, before, {("Box", "2")})[0], {("bell", "switch", False)})

    def test_a_library_class_above(self):
        text = "=== app/a.py\nclass Row:\n    def __init__(self, name, on=None):\n        self.on = on or name\n\n\nprint(Row(1).on)\n"
        self.assertEqual(self.found(text)[0], {("on", "switch", False)})
        self.assertEqual(self.found(text.replace("class Row:", "from library import Base\n\n\nclass Row(Base):"))[0], set())
        self.assertEqual(self.found(text.replace("on=None", "on=None, **more"))[0], set())

    def test_a_function_inside_a_function(self):
        text = "def told(rows):\n    def one(row, default=False):\n        return default or rows.get(row)\n    return one(1), one(2)\n\n\nprint(told({}))\n"
        self.assertEqual({one[0] for one in self.found("=== app/a.py\n" + text)[0]}, {"default"})
        self.assertEqual(self.found("=== app/a.py\n" + text, ast.parse(text))[0], set())

    def test_other_callers_are_possible(self):
        for name, more in (("a value", "TASKS = [Box, save, send]"), ("stars", "def all_of(rows, **words):\n    Box(rows, **words)\n    save(1, 2, **words)\n    send(rows, **words)"),
                           ("passed", "Box([], bell=True)\nprint(save(1, 2, 'cet', 3))\nprint(send([], limit=3))")):
            with self.subTest(name):
                self.assertEqual(self.found(OFFERS + CALLS + "=== app/c.py\nfrom app.a import Box, save, send\n\n" + more + "\n"), (set(), set()))

    def test_a_layer_with_one_caller(self):
        text = "=== app/a.py\nfrom app.c import store\n\n\ndef keep(row, name):\n    return store(row, name=name)\n\n\ndef run(row):\n    return keep(row, 'day')\n\n\nprint(run(1), run(2))\n"
        for name, body, expected in (("own arguments", text, [("keep", "store")]), ("a constant gives it a meaning", text.replace("name=name", "name='day'"), []),
                                     ("a text says what it is for", text.replace("    return store", "    \"\"\"Rows of one day.\"\"\"\n    return store"), []),
                                     ("the argument means something else there", text.replace("def keep(row, name)", "def keep(row, day)").replace("name=name", "name=day"), [])):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                marks = project_of(body + "=== app/c.py\ndef store(row, name):\n    return row, name\n", folder)
                self.assertEqual([(one.name, one.value) for one in Unneeded(knowledge(folder, marks)).layers("app/a.py")], expected)

    def test_a_method_the_library_calls_by_its_prefix(self):
        text = "=== app/a.py\nfrom app.c import Base\n\n\nclass Row(Base):\n    def %s(self, value):\n        self.last = value\n        return value\n\n    def run(self):\n        self.%s(1)\n\n\nRow().run()\n=== app/c.py\nclass Base:\n    pass\n"
        for name, expected in (("keep_code", ["keep_code"]), ("validate_code", [])):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                marks = project_of(text % (name, name), folder)
                self.assertEqual([one.name for one in Unneeded(knowledge(folder, marks)).returns("app/a.py")], expected)

    def test_lost_arguments(self):
        self.assertEqual(lost_arguments([ast.parse("send(1, limit=2)\nsend(2, limit=2, a=1)")], [ast.parse("send(1)\nsend(3, a=3)")]), {("send", "limit")})
        self.assertEqual(lost_arguments([ast.parse("send(1, 2)")], [ast.parse("send(1)")]), {("send", "2")})


if __name__ == "__main__":
    unittest.main()
