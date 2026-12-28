"""A part of test_review_checks__whole.py: what the list leaves out, and the report in a file (--output)."""
import os
import subprocess
import sys
import unittest

from load_modules import PASSED, REPO
from test_review_checks__whole import FILES, WholeCase


class TestCopiesLeftOut(WholeCase):
    files = {"tools/{}.py".format(name): (
        "import sys\n\nfrom tools.common import connect, load, store\n\n\ndef main():\n    client = connect(sys.argv[1])\n"
        "    rows = load(client, '{0}')\n    kept = [row for row in rows if row.active and row.owner]\n    for row in kept:\n"
        "        store(client, row.name, row.owner, '{0}')\n    print(len(kept), 'stored')\n    return len(kept)\n").format(name)
        for name in ("awards", "fields")}

    def test_the_note_names_the_command_for_the_whole_project(self):
        self.run_checks("--all", "--output", "report.txt")
        for report in (self.report("--all"), (self.root / "report.txt").read_text(encoding="utf-8")):
            notes = [line for line in report.splitlines() if "of less weight, to list it" in line]
            self.assertEqual([note.split("to list it: ")[1] for note in notes], [PASSED["RACCODE_COMMAND"] + " clones . --weak"], report)


class TestManyLikelyCopies(WholeCase):
    """Twenty-two pairs: a report on the whole project has the twenty strongest, one on a folder has every one."""
    files = {"shop/{}{}.py".format(name, number): (
        "from shop.base{0} import find{0}, open{0}\n\n\ndef {1}{0}(request, key):\n    item{0} = find{0}(key, active=True)\n"
        "    if item{0}.owner{0} != request.user.pk:\n        raise PermissionError('no{0}')\n    rows{0} = item{0}.lines{0}.filter(kind='{1}', hidden=False)\n"
        "    book{0} = open{0}(item{0}.folder, '{1}')\n    for row{0} in rows{0}:\n        book{0}.write{0}([row{0}.pk, row{0}.{1}, row{0}.day{0}])\n"
        "    book{0}.close{0}()\n    return book{0}.path{0}\n").format(number, name) for number in range(22) for name in ("awards", "fields")}

    def test_the_rest_is_counted_in_one_line(self):
        def likely(report):
            return report.count("DUPLICATE_FUNCTION/likely-copy"), [line.split("to see them: ")[1] for line in report.splitlines() if "2 more likely copies below the 20 strongest" in line]
        self.run_checks("--all", "--output", "report.txt")
        self.assertEqual(likely((self.root / "report.txt").read_text(encoding="utf-8")),
                         (20, [PASSED["RACCODE_COMMAND"] + " clones . --weak, or a review of one folder with --path"]))
        self.run_checks("--all", "--path", "shop", "--output", "report.txt")
        self.assertEqual(likely((self.root / "report.txt").read_text(encoding="utf-8")), (22, []))


class TestOutputFile(WholeCase):
    files = dict(FILES, **{"shop/api.py": FILES["shop/api.py"] + "".join(
        "\n\ndef load_курс_{0}(url):\n    return session.get(url)\n".format(number) for number in range(90))})

    def test_the_file_has_every_line_in_utf8(self):
        result = self.run_checks("--all", "--only", "HTTP_WITHOUT_TIMEOUT,UNUSED_NEW_CODE", "--output", "report.txt", folder="shop")
        text = (self.root / "shop/report.txt").read_bytes().decode("utf-8")
        self.assertEqual(91, text.count("[HTTP_WITHOUT_TIMEOUT]"))
        self.assertIn("load_курс_89", text)
        self.assertNotIn("more: fix the ones above", text)
        self.assertNotIn("\r", text)
        self.assertEqual([text.splitlines()[0], "The whole report: " + str(self.root / "shop/report.txt")], result.stdout.splitlines())

    def test_a_cut_report_names_the_option(self):
        self.assertIn("more: fix the ones above, then run again (every line: --output FILE).", self.report("--all"))

    def test_a_place_that_cannot_be_written_is_said_before_the_run(self):
        result = self.run_checks("--all", "--output", "no-such-folder/report.txt")
        self.assertEqual((2, ""), (result.returncode, result.stdout))
        self.assertIn("--output", result.stderr)
        self.assertEqual(2, self.run_checks("--file", "shop/api.py", "--output", "report.txt").returncode)

    def test_the_list_of_copies_goes_to_a_file_too(self):
        body = "(orders, rate):\n    total = 0\n    for order in orders:\n        if order.is_paid and not order.is_closed:\n" \
               "            total += order.amount * rate\n            order.note = 'counted again ' + str(total)\n            order.save()\n" \
               "        elif order.is_late:\n            total -= order.fine\n    return round(total, 2)\n"
        for name in ("sums", "totals"):
            (self.root / "shop" / (name + ".py")).write_text("def сумма_" + name + body, encoding="utf-8")
        result = subprocess.run([sys.executable, "-m", "raccode.clones", ".", "--no-cache", "--output", "copies.txt"],
                                cwd=self.root, env=dict(os.environ, PYTHONPATH=str(REPO / "src")),
                                capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual("The whole report: {}\n".format(self.root / "copies.txt"), result.stdout, result.stderr)
        self.assertIn("сумма_totals", (self.root / "copies.txt").read_bytes().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
