"""A part of test_review_checks__workers.py: the report is the same with workers and without them."""
import concurrent.futures
import contextlib
import io
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_review_checks__workers import EMPTY_TREE
from raccode import cli, run
from raccode.model import index as model_index


MODELS = ("from django.db import models\n\n\nclass Order(models.Model):\n    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n"
          "    total = models.IntegerField(default=0)\n")
SERVICE = """import logging
import urllib.request

from shop.models import Order

logger = logging.getLogger(__name__)
API_KEY = 'sk_live_51HqJ8sKx9TfLmQ2wZ'


def owners_{n}(orders):
    return urllib.request.urlopen(orders.address).read()


def close_{n}(order, reason):
    try:
        order.close(reason)
    except Exception:
        pass
    total = order.total * 100
    logger.info("closed %s", order.pk)
    order.total = total
    order.reason = reason
    order.closed = True
    order.save()
    return total
"""


class SameReport(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "shop").mkdir()
        (self.root / "shop/__init__.py").write_text("", encoding="utf-8")
        (self.root / "shop/models.py").write_text(MODELS, encoding="utf-8")
        for number in range(6):
            (self.root / f"shop/service_{number}.py").write_text(SERVICE.replace("{n}", str(number)), encoding="utf-8")
        for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-qm", "a"]):
            subprocess.run(["git", *command], cwd=self.root, check=True, capture_output=True)
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.root)
        self.addCleanup(run.needed_codes.clear)   # --only holds for the whole process

    def report(self, fewest_files, can_fork=True, arguments=(), alone=0):
        """(the report, how many files the workers checked, the codes they found)"""
        text, parts = io.StringIO(), []
        merge = run.merge_file_results
        with mock.patch.object(run, "PARALLEL_MIN_FILES", fewest_files), mock.patch.object(run, "can_fork", lambda: can_fork), \
                mock.patch.object(run, "is_worth_workers", lambda seconds, files_left, is_forked: files_left >= fewest_files and len(seconds) >= alone), \
                mock.patch.object(run, "SECONDS_ALONE", 0), \
                mock.patch.object(run, "parallel_worker_count", lambda is_forked, taken=0, own_work=0, still_to_come=None: 2), \
                mock.patch.object(run, "merge_file_results", lambda results, *rest: parts.extend(results) or merge(results, *rest)), \
                contextlib.redirect_stdout(text):
            cli.main(["--base", EMPTY_TREE, "--all-lines", "--no-django", *arguments])
        return text.getvalue(), len(parts), {finding[3] for part in parts for finding, _sub_rule in part[2]}

    def test_same_report(self):
        for arguments in ((), ("--only", "HTTP_WITHOUT_TIMEOUT")):
            with self.subTest(arguments=arguments):
                one, checked, _codes = self.report(10 ** 6, arguments=arguments)
                self.assertEqual(0, checked)
                self.assertIn("[HTTP_WITHOUT_TIMEOUT]", one)
                for can_fork in (False, True) if run.sys.platform.startswith("linux") else (False,):
                    several, checked, codes = self.report(2, can_fork=can_fork, arguments=arguments)
                    self.assertEqual((one, 7), (several, checked))
                    self.assertEqual({}, run.parallel_review)
                    self.assertEqual(not arguments, "SECRET_LITERAL" in codes)   # a worker runs only the asked checks

    @unittest.skipUnless(run.sys.platform.startswith("linux"), "fork")
    def test_giant_project(self):
        """A very large project: the workers take the files in rounds, the report is the same; when the time is up, the report comes and names what is not checked."""
        one, _checked, _codes = self.report(10 ** 6)
        with mock.patch.object(model_index, "BIG_PROJECT_BYTES", 10):
            self.assertEqual((one, 7), self.report(2, alone=1)[:2])   # not one file in this process
            for places in (0, 1, 3):   # the searches here, one after another, side by side
                said = io.StringIO()
                with self.subTest(places), mock.patch.object(run, "PART_OF_GIANT", 2), mock.patch.object(run, "whole_check_places", return_value=places), \
                        contextlib.redirect_stderr(said):
                    self.assertEqual((one, 7), self.report(2, alone=1)[:2])
                    self.assertNotIn("failed", said.getvalue())
            with mock.patch.object(run, "RUN_SECONDS", -60), mock.patch.object(run, "SECONDS_AFTER", 61), \
                    mock.patch.object(run, "search_whole_project", lambda *_rest: run.time.sleep(60)):
                late, checked, _codes = self.report(2, alone=1)
        self.assertEqual(0, checked)
        self.assertIn("NOT CHECKED: 7 files", late)   # the time is over before the first of them
        self.assertIn(": shop (7). Check them with --path FOLDER", late)
        self.assertIn("NOT FINISHED in 0 minutes, nothing of it is in the report: the search for definitions nobody uses, copies of functions and classes", late)

    def test_a_search_that_fails_where_nothing_forks(self):
        """One of the checks failed, the next one has not begun: both run here, the run does not fail."""
        failed = concurrent.futures.Future()
        failed.set_exception(ValueError("odd code"))
        with mock.patch.object(run, "can_fork", return_value=False), contextlib.redirect_stderr(io.StringIO()) as said:
            workers = run.Workers(["copies", "constants"], [], {}, "", None, False)
            workers.waiting, workers.searches = ["constants"], {"copies": failed}
            self.assertEqual([None, None], [workers.found(name) for name in ("copies", "constants")])
        self.assertIn("odd code", said.getvalue())

    def test_workers_take_over_the_files_that_are_left(self):
        one, _checked, _codes = self.report(10 ** 6)
        for can_fork in (False, True) if run.sys.platform.startswith("linux") else (False,):
            several, checked, _codes = self.report(2, can_fork=can_fork, alone=3)
            self.assertEqual((one, 4), (several, checked))

    def test_checks_of_the_whole_project_side_by_side(self):
        """Copies, constants and unneeded code in processes of their own give the same report in the same order; if a process fails, the check runs here."""
        (self.root / "shop/states.py").write_text("PAID = 'fully_paid_by_card'\n\n\ndef pay(order):\n    if order.state == PAID:\n        order.save()\n", encoding="utf-8")
        (self.root / "shop/late.py").write_text("from shop.states import PAID\n\n\ndef later(order):\n    if order.state == 'fully_paid_by_card':\n        return PAID\n    return None\n", encoding="utf-8")
        ways = [(3, False, True)] + [(3, True, True), (2, True, True), (3, True, False)] * run.sys.platform.startswith("linux")
        for setting in ("", "on"):
            with mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": setting}):
                one, found = self.side_by_side(0)
                self.assertEqual(["copies", "constants", "leftovers"], [name for name, is_found in found if not is_found])
                self.assertIn("[DUPLICATE_FUNCTION]", one)
                self.assertIn("[USE_EXISTING_CONSTANT]", one)
                for places, can_fork, is_alive in ways:
                    with self.subTest(setting=setting, places=places, can_fork=can_fork, is_alive=is_alive):
                        several, found = self.side_by_side(places, can_fork, is_alive)
                        self.assertEqual(one, several)
                        self.assertEqual([("copies", is_alive), ("constants", is_alive), ("leftovers", is_alive)], found)
                        self.assertEqual({}, run.parallel_review)

    @unittest.skipUnless(run.sys.platform.startswith("linux"), "fork")
    def test_the_searches_leave_no_thread(self):
        """The workers for files are created after the searches over the whole project and get what the process knows by then: otherwise each of them learns it again."""
        lines = {"shop/models.py": {1}}
        workers = run.Workers(["leftovers"], ["shop/models.py"], lines, EMPTY_TREE, run.read_repository_index(lines, EMPTY_TREE), False)
        self.addCleanup(workers.close)
        with mock.patch.object(run, "whole_check_places", lambda size: 1):
            workers.start()
        self.assertEqual(["leftovers"], list(workers.searches))
        self.assertTrue(run.can_fork())
        self.assertEqual(([], []), workers.found("leftovers"))  # findings, notes

    def side_by_side(self, places, can_fork=True, is_alive=True):
        """(the report, [(check of the whole project, was it found by a worker)])"""
        asked, found = [], run.Workers.found

        def noted(workers, name):
            result = found(workers, name)
            asked.append((name, result is not None))
            return result
        with mock.patch.object(run.Workers, "found", noted), mock.patch.object(run, "whole_check_places", lambda size: places), \
                mock.patch.object(run, "FILES_WITHOUT_FORK", 0), contextlib.redirect_stderr(io.StringIO()), \
                (contextlib.nullcontext() if is_alive else mock.patch.object(run, "search_whole_project", os._exit)):
            return self.report(2, can_fork)[0], asked

    def test_code_off_by_default_is_not_looked_for(self):
        """A check whose codes are all off does not run in the processes either; REVIEW_ALL_CODES brings it back."""
        (self.root / "shop/checks.py").write_text("def check_port(port):\n    return int(port)\n", encoding="utf-8")
        ways = [(10 ** 6, True), (2, False)] + [(2, True)] * run.sys.platform.startswith("linux")
        for setting in ("", "on"):
            with self.subTest(setting=setting), mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": setting}):
                reports = [self.report(fewest_files, can_fork) for fewest_files, can_fork in ways]
                self.assertEqual(1, len({text for text, _checked, _codes in reports}))
                self.assertEqual(bool(setting), "[VALIDATOR_CHECKS_NOTHING]" in reports[0][0])
                self.assertEqual(not setting, bool(re.search("not looked for: .*VALIDATOR_CHECKS_NOTHING", reports[0][0])))
                self.assertEqual({bool(setting)}, {"VALIDATOR_CHECKS_NOTHING" in codes for _text, _checked, codes in reports[1:]})


if __name__ == "__main__":
    unittest.main()
