"""Unit tests of small functions that repeat another one in full (clones/short.py)."""
import textwrap
import unittest
import unittest.mock

import test_rc_clones
from test_rc_clones__same import BODY, CHANGES, FRAMES, HEAD, NAMED, SPELLINGS, SameCase, function
from raccode import core, outside_callers
from raccode.clones import short, unused
from raccode.rules import copies

COERCE = '''def coerce(value):
    return int(value.strip()) if value else 0
'''
KEY_OF = '''class {name}:
    def key_of(self, title):
        for key, value in self.rows.items():
            if value == title:
                return key
        return None
'''
DAY = "class {name}:\n    def day_of(self, day):\n        return f'{{day[:4]}}-{{day[4:6]}}-{{day[6:8]}}' if len(day) == 8 and day.isdigit() else day\n"
MODEL = '''from django.db import models


class {name}(models.Model):
    first = models.CharField(max_length=20)

    def full_name(self):
        return f"{{self.first}} {{self.last}}".strip()
'''


class ShortCopies(test_rc_clones.Projects):
    def told(self, files, base=None):
        self.write({"app/__init__.py": "", "app/views.py": "from app import a, b\n\nprint(a, b)\n", **files})
        return [finding for finding in self.find({}, base) if finding.sub_rule in ("short-copy", "short-copy-hint")]

    def names(self, files, base=None):
        return [(finding.pair.own.name, finding.pair.other.name) for finding in self.told(files, base)]

    def test_a_function_of_three_lines_in_two_modules(self):
        found = self.told({"app/a.py": COERCE, "app/b.py": COERCE})
        self.assertEqual(["DUPLICATE_FUNCTION/short-copy-hint"], [finding.rule_id for finding in found])
        self.assertIn("coerce", found[0].message)

    def test_how_much_work_is_worth_a_line(self):
        kept = "class {name}:\n    def change(self, one, two, three, four):\n        self.one = one\n        self.two = two\n        self.three = three\n        self.four = four\n"
        for name, text, sub_rule in (
                ("four statements", KEY_OF, "short-copy"), ("three", KEY_OF.replace("        return None\n", ""), "short-copy-hint"), ("one long expression", DAY, "short-copy"),
                ("values that are only kept", kept, "short-copy-hint"), ("a docstring is no work", COERCE.replace("coerce(value):", 'coerce(value):\n    """The number."""'), "short-copy-hint")):
            with self.subTest(name):
                self.assertEqual([sub_rule], [finding.sub_rule for finding in self.told({"app/a.py": text.replace("{name}", "Orders").replace("{{", "{").replace("}}", "}"),
                                                                                         "app/b.py": text.replace("{name}", "Stock").replace("{{", "{").replace("}}", "}")})])

    def test_a_switched_off_hint_is_not_searched(self):
        with unittest.mock.patch.object(core, "silent_codes", {"DUPLICATE_FUNCTION/short-copy-hint"}):
            self.assertEqual([], self.names({"app/a.py": COERCE, "app/b.py": COERCE}))
            self.assertEqual(1, len(self.names({"app/a.py": KEY_OF.format(name="Orders"), "app/b.py": KEY_OF.format(name="Stock")})))

    def test_other_names_of_variables(self):
        self.assertEqual(1, len(self.names({"app/a.py": COERCE, "app/b.py": COERCE.replace("value", "amount").replace("def coerce", "def number_of")})))

    def test_a_method_of_one_line_in_two_models(self):
        self.assertEqual([("Guest.full_name", "Owner.full_name")], self.names({"app/a.py": MODEL.format(name="Owner"), "app/b.py": MODEL.format(name="Guest")}))

    def test_one_value_differs(self):
        self.assertEqual([], self.names({"app/a.py": COERCE, "app/b.py": COERCE.replace("else 0", "else 1")}))

    def test_a_body_as_short_as_a_call(self):
        for body in ("return row.name", "return link_to('order', args=(row.order.number, row.kind))", "row.full_clean()\n    return row"):
            with self.subTest(body):
                body = "def name_of(row):\n    {}\n".format(body)
                self.assertEqual([], self.names({"app/a.py": body, "app/b.py": body}))

    def test_a_hook_that_only_goes_on_to_the_base(self):
        save = MODEL.replace("def full_name(self)", "def save(self, *args, **kwargs)").replace('return f"{{self.first}} {{self.last}}".strip()', "{work}\n        super().save(*args, **kwargs)")
        for work, count in (("self.full_clean()", 0), ("self.total = self.price * self.amount", 1)):
            with self.subTest(work):
                self.assertEqual(count, len(self.names({"app/a.py": save.format(name="Owner", work=work), "app/b.py": save.format(name="Guest", work=work)})))

    def test_a_call_with_two_conditions(self):
        body = "def open_rows(user):\n    return Row.objects.filter(owner=user, is_closed=False)\n"
        self.assertEqual(1, len(self.names({"app/a.py": "from app.models import Row\n\n\n" + body, "app/b.py": "from app.models import Row\n\n\n" + body})))

    def test_a_function_inside_another_with_its_variables(self):
        body = "def {}(rows, limit):\n    total = [0]\n\n    def add(row):\n        total[0] += row.price * limit\n    {}(add, rows)\n    return total\n"
        self.assertEqual([], self.names({"app/a.py": body.format("sum_of", "map_all"), "app/b.py": body.format("price_of", "each_of")}))

    def test_several_copies_of_the_same_two_files_are_one_finding(self):
        text = "".join(COERCE.replace("coerce", name).replace("0", str(number)) + "\n\n" for number, name in enumerate(("one", "two", "three")))
        more = "def {}(rows):\n    return [row for row in rows if row.day > 5 and row.kind not in ('a', 'b')] or sorted(rows)[:7] or rows[1:9]\n"
        found = self.told({"app/a.py": text + more.format("first"), "app/b.py": text + more.format("second").replace("day > 5", "size < 4")})
        self.assertEqual(1, len(found))
        self.assertIn("3 functions of this file repeat app/a.py", found[0].message)
        self.assertEqual("DUPLICATE_FUNCTION/short-copy-hint", found[0].rule_id)   # three times little work
        found = self.told({"app/a.py": text + KEY_OF.format(name="Orders"), "app/b.py": text + KEY_OF.format(name="Stock")})
        self.assertEqual(["DUPLICATE_FUNCTION/short-copy"], [finding.rule_id for finding in found])

    def test_a_file_that_a_script_writes(self):
        text = "".join(COERCE.replace("coerce", name).replace("0", str(number)) + "\n\n" for number, name in enumerate(("one", "two", "three")))
        self.assertEqual([], self.told({"app/_client.py": text, "app/client.py": text + "print(1)\n", "app/build.py": 'text = open("_client.py").read()\nwith open("client.py", "w") as handle:\n    handle.write(text)\n'}))

    def test_a_copy_of_the_library_of_python(self):
        parts = {"app/python/{}.py".format(name): "" for name in ("abc", "ast", "bdb", "bisect", "calendar", "cmd", "code", "codecs", "copy", "csv", "dis", "enum", "fnmatch",
                                                                "glob", "gzip", "heapq", "hmac", "imp", "inspect", "io", "keyword", "locale", "mailbox", "numbers", "opcode", "os", "pdb")}
        self.assertEqual([], self.names({**parts, "app/python/shelve.py": COERCE, "app/python/shlex.py": COERCE}))

    def test_the_side_nobody_uses(self):
        """On a branch the advice is to delete it; of a whole project the rules of unused code tell it, and asking twice takes time."""
        files = {"app/a.py": COERCE, "app/b.py": COERCE.replace("coerce", "number_of") + "\n\ndef more():\n    return 1\n",
                 "app/views.py": "from app.a import coerce\nfrom app.b import more\n\nmore(coerce(2))\n"}
        self.commit({"app/__init__.py": "", "app/a.py": files["app/a.py"]})
        self.write(files)
        self.git("add", "-A")
        for item in (*vars(unused).values(), *vars(outside_callers).values()):   # another project stood here before
            if hasattr(item, "cache_clear"):
                item.cache_clear()
        self.assertEqual(["delete the unused function number_of in app/b.py, no code calls it: do not merge the two"], [finding.fix for finding in self.told(files, "HEAD")])
        self.assertEqual(["call coerce instead of keeping a copy"], [finding.fix for finding in self.told(files)])

    def test_a_body_that_only_raises(self):
        text = "class {}:\n    @property\n    def {}(self):\n        raise NotImplementedError(self.name)\n"
        self.assertEqual([], self.names({"app/a.py": text.format("One", "engine"), "app/b.py": text.format("Two", "target")}))

    def test_every_row_is_one_thing(self):
        text = "def {}(db):\n    rows = db.query(Tool){}.all()\n    return rows\n"
        self.assertEqual([], self.names({"app/a.py": text.format("tools", ""), "app/b.py": text.format("open_tools", "")}))
        self.assertEqual(1, len(self.names({"app/a.py": text.format("tools", ".filter(Tool.is_open)"), "app/b.py": text.format("open_tools", ".filter(Tool.is_open)")})))

    def test_two_results(self):
        text = "class {}:\n    def {}(self, store){}:\n        return store.rows().get(self.name, self.default)\n"
        for results, count in ((("-> float", "-> bool"), 0), (("-> float", "-> float"), 1), (("-> float", ""), 1), (("-> One", "-> Two"), 1)):
            with self.subTest(results):
                self.assertEqual(count, len(self.names({"app/a.py": text.format("One", "value", results[0]), "app/b.py": text.format("Two", "is_on", results[1])})))

    def test_two_quantities_of_one_class(self):
        text = "    def {}(self, camera, {}):\n        return round(float(camera) / float({}), 3)\n"
        self.assertEqual([], self.names({"app/a.py": "class Lens:\n" + text.format("zoom", "size", "size") + "\n" + text.format("size_of", "zoom", "zoom")}))
        self.assertEqual(1, len(self.names({"app/a.py": "class Lens:\n" + text.format("zoom", "size", "size") + "\n" + text.format("scale", "size", "size")})))

    def test_a_name_that_is_something_else_in_each_module(self):
        body = "LIMIT = {}\n\n\ndef is_over(rows):\n    return len(rows) - 1 > LIMIT or None\n"
        self.assertEqual([], self.names({"app/a.py": body.format(5), "app/b.py": body.format(9)}))
        self.assertEqual(1, len(self.names({"app/a.py": body.format(5), "app/b.py": body.format(5)})))

    def test_another_default(self):
        body = "def cut(text, size={}):\n    return text[:size].strip() + '...' if len(text) > size else text\n"
        self.assertEqual([], self.names({"app/a.py": body.format(20), "app/b.py": body.format(80)}))

    def test_sync_and_async(self):
        self.assertEqual([], self.names({"app/a.py": COERCE, "app/b.py": "async " + COERCE}))

    def test_one_work_registered_twice(self):
        body = "from django.db.models.signals import post_save\nfrom django.dispatch import receiver\nfrom app.models import {0}\n\n\n@receiver(post_save, sender={0})\ndef give_{0}_a_site(instance, **kwargs):\n    if not instance.sites.count():\n        instance.sites.add(1)\n"
        found = self.told({"app/a.py": body.format("Owner"), "app/b.py": body.format("Guest")})
        self.assertEqual(["keep one function under the decorators of both; where the decorator takes one only, let both call one function"], [finding.fix for finding in found])

    def test_other_decorators(self):
        self.assertEqual([], self.names({"app/a.py": COERCE, "app/b.py": "import functools\n\n\n@functools.cache\n" + COERCE}))

    def test_a_dunder_method_is_called_by_python(self):
        self.assertEqual([], self.names({"app/a.py": MODEL.format(name="Owner").replace("full_name", "__str__"),
                                         "app/b.py": MODEL.format(name="Guest").replace("full_name", "__str__")}))

    def test_foreign_and_old_code(self):
        for path in ("app/vendor/b.py", "app/old/b.py", "examples/b.py"):
            with self.subTest(path):
                self.assertEqual([], self.names({"app/a.py": COERCE, path: COERCE}))

    APPS = {path + "/__init__.py": "" for path in ("shop", "shop/orders", "shop/stock", "shop/core")}

    def test_the_same_file_of_two_apps_that_load_one_module(self):
        """orders/views.py and stock/views.py: the usual names of Django, not plug-ins. Both load core/money.py: one function has a place there."""
        text = "from shop.core import money\n\nPRICE = money.PRICE\n\n\n" + COERCE
        core = {**self.APPS, "shop/core/money.py": "PRICE = 1\n"}
        self.assertEqual(1, len(self.names({**core, "shop/orders/views.py": text, "shop/stock/views.py": text.replace("PRICE = money", "COST = money")})))
        self.assertEqual([], self.names({**core, "shop/orders/views.py": COERCE, "shop/stock/views.py": COERCE}))   # plug-ins: nothing says that they run together

    def test_a_folder_that_stands_there_twice(self):
        """one/shop and two/shop: both write from shop.core import money, and each means its own."""
        text = "from shop.core import money\n\nPRICE = money.PRICE\n\n\n" + COERCE
        files = {"{}/shop/{}".format(top, name): body for top in ("one", "two") for name, body in (
            ("__init__.py", ""), ("core/__init__.py", ""), ("core/money.py", "PRICE = 1\n"), ("views.py", text))}
        self.assertEqual([], self.names(files))

    def test_two_folders_of_one_package(self):
        """The nearest folder of both is a package: each can import what stands there, although they load nothing in common now."""
        self.assertEqual(1, len(self.names({**self.APPS, "shop/orders/keys.py": COERCE, "shop/stock/tools/__init__.py": "", "shop/stock/tools/numbers.py": COERCE})))

    def test_two_folders_without_a_package(self):
        self.assertEqual([], self.names({"left/keys.py": COERCE, "right/numbers.py": COERCE}))

    def test_two_services_with_their_own_packages(self):
        built = '[project]\nname = "{}"\nversion = "1"\n'
        self.assertEqual([], self.names({"one/pyproject.toml": built.format("one"), "one/a.py": COERCE, "two/pyproject.toml": built.format("two"), "two/b.py": COERCE}))

    def test_versions_side_by_side(self):
        self.assertEqual([], self.names({"app/v1/a.py": COERCE, "app/v2/a.py": COERCE}))

    def test_a_comment_that_says_it(self):
        self.assertEqual([], self.names({"app/a.py": COERCE, "app/b.py": "# a copy of app/a.py: this file is shipped alone\n" + COERCE}))

    def test_a_pair_is_told_once(self):
        longer = COERCE.replace("    return", "    if value is None:\n        return 5\n    return")
        self.assertEqual([], self.names({"app/a.py": longer, "app/b.py": longer}))
        self.assertEqual(["function-copy"], [finding.sub_rule for finding in self.find({})])

    def test_a_long_copy_keeps_its_rule(self):
        self.assertEqual([], self.names({"app/a.py": test_rc_clones.SAME_EXPORT.format("a"), "app/b.py": test_rc_clones.SAME_EXPORT.format("b")}))

    def test_a_branch_writes_a_copy(self):
        self.commit({"app/__init__.py": "", "app/views.py": "", "app/a.py": COERCE, "app/b.py": "print(1)\n"})
        self.assertEqual([("coerce", "coerce")], self.names({"app/b.py": "print(1)\n\n\n" + COERCE}, "HEAD"))
        self.assertEqual("app/b.py", self.told({}, "HEAD")[0].pair.own.file)

    def test_a_branch_that_only_moves_lines(self):
        self.commit({"app/__init__.py": "", "app/views.py": "", "app/a.py": COERCE, "app/b.py": COERCE})
        self.assertEqual([], self.names({"app/b.py": "print(1)\n\n\n" + COERCE}, "HEAD"))


class WhatDiffers(SameCase):
    """One change of behaviour in a small function: there is no finding, or it names the difference."""
    PARTS = [BODY[BODY.index(first):BODY.index(last)] for first, last in (
        ("total = 0", "if parser.name"), ("if parser.name", "for item in"), ("for item in", "self.first(rows)"), ("self.first(rows)", "while count"), ("while count", "result = "))]

    def told(self, head, body):
        own, old = ("class {}:\n".format(name) + textwrap.indent(function(first, text), "    ") for name, first, text in (("Two", head, body), ("One", HEAD, self.old)))
        return [finding for finding in self.copies({"app/base.py": old, "app/own.py": own}) if finding.sub_rule in ("short-copy", "short-copy-hint")]

    def test_a_copy_names_what_differs(self):
        asked = 0
        self.enterContext(unittest.mock.patch.object(short, "is_told", lambda *_: False))   # what another kind tells is asked of this one too
        for self.old in self.PARTS:
            self.assertEqual(1, len(self.told(HEAD, self.old)), self.old)
            for old, new in CHANGES + SPELLINGS:
                if old in self.old:
                    asked += 1
                    with self.subTest(old, new=new):
                        self.assertEqual([], self.told(HEAD, self.old.replace(old, new, 1)))
        self.assertGreater(asked, 45)

    def test_what_a_call_gives_and_gets(self):
        self.old = "self.name = url.strip()\nreturn self.name[limit]\n"
        self.assertEqual(1, len(self.told(HEAD, self.old)))
        for _head, head in FRAMES:
            with self.subTest(head):
                self.assertEqual([], [finding.message for finding in self.told(head, self.old) if not NAMED.search(finding.message)])


class TheRule(unittest.TestCase):
    def test_it_never_blocks(self):
        self.assertIn("DUPLICATE_FUNCTION/short-copy", core.COPIES_THAT_NEVER_BLOCK)
        self.assertEqual(core.CHECK, copies.COPY_RULES["DUPLICATE_FUNCTION/short-copy"][0])


if __name__ == "__main__":
    unittest.main()
