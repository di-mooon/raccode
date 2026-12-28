"""The tests against the faults: several processes of pytest at once, each with one changed module."""
import collections
import concurrent.futures
import os
import threading
import time

from raccode.run import free_and_own_memory
from raccode.test_runs import kernel
from raccode.test_runs.inside import DJANGO_DRIVERS
from raccode.test_runs.process import FAILED, LEAST_MEMORY, MOST_MEMORY, PASSED, run_pytest

CAUGHT, MISSED, UNKNOWN = "caught", "missed", "unknown"
MOST_WORKERS = 4
BYTES_FOR_A_WORKER = 700 << 20   # a run of pytest over a Django project takes about half of it
HANG_FACTOR, HANG_SECONDS = 5, 20   # so many times longer than without the fault, and never less than so many seconds more
LEAST_SECONDS = 5   # nothing is started for less
SHARED_SERVER = "REVIEW_TESTS_SHARED_SERVER"   # a person sets it: a fault may run beside other databases of the server
IN_MEMORY = "MSYS_NO_PATHCONV=1 docker run -d --rm --name tests-db -p 127.0.0.1:55432:{} -e {}=tests --tmpfs /var/lib/{} {}"
THROW_AWAY = {"postgresql": (IN_MEMORY.format(5432, "POSTGRES_PASSWORD", "postgresql/data", "postgres:16-alpine"), "postgres"),
              "mysql": (IN_MEMORY.format(3306, "MYSQL_ROOT_PASSWORD", "mysql", "mysql:8"), "root")}


class Trial:
    """tests: those that meet the fault. all_answers: every one of them is asked, else the first that fails ends the run.
    verdict: CAUGHT, MISSED or UNKNOWN with a reason. failed, passed: {(test, row)}; CAUGHT without a failed test: none of them came to an end"""

    def __init__(self, mutant, tests, all_answers=False, is_open=lambda: True):
        self.mutant, self.tests, self.all_answers, self.is_open = mutant, tests, all_answers, is_open
        self.verdict, self.reason, self.failed, self.passed = None, "", set(), set()


class Bench:
    def __init__(self, project, folder, measured, deadline):
        self.project, self.folder, self.measured, self.deadline = project, folder, measured, deadline
        self.shaky, self.why_alone, self.why_not = set(), "", ""
        self.unheld, self.no_limit = "", ""   # the unknown libraries, "" when there are none; why the kernel does not hold them
        self.pretended = {}   # {test: a call that did nothing under the limit}: what a fault does to it nobody would see
        self.servers = None   # [[vendor, what tells it from others]] whose databases a run without a fault has seen; None: not yet
        self.said = set()   # about the server of the test databases
        self.refused = {}   # {test: what the guard refused without any fault, and it failed}
        self.known_sql = None   # signs of SQL the server puts together itself, in runs without a fault; None: before them
        self.usual_refusals = set()   # {(what, test)}: a test may pass all the same, code often tries and goes on: with a fault it means nothing either
        self.usual_of = {}   # {tests: the same when these run alone}: another of them comes first then and makes the fixture they share
        drivers = measured.libraries.intersection(DJANGO_DRIVERS) if measured.is_django else set()
        if "lxml" in measured.libraries and not project.names_lxml:
            drivers = drivers | {"lxml"}
        self.may = None if project.settings.is_disposable else {"appended": measured.appended, "may_load": drivers}
        self.workers = self._workers()
        self.has_database = set()   # slots whose test database is made and in order

    def _workers(self):
        memory = free_and_own_memory()
        by_memory = 2 if memory is None else memory[0] // BYTES_FOR_A_WORKER
        most = self.project.settings.workers or min(MOST_WORKERS, (os.cpu_count() or 2) // 2)
        unknown = self.measured.libraries - self.may["may_load"] if self.may is not None else set()
        if unknown:
            self.unheld = ", ".join(sorted(unknown))
            why = kernel.why_not_offered(self.measured.libraries)
            if why:
                self.why_not = self.without_limit(why)
            else:
                self.may["is_limited"] = True
        if self.may is None:
            self.why_alone = "tests-disposable is on, and only Django gives each run a database of its own" if not self.measured.is_django else ""
            return 1 if self.why_alone else max(1, min(most, by_memory))
        return max(1, min(most, by_memory))

    def without_limit(self, why):
        self.no_limit = why
        return "the tests load {}: compiled code can change files and databases past the guard of this command{}. The kernel does not hold it here: {}. Tests " \
               "that run in a copy or on a stand where nothing can be lost: tests-disposable = true".format(
                   self.unheld, " (lxml is let through only when no file of the project names it, {} does)".format(self.project.names_lxml)
                   if "lxml" in self.unheld.split(", ") else "", why)

    def memory_of_a_run(self):
        return memory_limit(self.project, self.workers)

    def seconds_of(self, tests):
        return self.measured.startup + sum(self.measured.seconds_of[test] for test in tests)

    def run(self, tests, slot, mutant=None, stop_at_first=False, seconds=None):
        """An Outcome of these tests, in the order in which the whole run had them."""
        ordered = sorted(tests, key=lambda test: self.measured.order.get(test, 0))
        arguments = [*(["--no-cov"] if self.project.has["pytest_cov"] else []), *(["-x"] if stop_at_first else [])]
        had_database = slot in self.has_database
        if self.project.has["pytest_django"]:
            arguments += ["--reuse-db"] + ([] if had_database else ["--create-db"])
            self.has_database.discard(slot)
        arguments += [os.path.join(self.project.root, *test.partition("::")[0].split("/")) + "::" + test.partition("::")[2] for test in ordered]
        outcome = run_pytest(self.project, self.folder, arguments, seconds, slot, (mutant.file, mutant.text) if mutant is not None else None,
                             self.memory_of_a_run(), may=self.may and dict(self.may, **self._seen_before(mutant)))
        if outcome.exit in (0, 1) and (had_database or outcome.has_made):   # a run that was ended may have left rows
            self.has_database.add(slot)
        return outcome

    def _seen_before(self, mutant):
        """None lets a run see other servers and SQL and tell them. With a fault that is never so: what nobody has seen is refused."""
        seen = {"servers": self.servers, "known_sql": self.known_sql}
        return seen if mutant is None else {name: [] if value is None else value for name, value in seen.items()}

    def judges(self, tests):
        """Those that pass each time."""
        return (tests & self.measured.passed) - self.shaky - self.measured.failing

    # ---- the same runs without a fault ----
    def rehearse(self, tests):
        """The unchanged code, as many runs beside each other as later. A test that fails here fails without a fault: it is no judge, and what makes
        it fail may be the run beside it (a file, a port, a cache), so then the faults go one by one. "" or why nothing can be tried: then nothing
        counts as seen, for faults that wait since an earlier call."""
        why = self.why_not or self._rehearse(tests)
        if why:
            self.servers = self.known_sql = None
        return why

    def _rehearse(self, tests):
        tests, self.servers, known_sql, self.known_sql = self.judges(tests), None, self.known_sql or [], None
        if not tests:   # pytest without a name of a test would run all of them
            return "every test that runs it fails, or is skipped, without a fault too"
        left = self.deadline - time.monotonic()
        if left < self.seconds_of(tests) + LEAST_SECONDS:
            return "no time left to run {} tests without a fault first".format(len(tests))
        with concurrent.futures.ThreadPoolExecutor(self.workers) as pool:
            outcomes = list(pool.map(lambda slot: self.run(tests, str(slot), seconds=left), range(self.workers)))
        for outcome in outcomes:
            self.said |= outcome.said
            if outcome.no_limit:
                self.why_not = self.without_limit(outcome.no_limit)
                return self.why_not
            if outcome.has_no_guard:
                return "Python 3.7 cannot keep a fault away from the files of the project: Python 3.8 or newer is needed"
            if outcome.too_much:
                return outcome.too_much
            if outcome.is_lost:
                return "a test hinders the guard from telling what it saw"
            if outcome.exit is None or outcome.is_stopped:
                return "the tests of the changed code did not end in {:.0f} s without a fault".format(left)
            if outcome.exit not in (0, 1) or not outcome.states:
                return "the tests do not run again on their own (exit code {}): {}".format(outcome.exit, outcome.last_lines())
            for what, refused in outcome.refused.items():
                self.usual_refusals |= pairs(outcome, what)
                self.refused.update({outcome.items[node].test: what for node in refused if outcome.states.get(node) == FAILED and node in outcome.items})
            if not outcome.tests(PASSED):
                what = next(iter(outcome.refused), "")
                return "without a fault every test fails in a run that may not change files or start programs{} (tests-disposable = true lets it)".format(
                    ": " + what if what else "")
            self.shaky |= outcome.tests(FAILED) | (tests - outcome.tests(PASSED))
            self.pretended.update({outcome.items[node].test: what for node, what in outcome.pretended.items() if node in outcome.items})
        if self.unheld:   # in every run, so not because of the run beside it
            each = set.intersection(*(tests - outcome.tests(PASSED) for outcome in outcomes))
            self.refused.update(dict.fromkeys(each - set(self.refused), "something the kernel refuses where a compiled library may go past the guard"))
        self.known_sql = sorted(set(known_sql).union(*(outcome.unclear_sql for outcome in outcomes)))
        seen = [row for outcome in outcomes for row in outcome.servers]
        self.servers = "every" if os.environ.get(SHARED_SERVER, "").strip().lower() == "yes" else [row["server"] for row in seen]
        if self.servers != "every" and why_no_fault(seen):
            return why_no_fault(seen)
        beside = self.shaky - set(self.refused)
        if beside and self.workers > 1:
            self.workers, self.why_alone = 1, "tests failed when they ran beside each other: " + ", ".join(sorted(beside)[:3])
        return ""

    # ---- with a fault ----
    def try_all(self, trials):
        """Fills the verdict of each trial; what the time did not reach stays UNKNOWN."""
        waiting, lock = collections.deque(trials), threading.Lock()
        is_over = threading.Event()

        def work(slot):
            while not is_over.is_set():
                with lock:
                    if not waiting:
                        return
                    trial = waiting.popleft()
                if trial.is_open():
                    self._try(trial, str(slot))
        with concurrent.futures.ThreadPoolExecutor(self.workers) as pool:
            works = [pool.submit(work, slot) for slot in range(self.workers)]
            try:
                for one in works:
                    one.result()
            except BaseException:   # before the pool waits for its threads
                is_over.set()
                raise

    def _try(self, trial, slot):
        judges = frozenset(self.judges(trial.tests))
        left = self.deadline - time.monotonic()
        hang = HANG_SECONDS + HANG_FACTOR * self.seconds_of(judges)
        if not judges or left < LEAST_SECONDS:
            trial.verdict, trial.reason = UNKNOWN, "the time was over" if judges else "every test that runs it fails without a fault too"
            return
        outcome = self.run(judges, slot, trial.mutant, not trial.all_answers, min(left, hang))
        if leave_usual(outcome, self.usual_refusals) & {what for what, _test in self.usual_refusals}:
            if judges not in self.usual_of:
                alone = self.run(judges, slot, seconds=max(LEAST_SECONDS, self.deadline - time.monotonic()))
                self.usual_of[judges] = set().union(*(pairs(alone, what) for what in alone.refused)) if alone.exit in (0, 1) else set()
            leave_usual(outcome, self.usual_of[judges])
        judge(trial, outcome, judges, is_hang=left > hang)
        pretended = {**self.pretended, **{outcome.items[node].test: what for node, what in outcome.pretended.items() if node in outcome.items}}
        if outcome.no_limit:
            trial.verdict, trial.reason = UNKNOWN, self.without_limit(outcome.no_limit)
        elif trial.verdict == MISSED and judges.intersection(pretended):
            trial.verdict, trial.reason = UNKNOWN, did_nothing(pretended[min(judges.intersection(pretended))])


def did_nothing(call):
    return "{} did nothing in this run (the kernel holds the compiled libraries the tests load), so a test could not notice it".format(call)


def why_no_fault(servers):
    """Why no fault may run beside what the servers of the test databases hold, with the way on; "" when it may."""
    reasons, vendor = [], ""
    for row in servers:
        others, own_vendor = row.get("others") or [], row["server"][0]
        if others or row.get("why"):
            found = "holds {}{}".format(", ".join(others[:5]), " and {} more".format(len(others) - 5) if len(others) > 5 else "") if others \
                else "does not tell its databases ({})".format(row["why"])
            reason = "the database server of the tests ({}, {}) {}".format(own_vendor, row.get("at") or "this machine", found)
            reasons += [reason] if reason not in reasons else []
            vendor = vendor or own_vendor
    if not reasons:
        return ""
    way = "start a throw-away server ({}), point DATABASES of the test settings to it (HOST 127.0.0.1, PORT 55432, USER {}, PASSWORD tests) and run this again. ".format(
        *THROW_AWAY[vendor]) if vendor in THROW_AWAY else ""
    return "{}, and a fault could destroy that data. The way on: {}When no data on that server matters, a person sets the environment variable {}=yes".format(
        "; ".join(reasons), way, SHARED_SERVER)


def pairs(outcome, what):
    """{(what, the test that was refused it)}"""
    return {(what, outcome.items[node].test if node in outcome.items else "") for node in outcome.refused[what]}


def leave_usual(outcome, usual):
    """Takes the refusals of usual out of the outcome. Returns what is left."""
    for what in list(outcome.refused):
        nodes = {node for node in outcome.refused[what] if (what, outcome.items[node].test if node in outcome.items else "") not in usual}
        if nodes:
            outcome.refused[what] = nodes
        else:
            del outcome.refused[what]
    return set(outcome.refused)


def judge(trial, outcome, judges, is_hang):
    failed = {(outcome.items[node].test, outcome.items[node].row) for node, state in outcome.states.items() if state == FAILED and node in outcome.items}
    trial.failed = {(test, row) for test, row in failed if test in judges}
    trial.passed = {(outcome.items[node].test, outcome.items[node].row) for node, state in outcome.states.items() if state == PASSED and node in outcome.items}
    stopped = {outcome.items[node].test for nodes in outcome.refused.values() for node in nodes if node in outcome.items}
    if outcome.too_much:
        trial.verdict, trial.reason, trial.failed = UNKNOWN, outcome.too_much, set()
    elif outcome.is_lost:
        trial.verdict, trial.reason, trial.failed = UNKNOWN, "the guard could not tell everything it saw in this run", set()
    elif {test for test, _row in trial.failed} - stopped:
        trial.verdict = CAUGHT
    elif outcome.refused:   # the refusal made the test fail, not a check of it
        trial.verdict, trial.reason, trial.failed = UNKNOWN, "stopped before it did harm: {}".format(next(iter(outcome.refused))), set()
    elif outcome.real_database:
        trial.verdict, trial.reason = UNKNOWN, "stopped before it used the database " + outcome.real_database
    elif outcome.other_way:
        trial.verdict, trial.reason = UNKNOWN, "a test runs {} past the import, without the fault: {}".format(trial.mutant.file, min(outcome.other_way))
    elif outcome.exit is None or outcome.is_stopped:   # an endless loop is noticed by whoever runs the tests
        trial.verdict, trial.reason = (CAUGHT, "the tests did not end") if is_hang and outcome.loaded else (UNKNOWN, "the time was over")
    elif not outcome.loaded:
        trial.verdict, trial.reason = UNKNOWN, "the tests do not import {} from its file in the usual way".format(trial.mutant.file)
    elif judges <= {test for test, _row in trial.passed}:
        trial.verdict = MISSED
    elif not outcome.states:   # the same tests ran without the fault: the module breaks at import, or the process died
        trial.verdict, trial.reason = CAUGHT, "the tests did not start"
    else:
        trial.verdict, trial.reason = UNKNOWN, "exit code {}: {}".format(outcome.exit, outcome.last_lines(3))


def memory_limit(project, workers):
    """Bytes for one process of the tests: the setting, else its share of what is free now."""
    if project.settings.megabytes:
        return max(256, project.settings.megabytes) << 20
    memory = free_and_own_memory()
    return MOST_MEMORY if memory is None else max(LEAST_MEMORY, min(MOST_MEMORY, memory[0] // (workers + 1)))
