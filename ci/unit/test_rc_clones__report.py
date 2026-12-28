"""A part of test_rc_clones.py: the report, the commands, the cache and what is left after an edit."""
import ast
import collections
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

from test_rc_clones import BASE_FORM, BILL, CLIENT, EXPORT, Projects, SAME_EXPORT, rc_clones, rc_clones_index, unit
from raccode import cli, core
from raccode.clones import proven, report, worth
from raccode.rules import copies


TOTALS = """
def {0}(orders, rates):
    result = {{}}
    for order in orders:
        if order.cancelled or order.total < rates.minimum:
            continue
        result[order.pk] = round(order.total * rates.of(order.currency), 2) + order.shipping
    return result
"""


class CallOfBaseTest(unittest.TestCase):
    def test_how_a_method_hands_on_to_the_base_class(self):
        for text, call in (("def total(self): return 1", "return super().total(...)"), ("async def total(self): return 1", "return await super().total(...)"),
                           ("@property\ndef total(self): return 1", "return super().total"), ("@functools.cached_property\ndef total(self): return 1", "return super().total"),
                           ("@property\nasync def total(self): return 1", "return await super().total"), ("@staticmethod\ndef total(): return 1", "return Bills.total(...)"), ("async def total(self): yield 1", "go through super().total(...)")):
            with self.subTest(text), unittest.mock.patch.object(report, "function_node", return_value=ast.parse(text).body[0]):
                self.assertEqual(call, report.call_of_base(types.SimpleNamespace(short_name="total"), types.SimpleNamespace(name="Bills.total")))


class LeftBehind(Projects):
    """The branch changes one of the copies that were there before it."""
    COPY = EXPORT.format("awards", "Award")
    # the same work in another application, with other names
    RENAMED = """
        import base


        def dump_parts(call, number):
            owner = load_account(number, active=True)
            if owner.owner_id != call.user.id:
                raise PermissionError("not your account")
            parts = Part.objects.filter(account=owner, hidden=False).order_by("created_at")
            target = open_writer(owner.folder, "parts.csv")
            for part in parts:
                target.write([part.id, part.title, part.created_at.isoformat()])
            target.close()
            return target.path
        """

    def changed(self, old, new, files=None):
        """Findings after this edit of the first of two copies."""
        self.commit(files or {"app/a.py": self.COPY, "shop/reports/tools/b.py": self.RENAMED})
        source = Path("app/a.py").read_text(encoding="utf-8")
        self.assertIn(old, source)
        self.write({"app/a.py": source.replace(old, new)})
        return self.find(base="HEAD")

    def test_the_copy_that_stayed_is_told(self):
        for name, old, new, words in (
                ("a condition more", "if account.owner_id != request.user.id:",
                 "if account.owner_id != request.user.id or account.is_closed:", "added account.is_closed"),
                ("another value", "active=True", "active=None", "True -> None"),
                ("a new guard", "    account = load_account", "    if request.is_robot:\n        return None\n    account = load_account",
                 "added lines 3-4"),
                ("a new statement", "    writer.close()", "    writer.flush(sync=True)\n    writer.close()", "added line 10"),
                ("a statement less", "    writer.close()\n", "", "removed line 13 of the copy"),
                ("another call", "row.created_at.isoformat()", "row.created_at.date()", "isoformat -> date")):
            with self.subTest(name):
                found = self.changed(old, new)
                self.assertEqual([(finding.sub_rule, finding.message) for finding in found], [(
                    "copy-not-changed", "this branch changes export_awards ({}) but not its copy: dump_parts "
                    "(shop/reports/tools/b.py:5).".format(words))])

    def test_a_step_less_for_a_value_that_changes(self):
        """Without the step the value is used where it is made: only the step is what differs."""
        total = """
def {0}({1}, discount, rate):
    amount = 0
    for {2} in {1}:
        if {2}.quantity > 0:
            amount += {2}.price * {2}.quantity
    if discount:
        amount = amount * (1 - discount)
    whole = amount * (1 + rate)
    return round(whole, 2)
"""
        found = self.changed("    if discount:\n        amount = amount * (1 - discount)\n", "", {
            "app/a.py": total.format("total_price", "items", "item"), "shop/b.py": total.format("compute_total", "rows", "row")})
        self.assertEqual([(finding.sub_rule, finding.message) for finding in found], [(
            "copy-not-changed", "this branch changes total_price (removed lines 7-8 of the copy) but not its copy: "
            "compute_total (shop/b.py:2).")])

    def test_no_difference_that_the_copy_lacks(self):
        for name, old, new in (
                ("another name of a variable", "rows", "records"),
                ("layout and a comment", "    writer.close()\n", "\n    # all rows are written\n    writer.close()\n"),
                ("another way to write it", "    return writer.path", "    path = writer.path\n    return path"),
                ("another name of the function", "def export_awards", "def save_awards"),
                ("a place that differed before", "awards.csv", "prizes.csv"),
                ("it calls the copy now", self.COPY[self.COPY.index("    account"):],
                 "    return dump_parts(request, account_id)\n")):
            with self.subTest(name):
                self.assertEqual(self.changed(old, new), [])

    def test_change_that_makes_it_like_the_copy(self):
        odd = self.COPY.replace("active=True", "active=False")
        self.assertEqual(self.changed("active=False", "active=True", {"app/a.py": odd, "shop/b.py": self.RENAMED}), [])
        # closer, though not equal: the calls stand against others than before
        query = 'Award.objects.filter(account=account, hidden=False).order_by("created_at")'
        odd = self.COPY.replace(query, "Award.objects.select_related('account').prefetch_related('rows').filter(owner=account)")
        near = "Award.objects.select_related('account').prefetch_related('rows').filter(account=account, hidden=False)"
        self.assertEqual(self.changed(odd[odd.index("Award.objects"):odd.index("\n    writer = ")], near,
                                      {"app/a.py": odd, "shop/b.py": self.RENAMED}), [])

    def test_the_same_change_in_all_copies(self):
        self.commit({"app/a.py": self.COPY, "shop/b.py": self.RENAMED})
        self.write({"app/a.py": self.COPY.replace("active=True", "active=None"),
                    "shop/b.py": self.RENAMED.replace("active=True", "active=None")})
        self.assertEqual(self.find(base="HEAD"), [])

    def test_change_outside_of_the_lines_in_common(self):
        more = """
    totals = {}
    for row in rows:
        totals.setdefault(row.year, []).append(row.price * row.count)
    for year, prices in totals.items():
        report.add(year, sum(prices), max(prices), min(prices))
"""
        source = self.COPY.rstrip().rsplit("\n", 1)[0] + more
        found = self.changed("max(prices)", "max(prices, default=0)", {"app/a.py": source, "shop/b.py": self.RENAMED})
        self.assertEqual(found, [])

    def test_two_of_three_copies(self):
        """One finding for the change, every copy without it by its place."""
        names = ["awards", "fields", "parts", "teams"]
        self.commit({"app/{}.py".format(name): EXPORT.format(name, name.title()) for name in names})
        self.write({"app/{}.py".format(name): EXPORT.format(name, name.title()).replace("active=True", "active=None")
                    for name in names[:2]})
        self.assertEqual([finding.message for finding in self.find(base="HEAD")], [
            "this branch changes export_awards and export_fields (True -> None) but not its 2 copies: "
            "export_parts (app/parts.py:2), export_teams (app/teams.py:2)."])

    def test_short_method_of_a_copied_class(self):
        found = self.changed('"application/json"', '"text/csv"', {
            "app/a.py": CLIENT.format("Jira", "https://jira"), "shop/b.py": CLIENT.format("Git", "https://git")})
        self.assertEqual([(finding.sub_rule, finding.message) for finding in found], [(
            "copy-not-changed", "this branch changes JiraClient.headers ('application/json' -> 'text/csv') but not its "
                                "copy: GitClient.headers (shop/b.py:11).")])

    def test_property_and_its_setter(self):
        """Two functions of one name: each is compared with its own old version."""
        source = """
            class Box:
                @property
                def size(self):
                    return self.width * self.height * self.depth + self.border * 2 + self.margin_of(self.kind, False)

                @size.setter
                def size(self, value):
                    self.width, self.height, self.depth = split_size(value, self.kind, strict=True, unit="mm")
            """
        self.assertEqual(self.changed("class Box:", "class Box:\n    # sizes in mm", {
            "app/a.py": source, "shop/b.py": source.replace("Box", "Bag")}), [])


class DeployedApart(Projects):
    """Two images that hold only their own folder: the copies change together, no module can hold them for both."""
    APART = " The two are deployed apart: there is no module both can import."
    IMAGES = {"tools/scan/Dockerfile": "FROM python", "tools/mail/Dockerfile": "FROM python"}
    COPIES = {"tools/scan/app.py": LeftBehind.COPY, "tools/mail/app.py": LeftBehind.RENAMED}

    def test_new_copy(self):
        self.commit({**self.IMAGES, "tools/mail/app.py": LeftBehind.RENAMED})
        found = self.find({"tools/scan/app.py": LeftBehind.COPY}, "HEAD")
        self.assertEqual([(finding.code, finding.sub_rule, finding.fix) for finding in found],
                         [("DUPLICATE_FUNCTION", "separate-packages", "change both together, or make a shared package")])
        self.assertIn("export_awards is the same code as dump_parts in tools/mail/app.py:5", found[0].message)
        self.assertTrue(found[0].message.endswith(self.APART))

    def test_change_of_one_copy(self):
        self.commit({**self.IMAGES, **self.COPIES})
        self.assertEqual(self.find(base="HEAD"), [])
        found = self.find({"tools/scan/app.py": LeftBehind.COPY.replace("active=True", "active=None")}, "HEAD")
        self.assertEqual([(finding.sub_rule, finding.message, finding.fix) for finding in found], [(
            "separate-packages", "this branch changes export_awards (True -> None) but not its copy: dump_parts "
            "(tools/mail/app.py:5)." + self.APART, "change both together, or make a shared package")])

    def test_the_last_of_the_list(self):
        near = EXPORT.format("fields", "Field")
        found = self.find({**self.IMAGES, **self.COPIES, "app/a.py": near, "app/b.py": near.replace("fields", "teams")})
        self.assertEqual([finding.sub_rule for finding in found][-1], "separate-packages")
        self.assertEqual([finding.sub_rule for finding in found].count("separate-packages"), 1)

    def test_a_copy_nearby_comes_first(self):
        """The function of this image is to be called: then nothing is left to say about the other image."""
        self.commit({**self.IMAGES, **self.COPIES, "tools/scan/util.py": LeftBehind.COPY.replace("export_awards", "save")})
        found = self.find({"tools/scan/more.py": LeftBehind.COPY.replace("export_awards", "export_again")}, "HEAD")
        self.assertEqual([finding.sub_rule for finding in found], ["function-copy"])

    def test_kept_on_purpose_all_the_same(self):
        for folder in ("examples", "tools/scan/migrations"):
            with self.subTest(folder):
                self.assertEqual(self.find({**self.IMAGES, "tools/mail/app.py": LeftBehind.RENAMED,
                                            folder + "/app.py": LeftBehind.COPY}), [])
                Path(folder, "app.py").unlink()


class InTheReport(Projects):
    """rules/copies.py: levels and what the other checks of the same function keep saying."""
    def report(self, *files, gate="block", before=()):
        self.index()
        findings, notes = core.FindingList(), []
        for line, code, sub_rule in before:
            findings.add(core.CHECK, files[0], line, code, "", "", sub_rule=sub_rule)
        with unittest.mock.patch.dict(os.environ, DUPLICATES_GATE=gate):
            copies.check_python_copies("HEAD", unittest.mock.Mock(whole_project=False, code_files=None), findings, notes)
        return [(finding[0], finding[2], finding.rule_id) for finding in findings.findings]

    def test_levels(self):
        self.commit({**DeployedApart.IMAGES, "tools/mail/app.py": LeftBehind.RENAMED})
        self.write({"tools/scan/app.py": LeftBehind.COPY})
        for gate in ("block", "report"):
            self.assertEqual(self.report("tools/scan/app.py", gate=gate), [("CHECK", 2, "DUPLICATE_FUNCTION/separate-packages")])
        self.commit({"app/a.py": SAME_EXPORT.format("awards"), "app/bill.py": BILL.format("bill", "")})
        self.write({"app/c.py": BILL.format("invoice", "").replace("position", "created_at")})
        for gate in ("block", "report"):   # a place that differs: never blocks
            self.assertEqual(self.report("app/c.py", gate=gate), [("CHECK", 2, "DUPLICATE_FUNCTION/likely-copy")])
        Path("app/c.py").unlink()
        self.write({"app/b.py": SAME_EXPORT.format("fields")})
        for gate, level in (("block", "BLOCKING"), ("report", "CHECK")):
            self.assertEqual(self.report("app/b.py", gate=gate), [(level, 2, "DUPLICATE_FUNCTION/function-copy")])
        Path("app/b.py").unlink()
        work = "    rows = load_rows(shop, day)\n    total = 0\n    for row in rows:\n        if row.closed or row.amount < shop.least:\n            continue\n" \
               "        total += row.amount * row.rate\n        row.told = notify(row.owner, row.amount)\n        row.save()\n" \
               "    shop.total = round(total, 2)\n    shop.save()\n    write_log(shop, day, total)\n"   # a part of two functions
        self.commit({"app/day.py": "def close_day(shop, day):\n    lock(shop)\n" + work + "    return open_report(shop)\n"})
        self.write({"app/part.py": "def pay(shop, day, user):\n    check(user, shop)\n" + work + "".join("    user.{0} = [{0}(item, day) for item in user.{0}_items if item.{0} > {1}]\n".format(name, number)
                                                                                              for number, name in enumerate(("bonus", "tax", "loan", "fine", "gift", "trip"), 3))})
        for gate, level in (("block", "BLOCKING"), ("report", "CHECK")):
            self.assertEqual([(told, rule) for told, _, rule in self.report("app/part.py", gate=gate)], [(level, "DUPLICATE_BLOCK/existing-helper")])
        Path("app/part.py").unlink()
        late = "def {0}(rows, limit):\n    late = [row for row in rows if row.days > limit]\n" \
            "    late.sort(key=lambda row: (row.days, row.number))\n    worst = late[-1].days - limit\n    late.append(summary_of(late, worst))\n    return late\n"
        self.commit({"app/late.py": late.format("late")})
        self.write({"app/due.py": late.format("due")})
        for gate in ("block", "report"):
            self.assertIn(("CHECK", 1, "DUPLICATE_FUNCTION/possible-copy"), self.report("app/due.py", gate=gate))

    def test_a_copy_written_another_way_never_blocks(self):
        """Equal in the normal form, but not in the text: a person reads such a finding."""
        body = SAME_EXPORT.format("awards")
        self.commit({"app/a.py": body})
        for source, level in ((body, "BLOCKING"), (body.replace("    return writer.path", "    path = writer.path\n    return path"), "CHECK")):
            self.write({"app/b.py": source})
            self.assertEqual(self.report("app/b.py"), [(level, 2, "DUPLICATE_FUNCTION/function-copy")])

    def test_every_named_difference_keeps_a_copy_from_blocking(self):
        body = SAME_EXPORT.format("awards")
        self.commit({"app/a.py": body})
        for source, level in ((body.replace("def", "async def", 1), "CHECK"), (body.replace("account_id)", "account_id=5)", 1), "CHECK"), (body.replace("def export_awards(request, account_id)", "def export_awards(account_id, request)"), "CHECK"),
                              (body.replace("    account =", "    # its account\n    account =", 1), "BLOCKING")):
            with self.subTest(source[:60]):
                self.write({"app/b.py": source})
                self.assertEqual({told for told, _, _ in self.report("app/b.py")}, {level})

    def test_an_override_without_a_difference_never_blocks(self):
        self.commit({"app/base.py": BASE_FORM})
        self.write({"app/own.py": "from app.base import BaseForm\n" + BASE_FORM.split("    def notes")[0].replace(
            "class BaseForm:", "class Own(BaseForm):")})
        for gate in ("block", "report"):
            self.assertEqual(self.report("app/own.py", gate=gate), [("CHECK", 4, "DUPLICATE_FUNCTION/override")])

    def test_likely_copies_are_shown_at_every_gate(self):
        for gate in ("block", "report"):
            core.duplicates_block.cache_clear()
            findings = core.FindingList()
            with unittest.mock.patch.dict(os.environ, DUPLICATES_GATE=gate, REVIEW_ALL_CODES="off"):
                for line, name in enumerate(("whole-copy", "likely-copy", "function-copy", "separate-packages"), 1):
                    findings.add(core.CHECK, "app/a.py", line, "DUPLICATE_FUNCTION", name, "", sub_rule=name)
                core.hide_default_off(findings, None, [])
            self.assertEqual([finding.rule_id.split("/")[1] for finding in findings.findings],
                             ["whole-copy", "likely-copy", "function-copy"])
            self.assertEqual([finding[0] for finding in findings.findings][:2], ["CHECK", "CHECK"])
        core.duplicates_block.cache_clear()

    def test_copies_of_scripts_never_block(self):
        for gate in ("block", "report"):
            core.duplicates_block.cache_clear()
            findings = core.FindingList()
            with unittest.mock.patch.dict(os.environ, DUPLICATES_GATE=gate):
                for line, (code, name) in enumerate((
                        ("DUPLICATE_FUNCTION", "script-copy"), ("DUPLICATE_FUNCTION", "likely-script-copy"), ("DUPLICATE_FUNCTION", "same-script-type"),
                        ("DUPLICATE_FUNCTION", "short-script-copy"),
                        ("DUPLICATE_CONSTANT", "same-script-values"), ("USE_EXISTING_CONSTANT", "declared-script-place"),
                        ("USE_EXISTING_CONSTANT", "same-script-place"), ("USE_EXISTING_CONSTANT", "script-written-by-name")), 1):
                    findings.add(core.CHECK, "app/a.ts", line, code, "", "", sub_rule=name)
            self.assertEqual([finding[0] for finding in findings.findings], ["CHECK"] * 8, gate)
        core.duplicates_block.cache_clear()

    def test_likely_copies_are_printed_last(self):
        findings = core.FindingList()
        for path, code, name in (("app/a.py", "DUPLICATE_FUNCTION", "likely-copy"), ("app/b.py", "DUPLICATE_FUNCTION", "whole-copy"),
                                 ("app/c.py", "N_PLUS_ONE", ""), ("app/d.py", "DUPLICATE_FUNCTION", "override")):
            findings.add(core.CHECK, path, 1, code, "message", "fix", sub_rule=name)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli.print_review_report(findings, [], [], [], "main", 4, 8)   # room for three
        self.assertEqual(re.findall(r"app/.\.py", output.getvalue()), ["app/c.py", "app/d.py", "app/b.py"])

    def test_a_manifest_is_read_once(self):
        self.write({"web/package.json": "{}", "mobile/package.json": "{}"})
        for _ in range(3):
            copies.is_copy_between_apps("web/a.ts", "mobile/a.ts")
        self.assertEqual(copies.nearest_package_manifest.cache_info().misses, 2)

    def test_a_copy_tells_it_for_the_query_in_it(self):
        self.commit({"app/a.py": SAME_EXPORT.format("awards")})
        self.write({"app/b.py": SAME_EXPORT.format("fields")})
        query = ("SIMILAR_QUERY", "same-rows")
        self.assertEqual(self.report("app/b.py", before=[(2, *query), (20, *query), (6, "N_PLUS_ONE", "")]),
                         [("CHECK", 20, "SIMILAR_QUERY/same-rows"), ("CHECK", 6, "N_PLUS_ONE"),
                          ("BLOCKING", 2, "DUPLICATE_FUNCTION/function-copy")])


class WholeProject(Projects):
    """A branch is compared with all code; the old groups are counted, not told."""

    def test_new_code_against_every_folder(self):
        renamed = LeftBehind.RENAMED
        for place in ("app/b.py", "billing/utils/deep/old.py", "tool.py", "packages/shop/src/shop/export.py"):
            with self.subTest(place):
                Path("web/new.py").unlink(missing_ok=True)
                self.commit({place: renamed, "packages/shop/pyproject.toml": "[project]\nname = 'shop'\n"})
                self.write({"web/new.py": EXPORT.format("awards", "Award")})
                found = self.find(base="HEAD")
                self.assertEqual([(finding.sub_rule, finding.pair.own.file, finding.pair.other.file) for finding in found],
                                 [("function-copy", "web/new.py", place)])
                self.git("rm", "-qf", place)

    def test_changed_code_that_becomes_a_copy(self):
        self.commit({"billing/old.py": LeftBehind.RENAMED, "web/new.py": "def export_awards(request, account_id):\n    return None\n"})
        self.write({"web/new.py": EXPORT.format("awards", "Award")})
        self.assertEqual([finding.sub_rule for finding in self.find(base="HEAD")], ["function-copy"])

    def test_new_class_against_another_package(self):
        self.commit({"packages/one/one/client.py": CLIENT.format("Jira", "https://jira")})
        self.write({"packages/two/two/client.py": CLIENT.format("Git", "https://git")})
        self.assertEqual([finding.sub_rule for finding in self.find(base="HEAD")], ["class-copy"])

    def run_main(self, *arguments):
        self.index()
        return Commands.run_main(self, "--cache", ".git/clones", *arguments, no_cache=())

    def old_groups(self, *arguments):
        return [line.split(" of copies")[0] for line in self.run_main(*arguments)[0].splitlines() if "older group" in line]

    def test_old_groups_are_counted(self):
        copies = {"app/{}.py".format(name): SAME_EXPORT.format(name) for name in ("awards", "fields", "parts")}
        longer = TOTALS.replace("    return", "    result[None] = sum(result.values())\n    rates.keep(result)\n    rates.close()\n    return")
        totals = {"lib/{}.py".format(name): longer.format(name) for name in ("first", "second")}
        likely = {"web/{}.py".format(name): CLIENT.format(name, "https://" + name) for name in ("Jira", "Git")}   # not counted
        self.commit({**copies, **totals, **likely})
        self.write({"web/new.py": "def first(rows):\n    return rows[0]\n"})
        self.assertEqual(self.old_groups("--changed", "HEAD"), [])   # nobody has listed them: how to do it is told
        self.assertIn("to list and count them", self.run_main("--changed", "HEAD")[0])
        self.old_groups()
        self.assertEqual(self.old_groups("--changed", "HEAD"), ["2 older groups"])
        self.write({"app/awards.py": copies["app/awards.py"].replace("active=True", "active=None")})
        self.assertEqual(self.old_groups("--changed", "HEAD"), ["1 older group"])   # the other one is told
        closed = "def {0}(shop, day):\n    rows = load_rows(shop, day, limit=shop.limit, order=\"created\")\n    shop.total = round(sum(row.amount * row.rate for row in rows), 2)\n" \
            "    shop.save(update_fields=[\"total\", \"closed_at\"])\n    history.add(shop, \"closed\", total=shop.total, rows=len(rows))\n    return rows\n"
        self.commit({"app/{}.py".format(name): closed.format(name) for name in ("night", "evening")})   # new in the base: compared alone and added
        self.write({"web/new.py": "def last(rows):\n    return rows[-1]\n"})
        self.assertEqual(self.old_groups("--changed", "HEAD"), ["3 older groups"])

    def test_old_groups_of_another_version_are_listed_again(self):
        """After an update of the checks the count is gone until somebody lists the copies again; it is told how."""
        self.commit({"app/{}.py".format(name): SAME_EXPORT.format(name) for name in ("awards", "fields")})
        self.write({"web/new.py": "def first(rows):\n    return rows[0]\n"})
        self.old_groups()
        self.assertEqual(self.old_groups("--changed", "HEAD"), ["1 older group"])
        with unittest.mock.patch("raccode.clones.index.source_hash", return_value="another version"):
            self.assertIn("to list and count them", self.run_main("--changed", "HEAD")[0])
            self.old_groups()
            self.assertEqual(self.old_groups("--changed", "HEAD"), ["1 older group"])

    def test_most_saved_first(self):
        found = self.find({**{"lib/{}.py".format(name): CLIENT.format(name, "https://" + name) for name in ("Jira", "Git")},
                           "app/a.py": LeftBehind.COPY, "app/b.py": LeftBehind.RENAMED})
        self.assertEqual({finding.sub_rule for finding in found}, {"class-copy", "function-copy"})
        self.assertEqual([finding.level for finding in found], [rc_clones.LIKELY] * 2)   # these stand by their strength
        found = self.find({"lib/Jira.py": TOTALS.format("first"), "lib/Git.py": TOTALS.format("second"),
                           "app/a.py": SAME_EXPORT.format("awards"), "app/b.py": SAME_EXPORT.format("fields")})
        self.assertGreater(min(finding.level for finding in found), rc_clones.LIKELY)
        self.assertEqual((len(found), found), (2, sorted(found, key=lambda finding: -finding.saved)))


class Commands(Projects):
    def run_main(self, *arguments, no_cache=("--no-cache",)):
        with unittest.mock.patch.object(sys, "argv", ["rc_clones.py", ".", *no_cache, *arguments]), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
                unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            rc_clones.main()
        return out.getvalue(), err.getvalue()

    def test_json_has_every_pair_once(self):
        self.index()
        self.write({"app/{}.py".format(name): EXPORT.format(name, name.title()) for name in ("a", "b", "c")})
        records = json.loads(self.run_main("--json", "--candidates")[0])
        self.assertEqual(collections.Counter((record["kind"], record["reported"]) for record in records),
                         {("function-copy", True): 1, ("pair", True): 3})
        self.assertEqual((records[0]["file"], records[0]["line"], records[0]["end_line"], records[0]["other_name"]),
                         ("app/b.py", 2, 11, "export_a"))

    def test_copies_among_tests_on_request(self):
        self.index()
        self.write({"tests/test_{}.py".format(name): EXPORT.format(name, name.title()) for name in ("a", "b")})
        self.assertEqual(self.run_main(), ("not compared on purpose: 2 tests (--tests)\n", ""))
        self.assertIn("tests/test_b.py:2 [DUPLICATE_FUNCTION] export_b is the same code as export_a", self.run_main("--tests")[0])
        self.assertIn("Rule: DUPLICATE_FUNCTION/test-copy.", self.run_main("--tests")[0])

    def test_files_nobody_can_read_are_told(self):
        self.index()
        self.write({"app/a.ts": "export const a = 1;\n"})
        with unittest.mock.patch.object(rc_clones.ScriptFiles, "missing", return_value=["tree_sitter"]):
            out, err = self.run_main()
        self.assertEqual((out, err), ("not checked: 1 script files, not installed: tree_sitter\n", ""))

    def test_no_file_is_left_out_in_silence(self):
        self.write({"app/broken.py": "def f(:\n    pass\n", "app/tests/test_a.py": "x = 1\n", "app/migrations/0001_a.py": "x = 1\n"})
        expected = ["not checked for copies: 1 file that cannot be read by Python {}.{} (one of a newer version may need a newer "
                    "Python): app/broken.py, line 1: invalid syntax".format(*sys.version_info[:2]),
                    "not compared on purpose: 1 migrations, 1 tests (--tests)"]
        for name in ("read", "from the cache"):
            with self.subTest(name):
                self.index()
                self.assertEqual(self.run_main()[0].splitlines(), expected)
        with unittest.mock.patch.object(rc_clones, "units_of", side_effect=RecursionError):
            self.index()
            self.assertIn("; lib/other.py, too deeply nested", self.run_main("--no-cache")[0])

    def test_files_a_program_writes(self):
        copies = {"sdk/{}.py".format(name): EXPORT.format(name, name.title()) for name in ("awards", "fields", "parts")}
        for name, marks, left_out in (
                ("no fact", {}, 0), ("attribute", {".gitattributes": "sdk/** linguist-generated=true\n"}, 3),
                ("attribute off", {".gitattributes": "sdk/** linguist-generated=true\nsdk/*.py -linguist-generated\n"}, 0),
                ("list", {".gitattributes": "", "sdk/.openapi-generator/FILES": "awards.py\nfields.py\nREADME.md\n"}, 2)):
            with self.subTest(name):
                self.commit({**copies, **marks})
                self.index()
                out = self.run_main()[0]
                self.assertEqual("not compared on purpose: {} a generated file".format(left_out) in out, bool(left_out))
                self.assertEqual("DUPLICATE_FUNCTION" in out, not left_out)


class Caches(Projects):
    def test_unchanged_files_are_not_read_again(self):
        self.write({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        first = self.index("cache")
        read = []

        class Reader(rc_clones.PythonFiles):
            @staticmethod
            def read(path):
                read.append(path)
                return rc_clones.PythonFiles.read(path)
        again = rc_clones_index.Index(first.files, Reader, "cache")
        self.assertEqual(read, [])
        self.assertEqual([(entry.name, entry.key, entry.features) for entry in again.entries],
                         [(entry.name, entry.key, entry.features) for entry in first.entries])
        self.assertEqual([finding.text() for finding in rc_clones.find_copies(again)[0]],
                         [finding.text() for finding in rc_clones.find_copies(first)[0]])
        read.clear()
        self.write({"app/b.py": EXPORT.format("parts", "Part") + "\n"})
        rc_clones_index.Index(first.files, Reader, "cache")
        self.assertEqual(read, ["app/b.py"])

    def test_counts_of_a_stale_cache(self):
        """The files changed after the cache was written: the count of features and the findings are the same as without the cache."""
        one, two, three = (EXPORT.format(name, name.title()) for name in ("awards", "fields", "parts"))
        other = "def total(rows):\n    return sum(row.price * row.amount for row in rows if row.is_paid and not row.is_gone)\n"
        many = {"lib/more{}.py".format(number): other.replace("total", "total{0}".format(number)).replace("price", "price{0}".format(number))
                for number in range(30)}
        start = {**many, "app/a.py": one, "app/b.py": two, "app/c.py": one + other, "app/d.py": other}
        for name, changes in (("nothing", {}), ("another text", {"app/b.py": three + "\n"}), ("the first of two copies is gone", {"app/a.py": None}),
                              ("a new file", {"app/aa.py": two + other}), ("a file without functions", {"app/d.py": "ROWS = 1\n"}),
                              ("a file that cannot be read", {"app/c.py": "def (\n"}), ("most of the project", {path: three for path in many})):
            with self.subTest(name):
                self.write(start)
                Path("cache").unlink(missing_ok=True)
                Path("app/aa.py").unlink(missing_ok=True)
                rc_clones_index.Index(sorted(start), rc_clones.PythonFiles, "cache")
                self.write({path: text for path, text in changes.items() if text is not None})
                files = sorted(path for path in {**start, **changes} if changes.get(path, "") is not None)
                for turn in ("first", "second"):
                    kept, fresh = (rc_clones_index.Index(files, rc_clones.PythonFiles, cache) for cache in ("cache", None))
                    self.assertEqual([+counts for counts in kept.frequency], list(fresh.frequency), turn)
                    self.assertEqual(kept.rarities, fresh.rarities, turn)
                    self.assertEqual(*([finding.text() for finding in rc_clones.find_copies(index)[0]] for index in (kept, fresh)), turn)

    def test_broken_cache_is_made_again(self):
        self.write({"app/a.py": EXPORT.format("awards", "Award")})
        for content in (b"", b"{}\n", b"[1]\n", b"\xff\xfe"):
            Path("cache").write_bytes(content)
            self.assertEqual(len([entry for entry in self.index("cache").entries if entry.file == "app/a.py"]), 1)


class WorthAChange(Projects):
    """A likely copy is told when the two share work of their own, not the frame the whole project has."""
    LINES = ("page = get_page(request, pk)", "context = make_context(request, page)",
             'context["menu"] = menu_of(request.user, page.section)',
             'context["trail"] = trail_of(request, page.parent, page.title)',
             "messages.info(request, page.greeting, extra_tags=page.kind)")

    def views(self):
        """Two views of the same lines, each with a template of its own."""
        return {"app/{}.py".format(name): "def show_{0}(request, pk):\n    {1}\n    return render(request, '{0}.html', context)\n".format(
            name, "\n    ".join(self.LINES)) for name in ("news", "shops")}

    def users_of_the_lines(self, count=120):
        """Functions that are no copies of each other: each has one of the lines among work of its own."""
        return {"app/users.py": "\n".join(
            "def use{0}(request, pk, page, context):\n    {1}\n    return own{0}(page.part{0}, context.item{0})\n".format(
                number, self.LINES[number % len(self.LINES)]) for number in range(count))}

    @staticmethod
    def small(count=120):
        return {"app/small.py": "\n".join("def step{0}(a):\n    return size{0}(a.name{0}, a.kind{0}) + rest{0}(a.tail)\n".format(number)
                                          for number in range(count))}

    def likely(self, files):
        return [finding for finding in self.find(files) if finding.rule_id == "DUPLICATE_FUNCTION/likely-copy"]

    def test_work_of_two_functions_is_told(self):
        found = self.likely({**self.small(), "app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        self.assertEqual([finding.names for finding in found], [("export_fields", "export_awards")])

    def scores(self, files):
        seen, weigh = [], worth.worth_of
        with unittest.mock.patch.object(worth, "worth_of", side_effect=lambda facts: seen.append(weigh(facts)) or seen[-1]):
            self.likely(files)
        return seen

    def test_lines_the_whole_project_has_count_less(self):
        """The same two functions, their lines nowhere else or in many functions that are no copies."""
        rare, = self.scores({**self.small(), **self.views()})
        common, = self.scores(self.users_of_the_lines())
        self.assertLess(common, rare)
        for limit, told in ((common - .01, 1), (common + .01, 0)):
            with unittest.mock.patch.object(worth, "WORTH", limit):
                self.assertEqual(len(self.likely({})), told)

    def test_copies_that_are_left_apart(self):
        """Lessons and samples: only counted. What a package holds is told, and so are two programs that are started by their path."""
        first, second = EXPORT.format("awards", "Award"), EXPORT.format("fields", "Field")
        guard = "\n\nif __name__ == '__main__':\n    export_{0}(1, 2)\n"
        programs = first + guard.format("awards"), second + guard.format("fields")
        plain, package = (first, second), "__init__.py"
        for paths, sources, more, told in (
                (("docs_src/one/a.py", "docs_src/two/a.py"), plain, {"docs_src/one/" + package: ""}, 0),
                (("lessons/a.py", "lessons/b.py"), plain, {}, 0), (("lessons/a.py", "lessons/b.py"), plain, {"lessons/" + package: ""}, 1),
                (("lessons/a.py", "app/b.py"), plain, {}, 1), (("work/01-start/a.py", "work/02-next/a.py"), plain, {}, 0),
                # numbers that are the order of a menu, a date, a service, a part of the name
                (("pages/1_Orders.py", "pages/2_Bills.py"), plain, {}, 1), (("jobs/2024_01_load.py", "jobs/2024_02_load.py"), plain, {}, 1),
                (("services/1-orders/app.py", "services/2-bills/app.py"), plain, {}, 1), (("01-backend/shop/a.py", "01-backend/shop/b.py"), plain, {}, 1),
                (("tools/a.py", "tools/b.py"), programs, {}, 1)):
            with self.subTest(paths, more=more), tempfile.TemporaryDirectory() as folder:
                os.chdir(folder)
                self.git("init", "-q")
                self.commit({**self.small(), **dict(zip(paths, sources)), **more})
                index = self.index()
                found = rc_clones.find_copies(index)[0]
                os.chdir(os.path.dirname(folder))
                self.assertEqual(([finding.rule_id for finding in found], len(index.weak)), (["DUPLICATE_FUNCTION/likely-copy"] * told, 1 - told))

    def test_lines_that_only_hand_on(self):
        """One object of values as they are is nothing to share; a query, a chosen value, a call and a computation are."""
        for value, is_left in (
                ("Price(id=row.id, name=row.name)", True), ("shop.Price(row.id, [item.name for item in row.items])", True),
                ("{'id': row.id, 'name': row.name, 'lines': [line.to_dict() for line in row.lines]}", True),
                ("Price(id=row.id, count=0, done=False, text=str(row), name=names['first'])", True),
                ("row.items.filter(kind=row.kind)", False), ("Q(owner=row.owner, kind=row.kind)", False), ("Price(id=row.id, state='open')", False),
                ("Price(row.id, days=14)", False), ("Price(id=row.get('id', 0))", False), ("Price(id=row.id, tax=tax_of(row.kind))", False),
                ("{'models': row.related(omit=[Site, Rack])}", False), ("Price(id=row.id, kinds=['new', 'old'])", False),
                ("Price(id=row.id, total=row.price * row.count)", False), ("Price([item for item in row.items if item.name])", False),
                ("Price(id=row.id, title=f'No. {row.id}')", False), ("Price(id=row.id, short=row.name[:40])", False),
                ("Price(id=row.id, open=not row.closed)", False), ("Price(id=row.id, after=lambda: 5)", False), ("Price(id=row.id, shift=-30)", False),
                ("{row.kind: row.name, **row.more}", True), ("{key_of(row): row.name}", False), ("{f'no-{row.id}': row.name}", False),
                ("rows_of(row).Price(row.id)", False), ("Price(name=row.name.strip().lower())", False),
                ("{'new': 5, 'old': 7}", False), ("Price()", False), ("row.name if row.name else row.id", False), ("", False)):
            with self.subTest(value):
                self.write({"app/one.py": "def one(row, names):\n    'A text.'\n    return " + value + "\n"})
                entry, = [entry for entry in self.index().entries if entry.file == "app/one.py"]
                self.assertEqual(proven.only_hands_on(worth.Side(entry, None)), is_left)
        self.write({"app/one.py": "def one(row, names):\n    row.closed_by = names\n    row.queue = None\n"})   # a state of the row
        entry, = [entry for entry in self.index().entries if entry.file == "app/one.py"]
        self.assertFalse(proven.only_hands_on(worth.Side(entry, None)))

    def test_two_entry_points_and_old_folders_are_not_told(self):
        source, twin = EXPORT.format("awards", "Award"), EXPORT.format("fields", "Field")
        main = [text.replace("def export_" + name, "def main") for text, name in ((source, "awards"), (twin, "fields"))]
        self.assertEqual(self.likely({"app/a.py": main[0], "app/b.py": main[1]}), [])
        for path in ("app/a.py", "app/b.py"):
            os.remove(path)
        self.assertEqual(self.likely({"app/deprecated/a.py": source, "app/b.py": twin}), [])

    def test_without_a_limit_every_likely_copy_is_told(self):
        main = [EXPORT.format(name, name.title()).replace("def export_" + name, "def main") for name in ("awards", "fields")]
        self.write({"app/a.py": main[0], "app/b.py": main[1]})
        for limit, told in ((None, 1), (worth.WORTH, 0)):
            with unittest.mock.patch.object(worth, "WORTH", limit):
                self.assertEqual(len(self.likely({})), told)

    def test_what_is_left_out_is_counted_and_can_be_listed(self):
        self.commit(self.small())
        self.write({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        for limit, told, weak in ((worth.WORTH, 1, 0), (10 ** 6, 0, 1)):
            with self.subTest(limit), unittest.mock.patch.object(worth, "WORTH", limit):
                self.index()
                findings, notes = rc_clones.review_findings("HEAD")
                self.assertEqual(len(findings), told)
                self.assertEqual([note.split(",")[0] for note in notes if "less weight" in note],
                                 ["1 further similar pair of less weight"] * weak)
                listed = Commands.run_main(self, "--changed", "HEAD", "--weak")[0]
                self.assertEqual(listed.count("DUPLICATE_FUNCTION/likely-copy"), weak)
                self.assertNotIn("less weight", listed)
                self.assertEqual("less weight" in Commands.run_main(self, "--changed", "HEAD")[0], bool(weak))

    def test_a_whole_run_counts_what_is_left_out(self):
        """The command of the note is the one that lists them: without a base commit."""
        self.commit({**self.small(), "app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})

        def counted(text):
            return [line.split("to list it: ")[1] for line in text.splitlines() if "1 further similar pair of less weight" in line]
        command = rc_clones.checks_command() + " clones . --weak"
        with unittest.mock.patch.object(worth, "WORTH", 10 ** 6):
            self.index()
            self.assertEqual(counted("\n".join(rc_clones.review_findings(None)[1])), [command])
            self.assertEqual(counted(Commands.run_main(self)[0]), [command])
            Commands.run_main(self, "--output", "report.txt")
            with open("report.txt", encoding="utf-8") as report:
                self.assertEqual(counted(report.read()), [command])
            out, err = Commands.run_main(self, "--json")
            self.assertNotIn("less weight", out + err)
        self.assertEqual(counted(Commands.run_main(self)[0]), [])

    SMALL = """def {name}(shop, day):
    rows = load_rows(shop.account, day, active=True, hidden=False, order="created")
{more}    total = add_up(rows, shop.rate, {value})
    send_total(shop.owner, total, day, "{name}")
    return total
"""

    def told_and_weak(self, one, two):
        """(rules of the report, notes of what is only counted) of two functions with these places."""
        shutil.rmtree("app", ignore_errors=True)
        self.write({"app/a.py": self.SMALL.format(name="awards", **one), "app/b.py": self.SMALL.format(name="fields", **two)})
        index = self.index()
        with unittest.mock.patch.object(worth, "WORTH", -100):
            found = rc_clones.find_copies(index)[0]
        return [finding.rule_id for finding in found], [finding.note for finding in index.weak]

    def test_copies_with_few_equal_decisions_and_statements_are_only_counted(self):
        few = "Decide whether to join them: few decisions and statements are equal."
        decides = "    if shop.closed:\n        raise Closed(shop)\n    for row in rows:\n        row.mark(day)\n"
        works = "    audit(rows, day)\n    shop.total = count_of(rows)\n    shop.owner.tell(day, rows)\n    store(shop, rows, day)\n"
        for name, more, is_told in (("little", "", False), ("two decisions", decides, True), ("four statements", works, True)):
            with self.subTest(name):
                told, weak = self.told_and_weak(dict(more=more, value=1), dict(more=more, value="shop.tax + 4"))
                self.assertEqual((told, [few in note for note in weak]), (["DUPLICATE_FUNCTION/likely-copy"], []) if is_told else ([], [True]))

    def test_a_short_rule_with_one_other_value_is_told(self):
        rule = "def {0}(self, request, item=None):\n    may = request.user.has_perm(self.name_of({1!r}), item)\n    if item is None:\n" \
            "        return may and can_make_content(request.user, self.scope)\n    return may and can_change(request.user, item, self.scope)\n"
        self.write({"app/a.py": rule.format("may_drop", "drop"), "app/b.py": rule.format("may_edit", "edit")})
        found, = rc_clones.find_copies(self.index())[0]
        self.assertEqual(found.rule_id, "DUPLICATE_FUNCTION/likely-copy")
        with unittest.mock.patch.object(proven, "FEW_PLACES", 0):   # it is this fact that keeps it
            self.assertEqual(rc_clones.find_copies(self.index())[0], [])

    def test_equal_lines_are_told_though_they_decide_little(self):
        """Five lines and more without any place that differs; fewer, or a whole function where a constant differs, are only counted."""
        work = "    sent = mailer.send(order.user, order.total, order.currency)\n    order.paid_at = clock.now(order.zone)\n" \
            "    history.write(order, {0}, sent.number)\n    order.save(update_fields=[{1}])\n    return sent\n"
        other_work = "".join("    order.{0} = {0}_of(order, user, {1})\n".format(name, number) for number, name in enumerate(("tax", "rent", "gift", "loan", "fine", "trip")))
        lines = "    ledger.open(order.shop, order.day)\n    ledger.add(order.total, order.currency, order.user)\n    ledger.close(order.shop.owner, order.number)\n"
        long_lines = lines.replace("order.currency, order.user)", "order.currency,\n               order.user,\n               order.zone)")   # as few statements
        for name, own, existing, is_told in (
                ("one constant", "def pay(order):\n" + work.format("'paid'", "'day'"), "def refund(order):\n" + work.format("'back'", "'day'"), False),
                ("a call", "def pay(order):\n" + work.format("book_of(order, 7)", "'day'"), "def refund(order):\n" + work.format("order.shop.name", "'day'"), False),
                ("three equal lines", "def pay(order, user):\n" + other_work + lines, "def refund(order, user):\n    check(user)\n" + lines + "    drop(user, order)\n", False),
                ("five equal lines", "def pay(order, user):\n" + other_work + long_lines, "def refund(order, user):\n    check(user)\n" + long_lines + "    drop(user, order)\n", True)):
            with self.subTest(name):
                shutil.rmtree("app", ignore_errors=True)
                self.write({"app/a.py": existing, "app/b.py": own})
                index = self.index()
                found = rc_clones.find_copies(index)[0]
                self.assertEqual(([finding.rule_id for finding in found], len(index.weak)), (["DUPLICATE_FUNCTION/likely-copy"], 0) if is_told else ([], 1))

    def test_lines_a_function_has_already_are_told_however_few(self):
        helper = "def load_once(path):\n    with lock:\n        if path not in loaded:\n            loaded[path] = read_file(path)\n"
        user = helper.replace("load_once(path)", "names_of(path, prefix)") + "    return sorted(name for name in loaded[path].names if name.startswith(prefix))\n"
        self.write({"app/a.py": helper, "app/b.py": user})
        found, = rc_clones.find_copies(self.index())[0]
        self.assertEqual((found.rule_id, found.fix), ("DUPLICATE_FUNCTION/likely-copy", "call load_once for these lines"))

    def many(self):
        """Three likely copies: the more tests both have, the stronger."""
        text = ("def export_{kind}_{name}(request, key):\n    {kind} = find_{kind}(key, active=True)\n{tests}"
                "    rows_{kind} = {kind}.lines_{kind}.filter(kind='{name}', hidden=False)\n    for row_{kind} in rows_{kind}:\n"
                "        {kind}.write_{kind}([row_{kind}.pk, row_{kind}.{name}, row_{kind}.day_{kind}])\n    {kind}.close_{kind}()\n"
                "    request.audit_{kind}({kind}.path_{kind}, len(rows_{kind}))\n    return {kind}.path_{kind}\n")
        return {"app/{}_{}.py".format(kind, name): text.format(kind=kind, name=name, tests="".join(
            "    if {0}.{0}{1}:\n        raise {0}Error{1}({0})\n".format(kind, number) for number in range(count)))
            for count, kind in enumerate(("weak", "middle", "strong")) for name in ("awards", "fields")}

    def test_the_strongest_are_told_first_and_a_whole_run_has_only_so_many(self):
        self.commit({**self.small(), **self.many()})
        whole = rc_clones.find_copies(self.index())[0]
        self.assertEqual([re.match(r"export_([a-z]+)_", finding.names[0])[1] for finding in whole], ["strong", "middle", "weak"])
        with unittest.mock.patch.object(rc_clones, "MOST_LIKELY", 2):
            kept, cut = rc_clones.strongest_likely(whole)
            self.assertEqual((kept, cut), (whole[:2], whole[2:]))
            report = Commands.run_main(self)[0]
            self.assertEqual(report.count("DUPLICATE_FUNCTION/likely-copy"), 2)
            note, = [line for line in report.splitlines() if "more likely copy" in line]
            self.assertTrue(note.startswith("1 more likely copy below the 2 strongest, to see it: ") and " . --weak" in note and "--path" in note, note)
            self.assertIn("export_weak", Commands.run_main(self, "--weak")[0])
            self.assertEqual(Commands.run_main(self, "--json")[0].count('"sub_rule": "likely-copy"'), 3)

    def test_a_branch_has_every_likely_copy(self):
        self.commit(self.small())
        self.write(self.many())
        with unittest.mock.patch.object(rc_clones, "MOST_LIKELY", 1):
            self.index()
            report = Commands.run_main(self, "--changed", "HEAD")[0]
        self.assertEqual((report.count("DUPLICATE_FUNCTION/likely-copy"), "more likely" in report), (3, False))

    def test_the_nearest_to_the_limit_is_listed_first(self):
        self.write({**self.small(), "app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field"),
                    **self.views()})
        with unittest.mock.patch.object(worth, "WORTH", 10 ** 6):
            index = self.index()
            rc_clones.find_copies(index)
        weights = [finding.weight for finding in index.weak]
        self.assertEqual((len(weights), weights), (2, sorted(weights, reverse=True)))
        self.assertEqual(index.weak[0].record()["weight"], round(weights[0], 3))

    ALLOWED = ("def can_edit(request, page):\n    if request.user.has_membership(page.team):\n"
               "        return request.user.membership.is_admin and page.is_open\n    return request.user.is_superuser\n")
    HANDED = ("def keep_page(request, page):\n    store = open_store(request.user, page.team)\n"
              "    store.keep(page.title, page.body)\n    return store.receipt(page.kind)\n")

    def test_a_short_rule_kept_twice_is_told_whatever_it_weighs(self):
        """Not when the equal body decides nothing. A pair with places that differ is weighed: test_what_is_left_out."""
        for function, told in ((self.ALLOWED, 1), (self.HANDED, 0)):
            files = {"app/pivots.py": function, "app/plugins.py": function}
            with self.subTest(function[:12]):
                with unittest.mock.patch.object(worth, "WORTH", None):
                    self.assertEqual(len(self.likely({**self.small(), **files})), 1)
                with unittest.mock.patch.object(worth, "WORTH", 10 ** 6):
                    self.assertEqual(len(self.likely({})), told)

    def test_a_small_project_is_not_weighed(self):
        """In a few functions no statement is common."""
        self.write({"app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        with unittest.mock.patch.object(worth, "worth_of", side_effect=AssertionError):
            self.assertEqual(len(self.likely({})), 1)

    def test_only_likely_copies_of_functions_are_weighed(self):
        """The weights were fitted on nothing else: sure copies and copied classes are told as before."""
        same = {**self.small(), "app/a.py": SAME_EXPORT.format("awards"), "app/b.py": SAME_EXPORT.format("fields")}
        with unittest.mock.patch.object(worth, "worth_of", side_effect=AssertionError):
            self.assertEqual([finding.rule_id for finding in self.find(same)], ["DUPLICATE_FUNCTION/function-copy"])

    def test_every_fact_has_a_weight(self):
        self.write({**self.small(), "app/a.py": EXPORT.format("awards", "Award"), "app/b.py": EXPORT.format("fields", "Field")})
        seen = []
        weigh = worth.worth_of
        with unittest.mock.patch.object(worth, "worth_of", side_effect=lambda facts: seen.append(facts) or weigh(facts)):
            self.likely({})
        self.assertEqual([set(facts) for facts in seen], [set(worth.FACTS)])

    def test_kept_counts_are_the_same(self):
        self.write({**self.small(), "app/a.py": EXPORT.format("awards", "Award")})
        numbers = []
        for _ in range(2):   # the second one reads the file
            index = self.index("cache")
            numbers.append([(entry.name, [list(features) for features in entry.features]) for entry in index.entries])
        self.assertEqual(numbers[0], numbers[1])
        self.assertTrue(all(features[2] and features[3] for _, features in numbers[0]))

    def test_shape_of_a_statement(self):
        """Constants and names of what is read do not count, the name of what is called does."""
        def shape(source):
            return worth.shape_of(unit("def f(a):\n    " + source).steps[0])
        self.assertEqual(shape("send(a.name, 1)"), shape("send(a.title, 2)"))
        self.assertNotEqual(shape("send(a.name, 1)"), shape("drop(a.name, 1)"))
        self.assertNotEqual(shape("a.send(1)"), shape("a.drop(1)"))


if __name__ == "__main__":
    unittest.main()
