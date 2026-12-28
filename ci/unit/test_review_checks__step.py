"""The check after one edit (raccode: step.py, prepare.py, --file, --build-index) with a real git."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from load_modules import REVIEW_CHECKS, REPO, load

step = load("src/raccode/step.py")
prepare = load("src/raccode/prepare.py")
index = load("src/raccode/index.py")

TOTAL = '''def order_total(order, rate):
    total = 0
    for line in order.lines:
        price = line.price * line.quantity
        if line.discount:
            price -= price * line.discount / 100
        total += price
    if order.is_abroad:
        total += order.shipping * rate
    total += rate.fee
    return round(total, 2)
'''
COPY = TOTAL.replace("order_total", "basket_sum").replace("order", "basket").replace("total", "amount")
FOLDER = "мой проект"   # a path with a space and other letters, in every test


class ProjectCase(unittest.TestCase):
    """A project of two files in git, the branch task."""
    files = {"shop/prices.py": TOTAL, "shop/basket.py": "RATE = 3\n"}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.join(folder.name, FOLDER)
        os.makedirs(self.root)
        self.git("init", "-q", "-b", "main")
        for path, text in self.files.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.git("checkout", "-q", "-b", "task")

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *arguments], cwd=self.root, check=True,
                       capture_output=True)

    def write(self, path, text):
        os.makedirs(os.path.dirname(os.path.join(self.root, path)), exist_ok=True)
        with open(os.path.join(self.root, path), "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def command(self, *arguments):
        return [sys.executable, str(REPO / REVIEW_CHECKS), *arguments]

    def environment(self, **settings):
        return dict(os.environ, **{"REVIEW_ON_EDIT": "on", "RUFF_ON_EDIT": "off", "BASE_BRANCH": "main",
                                   "DUPLICATES_GATE": "report", **settings})

    def run_checks(self, *arguments, **settings):
        return subprocess.run(self.command(*arguments), cwd=self.root, capture_output=True, encoding="utf-8",
                              env=self.environment(**settings), check=False)

    def edit(self, path, text, *arguments, **settings):
        """(exit code, part -> its answer) after the file got this text."""
        self.write(path, text)
        result = self.run_checks("--file", os.path.join(self.root, path), "--json", *arguments, **settings)
        self.assertEqual(result.stderr, "")
        return result.returncode, {part["part"]: part for part in map(json.loads, result.stdout.splitlines())}

    def copy_notes(self, path, text, *arguments, **settings):
        code, parts = self.edit(path, text, *arguments, **settings)
        self.assertEqual(code, 0)
        return parts.get("copies", {}).get("notes", [])


class QueryInASerializerTests(ProjectCase):
    """The review tells a query in a serializer method with SERIALIZER_QUERY; its search is too dear for a step."""
    files = {"shop/models.py": "from django.db import models\n\n\nclass Article(models.Model):\n"
                               "    name = models.TextField()\n\n\nclass Line(models.Model):\n"
                               "    article = models.ForeignKey(Article, on_delete=models.CASCADE)\n",
             "shop/serializers.py": "from rest_framework import serializers\n"}
    text = """from rest_framework import serializers

from shop.models import Article, Line


class OrderSerializer(serializers.Serializer):
    names = serializers.SerializerMethodField()

    def get_names(self, order):
        names = []
        for line in Line.objects.all():
            names.append(Article.objects.get(pk=line.article_id).name)
        return names
"""

    def test_the_loop_is_told_although_the_review_names_the_serializer(self):
        _, parts = self.edit("shop/serializers.py", self.text)
        self.assertEqual([(note["rule"], note["line"]) for note in parts["rules"]["notes"]], [("QUERY_IN_LOOP/get-per-row-hint", 12)])

    def test_codes_of_a_step(self):
        with mock.patch.object(step, "read_check_mode", return_value=""):
            self.assertNotIn("SERIALIZER_QUERY", step.codes_of_a_step(True))
        with mock.patch.object(step, "read_check_mode", return_value=step.SETTING_BLOCK):
            self.assertIn("SERIALIZER_QUERY", step.codes_of_a_step(True))


# Equal statements in a row: with them a copy with a place that differs is a sure one, a short function without them is only
# a likely one (told by the review only)
SENT = """    order.history.add(order.owner, total=rate.total, reason=rate.reason, at=rate.now)
    order.mailer.send(order.owner.email, "order counted", number=order.number, url=order.url)
    order.archive.store(order.number, order.owner, folder=rate.folder, kind="order", at=rate.now)
    order.metrics.count("orders", 1, team=order.team, plan=order.owner.plan)
"""


def with_equal_statements(text):
    """The function with SENT in front of its return, under the names of its own parameters."""
    head, answer = text.rsplit("    return ", 1)
    return head + (SENT.replace("order.", "basket.") if "basket" in text else SENT) + "    return " + answer


class CopyAfterAnEditTests(ProjectCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_checks("--build-index").stdout, "")

    def test_the_note_names_the_place_and_what_to_do(self):
        notes = self.copy_notes("shop/basket.py", "RATE = 3\n\n\n" + COPY)
        self.assertEqual([(note["rule"], note["line"], note["text"]) for note in notes], [(
            "DUPLICATE_FUNCTION/function-copy", 4,
            "basket_sum is the same code as order_total in shop/prices.py:1. Call order_total instead of keeping a copy.")])

    def test_copy_is_a_note_with_the_gate_of_duplicates(self):
        code, parts = self.edit("shop/basket.py", COPY, DUPLICATES_GATE="block")
        self.assertEqual((code, parts["copies"].get("problem")), (0, None))
        self.assertEqual([note["rule"] for note in parts["copies"]["notes"]], ["DUPLICATE_FUNCTION/function-copy"])

    def test_text_for_a_reader_without_json(self):
        self.write("shop/basket.py", COPY)
        self.assertIn("Note, line 1: basket_sum is the same code as order_total",
                      self.run_checks("--file", "shop/basket.py").stdout)

    def test_only_the_functions_of_the_edit(self):
        text = COPY + "\n\ndef empty(basket):\n    return not basket.lines\n"
        self.assertEqual(self.copy_notes("shop/basket.py", text, "--lines", "14-16"), [])
        self.assertEqual(len(self.copy_notes("shop/basket.py", text, "--lines", "5-5")), 1)

    def test_copy_from_before_the_branch_is_silent(self):
        self.git("checkout", "-q", "main")
        self.write("shop/basket.py", COPY)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "old copy")
        self.git("checkout", "-q", "-B", "task")
        self.assertEqual(self.copy_notes("shop/basket.py", COPY.replace("return round(", "return  round(")), [])

    def test_moved_code_is_silent_when_the_old_place_is_gone(self):
        self.assertEqual(len(self.copy_notes("shop/totals.py", TOTAL)), 1)
        self.write("shop/prices.py", "")
        self.assertEqual(self.copy_notes("shop/totals.py", TOTAL), [])

    def test_key_stays_when_the_copy_moves_in_the_file(self):
        first, second = self.copy_notes("shop/basket.py", COPY), self.copy_notes("shop/basket.py", "RATE = 3\n\n\n" + COPY)
        self.assertEqual((first[0]["key"], first[0]["line"], second[0]["line"]), (second[0]["key"], 1, 4))

    def test_copy_that_differs_in_several_places_waits_for_the_review(self):
        one = COPY.replace("/ 100", "/ 1000")
        self.assertEqual(self.copy_notes("shop/basket.py", one), [])   # likely-copy: the review tells it
        self.write("shop/prices.py", with_equal_statements(TOTAL))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "longer")
        self.git("branch", "-f", "main")
        one = with_equal_statements(one)
        self.assertIn("1 place differs", self.copy_notes("shop/basket.py", one)[0]["text"])
        two = one.replace("basket.shipping", "basket.delivery")
        self.assertEqual(self.copy_notes("shop/basket.py", two), [])
        self.assertIn("2 places differ", self.run_checks("--only", "DUPLICATE_FUNCTION", DUPLICATES_GATE="report").stdout)

    def test_key_is_the_same_while_the_code_moves_to_a_shared_place(self):
        """The model was told of order_total and moves it: the new place is a copy of it for one edit, not a new note."""
        copy, shared = self.copy_notes("shop/basket.py", COPY), self.copy_notes("shop/sums.py", TOTAL)
        self.assertEqual(copy[0]["key"], shared[0]["key"])
        self.write("shop/prices.py", "from shop.sums import order_total\n")   # the old place is gone: the first copy is found
        self.assertEqual(self.copy_notes("shop/sums.py", TOTAL)[0]["key"], copy[0]["key_of_new"])

    def test_short_function(self):
        """The review calls it possible-copy; right after the edit it is told as a copy, without a doubt."""
        short = "def order_{0}(order, rate):\n    total = sum(line.price * line.quantity for line in order.lines)\n    if order.is_abroad:\n" \
                "        total += order.shipping * rate\n    return round(total, 2)\n"
        self.write("shop/prices.py", TOTAL + "\n\n" + short.format("sum"))
        notes = self.copy_notes("shop/basket.py", short.format("worth"))
        self.assertEqual([note["rule"] for note in notes], ["DUPLICATE_FUNCTION/function-copy"])
        self.assertNotIn("Decide", notes[0]["text"])
        self.assertIn("DUPLICATE_FUNCTION/possible-copy", self.run_checks("--only", "DUPLICATE_FUNCTION", DUPLICATES_GATE="report").stdout)

    def test_class_that_differs_waits_for_the_review(self):
        method = "    def {}(self, order, rate):\n" + "".join(
            "    " + line + "\n" for line in with_equal_statements(TOTAL).splitlines()[1:])
        prices = "class Prices:\n" + method.format("total") + "\n" + method.format("weight").replace("price", "weight")
        self.write("shop/prices.py", prices)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "classes")
        self.git("branch", "-f", "main")
        sums = prices.replace("Prices", "Sums")
        self.assertEqual([note["rule"] for note in self.copy_notes("shop/basket.py", sums)], ["DUPLICATE_CLASS/class-copy"])
        one = sums.replace("/ 100", "/ 1000", 1)
        self.assertEqual(self.copy_notes("shop/basket.py", one), [])   # possible-copy: the review tells it
        self.assertIn("1 place differs", self.run_checks("--only", "DUPLICATE_FUNCTION", DUPLICATES_GATE="report").stdout)
        self.assertEqual(self.copy_notes("shop/basket.py", one.replace("weight * line.discount", "weight * line.bonus")), [])
        self.assertIn("2 places differ", self.run_checks("--only", "DUPLICATE_FUNCTION", DUPLICATES_GATE="report").stdout)

    def test_tests_and_migrations_are_not_compared(self):
        self.assertEqual(self.copy_notes("shop/tests/test_basket.py", COPY), [])
        self.assertEqual(self.copy_notes("shop/migrations/0002_sums.py", COPY), [])

    def test_file_that_does_not_parse_at_the_moment(self):
        self.assertEqual(self.copy_notes("shop/basket.py", COPY + "\n\ndef half(:\n"), [])

    def test_file_with_windows_line_ends(self):
        self.assertEqual(len(self.copy_notes("shop/basket.py", COPY.replace("\n", "\r\n"), "--lines", "1-11")), 1)

    def test_rule_out_of_the_list_is_not_told(self):
        with mock.patch.dict(os.environ, DUPLICATES_GATE="report"), mock.patch.object(step, "STEP_RULES", ("DEAD_CHECK/never",)):
            finding = step.FindingList()
            finding.add("CHECK", "a.py", 1, "DUPLICATE_CLASS", "m", "f", sub_rule="class-copy")
            finding.add("CHECK", "a.py", 2, "DEAD_CHECK", "m", "f", sub_rule="never")
            with mock.patch.object(step, "read_enabled_codes", return_value=set()):
                blocking, told = step.split_findings(finding, "", [])
        self.assertEqual((blocking, [item[3] for item in told]), ([], ["DEAD_CHECK"]))


class OtherRulesAfterAnEditTests(ProjectCase):
    def test_condition_that_never_holds_is_a_note(self):
        text = "def price(line):\n    if line.kind == 'a':\n        return 2\n    if line.kind == 'a':\n        line.size = 3\n    return line.size\n"
        code, parts = self.edit("shop/basket.py", text)
        self.assertEqual((code, [note["rule"] for note in parts["rules"]["notes"]]), (0, ["DEAD_CHECK/never"]))

    def test_new_function_nobody_calls_is_not_told(self):
        code, parts = self.edit("shop/basket.py", "def lines_of(basket):\n    return list(basket.lines)\n")
        self.assertEqual((code, parts["rules"]), (0, {"part": "rules", **({"unchecked": step.NO_INDEX}
                                                                          if "unchecked" in parts["rules"] else {})}))

    def test_crash_of_a_check_is_no_note(self):
        """The person hears it; the other checks still answer."""
        findings = step.FindingList()
        findings.add("CHECK", "a.py", 1, "CHECKS_SKIPPED", "the check x did not finish on this file: it crashed.", "read it")
        self.assertEqual(step.crashed_checks(findings), ["the check x did not finish on this file: it crashed."])
        with mock.patch.object(step, "read_enabled_codes", return_value=set()):
            self.assertEqual(step.split_findings(findings, "", []), ([], []))

    def test_blocking_finding_stays_a_problem(self):
        code, parts = self.edit("shop/basket.py", "import requests\n\n\ndef page(url):\n    session = requests.Session()\n    return session.get(url)\n")
        self.assertEqual(code, 3)
        self.assertIn("HTTP_WITHOUT_TIMEOUT", parts["rules"]["problem"])

    def test_review_on_edit_off_says_nothing(self):
        self.assertEqual(self.edit("shop/basket.py", COPY, REVIEW_ON_EDIT="off"), (0, {}))


class WithoutAnIndexTests(ProjectCase):
    """The project was not read yet: nobody waits for it."""
    files = {"shop/part{}.py".format(number): "def part_{0}(row):\n    return row.size + {0}\n".format(number) for number in range(30)}
    files = {**files, "shop/prices.py": TOTAL}

    def test_copies_are_searched_in_the_file_only_and_it_is_said(self):
        code, parts = self.edit("shop/basket.py", COPY)
        self.assertEqual((code, parts["copies"]), (0, {"part": "copies", "unchecked": step.NO_INDEX}))
        self.assertEqual(parts["rules"]["unchecked"], step.NO_INDEX)
        notes = self.copy_notes("shop/basket.py", TOTAL + "\n\n" + COPY, "--lines", "14-24")
        self.assertEqual([note["text"].split(".")[0] for note in notes],
                         ["basket_sum is the same code as order_total in shop/basket"])

    def test_build_that_was_killed_goes_on(self):
        path = os.path.join(self.root, ".git", "raccode-index.json")
        with mock.patch.dict(os.environ, self.environment()), mock.patch.object(index, "read_text", side_effect=slow_read):
            folder = os.getcwd()
            os.chdir(self.root)
            try:
                with self.assertRaises(KeyboardInterrupt):   # the process ends in the middle of the files
                    index.load_index_entries(sorted(self.files), save_seconds=0)
            finally:
                os.chdir(folder)
        with open(path, encoding="utf-8") as cache:
            self.assertEqual(len(json.load(cache)["files"]), 10)
        self.assertEqual(self.run_checks("--build-index").returncode, 0)
        self.assertEqual(len(self.copy_notes("shop/basket.py", COPY)), 1)

    def test_killed_process_frees_the_lock(self):
        holder = subprocess.Popen([sys.executable, "-c", "import sys, time\nfrom raccode import prepare\n"
                                   "kept = prepare.take_lock(sys.argv[1])\nprint(kept is not None, flush=True)\ntime.sleep(60)",
                                   self.lock_path()], stdout=subprocess.PIPE, text=True)
        self.assertEqual(holder.stdout.readline(), "True\n")
        self.assertIsNone(prepare.take_lock(self.lock_path()))
        self.assertEqual(self.run_checks("--build-index").returncode, 0)   # the second one leaves at once
        self.assertFalse(os.path.exists(os.path.join(self.root, ".git", "raccode-index.json")))
        holder.send_signal(getattr(signal, "SIGKILL", signal.SIGTERM))
        holder.wait()
        holder.stdout.close()
        self.run_checks("--build-index")
        self.assertTrue(os.path.exists(os.path.join(self.root, ".git", "raccode-index.json")))

    def lock_path(self):
        return os.path.join(self.root, ".git", prepare.LOCK_NAME)

    def test_files_of_a_killed_build_are_removed_when_they_are_old(self):
        git_folder = os.path.join(self.root, ".git")
        for name, age in (("raccode-index.json.1.tmp", 2 * prepare.FORGOTTEN_SECONDS), ("raccode-index.json.2.tmp", 0),
                          ("other.tmp", 2 * prepare.FORGOTTEN_SECONDS)):
            with open(os.path.join(git_folder, name), "w"):
                pass
            os.utime(os.path.join(git_folder, name), (time.time() - age,) * 2)
        prepare.remove_forgotten(git_folder)
        self.assertEqual({name for name in os.listdir(git_folder) if name.endswith(".tmp")}, {"other.tmp", "raccode-index.json.2.tmp"})

    def test_repository_without_a_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            self.root = folder
            self.git("init", "-q", "-b", "main")
            self.write("shop/prices.py", TOTAL)
            self.assertEqual(len(self.copy_notes("shop/basket.py", COPY)), 1)

    def test_cache_that_is_no_index_is_made_anew(self):
        path = os.path.join(self.root, ".git", "raccode-index.json")
        for text in ("null", "[]", "{", ""):
            with open(path, "w", encoding="utf-8") as cache:
                cache.write(text)
            self.assertEqual(self.run_checks("--build-index").returncode, 0)
            with open(path, encoding="utf-8") as cache:
                self.assertEqual(len(json.load(cache)["files"]), len(self.files), text)

    def test_no_git_repository(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "a.py"), "w", encoding="utf-8") as handle:
                handle.write(COPY)
            for arguments in (["--file", os.path.join(folder, "a.py"), "--json"], ["--build-index"]):
                result = subprocess.run(self.command(*arguments), cwd=folder, capture_output=True, text=True, check=False,
                                        env=self.environment(GIT_CEILING_DIRECTORIES=os.path.dirname(folder)))
                self.assertEqual((result.returncode, result.stderr), (0, ""))


def slow_read(path, read=[0]):   # noqa: B006 the count of the calls
    read[0] += 1
    if read[0] > 10:
        raise KeyboardInterrupt
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class LinesOfTheEditTests(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(step.parse_lines("3-5,9-9"), {3, 4, 5, 9})
        self.assertIsNone(step.parse_lines(None))

    def test_lines_move_with_the_formatter(self):
        before = ["import os", "x=1", "def a(b,", "  c):", "    return b", "y = 2"]
        after = ["import os", "", "x = 1", "", "def a(b, c):", "    return b", "", "y = 2"]
        self.assertEqual(step.moved_lines({5}, before, after), {6})
        self.assertIn(5, step.moved_lines({3, 4}, before, after))
        self.assertNotIn(8, step.moved_lines({3, 4}, before, after))
        self.assertIsNone(step.moved_lines(None, before, after))
        self.assertEqual(step.moved_lines({2}, before, before), {2})


if __name__ == "__main__":
    unittest.main()
