"""Which test ran which branch of the code: one run of the tests under pytest-cov with a context for each test, read from its data file."""
import collections
import os
import sqlite3
import tempfile
import time
from pathlib import Path

from raccode.test_runs.process import FAILED, SKIPPED, is_code_of_project, path_in, run_pytest
from raccode.test_runs.project import NotMeasured

PHASES = ("|setup", "|run", "|teardown")   # what pytest-cov writes behind the name of a test
SLOT = "cov"


class Measured:
    """What the runs under coverage saw; a second run (add) brings more tests.

    lines      {file: lines that ran, also at import}
    ran        {test: branches of the code it ran, fixtures included}; a branch is a number of `places`
    tests_at   {(file, line): tests that ran it}
    row_ran    {test: {row: branches}}"""

    def __init__(self):
        self.lines, self.ran, self.tests_at, self.row_ran = {}, {}, {}, {}
        self.places, self._numbers = [], {}
        self.items, self.signs, self.states = {}, {}, {}
        self.failing, self.passed, self.reasons, self.skipped, self.not_loaded, self.network = set(), set(), {}, set(), {}, {}
        self.python_starters = set()
        self.seconds_of, self.startup, self.order = collections.Counter(), 0, {}
        self.files_run, self.is_stopped = [], False
        self.has_memory_limit, self.is_django = None, False
        self.atoms, self.fixtures, self.appended, self.libraries, self.deselected = {}, {}, set(), set(), set()

    def _number(self, place):
        if place not in self._numbers:
            self._numbers[place] = len(self.places)
            self.places.append(place)
        return self._numbers[place]

    def add_outcome(self, outcome):
        for node, item in outcome.items.items():
            self.order.setdefault(item.test, len(self.order))
            state = outcome.states.get(node)
            if state == FAILED:
                self.failing.add(item.test)
                self.reasons.setdefault(item.test, outcome.reasons.get(node, ""))
            elif state is None:
                self.is_stopped = True
            elif state == SKIPPED:
                self.skipped.add(item.test)
            else:
                self.passed.add(item.test)
            self.fixtures.setdefault(item.test, item.fixtures)
            if item.row:
                self.atoms.setdefault(item.test, {})[item.row] = item.atoms
                self.signs.setdefault(item.test, {})[item.row] = item.signs
            self.seconds_of[item.test] += outcome.seconds_of.get(node, 0)
        self.not_loaded.update(outcome.not_loaded)
        self.network.update(outcome.network)
        self.startup = max(self.startup, outcome.startup)
        self.python_starters |= {outcome.items[node].test for node in outcome.python_starters if node in outcome.items}
        self.is_stopped = self.is_stopped or outcome.is_stopped
        self.appended |= outcome.appended
        self.libraries |= outcome.libraries
        self.deselected |= outcome.deselected
        self.is_django = self.is_django or outcome.is_django
        self.has_memory_limit = outcome.has_memory_limit

    def add_data(self, path, items, root):
        """The table of branches of coverage 5 and newer; a line stands in it as the end of a branch, a negative number is the way in or out."""
        connection = sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)
        try:
            files = {number: path_in(root, name) for number, name in connection.execute("SELECT id, path FROM file")}
            files = {number: name for number, name in files.items() if is_code_of_project(name)}
            contexts = {number: self._test_of(name, items) for number, name in connection.execute("SELECT id, context FROM context")}
            for file_number, context_number, start, end in connection.execute("SELECT file_id, context_id, fromno, tono FROM arc"):
                file = files.get(file_number)
                if file is None:
                    continue
                lines = [line for line in (start, end) if line > 0]
                self.lines.setdefault(file, set()).update(lines)
                item = contexts.get(context_number)
                if item is None:
                    continue
                number = self._number((file, start, end))
                self.ran.setdefault(item.test, set()).add(number)
                for line in lines:
                    self.tests_at.setdefault((file, line), set()).add(item.test)
                if item.row:
                    self.row_ran.setdefault(item.test, {}).setdefault(item.row, set()).add(number)
        finally:
            connection.close()

    @staticmethod
    def _test_of(context, items):
        for phase in PHASES:
            if context.endswith(phase):
                return items.get(context[:-len(phase)])
        return None

    def tests_of(self, file, first, last):
        """The tests that ran one of these lines."""
        return set().union(*(self.tests_at.get((file, line), ()) for line in range(first, last + 1)))

    def has_run(self, file, first, last):
        return not self.lines.get(file, set()).isdisjoint(range(first, last + 1))

    def lines_of(self, test):
        """{(file, line)} the test ran."""
        return {(self.places[number][0], line) for number in self.ran.get(test, ()) for line in self.places[number][1:] if line > 0}


def configuration(project):
    """Of this package, not of the project: a project leaves files out of its figure, here the question is which test runs them."""
    concurrency = "concurrency =\n    thread\n    greenlet\n" if project.has["greenlet"] else ""   # else the lines after a switch are lost
    return "[run]\nbranch = true\n" + concurrency


def without_bad_conftest(project, folder, outcome, test_files):
    """({test file: why} of the folder whose conftest does not load, the other files): pytest runs nothing at all because of it."""
    if outcome.states:   # tests ran
        return {}, test_files
    path, why = outcome.bad_conftest or conftest_named_last(project, folder, outcome, test_files)
    if not path:
        return {}, test_files
    lost = [file for file in test_files if file.startswith(os.path.dirname(path) + "/")]
    return dict.fromkeys(lost, "its {} does not load: {}".format(path, " ".join(why.split()))), [file for file in test_files if file not in lost]


def conftest_named_last(project, folder, outcome, test_files):
    """(path, the last line) of the conftest.py a traceback ends in, when pytest stopped later than at loading it: a hook that fails or that it does not know."""
    if outcome.exit in (None, 0, 5):   # the time was over, or no test was found
        return "", ""
    above, output = set(), outcome.output.replace(os.sep, "/")
    for file in test_files:
        while "/" in file:
            file = file.rpartition("/")[0]
            above.add(file + "/conftest.py")
    ends = []
    for path in above:
        if os.path.isfile(os.path.join(project.root, path)):
            for name in (os.path.join(project.root, path).replace(os.sep, "/"), os.path.relpath(path, folder or ".").replace(os.sep, "/")):
                start = output.rfind(name)
                if start >= 0:
                    ends.append((start + len(name), len(name), path))
    return (max(ends)[2], outcome.last_lines(1)) if ends else ("", "")


def folders_of_code(folder, code):
    """The folder pytest runs in, and those of the code that stands beside it: tests/manage.py checks a package next to tests/."""
    beside = {path.partition("/")[0] if "/" in path else "" for path in code if folder and not path.startswith(folder + "/")}
    return [""] if "" in beside else sorted({folder} | beside)


def measure(project, measured, folder, test_files, seconds, memory, code=()):
    """Runs the test files and adds what they did. Raises NotMeasured when nothing came of it."""
    with tempfile.TemporaryDirectory(prefix="review-coverage-", ignore_cleanup_errors=True) as place:
        settings, data = Path(place, "coveragerc"), Path(place, "data")
        settings.write_text(configuration(project), encoding="utf-8")
        sources = ["--cov=" + os.path.join(project.root, name) for name in folders_of_code(folder, code)]
        arguments = ["--continue-on-collection-errors", *sources, "--cov-config=" + str(settings), "--cov-context=test", "--cov-branch",
                     "--cov-report=", "--cov-fail-under=0", *(["--create-db"] if project.has["pytest_django"] else []),
                     *(os.path.join(project.root, path) for path in test_files)]
        environment = {"COVERAGE_FILE": str(data),
                       # the newer way of Python 3.12+ tells a line once, for the first test that runs it
                       "COVERAGE_CORE": "ctrace" if project.has["tracer"] else "pytrace"}
        start = time.monotonic()
        outcome = run_pytest(project, folder, arguments, seconds, SLOT, memory=memory, environment=environment, rows=True)
        lost, rest = without_bad_conftest(project, folder, outcome, test_files)
        if lost and rest:
            measured.not_loaded.update(lost)
            return measure(project, measured, folder, rest, max(1.0, seconds - (time.monotonic() - start)), memory, code)
        measured.files_run += test_files
        measured.add_outcome(outcome)
        if outcome.real_database:
            raise NotMeasured("the tests work with the database {} of the project, not with a test one: ended before the first query. Let the tests make "
                              "test databases (no django_db_setup of your own that leaves them out)".format(outcome.real_database))
        if outcome.too_much:
            raise NotMeasured(outcome.too_much)
        if outcome.is_lost:
            raise NotMeasured("a test changed or removed the file in which this command keeps what the tests did")
        if outcome.exit is None:
            raise NotMeasured("one test did not end in time, so the coverage of the others was not saved (running last: {})".format(
                last_started(outcome) or "nothing yet"))
        if not outcome.items:
            why = (next(iter(outcome.not_loaded.values()), "") or ": ".join(outcome.bad_conftest)).strip().splitlines()[-1:] or [outcome.last_lines() or "it ended with code {} and said nothing".format(outcome.exit)]
            raise NotMeasured("pytest found no test in {} test files: {}".format(len(test_files), why[0]))
        if not data.exists():
            raise NotMeasured("pytest-cov wrote no data (exit code {}): {}".format(outcome.exit, outcome.last_lines()))
        if set(outcome.states.values()) <= {SKIPPED}:
            raise NotMeasured("every test of {} test files was skipped".format(len(test_files)))
        try:
            measured.add_data(data, outcome.items, project.root)
        except sqlite3.Error as error:
            raise NotMeasured("the data of coverage cannot be read: {}".format(error)) from error
    return outcome


def last_started(outcome):
    return next(reversed([node for node in outcome.items if node not in outcome.states][:1]), "") if outcome.items else ""
