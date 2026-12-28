"""The reader of the import statements finds what a walk of the whole tree finds."""
import ast
import itertools
import json
import operator
import sys
import tempfile
import unittest
from pathlib import Path

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode import syntax  # noqa: E402
from raccode.cli import value_matches  # noqa: E402
from raccode.flow.conditions import verdict  # noqa: E402
from raccode.index import index_python_source  # noqa: E402
from raccode.model.api import ProjectModel  # noqa: E402
from raccode.model.rows import row_bound  # noqa: E402
from raccode.rules.constants import is_fact_number  # noqa: E402
from raccode.sides.variable_defaults import constant_of  # noqa: E402

SOURCE = '''import first
if first:
    import second
elif 1:
    from third import a
else:
    from . import b
for x in ():
    import fourth
else:
    import fifth
while x:
    import sixth
with open("a") as file:
    import seventh
try:
    import eighth
except ImportError:
    eighth = None
    import ninth
else:
    import tenth
finally:
    import eleventh
try:
    pass
except* ValueError:
    import twelfth
match x:
    case 1:
        import thirteenth
class Shop:
    import fourteenth
    async def total(self):
        async with x:
            import fifteenth
        async for y in x:
            import sixteenth
'''


class ImportNodes(unittest.TestCase):
    def test_every_place_a_statement_can_stand_in(self):
        for source in (SOURCE, SOURCE.replace("except* ValueError", "except ValueError")):
            try:
                tree = ast.parse(source)
            except SyntaxError:   # except* is newer than the oldest Python the package runs on
                continue
            walked = [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
            self.assertCountEqual(syntax.import_nodes(tree), walked)
            self.assertEqual(len(walked), 17)


class LongNumberTest(unittest.TestCase):
    """Python writes no number of more than 4300 digits, json neither: one such number must not end the report."""
    LONG, HALF = "0x" + "f" * 4400, "0x" + "f" * 3000

    def test_the_code_is_written_as_it_stands(self):
        tree = syntax.parse_python("LIMIT = {0}\n".format(self.LONG))
        self.assertEqual(ast.unparse(tree), "LIMIT = " + self.LONG)
        self.assertEqual(tree.body[0].value.value, int(self.LONG, 16))

    def test_the_index_goes_into_json(self):
        source = "LIMIT = {0}\nLEAST = -{0}\nROOM = {1} * {1}\nSHORT = 5\n".format(self.LONG, self.HALF)
        entry = index_python_source(source, "shop.py")
        self.assertEqual(json.loads(json.dumps(entry))["constants"], [["SHORT", 4, 5]])

    def test_a_number_above_every_float_is_compared(self):
        """2048 bits, the modulus of a key: float() raises OverflowError."""
        big = "0x" + "f" * 512

        def of(text):
            return ast.parse(text.replace("BIG", big), mode="eval").body

        self.assertIs(verdict(of("x > BIG"), [(of("x > 5"), False)]), False)
        self.assertIsNone(verdict(of("x < BIG"), [(of("x > 5"), True)]))
        self.assertIs(verdict(of("x > -BIG"), [(of("x > BIG"), True)]), True)
        self.assertIsNone(verdict(of("x > BIG"), [(of("x > 1e999"), False)]))
        self.assertTrue(is_fact_number(int(big, 16)))
        self.assertFalse(is_fact_number(int(big, 16) + 1))
        self.assertEqual(constant_of(of("-BIG")), ("text", "-" + str(int(big, 16))))
        self.assertTrue(value_matches(int(big, 16), str(int(big, 16))))
        self.assertFalse(value_matches(int(big, 16), "5"))
        self.assertNotEqual(constant_of(of("BIG")), constant_of(of("BIG0")))

    def test_neighbours_above_the_exact_floats_stay_apart(self):
        """Every pair of comparisons with near numbers, against the numbers themselves."""
        signs = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "==": operator.eq}
        for base in (0, 2 ** 53, 2 ** 60, -2 ** 60, 2 ** 1100):
            room = [base + step for step in range(-3, 6)]
            for (one, first), (two, second) in itertools.product(signs.items(), repeat=2):
                for left, right in ((base, base), (base, base + 1), (base + 1, base), (base, base + 2)):
                    known = {second(value, right) for value in room if first(value, left)}
                    said = verdict(ast.parse("x {} {}".format(two, right), mode="eval").body, [(ast.parse("x {} {}".format(one, left), mode="eval").body, True)])
                    with self.subTest(base=base, given=one, asked=two, apart=right - left):
                        if said is not None:
                            self.assertEqual({said}, known)

    def test_more_rows_than_a_list_can_have(self):
        with tempfile.TemporaryDirectory() as folder:
            code = "def f(rows):\n    a = rows[:{0}]\n    b = range({0})\n    c = range({0}, 0, -1)\n    d = range(3)\n".format(2 ** 64)
            Path(folder, "shop.py").write_text(code, encoding="utf-8")
            model = ProjectModel(folder, cache_dir=False)
            tree = model.tree("shop.py")
            limits = [getattr(row_bound(model, line.value, "shop.py"), "limit", None) for line in tree.body[0].body]
        self.assertEqual(limits, [sys.maxsize, sys.maxsize, sys.maxsize, 3])


if __name__ == "__main__":
    unittest.main()
