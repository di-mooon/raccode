"""A part of test_rc_clones__doubts.py: a copy that nobody uses."""
import copy
import textwrap
import unittest
import unittest.mock
from pathlib import Path

from test_rc_clones import EXPORT, SAME_EXPORT, rc_clones
from raccode import outside_callers
from raccode.clones import unused
from test_rc_clones__doubts import UnusedCopiesCase


class UnusedCopies(UnusedCopiesCase):
    """Of two copies the one nobody uses is deleted, the two are not merged."""

    def test_a_function_nobody_calls(self):
        used, dead = SAME_EXPORT.format("fields"), SAME_EXPORT.format("awards")
        self.assertEqual(self.only_fix({"app/a.py": used, "app/b.py": dead + "\n\ndef more():\n    return 1\n", "app/more.py": "from app.b import more\n\nmore()\n"}),
                         "delete the unused function export_awards in app/b.py, no code calls it: do not merge the two")

    INSTALLED = {"pyproject.toml": "[build-system]\nrequires = []\n[project]\nname = 'app'\nclassifiers = ['License :: MIT']\n"}

    def likely_copy(self, more, calls="more(export_fields)"):
        """The one finding of two exports with other names in them; no code calls export_awards, but what calls says."""
        self.write({"app/a.py": EXPORT.format("fields", "Field"), "app/b.py": EXPORT.format("awards", "Award") + "\n\ndef more(one):\n    return one\n",
                    "app/more.py": "from app.a import export_fields\nfrom app.b import more\n\n" + calls + "\n", **more})
        self.forget_the_last_project()
        finding, = rc_clones.find_copies(self.index())[0]
        self.assertEqual(finding.rule_id, "DUPLICATE_FUNCTION/likely-copy")
        return finding

    def test_a_likely_copy_nobody_calls(self):
        """Places that differ change nothing in that: the copy no code calls goes."""
        finding = self.likely_copy({"app/asgi.py": "from app import more\n\napplication = more.start\n"})
        self.assertEqual(finding.fix, "delete the unused function export_awards in app/b.py, no code calls it: do not merge the two")
        self.assertIsNone(finding.unused_at, "the rule of unused code would take the copy out of the report")

    def test_likely_copies_the_report_does_not_tell(self):
        """What strongest_likely() cuts is not asked for its users; which of equals it cuts is not known yet, so all of them are."""
        findings = [copy.copy(self.likely_copy({})) for number in range(rc_clones.MOST_LIKELY + 4)]
        for finding, strength in zip(findings, [1, 2, 4, 4, 4, *range(5, rc_clones.MOST_LIKELY + 4)]):
            finding.strength = strength
        self.assertEqual(rc_clones.without_weak_likely(findings), findings[2:])
        self.assertEqual(rc_clones.without_weak_likely(findings[:2]), findings[:2])

    def test_a_likely_copy_others_may_call(self):
        finding = self.likely_copy(self.INSTALLED)
        self.assertTrue(finding.fix.startswith("delete export_awards in app/b.py when nobody outside uses it, no code here does; otherwise "), finding.fix)

    def test_a_likely_copy_others_are_told_to_call(self):
        self.assertNotIn("delete", self.likely_copy({**self.INSTALLED, "README.md": "pip install app\n", "docs/usage.md": "::: app.b\n"}).fix)

    def test_a_likely_copy_in_use(self):
        self.assertNotIn("delete", self.likely_copy({}, calls="from app.b import export_awards\nmore(export_fields)\nmore(export_awards)").fix)

    def test_a_function_inside_of_a_command(self):
        """No code calls move_all: its decorator hands it to the program, and with it the function inside."""
        text, inner = SAME_EXPORT.format("fields"), textwrap.indent(SAME_EXPORT.format("awards").strip(), "    ")
        for decorator, is_unused in (("@app.command('move')", False), ("@functools.cache", True)):
            files = {"app/a.py": text, "app/b.py": "%s\ndef move_all(rows):\n%s\n\n    return export_awards(rows, 1)\n\n\ndef more():\n    return 1\n" % (decorator, inner),
                     "app/more.py": "from app.a import export_fields\nfrom app.b import more\n\nmore(export_fields)\n"}
            with self.subTest(decorator):
                self.assertEqual("delete the unused function move_all" in self.only_fix(files), is_unused, self.only_fix(files))

    def test_both_are_called(self):
        self.assertNotIn("delete", self.only_fix({"app/a.py": SAME_EXPORT.format("fields"), "app/b.py": SAME_EXPORT.format("awards"),
                                                  "app/more.py": "from app.b import export_awards\n\nexport_awards(1, 2)\n"}))

    def test_nobody_uses_either(self):
        fix = self.only_fix({"app/calls.py": "from app import a, b\n\nprint(a.__name__, b.__name__)\n", "app/a.py": SAME_EXPORT.format("fields"), "app/b.py": SAME_EXPORT.format("awards")})
        self.assertTrue(fix.startswith("nobody uses either copy: delete the unused function export_"), fix)

    def test_a_file_nobody_imports(self):
        """The class of the same name that is imported is the one of the other file."""
        body = SAME_EXPORT.format("fields")
        self.assertEqual(self.only_fix({"app/a.py": body, "app/b.py": body}), "delete the file app/b.py, nothing imports it: do not merge the two")

    def test_the_quick_search_for_a_word_finds_the_same_files(self):
        """In the files that have the word, or in all of them when these are too many or one has a name git writes in quotes."""
        pattern, files = r"[\"']prices\.[A-Za-z_]\w*[\"']", {"app/a.py": 'A = "prices.total"\n', "app/[b].py": 'B = "prices.sum"\n', "app/c.py": "import prices\n",
                                                                "app/d.py": 'D = "my_prices.total"\n', "run.yml": "do: 'prices.total'\n", "deploy/Makefile": "x: 'prices.all'\n"}
        for more, most in (({}, 100), ({}, 1), ({'app/q"q.py': 'E = "prices.last"\n'}, 100)):
            self.fixes({**files, **more})
            for places in unused.NARROWED:
                with self.subTest(places=places, most=most, more=more), unittest.mock.patch.object(unused, "MOST_NARROWED", most):
                    unused.files_with.cache_clear()
                    found = unused.files_with(pattern, *places, word="prices")
                    self.assertEqual(found, unused.files_with(pattern, *places))
                    self.assertTrue(found)

    def test_words_searched_for_together_find_the_same_files(self):
        """A word that is a part of another one, a line that has both, a name of a file with a colon; the names of the folders count too."""
        self.fixes({"shop/price.py": "import price_list, price\n", "shop/price_list.py": "price = price_list = 1\n", "a:b.txt": "price: shop\n", "deploy/Makefile": "run: my-price\n"})
        words, alone = ("price", "price_list", "shop"), {}
        for word in words:
            alone[word] = unused.files_with_word(word)
        unused.words_of_repository.cache_clear()
        unused.expect_files(["shop/price.py", "shop/price_list.py"])
        with unittest.mock.patch.object(unused.CORE, "run_process", side_effect=unused.CORE.run_process) as searches:
            self.assertEqual({word: unused.files_with_word(word) for word in words}, alone)
        self.assertEqual(searches.call_count, 1)
        self.assertEqual(alone["price"], ("a:b.txt", "deploy/Makefile", "shop/price.py", "shop/price_list.py"))

    def test_a_file_python_or_django_never_loads(self):
        for name, path, more, is_dead in (("a package of the same name stands beside it", "app/b.py", {"app/b/__init__.py": "", "app/more.py": "from app import b\n"}, True),
                                          ("a template library no template loads", "app/templatetags/money.py", {"app/templatetags/__init__.py": ""}, True),
                                          ("a template loads it", "app/templatetags/money.py", {"app/page.html": "{% load money %}"}, False)):
            with self.subTest(name):
                self.fixes({"app/a.py": "", path: "def price(value):\n    return value\n", **more})
                self.assertEqual(unused.is_never_loaded(path), is_dead)

    def test_a_class_nobody_names(self):
        files = {"app/a.py": "class Fields:\n" + self.METHOD + "\n\nclass Awards(object):\n" + self.METHOD, "app/calls.py": "from app.a import Fields\n\nFields().export(1, 2)\n"}
        self.assertEqual(self.only_fix(files), "delete the unused class Awards in app/a.py, no code names it: do not merge the two")

    def test_a_package_others_install(self):
        """Who uses the public names of a library is not known: the copy is not called dead."""
        files = {"app/a.py": SAME_EXPORT.format("fields"), "app/b.py": SAME_EXPORT.format("awards"), "app/more.py": "from app import b\n\nprint(b.__name__)\n",
                 "pyproject.toml": "[build-system]\nrequires = []\n[project]\nname = 'app'\nclassifiers = ['License :: MIT']\n"}
        fix = self.only_fix(files)
        self.assertTrue(fix.startswith("delete export_awards in app/b.py when nobody outside uses it, no code here does; otherwise "), fix)

    def test_a_use_that_is_hard_to_see(self):
        used, copy = SAME_EXPORT.format("fields"), SAME_EXPORT.format("awards")
        for name, files in (("the package hands on the one beside a module of its name", {
                                "app/calls.py": "from app.a import export_fields\nfrom app.tools import export_awards\n\nexport_awards(1, 2)\nexport_fields(1, 2)\n",
                                "app/tools/__init__.py": "from .fast import export_awards\n", "app/tools/fast.py": copy,
                                "app/tools/export_awards.py": "def export_awards(day):\n    return day\n"}),
                            ("any name is asked of the module under another name", {"app/b.py": copy, "app/more.py": "import sys\nfrom app import b as kinds\n\ngetattr(kinds, sys.argv[1])(1, 2)\n"}),
                            ("a tool reads the file", {"app/gunicorn_conf.py": copy, "app/more.py": "from app import gunicorn_conf\n\nprint(gunicorn_conf)\n"})):
            with self.subTest(name):
                self.assertNotIn("delete", " ".join(self.fixes({"app/a.py": used, **files})))
                for path in files:
                    Path(path).unlink()

    def test_a_caller_git_does_not_know_yet(self):
        self.fixes({"app/a.py": SAME_EXPORT.format("fields"), "app/b.py": SAME_EXPORT.format("awards")})
        self.write({"app/more.py": "from app.b import export_awards\n\nexport_awards(1, 2)\n"})
        for item in vars(unused).values():
            if hasattr(item, "cache_clear"):
                item.cache_clear()
        self.assertNotIn("delete", " ".join(finding.fix for finding in self.find({})))

    def test_a_search_that_fails_is_no_proof(self):
        self.fixes({"app/a.py": SAME_EXPORT.format("fields"), "app/b.py": SAME_EXPORT.format("awards")})
        for item in vars(unused).values():
            if hasattr(item, "cache_clear"):
                item.cache_clear()
        whole = unused.CORE.run_process
        without_perl = unittest.mock.Mock(side_effect=lambda command, **more: (128, "", "no PCRE") if "-P" in command else whole(command, **more))
        with unittest.mock.patch.object(unused.CORE, "run_process", without_perl):
            self.assertNotIn("delete", " ".join(finding.fix for finding in self.find({})))

    def test_a_method_only_the_other_class_calls(self):
        """self.export_rows() of the shop is no call of the one of the stock."""
        calls = "\ndef show(self):\n    return self.export_rows(1, 2)\n"
        more = "from app.a import Shop\nfrom app.b import Stock\n\nShop().show()\nStock().count()\n"
        count = "\ndef count(self):\n    return 1\n"
        dead = {"app/calls.py": "", "app/a.py": self.as_method("Shop", more=calls), "app/b.py": self.as_method("Stock", more=count), "app/more.py": more}
        self.assertEqual(self.only_fix(dead), "delete the unused method Stock.export_rows in app/b.py, its class never calls it: do not merge the two")
        outside = {**dead, "app/b.py": "from views import View\n\n\n" + self.as_method("Stock", base="View", more=count)}
        self.assertTrue(self.only_fix(outside).startswith("delete Stock.export_rows in app/b.py when the class it extends does not call it either, its class never calls it; otherwise "))
        for name, files in (("a class below calls it", {"app/low.py": "from app.b import Stock\n\n\nclass Low(Stock):\n    def show(self):\n        return self.export_rows(1, 2)\n"}),
                            ("it is called on an object", {"app/low.py": "def show(stock):\n    return stock.export_rows(1, 2)\n"}),
                            ("a template names it", {"app/low.html": "{{ stock.export_rows }}\n"}),
                            ("a mixin calls it", {"app/low.py": "from app.b import Stock\n\n\nclass Reader:\n    def show(self):\n        return self.export_rows(1, 2)\n\n\nclass Page(Reader, Stock):\n    pass\n"}),
                            ("the class has another name in the file below", {"app/low.py": "from app.b import Stock as Root\n\n\nclass Low(Root):\n    def show(self):\n        return self.export_rows(1, 2)\n"}),
                            ("the class is handed on", {"app/low.py": "from app.b import Stock\n\n\ndef made(root):\n    class Low(root):\n        def show(self):\n            return self.export_rows(1, 2)\n    return Low\n\n\nmade(Stock)().show()\n"}),
                            ("the name is built in another file", {"app/low.py": "def show(day, kind):\n    return getattr(day, 'export_' + kind)\n"}),
                            ("any name is called two lines below", {"app/low.py": "def show(day, kind):\n    call = getattr(day, kind, None)\n    if call:\n        return call(1, 2)\n"}),
                            ("the name is built before", {"app/low.py": "def show(day, kind):\n    name = f'export_{kind}'\n    return getattr(day, name)\n"}),
                            ("it is named and called at once", {"app/low.py": "def show(day, kind):\n    if call := getattr(day, kind, None):\n        return call(1, 2)\n"}),
                            ("a pool calls it", {"app/low.py": "def show(pool, day, kind):\n    pool.submit(getattr(day, kind), 1, 2)\n"}),
                            ("all it has is read", {"app/low.py": "def show(day):\n    return [getattr(day, name) for name in dir(day)]\n"}),
                            ("a class made in a function", {"app/low.py": "from app.b import Stock\n\n\ndef made():\n    class Low(Stock):\n        def show(self):\n            return self.export_rows(1, 2)\n    return Low\n"}),
                            ("a class below asks by a built name", {"app/low.py": "from app.b import Stock\n\n\nclass Low(Stock):\n    def show(self, kind):\n        return getattr(self, 'export_' + kind)(1, 2)\n"}),
                            ("a class below asks by name", {"app/low.py": "from app.b import Stock\n\n\nclass Low(Stock):\n    def show(self, kind):\n        call = getattr(self, kind)\n        return call(1, 2)\n"})):
            with self.subTest(name):
                self.assertNotIn("delete the unused", self.only_fix({**dead, **files}))
                for path in files:
                    Path(path).unlink()
        for name, line in (("a property is made of it", "rows = property(export_rows)"), ("a table of steps", "steps = dict(rows=export_rows)"), ("a decorator", "@export_rows\n    def two(self):\n        return 1")):
            with self.subTest(name):
                self.assertNotIn("delete the unused", self.only_fix({**dead, "app/b.py": dead["app/b.py"].rstrip() + "\n\n    " + line + "\n"}))

    def test_a_method_beside_three_public_ones_nobody_calls(self):
        """The public ones are a set offered to others, a private method is offered to nobody."""
        text = "class Mailbox:\n" + "\n".join("    def {}(self):\n        self.{} = 1\n".format(name, name[-3:]) for name in ("start", "pause_all", "drop_rows", "mail_owner", "read_answer", "_fail_answer"))
        self.fixes({"app/mailbox.py": text, "app/main.py": "from app.mailbox import Mailbox\n\nMailbox().start()\n"})
        for name, is_offered in (("read_answer", True), ("_fail_answer", False)):
            with self.subTest(name):
                line = text[:text.index("def " + name)].count("\n") + 1
                self.assertEqual(outside_callers.is_offered_to_others("app/mailbox.py", line, name), is_offered)

    def test_a_hook_of_a_library(self):
        """The library calls get_context_data() of both views; that one calls it on itself says nothing about the other."""
        calls = "\ndef show(self):\n    return self.get_context_data(1, 2)\n"
        fix = self.only_fix({"app/calls.py": "from app import a, b\n\na.Shop()\nb.Stock()\n",
                             "app/a.py": "from views import View\n\n\n" + self.as_method("Shop", "get_context_data", "View", calls),
                             "app/b.py": "from views import View\n\n\n" + self.as_method("Stock", "get_context_data", "View")})
        self.assertNotIn("when the class it extends", fix)

    def test_a_definition_that_a_later_one_replaces(self):
        copy = SAME_EXPORT.format("fields")
        later = "\n\ndef export_fields(rows, day):\n    return day\n"
        files = {"app/a.py": copy, "app/b.py": copy + later, "app/more.py": "from app.b import export_fields\n\nexport_fields(1, 2)\n"}
        fix = self.only_fix(files)
        self.assertRegex(fix, r"^delete the first export_fields in app/b.py, the definition in line \d+ replaces it: do not merge the two$")
        self.assertNotIn("first", self.only_fix({**files, "app/b.py": copy + "\nfirst = export_fields" + later}))
        self.assertNotIn("first", self.only_fix({**files, "app/b.py": "import kinds\n\n\n" + copy + "\nkinds.collect(__name__)" + later}))

    def test_a_file_only_an_unused_file_imports(self):
        body = SAME_EXPORT.format("fields")
        files = {"app/a.py": body, "app/b.py": body, "app/list.py": "from app.b import export_fields\n\n\ndef show():\n    return export_fields(1, 2)\n"}
        self.assertEqual(self.only_fix(files), "delete the file app/b.py, only app/list.py imports it, which nothing imports: do not merge the two")
        self.assertNotIn("delete", self.only_fix({**files, "app/start.py": "from app.list import show\n\nif __name__ == \"__main__\":\n    show()\n"}))

    def test_a_name_deleted_before_the_lines(self):
        """The lines catch that the name is gone; a function that is given it is never reached."""
        clean = ("        try:\n            item.clear()\n            above = item.parent()\n            if above is not None:\n                while item.previous() is not None:\n"
                 "                    above.drop(0)\n                above.remove(item)\n                log_size(above, len(above))\n            count_gone(item.kind)\n"
                 "            free(item.memory)\n        except Exception as error:\n            note(error)\n            failed.append(1)\n")
        for name, lost, is_doubted in (("deleted", "        if item.is_old:\n            keep(item)\n            del item\n", True), ("kept", "        if item.is_old:\n            keep(item)\n", False)):
            with self.subTest(name):
                self.fixes({"app/calls.py": "from app import a, b\n\na.read_all([], [])\nb.load_day(1, [])\n",
                            "app/a.py": "def read_all(items, failed):\n    for item in items:\n        start(item)\n" + clean + "    return failed\n",
                            "app/b.py": "def load_day(day, failed):\n    one, two = day.halves()\n    for item in one.join(two, day.name):\n" + lost + clean + "    day.close(1)\n    return two\n"})
                found = [finding for finding in self.find({}) if finding.level > rc_clones.LIKELY]
                self.assertEqual([finding.doubt.startswith("item may be deleted before the lines run") for finding in found], [is_doubted])

    def test_three_copies_of_which_two_are_dead(self):
        files = {"app/a.py": SAME_EXPORT.format("fields"), "app/b.py": SAME_EXPORT.format("awards"), "app/c.py": SAME_EXPORT.format("pages"), "app/more.py": "from app import b, c\n\nprint(b.__name__, c.__name__)\n"}
        fix = self.only_fix(files)
        self.assertIn("export_awards in app/b.py", fix)
        self.assertIn("export_pages in app/c.py", fix)
        self.assertIn("one copy is left, there is nothing to merge", fix)

    def test_a_new_copy_nobody_calls_yet(self):
        """On a branch too: what the branch adds and does not use is not worth a merge."""
        self.commit({"app/__init__.py": "", "app/a.py": SAME_EXPORT.format("fields"), "app/calls.py": self.CALLS, "app/more.py": "from app import b\n\nprint(b.__name__)\n"})
        fix = self.only_fix({"app/b.py": SAME_EXPORT.format("awards")}, "HEAD")
        self.assertEqual(fix, "delete the unused function export_awards in app/b.py, no code calls it: do not merge the two")

    def test_a_class_in_the_place_of_a_missing_library(self):
        """A class or function inside except ImportError is not among the definitions of the module: the search of copies does not fail on it."""
        fallback = "import json\ntry:\n    import library\nexcept ImportError:\n{}\n\ndef load():\n    return json.loads('1')\n"
        work = SAME_EXPORT.format("awards").strip()
        in_class = "class Rows:\n    @staticmethod\n" + textwrap.indent(work, "    ")
        for name, dead in (("class", in_class), ("function", work)):
            with self.subTest(name):
                fix = self.only_fix({"app/a.py": SAME_EXPORT.format("fields"), "app/b.py": fallback.format(textwrap.indent(dead, "    ")),
                                     "app/more.py": "from app.a import export_awards\nfrom app.b import load\n\nprint(load(), export_awards(1, 2))\n"})
                self.assertNotIn("delete the unused", fix)


if __name__ == "__main__":
    unittest.main()
