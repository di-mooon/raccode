"""The advice about copies says what else to change: a return among the shared lines, self.__name in a base class, different excepts."""
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_rc_clones
from raccode.clones import api

CHECKS = """{head}
def {name}(request, days):
    {before}
    name = request.form.get("name", "").strip()
    if not name:
        flash("The order needs a name.", "error")
        {leave}
    try:
        days = int(request.form.get("days", "").strip())
        if not (1 <= days <= 7300):
            raise ValueError(days)
    except ValueError:
        flash("The number of days must be a whole number.", "error")
        {leave}
    {after}
"""
ERROR = """import json


class {name}(Exception):
    def __init__(self, message, response):
        Exception.__init__(self)
        details = self.{mark}read_details(response) if response.headers.get("Content-Type") == "application/json" else None
        self.{mark}message = message + (" - " + details if details else "")
        self.{mark}response = response
        self.{mark}codes = [part.code for part in response.parts if part.code not in response.hidden]

    {rest}
"""
CATCH = "    except (KeyError{0}):\n        writer.discard()\n    writer.close()"


def checks(name, before, after, leave="return redirect(url_for('orders'))"):
    return CHECKS.format(head="from app.web import flash, redirect, url_for\n\n", name=name, before=before, after=after, leave=leave)


class AfterJoining(test_rc_clones.Projects):
    def one(self, files):
        found = self.find(files)
        self.assertEqual(len(found), 1, [finding.text() for finding in found])
        return found[0]

    def test_lines_that_return(self):
        """Lines with a return after which the function goes on: in a shared function the return ends only that function."""
        first, second = "limit = read_limit(request)", "close_old_orders(request.user, days)"
        for after, leave, note in (("return save_order(name, days, limit)", "return redirect(url_for('orders'))", "return from both functions: there the caller has to check"),
                                   ("return save_order(name, days, limit)", "raise WrongForm(request)", "")):
            with self.subTest(leave=leave):
                fix = self.one({"app/a.py": checks("create", first, after, leave), "app/b.py": checks("renew", second, "mark_paid(name)\n    return send_letter(name, days)", leave)}).fix
                self.assertIn("one function", fix)
                self.assertIn(note, fix)
                self.assertEqual("some of these lines return" in fix, bool(note), fix)

    def test_lines_that_return_at_the_end_of_one(self):
        """In one of the two functions nothing follows the lines: only the one that has to check the result is named."""
        end = "return save_order(name, days)"
        fix = self.one({"app/a.py": checks("create", "limit = read_limit(request)", end + "  # the last line"),
                        "app/b.py": checks("renew", "close_old_orders(request.user, days)", "return save_order(name, days)")}).fix
        self.assertNotIn("some of these lines return", fix)

    def private(self, mark, rest="@property\n    def text(self):\n        return self.{0}response.text\n\n    def {0}read_details(self, response):\n        return json.loads(response.text)", other=None):
        files = {"app/a.py": ERROR.format(name="OrderError", mark=mark, rest=rest.format(mark)),
                 "app/b.py": ERROR.format(name="LetterError", mark=mark, rest=(other or "def show(self):\n        return self.{0}message\n\n    def {0}read_details(self, response):\n        return response.reason").format(mark))}
        return self.one(files).fix

    def test_names_of_a_class(self):
        fix = self.private("__")
        self.assertIn("base class", fix)
        self.assertIn("self.__message and self.__read_details and 1 more are used by methods that stay too, and in another class Python gives them another name", fix)
        self.assertNotIn("another name", self.private("_"))

    def test_names_of_a_class_only_the_moved_method_uses(self):
        rest = "def show(self):\n        return {}\n\n    def read_all(self):\n        return self.args"
        files = {"app/{}.py".format(name): ERROR.format(name=name.title() + "Error", mark="__", rest=rest.format(value)).replace("self.__read_details(response)", "json.loads(response.text)")
                 for name, value in (("a", "1"), ("b", "'letter'"))}
        self.assertNotIn("another name", self.one(files).fix)

    def test_errors_only_one_side_catches(self):
        """In a copied module two functions catch the extra error: both are named."""
        def module(more):
            return "\n".join(test_rc_clones.SAME_EXPORT.format(name).replace("row.title", "row." + name).replace(
                "    writer.close()", "    try:\n        writer.write([sorted(rows, key=str)])\n" + CATCH.format("" if name == "pages" else more)) for name in ("awards", "fields", "pages"))
        found = [finding for finding in self.find({"app/a.py": module(""), "app/b.py": module(", OSError")}) if finding.sub_rule == "module-copy"]
        self.assertEqual(len(found), 1)
        self.assertRegex(found[0].message, r"Careful: only export_awards and export_fields of app/b\.py catch OSError\.")

    def test_giant_classes(self):
        """Two classes of a thousand methods: methods of one name are compared first, the finding stays."""
        def shop(name, last):
            work = "    def {0}(self, orders, rate):\n        kept = {{}}\n        for order in orders:\n            if order.{0} > rate:\n" \
                "                kept.setdefault(order.owner, []).append(order.{0} * rate)\n            else:\n                order.close(rate)\n        return sorted(kept.items(), key=len)\n"
            return "class {}:\n".format(name) + "\n".join(work.format(word) for word in ("price", "weight", "count", last))
        files = {"app/a.py": shop("Orders", "size"), "app/b.py": shop("Letters", "length")}
        usual = [finding.text() for finding in self.find(files)]
        self.assertIn("class Letters repeats class Orders", usual[0])
        self.assertIn("4 of 4 methods", usual[0])
        with unittest.mock.patch.object(api, "CLASSES_BUDGET", 5000):
            self.assertIn("4 of 4 methods", self.find(files)[0].text())   # one method is left on each side: compared as ever
        with unittest.mock.patch.object(api, "CLASSES_BUDGET", 1):
            self.assertIn("3 of 4 methods", self.find(files)[0].text())


if __name__ == "__main__":
    unittest.main()
