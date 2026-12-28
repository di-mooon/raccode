"""Unit tests of copies that are still to be decided (clones/proven.py, clones/unused.py): what is proven, what is left to the
reader, and what the advice says when nobody uses one of the sides."""
import ast
import ntpath
import os
import re
import subprocess
import sys
import textwrap
import unittest
import unittest.mock
from pathlib import Path

import test_rc_clones
import test_rc_clones__report
from test_rc_clones import SAME_EXPORT, rc_clones
from raccode import core, outside_callers, shared
from raccode.clones import proven, unused, worth
from raccode.clones.report import CORE


class WhatIsProvenCase(test_rc_clones.Projects):
    def doubt_of(self, own, other, path="app/b.py", other_path="app/a.py", more=None):
        found = [finding for finding in self.find({other_path: other, path: own, **(more or {})}) if finding.level > rc_clones.LIKELY]
        for written in (path, other_path):
            Path(written).unlink()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].rule_id == "DUPLICATE_FUNCTION/possible-copy", bool(found[0].doubt))
        return found[0].doubt

    CLOSE = """    rows = load_rows(shop, day)
    total = 0
    for row in rows:
        total += row.amount * row.rate
        row.told = notify(row.owner, row.amount)
        row.save()
    shop.total = round(total, 2)
    shop.save()
    write_log(shop, day, total)
    report = open_report(shop, day)
    report.send(shop.owner, total)
"""

    def doubt_of_part(self, lines, end="", callers="close_day(1, 2)\n{0}(1, 2, 3)\n", name="pay", more=None, owner=""):
        """Of the same lines in two functions that do other work too."""
        other_work = "".join("    user.{0} = [{0}(item, day) for item in user.{0}_items if item.{0} > {1}]\n".format(name, number)
                             for number, name in enumerate(("bonus", "tax", "loan", "fine", "gift", "trip"), 3))
        more_work = "".join("    shop.{0} = {0}_of(shop, day, limit={1}) or shop.{0}\n".format(name, number)
                            for number, name in enumerate(("rent", "light", "water", "guard", "cards", "taxi"), 9))
        self.commit({
            "app/day.py": "def close_day(shop, day):\n" + more_work + lines + end, "app/calls.py": "from app.day import *\n\n" + callers.format(name),
            "app/part.py": owner + textwrap.indent("def {}({}shop, day, user):\n".format(name, "self, " if owner else "") + other_work + lines + end, "    " if owner else ""),
            **(more or {})})
        found = [finding for finding in self.find({}) if finding.level > rc_clones.LIKELY]
        self.assertEqual([finding.code for finding in found], ["DUPLICATE_BLOCK"])
        return found[0].doubt

    REFUSES = """    rows = load_rows(shop, day)
    if rows.status != 200:
        body = rows.text.strip()
        show_message(shop.owner, body)
        return {"status": "error", "message": body}
    try:
        total = count_rows(rows, shop.rate)
    except ValueError as error:
        shop.state = describe(error)
        report_error(shop.owner, error)
        return {"status": "error", "message": str(error)}
"""
    FRAME = """def {name}(request, number):
    shop = {load}
    if shop is None:
        raise NotFound("no shop of that number")
    try:
        {work}
    except ShopError as error:
        LOG.warning("%s: %s", number, error)
        raise ServerError(str(error)) from error
    {answer}
"""
    THREE = """    first = load_first(shop.first_table, day=day)
    second = load_second(shop.second_table, day=day)
    first.join(second, on=shop.key)
"""
    LITTLE = "".join("    shop.{0} = {0}_of(shop, day, limit=shop.limit)\n".format(name) for name in ("rent", "light")) + "".join(
        "    if shop.{0} is None:\n        shop.state = None\n        flash(shop.message)\n        return None\n".format(name) for name in ("rent", "light"))

    def count_of_work(self, lines, more):
        self.write({"app/day.py": "def close_day(shop, day):\n" + lines, "app/told.py": more})
        index = self.index()
        side = worth.Side(next(entry for entry in index.entries if entry.name == "close_day"), None)
        return len(proven.core_statements(side, lambda statement: proven.only_tells(index, statement)))

    DATA_CLASS = "from dataclasses import dataclass\n\n\nclass Base:\n    def open(self):\n        return 1\n\n\n@dataclass\nclass Day(Base):\n"
    MESSAGE = "def pay():\n    raise TypeError('use pay_twice() instead')\n"
    PROGRAM = {"app/asgi.py": "from app import calls\n\napplication = calls.start\n", "app/main.py": "from app import part, day\n\nday.close_day(1, 2)\n"}


class OneCauseCase(WhatIsProvenCase):
    CAUSES = {"rules": (
        ("both rules", "", {}, (), ["UNUSED_NEW_CODE"]), ("a comment", "  # noqa: UNUSED_NEW_CODE", {}, (), ["DUPLICATE_FUNCTION"])), "options": (
        ("only the copies", "", {}, ("--only", "DUPLICATE_FUNCTION"), ["DUPLICATE_FUNCTION"]),
        ("a setting", "", {"pyproject.toml": "[tool.raccode]\nignore = [\"UNUSED_NEW_CODE\"]\n"}, (), ["DUPLICATE_FUNCTION"]))}

    def assert_told_once(self, part):
        """The report tells the side to delete: the copy of it goes, but not for a guess, and not when a comment, a setting or --path took that finding away."""
        lines = self.REFUSES + "    return total\n"
        self.commit({"app/__init__.py": "", "app/calls.py": "from app.day import close_day\n\n\ndef start():\n    close_day(1, 2)\n", **self.PROGRAM,
                     "app/main.py": "from app import calls, part\n\ncalls.start()\nprint(part.__name__)\n", "app/asgi.py": "from app import calls\n\napplication = calls.start\n",
                     "app/day.py": "def close_day(shop, day):\n    shop.rent = rent_of(shop, day)\n    shop.light = light_of(shop, day)\n    shop.water = water_of(shop)\n" + lines})
        dead = "def pay_twice(shop, day, user):COMMENT\n    user.bonus = [bonus(item, day) for item in user.items]\n    user.tax = tax_of(user.items, day)\n" + lines
        for name, comment, more, options, told in self.CAUSES[part]:
            with self.subTest(name):
                self.commit({"app/part.py": dead.replace("COMMENT", comment), **more})
                run = subprocess.run([sys.executable, "-m", "raccode", "--all", "--no-django", *options], capture_output=True, text=True,
                                     env={**os.environ, "PYTHONPATH": str(Path(core.__file__).parents[1])}, check=False)
                report = run.stdout.partition("Checks turned off")[0]
                self.assertEqual([code for code in re.findall(r"(?m)^  app/part.py:1 \[(\w+)\]", report)], told, run.stdout + run.stderr)
                for path in more:
                    Path(path).unlink()


class WhatIsProven(WhatIsProvenCase):
    """A sure copy with something left to decide is told as possible-copy, with the reason."""

    def test_the_parts_ask_every_cause(self):
        for part, name in (("rules", "cause"), ("options", "options")):
            text = Path(__file__).with_name("test_rc_clones__doubts_{}.py".format(name)).read_text(encoding="utf-8")
            self.assertIn('self.assert_told_once("{}")'.format(part), text)
        self.assertEqual(set(OneCauseCase.CAUSES), {"rules", "options"})

    def test_ten_lines_that_do_work(self):
        self.assertEqual(self.doubt_of(SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")), "")

    def test_one_name_twice_in_a_file(self):
        """The later one wins when both stand in one block; in the branches of an if, under a decorator or with a use between them each has its case."""
        text = SAME_EXPORT.format("awards")
        inner = textwrap.indent(text, "    ")
        for between, first, second, is_lost in (("\n\n", text, text, True), ("\n\nLIMIT = 3\n\n\ndef send():\n    export_awards()\n\n\n", text, text, True),
                                                ("\n\nOLD = export_awards\n\n\n", text, text, False), ("\n\n", "@register\n" + text, text, False),
                                                ("else:\n", "if FAST:\n" + inner, inner, False)):
            with self.subTest(between + first[:12]):
                path = "app/twice.py"
                found = [finding for finding in self.find({path: first.rstrip() + "\n" + between + second}) if finding.level > rc_clones.LIKELY]
                self.assertEqual([finding.doubt for finding in found], [
                    "the second definition replaces the first, which never runs" if is_lost else
                    "one name is defined twice in a row, the second takes its place unless a decorator keeps the first" if "@" in first else
                    "one name is defined twice, each for another case"])

    def test_the_common_folder_on_windows(self):
        index = unittest.mock.Mock()
        reached = unittest.mock.Mock(files={"src/shop/db.py"})
        with unittest.mock.patch.object(proven, "reached_modules", return_value=reached), unittest.mock.patch.object(proven.os, "path", ntpath):
            self.assertTrue(proven.have_one_home(index, "src/shop/orders/a.py", "src/shop/billing/b.py"))
            self.assertFalse(proven.have_one_home(index, "src/mail/a.py", "src/mail/deep/b.py"))

    def test_a_part_that_does_work(self):
        self.assertEqual(self.doubt_of_part(self.CLOSE), "")

    def test_a_part_that_mostly_refuses(self):
        """Tests of the input with their answers and the lines after an error are no work, whatever shows the text."""
        lines = self.REFUSES
        self.assertIn("little work", self.doubt_of_part(lines, end="    return total\n"))
        more = "    shop.total = round(total * shop.rate, 2)\n    shop.save(update_fields=[\"total\"])\n"
        self.assertEqual(self.doubt_of_part(lines + more, end="    return total\n"), "")

    def test_parts_of_old_code_are_only_counted(self):
        self.doubt_of_part(self.CLOSE)
        self.assertEqual(len(self.reported()), 1)
        text = Path("app/part.py").read_text()
        for path in ("app/legacy/part.py", "app/deprecated/part.py"):
            with self.subTest(path):
                Path("app/part.py").unlink(missing_ok=True)
                self.write({path: text})
                self.assertEqual(self.reported(), [])
                self.assertEqual([finding.doubt for finding in self.find()], [proven.STANDS_ALONE])
                Path(path).unlink()

    def test_whole_functions_of_a_script_or_old_code_are_only_counted(self):
        """Two programs of one project are told, a copy in a script or in old code only with --weak."""
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        for path, more, is_told in (("app/b.py", "", True), ("app/legacy/b.py", "", False), ("app/scripts/b.py", "\n\nif __name__ == \"__main__\":\n    export_awards(open(\"a\"), [])\n", False)):
            with self.subTest(path):
                self.write({"app/a.py": other, path: own + more})
                found, = self.find()
                self.assertEqual((found.doubt, len(self.reported())), ("" if is_told else proven.STANDS_ALONE, int(is_told)))
                Path(path).unlink()

    def test_code_put_away_is_only_counted(self):
        """A folder archive that is a package is a part of the program, one without __init__.py keeps what nobody runs."""
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        for path, more, is_told in (("app/archive/b.py", {}, False), ("app/archive/b.py", {"app/archive/__init__.py": ""}, True), ("app/_v1_archive/b.py", {}, False),
                                    ("app/unused_tasks/b.py", {"app/unused_tasks/__init__.py": ""}, False), ("app/archive.py", {}, True), ("app/unusedness/b.py", {}, True)):
            with self.subTest(path, more=more):
                self.write({"app/a.py": other, path: own, **more})
                self.assertEqual(len(self.find()), 1)
                self.assertEqual(len(self.reported()), int(is_told))
                for written in (path, *more):
                    Path(written).unlink()

    def test_a_copy_a_comment_speaks_of_is_only_counted(self):
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        for comment, is_told in (("# mirrors export_fields, keep both in sync", False), ("# the awards of one account", True)):
            with self.subTest(comment):
                self.write({"app/a.py": other, "app/b.py": comment + own})
                self.assertEqual((len(self.find()), len(self.reported())), (1, int(is_told)))

    def test_the_frame_of_a_handler_is_only_counted(self):
        """Its tests, its answers and what follows an error are equal, every statement that works has something of its own."""
        def index_of(second_load, second_work):
            self.write({"app/a.py": self.FRAME.format(name="close_shop", load="find_shop(number)", work="total = close(shop, request.day)", answer="return total"),
                        "app/b.py": self.FRAME.format(name="open_shop", load=second_load, work=second_work, answer="return total")})
            index = self.index()
            own, other = sorted((entry for entry in index.entries if entry.name in ("close_shop", "open_shop")), key=lambda entry: entry.file)
            pair = rc_clones.with_template(index, rc_clones.compare(index, own, other))
            finding = rc_clones.Finding(pair, "function-copy", "", "")
            return proven.is_bare_frame(index, finding, pair.match)
        self.assertTrue(index_of("Shop.objects.filter(number=number).first()", "total = reopen(shop, request.owner)"))
        self.assertFalse(index_of("find_shop(number)", "total = reopen(shop, request.owner)"))

    def test_a_statement_of_one_side_is_told(self):
        saved = "    shop.save()\n"
        self.doubt_of_part(self.CLOSE)
        self.write({"app/day.py": Path("app/day.py").read_text().replace(saved, saved + "    shop.lock(day)\n")})
        self.assertEqual([finding.doubt for finding in self.reported()], ["1 place differs, a statement stands in only one of the two"])

    def test_two_packages_of_one_program_are_told(self):
        """Packages that load nothing in common, side by side at the top or below one folder: the reader decides where the function goes."""
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        for path in ("mail/b.py", "app/mail/b.py"):
            with self.subTest(path):
                self.write({"app/shop/a.py": other, path: own})
                self.assertEqual([finding.doubt for finding in self.reported()], ["the two modules load nothing of the project in common"])
                Path(path).unlink()

    def test_parts_with_little_work_are_told(self):
        """Two queries and two tests in two functions: the same rule is kept twice, however little the lines do."""
        for part in (self.LITTLE, self.CLOSE):
            with self.subTest(part):
                self.doubt_of_part(part)
                self.assertEqual(len(self.reported()), 1)

    def test_a_long_list_of_parts_ends(self):
        """The longest are told, the others are counted with the similar pairs; whole functions are no part of it."""
        self.doubt_of_part(self.LITTLE)
        self.write({"app/a.py": SAME_EXPORT.format("fields"), "app/archive.py": SAME_EXPORT.format("awards")})
        everything = self.reported()
        with unittest.mock.patch.object(rc_clones, "MOST_DOUBTED_PARTS", 0):
            left = self.reported()
        self.assertEqual({finding.code for finding in everything} - {finding.code for finding in left}, {"DUPLICATE_BLOCK"})
        self.assertEqual(len(self.find()), len(everything))

    def test_what_a_function_does_decides_whether_a_call_is_work(self):
        """Not its name: one that stores or sends something works, one that only prints does not; a library is unknown."""
        lines, head = self.THREE + "    notify_owner(shop.owner, first.total)\n", "def notify_owner(owner, *totals):\n"
        for name, helper, expected in (
                ("unknown", "", True), ("sends", head + "    mailer.send(owner.email, totals)\n", True), ("prints", head + "    text = \"{} of {}\".format(owner, totals)\n    print(text)\n", False),
                ("hands on to one that prints", head + "    show(owner)\n\n\ndef show(owner):\n    LOG.info(\"asked %s\", owner)\n", False),
                ("hands on to one that stores", head + "    show(owner)\n\n\ndef show(owner):\n    owner.asked = count_of(owner)\n", True),
                ("calls itself", head + "    notify_owner(owner)\n", True), ("one of two works", head + "    print(owner)\n\n\nclass Desk:\n    def notify_owner(self, owner):\n        owner.save()\n", True)):
            with self.subTest(name):
                self.assertEqual(self.count_of_work(lines, helper), 3 + expected)

    def test_what_is_silent_is_counted_and_listed(self):
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        self.write({"app/archive/b.py": own, "app/a.py": other})
        shown = test_rc_clones__report.Commands.run_main(self)[0]
        self.assertIn("1 further similar pair of less weight", shown)
        self.assertNotIn("possible-copy", shown)
        listed = test_rc_clones__report.Commands.run_main(self, "--weak")[0]
        self.assertIn("possible-copy", listed)
        self.assertIn("app/archive/b.py", listed)

    def test_a_part_nobody_calls(self):
        """The one that is dead goes, it needs no function for its lines."""
        self.assertIn("no code calls pay_twice", self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="pay_twice"))

    def test_a_name_that_is_only_mentioned(self):
        """An import, __all__, a docstring, a comment and a guide call nothing; an argument, a text for getattr and a template do."""
        for text, is_dead in (("from app.part import pay_twice\n\n__all__ = ['pay_twice']\n", True), ('"""See pay_twice."""   # pay_twice\n', True),
                              ("def pay_twice():\n    return 1\n\n\npay_twice()\n", True),
                              ("from app.part import pay_twice as pay\n\npay(1, 2, 3)\n", False), ("from app import part\n\nJOBS = [part.pay_twice]\n", False), ("from app import part\n\nJOB = getattr(part, 'pay_twice')\n", False),
                              ("RUN = {'pay': 'app.part.pay_twice'}\n", False), ("MAIL = Template('{{ part.pay_twice(day) }}')\n", False),
                              ("def pay_twice(day):\n    from app.part import pay_twice\n    return pay_twice(day)\n", False),
                              ("class Run:\n    from app.part import pay_twice\n\n    def go(self):\n        self.pay_twice(1)\n", False)):
            with self.subTest(text):
                doubt = self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="pay_twice", more={"app/more.py": text, "guide.md": "pay_twice()\n"})
                self.assertEqual("no code calls pay_twice" in doubt, is_dead, doubt)

    def test_a_text_file_that_is_no_guide(self):
        for path in ("app/templates/mail.txt", "app/templates/mail.md", "app/templates/authors.html", "crontab.txt"):
            with self.subTest(path):
                self.assertNotIn("no code calls", self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="pay_twice", more={path: "{{ part.pay_twice }}\n"}))
                Path(path).unlink()

    def test_a_method_its_class_hands_out(self):
        """JOBS = {1: pay_twice} in the body of the class; clean() of a model is called by Django."""
        self.assertNotIn("no code calls", self.doubt_of_part(self.CLOSE, "\nJOBS = {1: pay_twice}\n", callers="close_day(1, 2)\n", name="pay_twice", owner="class Day:\n"))
        self.assertNotIn("no code calls", self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="clean", owner="class Day(models.Model):\n"))

    def test_a_method_nobody_calls(self):
        for base, more, is_dead in (("", "", True), ("(Plugin)", "", False), ("", "day.pay_twice(1, 2)\n", False), ("", "pay_twice = 3\nprint(pay_twice)\n", True)):
            with self.subTest(base + more):
                doubt = self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n" + more, name="pay_twice", owner="class Day{}:\n".format(base))
                self.assertEqual("no code calls Day.pay_twice" in doubt, is_dead, doubt)

    def test_a_file_with_a_mark_at_its_start(self):
        """The index reads its bytes, the rules its text: both see the same functions."""
        loop = "def open_rows(rows):\n    found = []\n    for row in rows:\n        if row.state == 'open' and row.total > 0:\n            found.append(row.total * row.rate + row.tax)\n" \
               "    log.info('rows', len(found))\n    return sorted(found)\n"
        short = "def late_rows(rows):\n    found = [row.total * row.rate + row.tax for row in rows if row.state == 'open' and row.total > 0]\n" \
                "    log.info('rows', len(found))\n    return sorted(found)\n"
        self.write({"app/loop.py": "\ufeff" + loop, "app/short.py": "\ufeff" + short})
        self.assertIsNotNone(CORE.parsed_repository_file("app/loop.py"))
        self.find()

    def test_a_class_nobody_names(self):
        """Its __init__ is dead with it, whatever other class has one; a class somebody makes, registers or loads is in use."""
        for owner, more, is_dead in (("class Day:\n", "", True), ("@dataclass\nclass Day:\n", "", True), ("class Day(torch.nn.Module):\n", "", True),
                                     ("class Day:\n", "part.Day(1, 2, 3)\n", False), ("@register\nclass Day:\n", "", False),
                                     ("class Day(BaseCommand):\n", "", False)):
            with self.subTest(owner + more):
                shared.forget_model()
                head = "import torch\nfrom dataclasses import dataclass\nfrom django.core.management import BaseCommand\nfrom app.kinds import register\n\n\n"
                doubt = self.doubt_of_part(self.CLOSE, callers="from app import part\n\nclose_day(1, 2)\n" + more, name="__init__", owner=head + owner)
                self.assertEqual("no code names the class Day" in doubt, is_dead, doubt)

    def test_a_name_read_at_run_time(self):
        for text in ("getattr(part, sys.argv[1])(1)", "vars(part)['pay_' + kind](1)", "dict(inspect.getmembers(part, inspect.isfunction))",
                     "# Code generated by a tool. DO NOT EDIT.\npart.pay_twice(1)"):
            with self.subTest(text):
                self.assertNotIn("no code calls", self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="pay_twice", more={
                    "app/more.py": (text if text.startswith("#") else "from app import part\n\n" + text) + "\n"}))

    def test_a_dead_method_is_no_advice_to_delete(self):
        """A library may call it on the object it was given."""
        doubt = self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="process_item", owner="class Day:\n", more={
            "app/asgi.py": "from app import calls\n\napplication = calls.start\n", "app/main.py": "from app import part, day\n\nday.close_day(1, 2)\nprint(part.Day())\n"})
        self.assertIn("no code calls Day.process_item", doubt)

    def test_a_method_only_a_message_names(self):
        """A class of the project above it and a data class are no library; the hint never says to delete it."""
        doubt = self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="pay_twice", owner=self.DATA_CLASS, more={"app/more.py": self.MESSAGE})
        self.assertEqual(doubt, "no code calls Day.pay_twice, one copy may be dead code")
        self.assertNotIn("delete", " ".join(finding.fix for finding in self.find({})))

    def test_a_side_that_may_be_called(self):
        """Each of these leaves the finding as it is."""
        for name, owner, more in (
                ("a library above", self.DATA_CLASS.replace("(Base)", "(Handler)"), {}),
                ("a library above the class above", self.DATA_CLASS.replace("class Base:", "class Base(Handler):"), {}),
                ("the class above declares it", self.DATA_CLASS.replace("def open", "def pay_twice"), {}),
                ("a decorator registers it", self.DATA_CLASS + "    @app.task\n", {}),
                ("a decorator of the project registers it", self.DATA_CLASS + "    @keep\n", {"app/keep.py": "JOBS = []\n\n\ndef keep(job):\n    JOBS.append(job)\n    return job\n"}),
                ("a class decorator registers it", self.DATA_CLASS.replace("@dataclass", "@register"), {}),
                ("a name nobody can read", self.DATA_CLASS, {"app/run.py": "from app.part import Day\n\ngetattr(Day(), input())(1, 2)\n"}),
                ("a library class of the same name above", "import admin\n\n\nclass Base(admin.Base):\n    pass\n\n\nclass Day(Base):\n", {}),
                ("an imported library class the project has a namesake of", "from logging import Handler\n\n\nclass Day(Handler):\n", {"app/keep.py": "class Handler:\n    pass\n"}),
                ("another class with the method", self.DATA_CLASS, {"app/run.py": "class Night:\n    def pay_twice(self):\n        return 1\n"}),
                ("the class above asks for a name", "from app.keep import Reader\n\n\nclass Day(Reader):\n", {
                    "app/keep.py": "class Reader:\n    def run(self, action):\n        return getattr(self, action)(1)\n"}),
                ("a call inside a message", self.DATA_CLASS, {"app/run.py": "print(getattr(day, 'pay_twice')(1))\n"}),
                ("a wrapper that is registered", self.DATA_CLASS + "    @keep\n", {"app/keep.py": "def keep(job):\n    @app.task\n    def run():\n        return job()\n    return run\n"}),
                ("its name as text", self.DATA_CLASS, {"app/run.py": "JOBS = ['pay_twice']\n"}),
                ("its name in a template", self.DATA_CLASS, {"app/run.py": "MAIL = Template('{{ day.pay_twice }}')\n"})):
            with self.subTest(name):
                outside_callers.definitions_of.cache_clear()
                self.assertEqual(self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="pay_twice", owner=owner, more={"app/more.py": self.MESSAGE, **more}), "")
                for path in more:
                    Path(path).unlink()

    def test_a_decorator_that_only_wraps(self):
        wraps = "def logged(job):\n    def run(*values):\n        print(job)\n        return job(*values)\n    return run\n"
        for decorator in ("@logged", "@retry(times=3)"):
            with self.subTest(decorator):
                doubt = self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="pay_twice", owner=self.DATA_CLASS + "    " + decorator + "\n", more={"app/logged.py": wraps})
                self.assertIn("no code calls Day.pay_twice", doubt)

    def test_a_caller_the_review_skips(self):
        """A generated file uses it: the hint names the file."""
        for path, text in (("app/more.py", "from app import part\n\npart.pay_twice(1)\n"), ("app/urls.py", "from app import part\n\nURLS = [part.pay_twice]\n"),
                           ("app/run.yaml", "run: app.part.pay_twice\n")):
            with self.subTest(path):
                doubt = self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="pay_twice", more={path: "# Code generated by a tool. DO NOT EDIT.\n" + text})
                self.assertEqual(doubt, "only {} uses pay_twice, a file the review skips".format(path))
                Path(path).unlink()

    def test_a_dead_part_is_deleted(self):
        """The rule of unused code proves it dead: the advice is to delete it, not to share its lines."""
        self.assertEqual(self.doubt_of_part(self.CLOSE, callers="close_day(1, 2)\n", name="pay_twice", more={
            "app/asgi.py": "from app import calls\n\napplication = calls.start\n", "app/main.py": "from app import part, day\n\nday.close_day(1, 2)\n"}), "")
        found = [finding for finding in self.find({}) if finding.level > rc_clones.LIKELY]
        self.assertEqual([finding.fix for finding in found], ["delete the unused function pay_twice in app/part.py, no code calls it: do not merge the two"])

    def test_little_work_and_a_side_nobody_uses(self):
        """There is another doubt, but a dead copy is not to be joined at all. What is not proven leaves the advice as it is."""
        dead = "no code calls pay_twice, one copy may be dead code"
        for name, callers, more, is_dead in (
                ("dead", "close_day(1, 2)\n", {}, True), ("called", "close_day(1, 2)\n{0}(1, 2, 3)\n", {}, False),
                ("a message names it", "close_day(1, 2)\n", {"app/more.py": self.MESSAGE}, False)):
            with self.subTest(name):
                doubt = self.doubt_of_part(self.REFUSES, end="    return total\n", callers=callers, name="pay_twice", more={**self.PROGRAM, **more})
                self.assertTrue(doubt)
                found, = (finding for finding in self.find({}) if finding.level > rc_clones.LIKELY)
                self.assertEqual((dead in found.message, found.fix.startswith("delete the unused function pay_twice in app/part.py"), found.unused_at),
                                 (True, True, ("app/part.py", 1)) if is_dead else (False, False, None), found.message + found.fix)
                self.assertEqual(found.message.count("Decide whether"), 1)
                for path in more:
                    Path(path).unlink()

    def test_a_side_others_may_use(self):
        """An installed package: that nothing here calls the function proves nothing."""
        self.doubt_of_part(self.REFUSES, end="    return total\n", callers="close_day(1, 2)\n", name="pay_twice", more={
            "app/main.py": "from app import part, day\n\nday.close_day(1, 2)\n", "pyproject.toml": "[project]\nname = 'app'\nversion = '1'\n[build-system]\nrequires = ['setuptools']\n"})
        found, = (finding for finding in self.find({}) if finding.level > rc_clones.LIKELY)
        self.assertNotIn("delete", found.fix)
        self.assertIsNone(found.unused_at)

    def test_three_statements(self):
        """Three small ones are the way to write it; one large query among them is a rule of the project."""
        small = "    order = session.get(key)\n    order.touch(day)\n    session.commit()\n"
        large = small.replace("session.get(key)", "session.query(Order).filter(Order.day == day, Order.shop == shop.id, Order.paid.is_(None)).order_by(Order.day, Order.id).first()")
        for code, is_small in ((small, True), (large, False), (small + "    order.tell(shop)\n", False)):
            with self.subTest(code):
                self.assertEqual(proven.is_small_work(unittest.mock.Mock(body=ast.parse(textwrap.dedent(code)).body)), is_small)

    def test_a_part_that_ends_the_loop_around_it(self):
        inside = textwrap.indent(self.CLOSE, "    ")
        for name, last, doubt in (("ends it", "        if total > shop.most:\n            shop.stop(day)\n            break\n", "end a loop"),
                                  ("a loop of its own", "        for owner in shop.owners:\n            if owner.tell(total):\n                break\n", "")):
            with self.subTest(name):
                lines = "    for step in range(shop.steps):\n" + inside + last
                told = proven.leaves_loop(ast.parse(textwrap.dedent(inside + last)).body)
                self.assertEqual(told, bool(doubt))
                self.assertEqual(self.doubt_of_part(lines), "")   # with its loop it can be moved

    def test_lines_that_only_test_and_tell(self):
        """What a person reads and the ways out are no work a shared function would save."""
        lines = """    self.stdout.write("Finished scanning the rows of " + shop.name)
    self.stdout.write("Found the logs of " + str(day))
    if shop.total == 0:
        self.stdout.write(self.style.success("No records of the day were found."))
        return None
    if shop.is_closed:
        flash_error(gettext("The shop is closed."))
        return redirect_to("shop", shop=shop.id)
    self.stdout.write("Removing the items of " + shop.name)
    self.stdout.write("Removed the items of " + str(day))
"""
        self.assertEqual(self.doubt_of_part(lines), proven.LITTLE_WORK)

    def test_a_line_that_undoes_or_writes_a_file_is_work(self):
        for code, doubt in (("if row is None:\n    db.rollback()\n    raise NotFound()", 2), ("handle.write(text)", 1), ("flash_firmware(device)", 1), ("messages.success(request, text)", 0),
                            ("sys.stderr.write(text)", 0), ("if row is None:\n    flash_error(text)\n    return None", 0)):
            with self.subTest(code):
                side = unittest.mock.Mock(body=ast.parse(code).body, code_lines=3)
                self.assertEqual(proven.work_in(side), (3, doubt))

    def test_the_else_of_a_loop_leaves_the_loop_around_it(self):
        for code, leaves in (("for x in y:\n    a(x)\nelse:\n    break", True), ("for x in y:\n    break\nelse:\n    a(x)", False),
                             ("while x:\n    if a(x):\n        continue", False), ("if x:\n    continue", True)):
            with self.subTest(code):
                block = ast.parse("while True:\n" + "\n".join("    " + line for line in code.split("\n"))).body[0].body
                self.assertEqual(proven.leaves_loop(block), leaves)

    def test_a_call_cannot_return_for_its_caller(self):
        find = """def find_total(shop, day):
    path = shop.folder / day.name
    if not path.exists():
        return None
    size = path.stat().st_size
    key = shop.key_of(path, size)
    saved = shop.cache / key
    if saved.exists():
        text = saved.read_text()
        shop.hits += 1
        return round(float(text), 2)
"""
        own = find.replace("find_total", "total_of") + "    total = count_rows(shop, day)\n    saved.write_text(str(total))\n    shop.misses += 1\n    return total\n"
        self.commit({"app/a.py": find + "\n\n" + own, "app/calls.py": "find_total(1, 2)\ntotal_of(1, 2)\n"})
        found = [finding for finding in self.find({}) if finding.level > rc_clones.LIKELY]
        self.assertEqual([(finding.fix, finding.doubt) for finding in found],
                         [("call find_total for these lines", "the lines return early, a call cannot do that for its caller")])

    def test_a_module_both_load(self):
        head = "from core.tools import load_account, open_writer\n\n"
        self.assertEqual(self.doubt_of(head + SAME_EXPORT.format("awards"), head + SAME_EXPORT.format("fields"), "mail/b.py", more={
            "core/tools.py": "def load_account(number, active):\n    return number\n\n\ndef open_writer(folder, name):\n    return name\n"}), "")

    def test_what_says_that_both_are_meant_to_stay(self):
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        tools = {"core/tools.py": "def load_account(number, active):\n    return number\n\n\ndef open_writer(folder, name):\n    return name\n"}
        head = "from core.tools import load_account, open_writer\n\n"
        for reason, arguments in (
                ("another project", (own, other, "app/vendor/b.py", "app/vendor/a.py")),
                ("same files", (head + own, head + own, "slack/send.py", "mail/send.py", tools)),
                ("shipped alone", (head + own, head + other, "mail/b.py", "app/a.py", {**tools, "mail/setup.py": ""})),
                ("async code", (own, own, "app/async_billing.py", "app/billing.py")),
                ("decorators", ("@cached\n" + own, other)),
                ("is known", ("# copied from a.py: that module loads this one\n" + own, other)),
                ("is known", (own, other.replace("):\n", "):\n    \"\"\"Duplicated in b.py.\"\"\"\n", 1)))):
            with self.subTest(reason):
                self.assertIn(reason, self.doubt_of(*arguments))
                if "setup" in str(arguments):
                    Path("mail/setup.py").unlink()

    def test_a_comment_that_speaks_of_something_else(self):
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        self.assertEqual(self.doubt_of("# drops duplicate rows\n" + own, other), "")

    def test_lines_every_module_of_the_project_writes(self):
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        lines = other.split("\n", 1)[1]
        others = {"app/m{}.py".format(number): "def work_{0}(rows):\n    first_{0}(rows, {0})\n{1}".format(number, lines) for number in range(12)}
        self.write(others)
        index = rc_clones.Index(sorted([*others]), rc_clones.PythonFiles)
        finding = unittest.mock.Mock(code="DUPLICATE_FUNCTION", copies=[])
        finding.pair.own = index.entries[0]
        self.assertFalse(proven.is_frame(index, finding))   # its first statement is its own
        finding.code, finding.lines = "DUPLICATE_BLOCK", (3, index.entries[0].end_line)
        self.assertTrue(proven.is_frame(index, finding))

    def test_the_other_value(self):
        own, other = (SAME_EXPORT.format(name).replace("account_id):", "account_id, old_id):") for name in ("awards", "fields"))
        self.assertEqual(self.doubt_of(own, other), "")
        self.assertIn("both have the two", self.doubt_of(own.replace("load_account(account_id", "load_account(old_id"), other))

    def test_the_module_both_load(self):
        """Neither of two integrations is the owner of the function: it goes to the module both have."""
        head = "from core.{} import load_account, open_writer\n\n"
        text = "def load_account(number, active):\n    return number\n\n\ndef open_writer(folder, name):\n    return name\n"
        files = {"core/a.py": head.format("common") + SAME_EXPORT.format("awards"), "core/b.py": head.format("common") + SAME_EXPORT.format("fields"), "core/common.py": text, "core/run.py": "from core import a, b\n\nJOBS = [a.export_awards, b.export_fields]\n"}
        self.assertEqual([finding.fix for finding in self.find(files)], ["move it to core/common.py, which both load, and call it in both places"])
        files["core/b.py"] = "from core.a import export_awards\n" + files["core/b.py"] + "\n\nexport_awards(1, 2)\n"
        self.assertNotIn("common.py", self.find(files)[0].fix)

    def test_each_side_loads_its_own_module_of_that_name(self):
        """lib.common is another file in each of the two folders that are put on a machine: neither is the module of both."""
        head = "from lib.common import load_account, open_writer\n\n"
        text = "def load_account(number, active):\n    return number\n\n\ndef open_writer(folder, name):\n    return name\n"
        files = {"board/lib/a.py": head + SAME_EXPORT.format("awards"), "board/lib/common.py": text, "phone/lib/b.py": head + SAME_EXPORT.format("fields"), "phone/lib/common.py": text + "\n\nLIMIT = 3\n"}
        self.assertTrue(self.find(files))
        self.assertEqual([finding.fix for finding in self.find(files) if "both load" in finding.fix], [])

    def test_a_base_class_with_a_method_of_this_name(self):
        method = textwrap.indent(SAME_EXPORT.format("rows").strip().replace("(request", "(self, request"), "    ")
        kids = "class One(Base):\n{0}\n\n\nclass Two(Base):\n{0}\n".format(method)
        for own, doubt in (("    kind = 1\n", ""), ("    def export_rows(self, request, account_id):\n        raise NotImplementedError\n", ""),
                           ("    def export_rows(self, request, account_id):\n        self.log(request.user, account_id)\n        return self.queue.put(request.user, account_id, wait=False)\n", "another method of this name")):
            with self.subTest(own):
                found = [finding for finding in self.find({"app/a.py": "class Base:\n" + own + "\n\n" + kids}) if finding.code == "DUPLICATE_FUNCTION"]
                self.assertEqual(len(found), 1)
                (self.assertIn if doubt else self.assertEqual)(doubt, found[0].doubt)

    def test_a_third_copy_that_is_not_the_same(self):
        """What has a place that differs is named apart, not counted as one more copy."""
        own, other = SAME_EXPORT.format("awards"), SAME_EXPORT.format("fields")
        third = SAME_EXPORT.format("parts").replace("active=True", "active=False")
        found = [finding for finding in self.find({"app/a.py": other, "app/b.py": own, "app/c.py": third}) if finding.level > rc_clones.LIKELY]
        self.assertNotIn("more cop", found[0].message)
        self.assertIn("Alike too, but not the same: ", found[0].message)


class UnusedCopiesCase(test_rc_clones.Projects):
    CALLS = "from app.a import export_fields\n\nexport_fields(1, 2)\n"

    def fixes(self, files, base=None):
        self.write({"app/__init__.py": "", "app/calls.py": self.CALLS, **files})
        self.forget_the_last_project()
        return [finding.fix for finding in self.find({}, base) if finding.level > rc_clones.LIKELY]

    def forget_the_last_project(self):
        self.git("add", "-A")
        for item in (*vars(unused).values(), *vars(outside_callers).values()):   # another project stood here before
            if hasattr(item, "cache_clear"):
                item.cache_clear()

    def only_fix(self, files, base=None):
        fixes = self.fixes(files, base)
        self.assertEqual(len(fixes), 1, fixes)
        return fixes[0]

    METHOD = "".join("    " + line + "\n" for line in SAME_EXPORT.format("fields").replace("def export_fields(", "def export(self, ").split("\n") if line)

    @staticmethod
    def as_method(class_name, name="export_rows", base="", more=""):
        body = SAME_EXPORT.format("x").replace("def export_x(", "def {}(self, ".format(name)).strip("\n")
        return "class {}{}:\n{}\n{}".format(class_name, "({})".format(base) if base else "", textwrap.indent(body, "    "), textwrap.indent(more, "    "))


if __name__ == "__main__":
    unittest.main()
