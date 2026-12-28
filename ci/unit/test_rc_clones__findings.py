"""A part of test_rc_clones.py: findings on a branch, levels and equal functions."""
import contextlib
import io
import os
import re
import textwrap
import unittest
import unittest.mock
from pathlib import Path

from test_rc_clones import BILL, EXPORT, OTHER, Projects, SAME_EXPORT, rc_clones
from raccode.clones import at_import, unused


class Findings(Projects):
    def test_function_inside_a_try_written_in_another_way(self):
        """The index of copies finds such a function, so the search by line and name must find it too: otherwise the search of copies fails."""
        head = "def {}(book, rows, rate):\n    try:\n        def add_rows(sheet, lines):\n"
        body = ("            sheet.start(rate, 'total')\n{}            sheet.write(0, sorted(found), rate * 2)\n"
                "            sheet.finish(len(found) + 1, 'done')\n            return found\n"
                "        return add_rows(book.sheet, rows)\n    finally:\n        book.close{}()\n")
        loop = "            found = []\n            for line in lines:\n                if line.price > rate:\n                    found.append(line.price * rate)\n"
        short = "            found = [line.price * rate for line in lines if line.price > rate]\n"
        found = self.rules({"app/a.py": head.format("save") + body.format(loop, ""), "app/b.py": head.format("dump") + body.format(short, "_all")})
        self.assertIn(("save.add_rows", "dump.add_rows"), {tuple(sorted(names, reverse=True)) for *_, own, other in found for names in [(own, other)]})

    def test_text_of_a_finding(self):
        found = self.find({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        self.assertEqual([finding.text() for finding in found], [
            "app/b.py:2 [DUPLICATE_FUNCTION] export_fields is the same code as export_awards in app/a.py:2, 2 places differ: "
            "Award -> Field, 'awards.csv' -> 'fields.csv'. Fix: give export_awards a parameter for what differs and call it. "
            "Rule: DUPLICATE_FUNCTION/likely-copy."])
        found = self.find({"app/a.py": SAME_EXPORT.format("awards"), "app/b.py": SAME_EXPORT.format("fields")})
        self.assertEqual([finding.text().rsplit(" Rule: ")[1] for finding in found], ["DUPLICATE_FUNCTION/function-copy."])

    def test_word_for_many_differences(self):
        """A similar copy that differs in eight places or more is not "the same code"."""
        body = ("def save_{}(rows, folder):\n    rows = list(rows)\n    lines = [{}Header('title', 'price', 'state')]\n    for row in rows:\n        total = {}Total(row.price * row.count, row.discount)\n"
                "        lines.append({}Line(row.title, total, row.state.lower()))\n        if row.is_late:\n            row.close(folder, len(lines))\n            lines.append({}Late(row.title, row.days))\n"
                "    lines.sort(key={}Order)\n    book = {}Workbook(lines, title={}Title(rows))\n    book.start(len(lines), folder.name)\n    {}Writer(book, folder)\n    book.close()\n    return book.path\n")

        def code(name, count):
            return body.format(name, *[name.title()] * count, *[""] * (8 - count))
        for count, said in ((7, "save_fields is the same code as save_awards in app/a.py:1, 7 places differ"), (8, "save_fields is similar code to save_awards in app/a.py:1, 8 places differ")):
            with self.subTest(count=count):
                found = self.find({"app/a.py": code("awards", count), "app/b.py": code("fields", count)})
                self.assertEqual([finding.rule_id for finding in found], ["DUPLICATE_FUNCTION/likely-copy"])
                self.assertIn(said, found[0].message)

    def test_copies_are_one_group(self):
        found = self.find({"app/{}.py".format(name): EXPORT.format(name, name.title()) for name in ("a", "b", "c", "d")})
        self.assertEqual((len(found), len(found[0].copies)), (1, 2))
        self.assertIn("; 2 more copies: ", found[0].message)

    def test_literal_copy_is_called(self):
        source = EXPORT.format("awards", "Award")
        found = self.find({"app/a.py": source, "app/b.py": source.replace("export_awards", "dump").replace("rows", "items")})
        self.assertEqual(found[0].fix, "call export_awards instead of keeping a copy")

    def test_module_that_imports_this_file(self):
        found = self.find({"app/a.py": EXPORT.format("awards", "Award"),
                           "app/b.py": "from app import a\n" + EXPORT.format("fields", "Field")}, None)
        self.assertEqual({finding.pair.own.file for finding in found}, {"app/b.py"})
        self.assertIn("app/b.py imports this file", rc_clones.advice(
            found[0].pair.other, found[0].pair.own, [], rc_clones.Hierarchy(self.index())))

    def test_sync_and_async_twins_versions_tests_and_migrations_are_silent(self):
        source, twin = EXPORT.format("awards", "Award"), EXPORT.format("fields", "Field")
        for name, paths in {"versions": ("api/v1/a.py", "api/v2/a.py"), "dated versions": ("sdk/v2025_10/a.py", "sdk/v2026_04/a.py"),
                            "migrations": ("app/a.py", "app/migrations/0002_x.py"), "tests": ("app/tests/a.py", "app/tests/b.py"),
                            "examples": ("app/a.py", "examples/a.py")}.items():
            with self.subTest(name):
                self.assertEqual(self.rules({paths[0]: source, paths[1]: twin}), [])
                for path in paths:
                    os.remove(path)
        self.assertEqual(self.rules({"app/a.py": source, "app/b.py": twin.replace("def ", "async def ").replace(
            "load_account(", "await load_account(")}), [])

    def test_two_examples_that_repeat_each_other(self):
        """Each example is read alone: what it repeats of the library or of another example is meant to be there."""
        source, twin = EXPORT.format("awards", "Award"), EXPORT.format("fields", "Field")
        for paths, expected in ((("examples/a.py", "examples/b.py"), 0), (("docs/a.py", "samples/b.py"), 0),
                                (("examples/a.py", "examples/migrations/b.py"), 0), (("examples/a.py", "app/b.py"), 0)):
            with self.subTest(paths):
                self.assertEqual(len(self.find({paths[0]: source, paths[1]: twin})), expected)
                for path in paths:
                    os.remove(path)

    def test_code_bound_to_its_module(self):
        """A few lines with a name each module defines for itself are no copy, a long function with it is one."""
        helper = "\n\ndef store(*rows, **options):\n    return {}(rows, options)\n"
        short = "def add(rows):\n    store(rows)\n    log(rows, 1)\n    return clean(rows.path)\n"
        long = EXPORT.format("awards", "Award").replace("load_account(", "store(")
        self.assertEqual(self.find({"app/a.py": short + helper.format("one"), "app/b.py": short + helper.format("two")}), [])
        self.assertEqual(len(self.find({"app/a.py": long + helper.format("one"), "app/b.py": long + helper.format("two")})), 1)
        beside = EXPORT.format("awards", "Award").replace("load_account(", "load_beside(__file__, ")
        self.assertEqual(len(self.find({"app/a.py": beside, "app/b.py": beside})), 1)

    def test_short_function_without_a_difference(self):
        """Shorter than a similar one must be; a hook a framework asks of every class is no copy."""
        equal = """
            class {}:
                def share_done(self):
                    total = self.count
                    if not total:
                        return 0
                    return floor((total - self.waiting) / total * 100)
            """
        hook = """
            class {}:
                def __getattr__(self, name):
                    if name.startswith("_") or name not in self.values:
                        raise AttributeError(name)
                    return self.values[name]
            """
        self.assertEqual(self.rules({"app/a.py": equal.format("Import"), "app/b.py": equal.format("Export")}),
                         [("DUPLICATE_FUNCTION", "method-copy", "Export.share_done", "Import.share_done")])
        self.assertEqual(self.rules({"app/a.py": hook.format("Import"), "app/b.py": hook.format("Export")}), [])

    def test_other_decorators_are_told(self):
        source, twin = EXPORT.format("awards", "Award"), EXPORT.format("fields", "Field")
        found = self.find({"app/a.py": "@needs('read')" + source, "app/b.py": "@needs('write')" + twin})
        self.assertIn("'awards.csv' -> 'fields.csv', the decorators differ.", found[0].message)
        self.assertEqual(found[0].fix, "move the body to one function with a parameter for what differs and call it in both places")

    def test_module_copied_whole(self):
        names = ("awards", "fields", "pages")
        files = {"app/{}.py".format(module): "\n".join(
            SAME_EXPORT.replace("writer.close()", "writer.close({!r})".format(name)).replace("Award", "{1}").replace(
                "rows.csv", "list.csv").format(name, name.title()) for name in names)
            for module in ("a", "b")}
        files["app/a.py"] = files["app/a.py"].replace("rows", "items")
        found = self.find(files)
        self.assertEqual([(finding.rule_id, finding.fix) for finding in found], [
            ("DUPLICATE_FUNCTION/module-copy", "import them from app/a.py instead of keeping copies"),
            ("DUPLICATE_FUNCTION/likely-copy", "give export_awards a parameter for what differs and call it")])

    def test_a_module_of_private_functions(self):
        """Names with an underscore belong to their module: no advice to import them."""
        files = {"app/{}.py".format(module): "\n".join(SAME_EXPORT.replace("def export", "def _export").format(name)
                                                       .replace("row.title", "row." + name) for name in ("awards", "fields", "pages")) for module in ("a", "b")}
        found = self.find(files)[0]
        self.assertEqual((found.rule_id, found.fix), (
            "DUPLICATE_FUNCTION/module-copy", "keep the shared code in one module and import it in both"))

    def test_a_plain_function_does_not_call_a_coroutine(self):
        plain, coroutine = SAME_EXPORT.format("fields"), SAME_EXPORT.format("awards").replace("def ", "async def ")
        for existing, new, fix in ((coroutine, plain, "move the work to a plain function and call it in both places"),
                                   (plain, coroutine, "call export_fields instead of keeping a copy")):
            self.commit({"app/a.py": existing, "app/b.py": "", "app/run.py": "from app import a, b\n\nJOBS = [a.export_awards, b.export_fields, a.export_fields, b.export_awards]\n"})
            self.assertEqual([finding.fix for finding in self.find({"app/b.py": new}, base="HEAD")], [fix])

    def test_the_same_lines_twice_in_one_function(self):
        """The branch wrote a copy of the lines into the same function; an old repeat with a new indent is not its work."""
        work = "    for {0} in {1}:\n        if {0}.price > 10:\n            total += {0}.price\n            stock.add({0})\n        else:\n" \
            "            stock.skip({0})\n        for part in {0}.parts:\n            if part.is_ok:\n                stock.keep(part)\n        stock.done({0})\n"
        once, again = work.format("row", "old"), work.format("item", "new")
        load = "def load(old, new, stock):\n    total = 0\n{}    return total\n"
        deeper = "    if stock.is_open:\n" + textwrap.indent(once + again, "    ")
        for name, before, after, count in (("written now", once, once + again, 1), ("both before", once + again, deeper, 0)):
            with self.subTest(name):
                self.commit({"app/stock.py": load.format(before)})
                self.write({"app/stock.py": load.format(after)})
                self.index()
                self.assertEqual([(finding.rule_id, finding.line) for finding in rc_clones.review_findings("HEAD")[0]],
                                 [("DUPLICATE_BLOCK/twice-in-function", 13)] * count)

    def test_the_only_changed_file_is_broken(self):
        self.commit({"app/a.py": EXPORT.format("awards", "Award")})
        self.write({"app/a.py": "def f(:\n"})
        self.index()
        findings, notes = rc_clones.review_findings("HEAD")
        self.assertEqual(findings, [])
        self.assertIn("app/a.py, line 1: invalid syntax", " ".join(notes))

    def test_broken_file_is_left_out(self):
        self.assertEqual(self.rules({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": "def f(:\n"}), [])


class Branches(Projects):
    def test_new_copy_of_existing_code(self):
        self.commit({"app/a.py": EXPORT.format("awards", "Award")})
        self.commit({"app/b.py": EXPORT.format("fields", "Field")})
        self.assertEqual(self.rules(base="HEAD~1"),
                         [("DUPLICATE_FUNCTION", "function-copy", "export_fields", "export_awards")])

    def test_new_file_not_in_git(self):
        self.commit({"app/a.py": EXPORT.format("awards", "Award")})
        self.assertEqual(self.rules({"app/b.py": EXPORT.format("fields", "Field")}, "HEAD"),
                         [("DUPLICATE_FUNCTION", "function-copy", "export_fields", "export_awards")])

    def test_copy_that_was_there_before_is_no_new_copy(self):
        """Only the change that the other one did not get is told."""
        self.commit({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        self.commit({"app/b.py": EXPORT.format("fields", "Field").replace("row.title", "row.name")})
        self.assertEqual([rule[1] for rule in self.rules(base="HEAD~1")], ["copy-not-changed"])

    def test_moved_copy_is_silent(self):
        self.commit({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        self.git("mv", "app/b.py", "app/c.py")
        self.commit({"app/c.py": EXPORT.format("fields", "Field").replace("export_fields", "fields_csv")})
        self.assertEqual(self.rules(base="HEAD~1"), [])

    def test_function_the_branch_made_a_copy(self):
        self.commit({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": "def export_fields(request):\n    return 1\n"})
        self.commit({"app/b.py": EXPORT.format("fields", "Field")})
        self.assertEqual(self.rules(base="HEAD~1"),
                         [("DUPLICATE_FUNCTION", "function-copy", "export_fields", "export_awards")])

    def test_the_one_that_can_call_the_other(self):
        """Two new copies: a method can call a function, a function cannot call a method."""
        method = "class Report:\n" + textwrap.indent(EXPORT.format("fields", "Field").strip("\n").replace("(request", "(self, request"), "    ")
        self.commit({"app/other.py": "x = 1\n"})
        self.write({"app/a.py": method + "\n", "app/b.py": EXPORT.format("awards", "Award")})
        self.assertEqual([(finding.pair.own.name, finding.fix) for finding in self.find(base="HEAD")],
                         [("Report.export_fields", "give export_awards a parameter for what differs and call it")])

    def test_two_new_copies_are_one_finding(self):
        self.commit({"app/x.py": "A = 1\n"})
        self.commit({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        found = self.find(base="HEAD~1")
        self.assertEqual(len(found), 1)
        self.assertIn(", which this branch also adds, ", found[0].message)

    def test_finding_stands_at_the_new_function(self):
        """The branch touched the old one too: that makes it no copy."""
        self.commit({"app/z.py": EXPORT.format("awards", "Award")})
        self.commit({"app/z.py": EXPORT.format("awards", "Award").replace("created_at", "made_at"),
                     "app/a.py": EXPORT.format("fields", "Field")})
        found = self.find(base="HEAD~1")
        self.assertEqual([(finding.pair.own.name, finding.pair.other.name) for finding in found],
                         [("export_fields", "export_awards")])
        self.assertNotIn("this branch", found[0].message)

    def review(self, *files):
        self.index()
        findings, notes = rc_clones.review_findings("HEAD", set(files) or None)
        return [(finding.pair.own.file, finding.lines[0], finding.sub_rule) for finding in findings], [
            note.split(" of copies")[0].split(" in code")[0] for note in notes]

    def test_findings_of_a_review(self):
        self.commit({"app/a.py": EXPORT.format("awards", "Award")})
        self.write({"app/b.py": EXPORT.format("fields", "Field"), "app/c.py": EXPORT.format("parts", "Part")})
        with unittest.mock.patch.object(rc_clones, "QUICK_FILES", 2):   # after an edit, nothing is kept yet
            self.assertEqual(self.review("app/c.py"), ([], []))
        self.assertEqual(self.review(), ([("app/b.py", 2, "function-copy")], ["copies"]))   # both new ones are one finding
        self.assertTrue(Path(".git/raccode-clones-python").is_file())
        with unittest.mock.patch.object(rc_clones, "QUICK_FILES", 0):
            self.assertEqual(self.review("app/c.py"), ([("app/c.py", 2, "function-copy")], []))
            self.write({"app/d.py": "x = 1\n"})
            self.assertEqual(self.review("app/c.py"), ([], []))

    def test_a_field_of_a_class_is_no_function(self):
        self.commit({"app/a.py": "class Page:\n    title = 'a'\n\n    def show(self):\n        return self.title\n"})
        self.write({"app/a.py": "class Page:\n    title = 'b'\n\n    def show(self):\n        return self.title\n"})
        self.index()   # forgets the files of the test before
        self.assertEqual(rc_clones.review_findings("HEAD"), ([], []))

    def test_nothing_to_say_about_copies(self):
        self.commit({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field"),
                     "app/old.py": "print 1\n"})
        self.assertEqual(self.review(), ([], []))
        self.write({"app/new.py": "LIMIT = 5\n", "README.md": "new\n"})
        self.assertEqual(self.review(), ([], []))
        self.write({"app/new.py": "def first(rows):\n    return rows[0]\n"})   # a function: what was not compared is told
        self.assertEqual([note[:32] for note in self.review()[1]], ["not checked for copies: 1 file t", "copies"])

    def test_lines_taken_away_make_a_copy(self):
        """The diff has no added line: the function stands in no list of changed lines."""
        self.commit({"app/a.py": BILL.format("bill", ""), "app/b.py": BILL.format("charge", "    trace(order, user)\n")})
        self.assertEqual(self.review(), ([], []))
        self.write({"app/b.py": BILL.format("charge", "")})
        self.assertEqual(self.review()[0], [("app/b.py", 2, "function-copy")])

    def test_unchanged_project_is_silent(self):
        self.commit({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        self.assertEqual(self.rules(base="HEAD"), [])


class EqualFirst(Projects):
    """A caller with little time gets the copies of whole functions before the rest is searched."""

    def handed_over(self, files):
        self.write(files)
        self.index()   # forgets the files of the last project
        early = []
        return early, rc_clones.review_findings(None, hand_over=early.extend)[0]

    def test_equal_functions_are_told_as_in_the_whole_search(self):
        for count in (2, 4, rc_clones.NEAR_EQUALS + 4):
            with self.subTest(count):
                early, whole = self.handed_over({"app/m{}.py".format(number): OTHER for number in range(count)})
                self.assertTrue(early)
                self.assertEqual([(finding.rule_id, finding.pair.own.file, finding.line, finding.message, finding.fix) for finding in whole if finding.is_sure],
                                 [(finding.rule_id, finding.pair.own.file, finding.line, finding.message, finding.fix) for finding in early])

    def test_one_that_is_kept_does_not_hide_the_others(self):
        """The first of twelve is deprecated and is compared with nobody: the other eleven are copies all the same."""
        files = {"app/m{}.py".format(number): OTHER for number in range(12)}
        files["app/m0.py"] = re.sub(r"(?m)^def ", "@deprecated\ndef ", OTHER)
        early, whole = self.handed_over(files)
        self.assertTrue(early)
        self.assertEqual([(finding.rule_id, finding.pair.own.file, finding.line) for finding in whole if finding.is_sure],
                         [(finding.rule_id, finding.pair.own.file, finding.line) for finding in early])   # the whole one counts the old function too

    def test_a_failure_leaves_the_whole_search(self):
        with unittest.mock.patch.object(rc_clones, "equal_pairs", side_effect=KeyError("odd")), contextlib.redirect_stderr(io.StringIO()) as said:
            early, whole = self.handed_over({"app/m{}.py".format(number): OTHER for number in range(2)})
        self.assertEqual(([], True), (early, bool(whole)))
        self.assertIn("odd", said.getvalue())

    def test_similar_functions_wait(self):
        early, whole = self.handed_over({"app/{}.py".format(name): EXPORT.format(name, name.title()) for name in ("awards", "fields", "parts")})
        self.assertEqual(([], 1), (early, len(whole)))


class Levels(Projects):
    """Sure copies are the same word for word; the others are told under a name that can be turned off."""

    def rules_of(self, files, base=None):
        return [(finding.rule_id.split("/")[1], finding.names) for finding in self.find(files, base=base)]

    def test_three_levels(self):
        long, short = SAME_EXPORT.format, "def {0}(rows, limit):\n    late = [row for row in rows if row.days > limit]\n" \
            "    late.sort(key=lambda row: (row.days, row.number))\n    return late\n"
        self.assertEqual(self.rules_of({"app/a.py": long("awards"), "app/b.py": long("fields")}),
                         [("function-copy", ("export_fields", "export_awards"))])
        self.assertEqual(self.rules_of({"app/a.py": short.format("late"), "app/b.py": short.format("overdue")}),
                         [("possible-copy", ("overdue", "late"))])
        self.assertEqual(self.rules_of({"app/a.py": long("awards"), "app/b.py": EXPORT.format("fields", "Field")}),
                         [("likely-copy", ("export_fields", "export_awards"))])

    def test_the_same_new_lines_in_both_copies(self):
        """A pair that was a copy before is not told as a new one, unless the branch writes the same into both."""
        old = {"app/a.py": SAME_EXPORT.format("awards"), "app/b.py": SAME_EXPORT.format("fields")}
        self.commit(old)
        self.write({"app/b.py": old["app/b.py"].replace("active=True", "active=None")})
        self.assertEqual(self.rules_of({}, "HEAD"), [("copy-not-changed", ("export_fields", "export_awards"))])
        self.write({path: text.replace("row.id, row.title", "row.id, row.number, row.title") for path, text in old.items()})
        self.assertEqual(self.rules_of({}, "HEAD"), [("function-copy", ("export_fields", "export_awards"))])

    def test_the_same_change_in_two_short_functions(self):
        """Too short to be told, but the branch had to write the change twice."""
        old = "class {0}(Page):\n    def can_add(self, request):\n        if settings.STAGE() == settings.STAGES.PROD:\n" \
            "            return False\n        elif request.user and is_staff(request.user):\n            return True\n" \
            "        else:\n            return False\n"
        files = {"app/a.py": old.format("First"), "app/b.py": old.format("Second")}
        self.assertEqual([rule for rule, _ in self.rules_of(files)], ["likely-copy"])
        self.commit(files)
        self.write({path: text.replace("is_staff(", "is_manager(") for path, text in files.items()})
        self.assertEqual([rule for rule, _ in self.rules_of({}, "HEAD")], ["possible-copy"])
        self.write({"app/b.py": files["app/b.py"].replace("PROD", "TEST").replace("is_staff(", "is_manager(")})
        self.assertNotIn("possible-copy", [rule for rule, _ in self.rules_of({}, "HEAD")])

    def test_the_equal_piece_when_much_differs(self):
        """A parameter for every place that differs is no function: only the lines that are the same are named."""
        body = SAME_EXPORT.format("awards").split("\n    ", 1)[1]
        different = "".join("    step_{0} = {1}_{0}(rows)\n".format(letter, "{0}") for letter in "abcdefgh")
        files = {"app/{}.py".format(name): "def export_{0}(rows):\n{1}    {2}".format(name, different.format(name), body)
                 for name in ("awards", "fields")}
        finding, = self.find(files)
        self.assertEqual((finding.level, finding.lines[0]), (2, 10))
        self.assertNotIn("differ", finding.message)

    def test_the_lines_that_make_it_sure_are_told(self):
        """The normal form pairs one line more eagerly than the equal statements, which only give names their values."""
        body = """
def {0}(key, number):
    {1}
    source = SOURCES.get(upload.source, UNKNOWN)
    states = (
        State.objects.filter(upload=upload, source=source, state=IMPORTED)
        .only("id")
        .iterator()
    )
    chunks = [[state.id for state in chunk] for chunk in batch(states, 100)]
    {2}
"""
        finding, = self.find({
            "app/a.py": body.format("resume", "progress = Progress.of(key)\n    upload = Upload.objects.get(pk=number)",
                                    "progress.total = len(chunks)\n    progress.save()\n    return [plan.s(ids) for ids in chunks]"),
            "app/b.py": body.format("run_now", "upload = Upload.objects.get(pk=number)\n    drop_old(upload)\n    log(key)",
                                    "for ids in chunks:\n        work(ids, number)\n    return finish(number)")})
        self.assertEqual((finding.level, [last - first >= 6 for first, last in (finding.lines, finding.other_lines)]),
                         (2, [True, True]), finding.message)

    def test_a_line_between_equal_pieces(self):
        """Three equal lines, a line of its own, three equal lines: one copy with a place that differs. The same six lines
        far apart, among other work, are two idioms."""
        body = """
def {0}(invoice, user, limits):
    {1}
    invoice.save(update_fields=["state", "number", "total", "closed_at"])
    notify_owner(invoice.owner, "closed", {{"number": invoice.number, "total": invoice.total}})
    history.add(invoice, "closed", {{"by": user.pk, "reason": limits.reason, "at": limits.now}})
    {2}
    mailer.send(user.email, "invoice closed", {{"number": invoice.number, "url": invoice.url}})
    archive.store(invoice.number, invoice.total, user.pk, folder=limits.folder, kind="invoice")
    metrics.count("invoice.closed", 1, tags={{"team": invoice.team, "plan": user.plan}})
    {3}
"""
        more = ["\n    ".join("{0}_{1} = {0}_{1}_of(user, {1})".format(name, number) for number in range(9)) for name in "ab"]
        for own, existing, levels in (("log.info('closed')", "user.refresh(invoice.team, force=True)", [2]), (*more, [0])):
            files = {"app/a.py": body.format("close", "log.info('a')", existing, "return limits.first"),
                     "app/b.py": body.format("finish", "check(user)", own, "drop(user, limits)")}
            for one, two in (("a", "b"), ("b", "a")):
                found = self.find({"app/a.py": files["app/{}.py".format(one)], "app/b.py": files["app/{}.py".format(two)]})
                self.assertEqual([finding.level for finding in found], levels, [finding.message for finding in found])

    def test_a_statement_that_is_repeated(self):
        """Six equal lines against four: the lines named on both sides are the same, and the order of the two functions
        does not decide the level."""
        line = "    a = session.scale(a.width, a.height, limits.maximum, mode='fast', owner=session.owner)\n"
        other = "".join("    step_{0} = make_{0}(session)\n".format(letter) for letter in "abcdef")
        for own, existing in ((4, 6), (6, 4)):
            finding, = self.find({"app/a.py": "def first(a, session, limits):\n" + other + line * existing + "    return a\n",
                                  "app/b.py": "def second(a, session, limits):\n    log(a)\n" + line * own + "    keep(a)\n"})
            self.assertEqual(finding.level, 2)
            self.assertEqual(finding.lines[1] - finding.lines[0], finding.other_lines[1] - finding.other_lines[0])
            self.assertNotIn("differ", finding.message)
            self.assertEqual(finding.lines[1] - finding.lines[0], 3, finding.message)
        short = "    total = rows.sum(limits.minimum, limits.maximum, limits.step)\n" \
            "    rows.close(total, limits.owner, limits.reason)\n" \
            "    history.add(rows, total, limits.owner, limits.maximum, limits.step, limits.reason, limits.source)\n"
        levels = [[finding.level for finding in self.find({
            "app/a.py": "def first(rows, limits):\n    log(rows)\n" + short * first + "    keep(rows)\n",
            "app/b.py": "def second(rows, limits):\n    check(limits)\n" + short * second + "    drop(rows)\n"})]
            for first, second in ((1, 2), (2, 1))]
        self.assertEqual(levels, [[0], [0]])   # three lines are an idiom, also when one function has them twice

    def test_an_inner_function_of_a_silent_hook(self):
        body = """
class {0}(Base):
    def to_representation(self, value):
        result = super().to_representation(value)

        def rows_of(items):
            found = {{}}
            for item in items:
                if item.hidden or item.total < self.minimum:
                    continue
                found[item.pk] = round(item.total * self.rate(item.currency), 2) + item.shipping
            return found
        result["rows"] = rows_of(value.items)
        return result
"""
        found = self.find({"app/a.py": body.format("First"), "app/b.py": body.format("Second")})
        self.assertEqual(len(found), 1)

    def test_a_private_function_of_another_module(self):
        text = SAME_EXPORT.replace("def export_{0}", "def _export_{0}") + "\n\nJOBS = [_export_{0}]\n"
        found = self.find({"app/a.py": text.format("awards"), "app/b.py": text.format("fields")})
        self.assertEqual([finding.fix for finding in found], [
            "move it to a shared module and call it in both places (_export_awards is private to app/a.py)"])

    def test_two_blocks_of_one_side_are_two_places(self):
        plain = SAME_EXPORT.format("awards")
        block = "    try:\n        {}()\n    except OSError:\n        pass\n"
        longer = plain.replace("    writer = ", block.format("lock") + "    writer = ").replace(
            "    writer.close()", block.format("wipe") + "    writer.close()").replace("export_awards", "export_all")
        message = self.find({"app/a.py": plain, "app/b.py": longer})[0].message
        self.assertIn("2 places differ: only here lines 7-10 (calls lock()), only here lines 15-18 (calls wipe())", message)


class ModulesThatWork(Projects):
    """A script without a guard runs when somebody imports it: its function moves to a module both can import."""
    COPY = SAME_EXPORT.format("fields")

    def fix(self, top, more=None, body=None):
        for item in (*vars(unused).values(), *vars(at_import).values()):
            if hasattr(item, "cache_clear"):
                item.cache_clear()
        self.write({"aday.py": self.COPY + top, "app/__init__.py": "", "app/other.py": (body or self.COPY) + "\n\ndef used():\n    return export_fields(1, 2)\n",
                    "app/calls.py": "from app.other import used\n\nused()\n", **(more or {})})
        found = [finding.fix for finding in self.find()]
        for path in more or {}:
            Path(path).unlink()
        self.assertEqual(len(found), 1, found)
        return found[0]

    def test_the_module_works(self):
        for name, top in (("arguments", "\n\nargs = parser.parse_args()\n"), ("the command line", "\n\nimport sys\nNAME = sys.argv[1]\n"), ("a file is written", "\n\nwith open('a.csv', 'w') as target:\n    target.close()\n"),
                          ("a picture", "\n\nfor day in range(3):\n    plt.plot(day)\n"), ("its own function is started", "\n\ndef work():\n    with open('a.csv', 'w') as target:\n        target.close()\n\n\nDONE = work()\n"),
                          ("rows are changed", "\n\nShop.objects.filter(id=1).delete()\n"), ("the input is read", "\n\nDATA = json.load(sys.stdin)\n"), ("a loop without an end", "\n\nwhile True:\n    step()\n"),
                          ("a client by its name", "\n\napi = httpx.Client()\nPAGE = api.get(URL)\n"), ("the other side of the guard", "\n\nif __name__ != '__main__':\n    args = parser.parse_args()\n"),
                          ("a request", "\n\nPAGE = requests.get(URL)\n")):
            with self.subTest(name):
                self.assertEqual(self.fix(top + "\nexport_fields(1, 2)\n"), "move it to a module both can import (aday.py does its work when it is imported)")

    def test_the_module_only_prepares(self):
        for name, top, more in (("constants", "\n\nPATTERN = re.compile('a')\nTEXT = open('a.txt').read()\n", {}), ("an application", "\n\napp = FastAPI()\napp.include_router(router)\napp.add_middleware(Middle)\n", {}),
                                ("a framework", "\n\ndjango.setup()\nadmin.site.register(Shop)\nlogging.basicConfig()\n", {}), ("its own preparation", "\n\ndef configure_logging():\n    return 1\n\n\nconfigure_logging()\n", {}),
                                ("others import it", "\n\nargs = parser.parse_args()\n", {"app/low.py": "import aday\n\naday.export_fields(1, 2)\n"}),
                                ("its own table", "\n\ndef fill():\n    TABLE.update(a=1)\n\n\nfill()\n", {}), ("a question to the command line", "\n\nTESTING = sys.argv[1] == 'test'\n", {}),
                                ("memory only", "\n\nBUFFER = io.StringIO()\nBUFFER.write('a')\nTEXT = yaml.dump(DEFAULTS)\n", {}), ("a guard", "\n\nif __name__ == '__main__':\n    args = parser.parse_args()\n", {}),
                                ("an old python", "\n\nif sys.version_info < (3, 10):\n    sys.exit('too old')\n", {}), ("only for the types", "\n\nif TYPE_CHECKING:\n    NAME = sys.argv[1]\n", {})):
            with self.subTest(name):
                self.assertNotIn("does its work", self.fix(top, more))


if __name__ == "__main__":
    unittest.main()
