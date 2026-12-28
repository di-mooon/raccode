"""The same lines twice in one function (clones/repeats.py): which lines are named and what the branch is silent about."""
import ast
import types
import unittest
import unittest.mock

from load_modules import load
from raccode.rules import copies

repeats = load("src/raccode/clones/repeats.py")

WORK = """    for {row} in {rows}:
        if {row}.price > {limit}:
            total += {row}.price
            stock.add({row})
        else:
            stock.skip({row})
        for part in {row}.parts:
            if part.is_ok:
                stock.keep(part)
        stock.done({row})
"""


def work(row="row", rows="old", limit="10"):
    return WORK.replace("{row}", row).replace("{rows}", rows).replace("{limit}", limit)


def function(*parts, head="def load(old, new, stock):"):
    return ast.parse(head + "\n    total = 0\n" + "".join(parts) + "    return total\n").body[0]


def places(node):
    return [(repeat.lines, repeat.other_lines, repeat.differences, others) for repeat, others in repeats.groups_of(repeats.repeats_of(node))]


class RepeatsTest(unittest.TestCase):
    def test_lines_and_what_differs(self):
        self.assertEqual(places(function(work(), work("item", "new", "20"))),
                         [((13, 22), (3, 12), ["row -> item", "old -> new", "10 -> 20"], [])])

    def test_it_goes_to_the_report(self):
        """The report asks every copy the same questions, whichever module found it."""
        node = function(work(), work("item", "new", "20"))
        (repeat, others), = repeats.groups_of(repeats.repeats_of(node))
        entry = types.SimpleNamespace(file="shop/orders.py", name="load", line=1, end_line=23)
        (rule_id, file, line, *_texts, (files, _size, _unused_at, sides, all_files)), = copies.plain_copies([repeats.RepeatFinding(entry, repeat, others)], [])[0]
        self.assertEqual(sides[0], (entry.file, entry.line, entry.name))
        self.assertEqual((rule_id, file, line, files, all_files), (repeats.RULE, "shop/orders.py", 13, ("shop/orders.py",), ("shop/orders.py",)))

    def test_the_third_copy_is_told_with_the_second(self):
        self.assertEqual(places(function(work(), work(rows="new"), work(rows="more")))[0][3], [23])
        self.assertEqual(len(places(function(work(), work(rows="new"), work(rows="more")))), 1)

    def test_a_function_inside_is_asked_alone(self):
        """A repeat in an inner function is a finding about that function, not about the outer one."""
        inner = "    def inner():\n        total = 0\n" + "".join("    " + line + "\n" for line in (work() + work(rows="new")).splitlines()) + "        return total\n"
        node = function(inner)
        self.assertEqual(places(node), [])
        self.assertEqual(len(places(node.body[1])), 1)

    def test_one_renaming_for_all_lines(self):
        for name, second, count in (("the same variable", work(), 1), ("another variable at the end", work().replace("stock.done(row)", "stock.done(part)"), 0),
                                    ("two variables become one", work().replace("part", "row"), 0)):
            with self.subTest(name):
                self.assertEqual(len(places(function(work(), second))), count)

    def test_a_later_start_that_goes_further(self):
        """The first line needs another renaming: the row without it is longer, and that row is named."""
        first = "    if stock.{0}:\n        stock.open({1})\n".format
        rest = "".join("    if stock.a{0}:\n        stock.b{0}(row)\n".format(number) for number in range(5))
        tail = "".join("    if {{0}}.c{0}:\n        {{0}}.d{0}(row)\n".format(number) for number in range(3)).format
        node = function(first("x", "new"), rest, tail("old"), "    print()\n", first("x", "old"), rest, tail("old"))
        self.assertEqual([lines for lines, *_ in places(node)], [(24, 39)])

    def test_names_of_a_handler_and_a_pattern(self):
        """A name in except and in case is a variable like any other: renamed everywhere it is a repeat, another one inside is not."""
        steps = "".join("        stock.step{0}(row, {{0}})\n".format(number) for number in range(9))
        for head in ("    try:\n        stock.open()\n    except KeyError as {0}:\n", *(["    try:\n        stock.open()\n    except* KeyError as {0}:\n"] if hasattr(ast, "TryStar") else [])):
            text = head + steps
            for name, second, count in (("renamed", text.format("err"), 1), ("another", head.format("e") + steps.format("new"), 0)):
                with self.subTest(head, name=name):
                    self.assertEqual(len(places(function(text.format("e"), second))), count)
        case = "    match old:\n        case {{'a': {0}, **{1}}}:\n" + "".join("            stock.step{0}({{0}}, {{1}})\n".format(number) for number in range(9))
        self.assertEqual(len(places(function(case.format("x", "more"), case.format("y", "others")))), 1)
        self.assertEqual(places(function(case.format("x", "more"), case.format("x", "more").replace("(x, more)", "(new, more)"))), [])

    def test_as_many_values_as_lines(self):
        """A function that has to take and return more than it has lines makes nothing simpler."""
        names = ["value{}".format(number) for number in range(12)]
        lines = "    if stock:\n" + "".join("        {0} = {0} + stock.{0}\n".format(name) for name in names[:9]) + "        stock.done()\n"
        head = "def load(stock, {}):".format(", ".join(names))
        self.assertEqual(places(function(lines, lines, "    print({})\n".format(", ".join(names)), head=head)), [])

    def test_what_the_branch_wrote(self):
        """A repeat that was there before the branch is not mentioned; half of the lines of one side is the work of the branch."""
        node = function(work(), work(rows="new"))
        other = "    while old:\n" + "".join("        stock.step{0}(old, total)\n".format(number) for number in range(10))
        entry = types.SimpleNamespace(kind="function", file="a.py", name="load", line=1, end_line=node.end_lineno)
        core = types.SimpleNamespace(parsed_repository_file=lambda file: ast.Module([node], []), is_frozen_constant_file=lambda file: file == "m.py")
        with unittest.mock.patch.object(repeats, "CORE", core):
            for name, changed_of, before, count in (
                    ("whole project", None, None, 1), ("a new file", lambda file: None, None, 1), ("another line", lambda file: {1, 2, 23}, None, 0),
                    ("one line of the copy", lambda file: {13}, None, 0), ("the second copy", lambda file: set(range(13, 23)), None, 1),
                    ("the first copy", lambda file: set(range(3, 9)), None, 1),
                    ("one copy before", lambda file: set(range(13, 23)), function(work()), 1),
                    ("both before, with other names", lambda file: set(range(3, 23)), function(work("item"), work("item", "new")), 0),
                    ("both before, one line of each changed", lambda file: set(range(3, 23)),
                     function(*(work(rows=rows).replace("stock.skip(row)", "stock.skip(row, 1)") for rows in ("old", "new"))), 0),
                    ("other lines twice before", lambda file: set(range(13, 23)), function(other, other.replace("old", "new")), 1)):
                with self.subTest(name):
                    self.assertEqual(len(repeats.repeat_findings([entry], changed_of, lambda asked, before=before: before)), count)
            entry.file = "m.py"
            self.assertEqual(repeats.repeat_findings([entry]), [])

    def test_a_text_of_several_lines_is_no_single_value(self):
        """Queries that differ in their columns are different work, not one value."""
        query = "    if row.is_new:\n        stock.run(\"\"\"\n            SELECT {}\n            FROM {}\n            {}\"\"\")\n"
        one = work() + query.format("id", "old", "WHERE a")
        found = places(function(one, "    print()\n", work() + query.format("id", "new", "WHERE a")))
        self.assertEqual([place[2] for place in found], [["'FROM old' -> 'FROM new'"]])
        found = places(function(one, "    print()\n", work() + query.format("id", "old", "WHERE a\n            LIMIT 1")))
        self.assertEqual([place[0] for place in found], [(19, 28)])   # the loop alone


if __name__ == "__main__":
    unittest.main()
