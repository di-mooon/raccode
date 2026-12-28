"""A part of test_review_checks__whole.py: one constant in several modules."""
import subprocess
import unittest
from test_review_checks__whole import EMPTY_TREE, WholeCase


USES = "\n\n\ndef name_of(row):\n    return %s + row\n"
PLOT = 'GARDEN_PLOT_PREFIX = "garden/"'
SAME_NAME = "Rule: DUPLICATE_CONSTANT/same-name."


class TestOneNameInSeveralModules(WholeCase):
    """Every copy sees the others; the report has one line for them all."""
    files = {"shop/__init__.py": "", "shop/sites.py": PLOT + USES % "GARDEN_PLOT_PREFIX",
             "shop/launch.py": "from shop.sites import name_of as site_name\n\n" + PLOT + USES % "GARDEN_PLOT_PREFIX" + "\n\nprint_name = site_name\n",
             "shop/views.py": "from shop.sites import name_of as site_name\n\n" + PLOT + USES % "GARDEN_PLOT_PREFIX" + "\n\nprint_name = site_name\n"}

    def lines(self, *arguments):
        return [line for line in self.report(*arguments).splitlines() if SAME_NAME in line]

    def change(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def test_one_line_at_a_copy_that_goes_away(self):
        for arguments in (("--all",), ("--all", "--path", "shop/sites.py")):
            with self.subTest(arguments):
                line, = self.lines(*arguments)
                self.assertIn("shop/launch.py:3 ", line)
                self.assertIn("(shop/sites.py:1)", line)
                self.assertIn("(shop/views.py:3)", line)
                self.assertIn("keep the constant of shop/sites.py:1 and import it here and in shop/views.py:3", line)

    def allow(self, name):
        path = self.root / name
        self.change(name, path.read_text(encoding="utf-8").replace(
            PLOT, PLOT + "  # review-check: allow DUPLICATE_CONSTANT the plots move to a service of their own"))

    def test_a_reason_settles_its_own_copy(self):
        self.allow("shop/launch.py")
        line, = self.lines("--all")
        self.assertIn("shop/views.py:3 ", line)
        self.assertNotIn("shop/launch.py", line)
        self.allow("shop/views.py")
        self.assertEqual(self.lines("--all"), [])

    def test_a_reason_in_the_old_code(self):
        """Only the copy of the branch is new; the old one says that it stays."""
        text = (self.root / "shop/launch.py").read_text(encoding="utf-8")
        for name in ("sites", "views"):
            self.allow("shop/{}.py".format(name))
        self.change("shop/launch.py", "")
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-qam", "b"], cwd=self.root, check=True, capture_output=True)
        self.change("shop/launch.py", text)
        self.assertEqual(self.lines("--base", "HEAD"), [])

    def test_a_text_and_a_folder_with_signs_of_the_message(self):
        folder = self.root / "shop (v2)"
        (self.root / "shop").rename(folder)
        value = '"garden; the same value is already in x (a.py:1)."'
        for name in ("sites", "launch", "views"):
            path = folder / (name + ".py")
            path.write_text(path.read_text(encoding="utf-8").replace('"garden/"', value).replace("from shop.sites", "from .sites"), encoding="utf-8")
        line, = self.lines("--all")
        self.assertIn("shop (v2)/launch.py:3 ", line)
        path = folder / "views.py"
        path.write_text(path.read_text(encoding="utf-8").replace(value, value + "  # review-check: allow DUPLICATE_CONSTANT the views move away"), encoding="utf-8")
        line, = self.lines("--all")
        self.assertNotIn("views.py", line)

    def test_a_name_of_one_word_and_a_number_with_a_point(self):
        """Two copies that see each other only through the module both import are named all the same."""
        for name in ("sites", "launch", "views"):
            path = self.root / "shop" / (name + ".py")
            self.change("shop/" + path.name, path.read_text(encoding="utf-8").replace(
                PLOT, "GRAVITY = " + ("96485" if name == "sites" else "96485.0")).replace("GARDEN_PLOT_PREFIX", "GRAVITY"))
        for arguments in (("--all",), ("--all", "--path", "shop/views.py")):
            with self.subTest(arguments):
                line, = self.lines(*arguments)
                self.assertIn("shop/launch.py:3 ", line)
                self.assertIn("import it here and in shop/views.py:3", line)

    def test_a_circle_through_a_third_module(self):
        gravity = "STANDARD_GRAVITY = 9.80665" + USES.replace("%s + row", "STANDARD_GRAVITY * row").replace("name_of", "weight")
        for name, text in {"sites": "from shop.launch import link\n\n" + gravity, "launch": "from shop.views import weight\n\nlink = weight\n", "views": gravity}.items():
            self.change("shop/{}.py".format(name), text)
        line, = self.lines("--all")
        self.assertIn("shop/sites.py:3 ", line)
        self.assertIn("keep the constant of shop/views.py:1 and import it here", line)

    def test_only_the_kept_one_is_new(self):
        text = (self.root / "shop/sites.py").read_text(encoding="utf-8")
        self.change("shop/sites.py", text.replace(PLOT, ""))
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-qam", "b"], cwd=self.root, check=True, capture_output=True)
        self.change("shop/sites.py", text)
        line, = self.lines("--base", "HEAD")
        self.assertIn("shop/sites.py:1 ", line)
        self.assertIn("keep the constant here and import it in shop/launch.py:3, shop/views.py:3", line)

    def test_all_are_new_on_a_branch(self):
        line, = self.lines("--base", EMPTY_TREE)
        self.assertIn("shop/launch.py:3 ", line)

    def test_two_constants_are_two_lines(self):
        for name in ("sites", "launch"):
            path = self.root / "shop" / (name + ".py")
            path.write_text(path.read_text(encoding="utf-8") + '\n\nORCHARD_PLOT_PREFIX = "orchard/"\nprint_plot = ORCHARD_PLOT_PREFIX.upper\n', encoding="utf-8")
        self.assertEqual(len(self.lines("--all")), 2)


class TestCodesOfAnswers(TestOneNameInSeveralModules):
    """A code of an answer has a name already: the one the project uses, not a constant of its own."""
    text = "%sNOT_FOUND = 404\n\n\ndef is_missing(answer):\n    return answer.status_code == NOT_FOUND\n"
    files = {"shop/__init__.py": "", "shop/calls.py": text % "", "shop/inbox.py": text % ""}
    test_one_line_at_a_copy_that_goes_away = test_a_reason_settles_its_own_copy = None
    test_a_name_of_one_word_and_a_number_with_a_point = test_a_circle_through_a_third_module = None
    test_a_reason_in_the_old_code = test_a_text_and_a_folder_with_signs_of_the_message = None
    test_only_the_kept_one_is_new = test_all_are_new_on_a_branch = test_two_constants_are_two_lines = None

    def test_the_name_the_project_has(self):
        used = "\n\n\ndef gone():\n    return %s\n"
        for name, files, expected in (
                ("nothing yet", {}, "use HTTPStatus.NOT_FOUND (from http import HTTPStatus) here and in shop/inbox.py:1"),
                ("the framework of the file", {"shop/calls.py": self.text % "from fastapi import Request\n\n"},
                 "use status.HTTP_404_NOT_FOUND (from fastapi import status) here and in shop/inbox.py:1"),
                ("the project uses the standard one", {"shop/other.py": "from http import HTTPStatus" + used % "HTTPStatus.GONE"},
                 "use HTTPStatus.NOT_FOUND (from http import HTTPStatus)"),
                ("two files use the status module", {
                    "shop/third.py": "from rest_framework import (\n    serializers,\n    status,\n)" + used % "status.HTTP_410_GONE, serializers",
                    "shop/fourth.py": "from rest_framework import status" + used % "status.HTTP_410_GONE"},
                 "use status.HTTP_404_NOT_FOUND (from rest_framework import status)")):
            with self.subTest(name):
                for path, text in files.items():
                    self.change(path, text)
                line, = self.lines("--all")
                self.assertIn(expected, line)

    def test_a_name_of_its_own_keeps_the_constant(self):
        for name in ("calls", "inbox"):
            self.change("shop/{}.py".format(name), (self.text % "").replace("NOT_FOUND", "LOCKED_ROOM"))
        line, = self.lines("--all")
        self.assertIn("keep the constant of shop/calls.py:1 and import it here", line)


class TestOneConstantWrittenAsATextInManyPlaces(WholeCase):
    """One line for all places of a constant, and one for the project when there are many constants."""
    RULE = "Rule: USE_EXISTING_CONSTANT/declared-field."
    NAMES = ["PART_{}".format(number) for number in range(12)]
    files = {
        "manage.py": "import django\n",
        "config/settings.py": 'INSTALLED_APPS = ["shop"]\n', "shop/__init__.py": "",
        "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    class Status(models.TextChoices):\n" + "".join(
            '        {} = "{}_state"\n'.format(name, name.lower()) for name in NAMES) + "\n    status = models.CharField(max_length=20, choices=Status.choices)\n",
        "shop/named.py": "from shop.models import Order\n" + "".join("\n\ndef named_{0}():\n    return Order.objects.filter(status=Order.Status.{0})\n".format(name) for name in NAMES)}

    def write(self, names):
        for number in range(2):
            (self.root / "shop/part_{}.py".format(number)).write_text("from shop.models import Order\n" + "".join(
                "\n\ndef plain_{0}():\n    return Order.objects.filter(status=\"{1}_state\")\n".format(name, name.lower()) for name in names), encoding="utf-8")

    def lines(self):
        return [line for line in self.report("--all", "--only", "USE_EXISTING_CONSTANT").splitlines() if self.RULE in line]

    def test_one_line_for_each_constant(self):
        self.write(self.NAMES[:2])
        first, second = self.lines()
        self.assertIn("shop/part_0.py:5 ", first)
        self.assertIn("written as a text at shop/part_1.py:5 too.", first)
        self.assertIn("shop/part_1.py:9", second)

    def test_one_line_for_a_project_with_many(self):
        self.write(self.NAMES)
        line, = self.lines()
        self.assertIn("12 constants are written as texts in 24 places: ", line)
        self.assertIn(" and 4 more in shop/part_0.py, shop/part_1.py (--path <file> lists all of a file).", line)

    def test_each_constant_of_one_file(self):
        self.write(self.NAMES)
        lines = [line for line in self.report("--all", "--only", "USE_EXISTING_CONSTANT", "--path", "shop/part_0.py").splitlines() if self.RULE in line]
        self.assertEqual(len(lines), 12)


if __name__ == "__main__":
    unittest.main()
