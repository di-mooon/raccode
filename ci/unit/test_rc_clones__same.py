"""The advice "the same", "delete", "import it instead of a copy" (clones/): one change of behaviour in a long function, and the finding
must name the difference. Every kind that says so against every change; a new kind does not pass here without a check."""
import ast
import functools
import json
import re
import textwrap
import types
import unittest
import unittest.mock
from pathlib import Path

from load_modules import load
from raccode import core, script_modules
from raccode.clones import report
from raccode.rules import script_types
from test_rc_clones import Projects, rc_clones

test_copies = load("src/raccode/clones/test_copies.py")
repeats = load("src/raccode/clones/repeats.py")
CATALOG = Path(__file__).resolve().parents[2] / "src/raccode/data/review-rules-catalog.json"

HEAD = "def work(self, url, limit=10):"
BODY = """parser = self.parser_of(url)
rows = []
total = 0
count = limit
if parser.get('general') in ['arm', 'armhfp']:
    return False
if parser.name is None:
    raise ValueError(url)
for item in parser.items(url):
    if item.size > limit and item.is_open:
        total += item.size
    elif item.size == 0:
        continue
    rows.append(item.name)
self.first(rows)
self.second(rows)
try:
    self.store.save(rows, force=True)
except KeyError:
    self.log.warning('missing', url)
    total = -1
while count > 0:
    count -= 1
    if self.step(count, total):
        break
names = [row.strip() for row in rows if row]
label = 'big' if total >= 100 else 'small'
self.label = label
with self.lock:
    self.push(names[1:], label)
result = {'names': names, 'total': total * 2}
total = total + parser.rest
self.finish(result, total)
return result
"""
CHANGES = [
    ("in ['arm'", "not in ['arm'"), ("'armhfp'", "'aarch64'"), ("return False\n", "return True\n"), ("return False\n", "return\n"), ("is None", "is not None"),
    ("ValueError(url)", "TypeError(url)"), ("item.size > limit", "item.size >= limit"), ("item.size > limit", "item.size < limit"), ("limit and item", "limit or item"),
    ("and item.is_open", "and not item.is_open"), ("total += item", "total -= item"), ("== 0", "!= 0"), ("== 0", "== 1"), ("    continue", "    break"),
    ("rows.append(item.name)", "rows.append(item.size)"), ("    rows.append(item.name)\n", ""), ("self.first(rows)\n", ""), ("force=True", "force=False"),
    (", force=True", ""), ("save(rows", "save(parser"), ("save(rows", "save(*rows"), ("except KeyError", "except OSError"), ("except KeyError", "except (KeyError, OSError)"),
    ("    total = -1\n", ""), ("total = -1", "total = 1"), ("while count > 0", "while count >= 0"), ("count -= 1", "count -= 2"),
    ("    if self.step(count, total):\n        break\n", "    self.step(count, total)\n"), ("step(count, total)", "step(total, count)"), ("if self.step", "if not self.step"),
    (" if row]", "]"), (" if row]", " if not row]"), ("'big' if total >= 100 else 'small'", "'small' if total >= 100 else 'big'"), ("total >= 100", "total > 100"),
    ("with self.lock:\n    self.push(names[1:], label)\n", "self.push(names[1:], label)\n"), ("self.lock:", "self.other:"), ("names[1:]", "names[:1]"), ("names[1:]", "names"),
    ("total * 2", "total / 2"), ("'names': names", "'label': names"), ("return result\n", ""), ("return result\n", "return names\n"), ("self.label = label\n", ""),
    ("    return False\n", "    self.stop()\n"), ("total = 0\n", "total = 1\n"),
    # the order of two statements
    ("self.first(rows)\nself.second(rows)\n", "self.second(rows)\nself.first(rows)\n"), ("total = total + parser.rest\nself.finish(result, total)\n", "self.finish(result, total)\ntotal = total + parser.rest\n"),
    ("self.label = label\nwith self.lock:\n    self.push(names[1:], label)\n", "with self.lock:\n    self.push(names[1:], label)\nself.label = label\n"),
    ("    count -= 1\n    if self.step(count, total):\n        break\n", "    if self.step(count, total):\n        break\n    count -= 1\n")]
# the normal form does not know these: then the finding says that the texts are not equal
SPELLINGS = [("for item in parser.items(url)", "async for item in parser.items(url)"), ("with self.lock:", "async with self.lock:"), ("rows = []\n", "rows = [one async for one in url]\n"),
             ("    self.push(names[1:], label)\nresult", "    pass\nself.push(names[1:], label)\nresult"), ("raise ValueError(url)", "raise ValueError(f'{url!r}')"),
             ("self.first(rows)\n", "self.first(lambda one, rows=rows: rows)\n"), ("self.first(rows)\n", "await self.first(rows)\n"), ("count = limit\n", "count = limit\ndel self.cache[url]\n"),
             ("self.first(rows)\n", "old = self.total\nself.first(rows)\n"), ("except KeyError:", "except* KeyError:")]
# what a call gives to the function and gets from it
FRAMES = [(HEAD, HEAD.replace(*change)) for change in (
    ("limit=10", "limit=20"), ("limit=10", "limit"), ("def", "async def"), ("def", "@staticmethod\ndef"), ("def", "@cached\ndef"), ("url, ", "url, /, "), ("limit=10", "limit=10, *rest"), ("limit=10", "*, limit=10"))]
NAMED = re.compile(r"places? differs?|decorators differ|parameters differ|only one of the two is async|in another order|not equal:|Careful|written another way")

CHECKED = {"override", "function-copy", "method-copy", "class-copy", "module-copy", "existing-helper", "block-copy", "twice-in-function", "test-repeat", "test-helper"}
NOT_ASKED = {
    "override-hint": "the text is the one of override with a reason behind it",
    "short-copy": "only equal texts are told: asked in test_rc_clones_short", "short-copy-hint": "as short-copy", "whole-copy": "a level: the text is the one of function-copy", "likely-copy": "a level: the text is the one of function-copy",
    "possible-copy": "a level: the text is the one of function-copy", "separate-packages": "a level: the text is the one of function-copy",
    "proven-script-copy": "a script: async and parameters are not compared yet", "script-copy": "a script: async and parameters are not compared yet",
    "likely-script-copy": "a script: async and parameters are not compared yet", "same-script-type": "asked in test_types_whose_fields_name_other_types",
    "short-script-copy": "a script: the forms of DUPLICATE_FUNCTION/short-script-copy"}


def function(head, body, name="work"):
    return head.replace("work", name) + "\n" + textwrap.indent(body, "    ")


def class_of(name, *methods):
    return "class {}:\n".format(name) + "\n".join(textwrap.indent(method, "    ") for method in methods)


def short_one(name):
    return function("def {}(self, url, limit=10):".format(name), "found = self.one(url)\nif found:\n    self.{0}(found, 5)\nfor item in found:\n    self.three(item, url)\n"
                    "    self.four(item, found, limit)\nself.five(found, '{0}')\nreturn found.{0}(url)\n".format(name))


def kinds():
    """name -> function(head, body) -> (text of the existing file, text of the new file)"""
    old, third, more = function(HEAD, BODY), short_one("third"), "\n\n".join(map(short_one, ("aa", "bb", "cc")))
    begin = "".join("self.begin{0}(url, '{0}')\nself.opened{0} = [one.key{0} for one in self.places{0} if one.url{0} == url]\nif not self.opened{0}:\n    self.warn{0}('closed{0}', url)\n"
                    "for place in self.opened{0}:\n    place.open{0}(self.key{0}, {0})\n".format(number) for number in range(3, 7))
    return {
        "override": lambda head, body: (class_of("Base", old), class_of("Own(Base)", function(head, body))),
        "override super": lambda head, body: (class_of("Base", old), class_of("Own(Base)", function(head, "self.opened = url\nself.seen.append(url)\n" + body))),
        "function-copy": lambda head, body: (old, function(head, body)),
        "method-copy": lambda head, body: (class_of("One", old), class_of("Two", function(head, body))),
        "class-copy": lambda head, body: (class_of("One", third, old), class_of("Two", third, function(head, body))),
        "module-copy": lambda head, body: (more + "\n\n" + class_of("Rows", third, short_one("fourth"), old), more + "\n\n" + class_of("Rows", third, short_one("fourth"), function(head, body))),
        "existing-helper": lambda head, body: (old, function(head, begin + body, "load"))}


# every kind against every change is the longest test: a file for each part, so that they run side by side
KIND_PARTS = {"override": ("override", "override super"), "function": ("function-copy", "method-copy"),
              "class": ("class-copy", "module-copy"), "helper": ("existing-helper",)}


class SameCase(Projects):
    def copies(self, files):
        """The findings of a project of these files; no process is started for it."""
        self.write(files)
        with unittest.mock.patch.object(rc_clones.CORE, "list_repository_code_files", lambda: list(files)), \
                unittest.mock.patch.object(rc_clones, "advise_to_delete", lambda *_: None):
            return self.find()

    def is_about_the_change(self, finding, kind):
        """Not a short method that is equal, and no lines that are equal letter for letter."""
        if finding.sub_rule == "module-copy":
            return True
        if not {finding.pair.own.short_name, finding.pair.other.short_name} & {"work", "load"} and finding.code != "DUPLICATE_CLASS":
            return False
        if finding.code != "DUPLICATE_BLOCK":
            return True
        texts = [textwrap.dedent("\n".join(Path(entry.file).read_text(encoding="utf-8").split("\n")[first - 1:last])) for entry, (first, last) in zip(
            (finding.pair.own, finding.pair.other), (finding.lines, finding.other_lines))]
        return kind == "existing-helper" and texts[0] != texts[1]

    def assert_names_what_differs(self, part):
        changes = [(HEAD, BODY, "nothing")] + [(HEAD, BODY.replace(old, new, 1), new) for old, new in CHANGES + SPELLINGS] + [(new, BODY, new) for _old, new in FRAMES]
        self.assertTrue(all(BODY.count(old) for old, _new in CHANGES + SPELLINGS))
        asked = kinds()
        for kind in KIND_PARTS[part]:
            texts_of = asked[kind]
            for head, body, name in changes:
                with self.subTest(kind=kind, change=name):
                    base, own = texts_of(head, body)
                    found = self.copies({"app/base.py": base, "app/own.py": ("from app.base import Base\n\n\n" if "(Base)" in own else "") + own})
                    if re.search("async for|async with|await", name) and kind in ("function-copy", "method-copy", "existing-helper"):
                        continue   # one waits, the other cannot: no function for both, nothing is told
                    self.assertTrue(found, "a true finding is gone")
                    silent = [finding.message + " Fix: " + finding.fix for finding in found
                              if self.is_about_the_change(finding, kind) and not NAMED.search(finding.message)]
                    if name == "nothing":
                        self.assertFalse(all(NAMED.search(finding.message) for finding in found))
                    elif kind != "override super" or head == HEAD:   # super().work(url, limit) does the work of the base, whatever else this one takes
                        self.assertEqual(silent, [])


class SameClaims(SameCase):
    def test_the_parts_ask_every_kind(self):
        self.assertEqual(sorted(kind for part in KIND_PARTS.values() for kind in part), sorted(kinds()))
        for part in KIND_PARTS:
            text = Path(__file__).with_name("test_rc_clones__same_{}.py".format(part)).read_text(encoding="utf-8")
            self.assertIn('self.assert_names_what_differs("{}")'.format(part), text)

    def test_every_kind_is_asked(self):
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
        kinds_told = {sub["id"] for rule in (catalog if isinstance(catalog, list) else catalog["rules"]) if rule["code"] in (
            "DUPLICATE_BLOCK", "DUPLICATE_CLASS", "DUPLICATE_FUNCTION", "DUPLICATE_TEST") for sub in rule["sub_rules"]}
        self.assertEqual(kinds_told, CHECKED | set(NOT_ASKED), "a kind that says two pieces of code are the same: ask it here")

    def test_a_short_override_stays_a_finding(self):
        """Below the threshold of an ordinary copy: if the finding about the override does not name the difference itself, nothing does."""
        body = "    def work(self, url, limit=10):\n        self.first(url)\n        self.second(limit)\n        self.third(url)\n"
        for new, text in ((body, "without a difference"), (body.replace("self, url, limit=10", "self, url, limit=10, *rest"), "the parameters differ"),
                          (body.replace("self.first(url)\n        self.second(limit)", "self.second(limit)\n        self.first(url)"), "in another order"),
                          (body.replace("def", "async def"), "only one of the two is async"), (body.replace("limit", "size"), "the parameters differ")):
            with self.subTest(text):
                found = self.copies({"app/base.py": "class Base:\n" + body, "app/own.py": "from app.base import Base\n\n\nclass Own(Base):\n" + new})
                self.assertEqual([finding.sub_rule for finding in found], ["override"])
                self.assertIn(text, found[0].message)
        stars = [body.replace("limit=10", "limit=10, *" + name).replace("self.third(url)", "self.third(*{})".format(name)) for name in ("args", "rest")]
        found = self.copies({"app/base.py": "class Base:\n" + stars[0], "app/own.py": "from app.base import Base\n\n\nclass Own(Base):\n" + stars[1]})
        self.assertIn("without a difference", found[0].message)

    def test_equal_code_has_no_note(self):
        """Names, type hints and a description are not named as a difference."""
        for old, new in (("rows", "lines"), ("label = ", "label: str = "), ("parser = ", "'''Loads.'''\nparser = ")):
            with self.subTest(new):
                message = self.copies({"app/base.py": function(HEAD, BODY), "app/own.py": function(HEAD, BODY.replace(old, new))})[0].message
                self.assertIsNone(NAMED.search(message))

    def test_a_static_method_has_no_self(self):
        static = "class One:\n    @staticmethod\n" + textwrap.indent(function("def work(url, limit=10):", BODY.replace("self.", "tools.")), "    ")
        found = self.copies({"app/base.py": function("def work(url, limit=10):", BODY.replace("self.", "tools.")), "app/own.py": static})
        self.assertTrue(found)
        self.assertNotIn("parameters differ", found[0].message)

    def text_of(self, source, lines=None, kind="function"):
        with unittest.mock.patch.object(report, "function_node", lambda _entry: ast.parse(source).body[0]):
            return report.plain_text(types.SimpleNamespace(kind=kind), lines)

    def test_texts_that_only_look_equal(self):
        """Only what is surely local is renumbered: an equal text must mean equal work."""
        for one, other in (
                ("def work(*args, **kw):\n    go(args)", "def work(*args, **kw):\n    go(kw)"),
                ("def work(*, a, b):\n    go(a - b)", "def work(*, a, b):\n    go(b - a)"),
                ("def work(rows):\n    go([one for one in rows])\n    go(one)", "def work(rows):\n    go([two for two in rows])\n    go(two)"),
                ("def work(rows):\n    go(lambda one: one)\n    go(one)", "def work(rows):\n    go(lambda two: two)\n    go(two)"),
                ("def work():\n    class Row:\n        colour = 1\n    go(Row)", "def work():\n    class Row:\n        weight = 1\n    go(Row)"),
                ("def work():\n    class Row(Base):\n        colour: int = 1\n    go(Row)", "def work():\n    class Row(Base):\n        colour: str = 1\n    go(Row)"),
                ("def work(user: Hint[str, Depends(admin)]):\n    go(user)", "def work(user: Hint[str, Depends(guest)]):\n    go(user)"),
                ("def work():\n    global total\n    total = 1", "def work():\n    global count\n    count = 1"),
                ("def work(a, b):\n    go(a, b)", "def work(a, b):\n    go(b, a)"), ("def work(a=1):\n    go(a)", "def work(a=2):\n    go(a)"),
                ("def work(a):\n    go(name=a)", "def work(a):\n    go(names=a)"), ("def work(a):\n    go('a')", "def work(b):\n    go('b')")):
            with self.subTest(other):
                self.assertNotEqual(self.text_of(one), self.text_of(other))

    def test_texts_that_are_equal(self):
        for one, other in (
                ("def work(rows):\n    go([one for one in rows])", "def work(lines: list) -> None:\n    'Goes.'\n    go([line for line in lines])"),
                ("def work():\n    try:\n        go()\n    except KeyError as error:\n        say(error)", "def work():\n    try:\n        go()\n    except KeyError as problem:\n        say(problem)"),
                ("def work(a):\n    match a:\n        case [b, c]:\n            go(c)", "def work(a):\n    match a:\n        case [d, e]:\n            go(e)"),
                ("def work():\n    def inner():\n        pass\n    go(inner)", "def work():\n    def other():\n        pass\n    go(other)"),
                ("def work(*, a, b):\n    go(a - b)", "def work(*, b, a):\n    go(a - b)")):
            with self.subTest(other):
                self.assertEqual(self.text_of(one), self.text_of(other))

    def test_types_whose_fields_name_other_types(self):
        """The same text of fields: Status of each file can be its own."""
        row = "export interface {} {{\n  id: string;\n  owner: string;\n  total: number;\n  room: string;\n  state: Status;\n}}\n"
        own, one = "export type Status = 'open' | 'closed';\n", "import {{ Status }} from '{}';\n".format
        cases = [(own, own, True), (one("./state"), one("./state"), False), (one("./state"), one("@/state"), False), (one("./state"), one("./stock"), True), (one("lib-a"), one("lib-a"), False),
                 (one("lib-a"), one("lib-b"), True), (own, one("./old"), False)]
        for old, new, is_other in cases:
            with self.subTest(old + new):
                files = {"src/old.ts": old + row.format("Bill"), "src/new.ts": new + row.format("Order"), "src/state.ts": own, "src/stock.ts": own}
                found = self.same_type(files)
                self.assertEqual("but Status there is another type" in found[4], is_other)
                self.assertEqual("compare Status first" in found[5], is_other)

    def same_type(self, files):
        """The finding about the type in src/new.ts, or None."""
        self.write(files)
        script_types.project_types.cache_clear()
        findings = core.FindingList()
        with unittest.mock.patch.object(script_types, "is_silent_rule", lambda _rule: False), \
                unittest.mock.patch.object(script_types, "script_modules", functools.lru_cache(lambda: script_modules.ScriptModules(sorted(files)))):
            script_types.check_same_types("src/new.ts", files["src/new.ts"], lambda path: "" if path == "src/new.ts" else files[path], set(range(1, 40)), findings)
        self.assertLessEqual(len(findings.findings), 1)
        return findings.findings[0] if findings.findings else None

    def test_types_written_in_another_way(self):
        """The order of the parts of a union, a sign inside a string, a field named like a type, an import under another name, a commented out declaration."""
        lines = ["id: string;", "owner: string;", "total: number;", "room: string;"]
        state = "export type State = 'open';\nexport type Mood = 'bad';\n"

        def row(name, *fields, before=""):
            return before + "export interface {} {{\n{}}}\n".format(name, "".join("  {}\n".format(field) for field in fields))
        status = [*lines, "state: Status;"]
        cases = [
            ("union", row("Bill", *lines, "state:", "  | 'a'", "  | 'b';"), row("Order", *lines, "state: 'b' | 'a';"), 5, False),
            ("sign", row("Bill", "sign: '<' | '<=';", *lines), row("Order", *lines, "sign: '<' | '<=';"), 5, False),
            ("bracket", row("Bill", "open: '{';", *lines), row("Order", *lines, "open: '{';"), 5, False),
            ("field name", row("Bill", *lines, "Status: string;", before="enum Status { A }\n"), row("Order", *lines, "Status: string;"), 5, False),
            ("renamed", row("Bill", *status, before="import { State as Status } from './state';\n"), row("Order", *status, before="import { Status } from './named';\n"), 5, False),
            ("two of one module", row("Bill", *status, before="import { State as Status } from './state';\n"),
             row("Order", *status, before="import { Mood as Status } from './state';\n"), 5, True),
            ("remark", row("Bill", *status, before="export type Status = 'open';\n"),
             row("Order", *status, before="/*\ntype Status = 'bad';\n*/\nimport { Status } from './old';\n"), 5, False)]
        kinds = [*lines, "kind: 'a' | 'b';"]
        cases += [(before, row("Bill", *kinds, before=before), row("Order", *kinds), 5, False) for before in (
            "export const Hint = () => <p>Don't</p>;\n", "export const re = /[']/g;\n", "export const text = (n: string) => `${n ? `it's` : ''}`;\n")]
        cases += [
            ("a part in a line", row("Bill", *lines, "state: Array<", "  | 'a'", "  | 'b'", ">;"), row("Order", *lines, "state: Array<", "  | 'b'", "  | 'a'", ">;"), 5, False),
            ("two signs", row("Bill", *lines, "state: 'a' | Date & Error;"), row("Order", *lines, "state: Error & Date | 'a';"), 5, False),
            ("a condition", row("Bill", *lines, "state: string extends 'a'", "  ? number", "  : Date;"), row("Order", *lines, "state: string extends 'a'", "  ? number", "  : Date;"), 5, False),
            ("a method", row("Bill", *lines, "load(id: string): void;", before="import { load } from './state';\n"), row("Order", *lines, "load(id: string): void;"), 5, False),
            ("a method for a type", row("Bill", *lines, "load<T>(id: T): T;", before="import { load } from './state';\n"), row("Order", *lines, "load<T>(id: T): T;"), 5, False),
            ("a word of the language", row("Bill", *kinds, before="import { string, number } from 'yup';\n"), row("Order", *kinds), 5, False),
            ("a name for all modules", row("Bill", *lines, "icon: React.ReactNode;", before="import React from 'react';\n"), row("Order", *lines, "icon: React.ReactNode;"), 5, False),
            ("a type of the browser", row("Bill", *lines, "reply: Response;", before="import { Response } from 'express';\n"), row("Order", *lines, "reply: Response;"), 5, True),
            ("a longer name", row("Bill", *lines, "Users: string;", before="export class User {}\n"), row("Order", *lines, "Users: string;"), 5, False),
            ("the default export", row("Bill", *status, before="enum Status { A }\nexport default Status;\n"), row("Order", *status, before="import Status from './old';\n"), 5, False)]
        for name, old, new, count, is_other in cases:
            with self.subTest(name):
                found = self.same_type({"src/old.ts": old, "src/new.ts": new, "src/state.ts": state, "src/named.ts": "export type { State as Status } from './state';\n"})
                self.assertIsNotNone(found)
                self.assertIn("the same {} fields".format(count), found[4])
                self.assertEqual("another type" in found[4], is_other)
        self.assertIsNone(self.same_type({"src/old.ts": row("Bill", *lines, "state: 'a' | 'b';"), "src/new.ts": row("Order", *lines, "state: 'a' | 'c';")}))

    def test_lines_are_numbered_by_themselves(self):
        """Names before these lines and parameters of the function do not change their numbering."""
        one, other = "def work(db, clone):\n    old = 1\n    db.add(clone)\n    say(old, clone)", "def work(size, db, row):\n    size += 1\n    db.add(row)\n    say(size, row)"
        self.assertEqual(self.text_of(one, (3, 4)), self.text_of(other, (3, 4)))
        self.assertNotEqual(self.text_of(one, (3, 4)), self.text_of(other.replace("say(size, row)", "say(row, size)"), (3, 4)))
        self.assertEqual(self.text_of(one, (3, 4)), self.text_of(one.replace("db, clone", "db, *, clone"), (3, 4)))
        self.assertEqual(self.text_of("def work(self, a):\n    go(a)", kind="method"), self.text_of("def work(b):\n    go(b)"))
        self.assertNotEqual(self.text_of("def work(self, a):\n    go(self, a)", kind="method"), self.text_of("def work(b):\n    go(b, b)"))

    def test_a_private_attribute_of_the_base(self):
        body = "    def work(self, url):\n        self.first(url, self.__token)\n        self.second(url)\n        self.third(url)\n"
        found = self.copies({"app/base.py": "class Base:\n" + body, "app/own.py": "from app.base import Base\n\n\nclass Own(Base):\n" + body})
        self.assertIn("self.__names are others in each class", found[0].message)

    def test_lines_twice_in_one_function(self):
        def part(body):
            return textwrap.indent(body.replace("return result\n", "self.done(result)\n").replace("    return False\n", "    self.fail(url)\n"), "    ")
        for old, new in CHANGES:
            text = "def work(self, url, limit=10):\n" + part(BODY) + "    self.between(url)\n" + part(BODY.replace(old, new, 1))
            lines = text.split("\n")
            with self.subTest(change=new):
                for repeat, _others in repeats.groups_of(repeats.repeats_of(ast.parse(text).body[0])):
                    if not repeat.differences:
                        self.assertEqual(*(lines[first - 1:last] for first, last in (repeat.lines, repeat.other_lines)))

    def test_tests_and_their_helpers(self):
        def unit(head, body, name):
            return next(unit for unit in test_copies.Module("tests/{}.py".format(name), function(head, body, name)).units if unit.name == name)
        for name in ("helper", "test_work"):
            old = unit(HEAD, BODY, name)
            for head, body, change in [(HEAD, BODY.replace(before, after, 1), after) for before, after in CHANGES] + [(after, BODY, after) for _before, after in FRAMES]:
                own = unit(head, body, name)
                with self.subTest(name=name, change=change):
                    if name == "test_work" and re.search(r"[*/]", head):
                        continue   # pytest gives a test its arguments by name: these two change nothing
                    if own.key == old.key:
                        self.assertTrue(name == "helper" and head != HEAD, "a test that repeats another one has no difference")
                        self.assertIn(", the parameters differ", test_copies.helper_finding(own, old, []).message)


del Projects   # its tests are run where it stands
if __name__ == "__main__":
    unittest.main()
