"""raccode tests: runs the tests of the project and says which changed code they do not run or do not check.

    raccode tests [--base <git ref>] [--json]      the branch: changed functions
    raccode tests <file> [...] [--json]            these files as if all of them were new

SAME_PATH_ROWS, off by default, looks at the rows of parametrize too: of new tests, of a named test file or file.py::Class::test.

Exit code: 0 measured, with or without findings; 4 nothing was measured, the first line says why."""
import argparse
import os
import re
import time

from raccode.cli import format_finding, has_git_folder, repository_for
from raccode.core import (
    FindingList, GitFailed, apply_allow_comments, apply_project_rules, ask_git, exceptions_commit, files_not_here, find_base_commit, fetch_old_contents, find_silent_codes,
    first_things_to_say, is_test_file, is_whole_project, list_changed_files, read_base_version, read_project_rules, read_text, refused_base_texts, remember_exclusions,
    remembered_git_answers, run_git, use_utf8_output,
)
from raccode.runtime import NOT_CHECKED_EXIT_CODE
from raccode.test_runs import matters, mutants, report as told, same_rows
from raccode.test_runs.branches import Measured, measure
from raccode.test_runs.changes import (
    changed_code, functions_in, leave_out_the_same, lines_nobody_asks_about, lines_of_other_systems, lines_outside_functions, named_tests, statements_of, tree_of, written_tests,
)
from raccode.test_runs.process import files_of_databases, path_in
from raccode.test_runs.project import NotMeasured, Project
from raccode.test_runs.same_code import has_no_effect, only_tells
from raccode.test_runs.texts import REQUEST, imports_by_text, text_of_test, text_with_helpers
from raccode.test_runs.trials import CAUGHT, MISSED, UNKNOWN, Bench, Trial, did_nothing, memory_limit

FIRST_RUN_SHARE = 0.45   # of the time: the first run of the tests under coverage
PROOF_SHARE = 0.6   # of what is left goes to the faults in the changed code before rows are compared
FEW_FILES = 30   # so few other test files run at once with the near ones
MOST_FAULTS_IN_A_FUNCTION = 6


class Files:
    """The Python files this call is about."""

    def __init__(self, base_commit, named, are_rows_compared):
        """named: [(file, test or "")]"""
        names = sorted({file for file, _test in named})
        self.is_named = bool(named)
        self.code, tests = changed_code(base_commit, names)
        self.new_tests, changed = written_tests("" if named else base_commit, sorted(tests))
        only = {file: {test for name, test in named if name == file} for file in names}
        if named:
            self.new_tests = {test for test in self.new_tests if "" in only[test.partition("::")[0]] or any(
                test == wanted or test.startswith(wanted + "::") for wanted in only[test.partition("::")[0]])}
        self.judged = self.new_tests | changed if are_rows_compared else set()   # tests whose rows are looked at
        self.tests = sorted(tests)
        self.unread, self.functions, self.statements, self.outside, self.elsewhere = [], {}, {}, {}, {}
        self.quiet = []   # changed lines that only log or print
        self.same, self.same_lines = [], 0   # functions where only the layout or words are new; such lines of functions with other changes
        for file, lines in self.code.items():
            text = read_text(file)
            tree = tree_of(text)
            if tree is None:
                self.unread.append(file)
                continue
            changed = functions_in(file, tree, lines)
            same, self.functions[file] = leave_out_the_same(changed, tree_of(read_base_version(base_commit, file) or "")) if base_commit and not named else (set(), changed)
            self.same += [function.place for function in changed if not function.changed]
            self.same_lines += len(same & {line for function in self.functions[file] for line in range(function.node.lineno, function.node.end_lineno + 1)})
            quiet = lines_nobody_asks_about(tree)
            self.quiet += ["{}:{}".format(file, line) for line in sorted({line for function in self.functions[file] for line in function.changed} & quiet)] if not named else []
            elsewhere = lines_of_other_systems(tree)
            self.elsewhere[file] = {line for line in elsewhere if line in lines}
            self.outside[file] = lines_outside_functions(tree, lines) - elsewhere
            self.statements[file] = [(first, last) for first, last in statements_of(tree, text.split("\n")) if any(line in lines and line not in same for line in range(first, last + 1))]


def main(arguments):
    use_utf8_output()
    parser = argparse.ArgumentParser(prog="raccode tests", formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__)
    parser.add_argument("files", nargs="*", metavar="FILE", help="code or test files to look at whole, instead of the branch; a test: file.py::Class::name")
    parser.add_argument("--base", default="", help="git reference to compare with (default: setting base-branch, then origin/HEAD, origin/main)")
    parser.add_argument("--json", action="store_true", help="the whole answer as one JSON object")
    options = parser.parse_args(arguments)
    if options.files and options.base:
        parser.error("name files or --base: files are looked at whole, not compared")
    named = [(os.path.realpath(file), test) for file, _, test in (name.partition("::") for name in options.files)]
    missing = [file for file, _test in named if not os.path.isfile(file)]
    if missing:
        parser.error("no such file: {}".format(", ".join(missing)))
    start = os.path.dirname(named[0][0]) if named else os.getcwd()
    with remembered_git_answers():
        root = run_git(["rev-parse", "--show-toplevel"], working_folder=start)
        if root is not None:
            os.chdir(root.strip())
            return answer(options, named)
        if has_git_folder(start):
            print("Test runs: NOT MEASURED, git cannot read this repository: {}".format(ask_git(["rev-parse", "--show-toplevel"], start)[1][:500]))
            return NOT_CHECKED_EXIT_CODE
        if not named:
            print("Test runs: NOT MEASURED, not a git repository: run from the work repository root, or name the files.")
            return NOT_CHECKED_EXIT_CODE
        folder = os.getcwd() if all(not path_in(os.getcwd(), file).startswith("../") for file, _test in named) else start
        with repository_for(folder):
            os.chdir(folder)
            return answer(options, named)


def answer(options, named):
    report = told.Report()
    started = time.monotonic()
    try:
        look(options, named, report)
    except NotMeasured as error:
        report.gaps.insert(0, ("everything", str(error)))
        report.is_measured = False
    except GitFailed as error:
        report.gaps.insert(0, ("everything", str(error)))
        report.is_measured = False
        report.attention += refused_base_texts(options.base, find_base_commit(options.base)[1]) if not named else []
    report.seconds = time.monotonic() - started
    print(report.as_json() if options.json else report.as_text(format_finding))
    return 0 if report.is_measured else NOT_CHECKED_EXIT_CODE


def look(options, named, report):
    """Everything between the arguments and the text."""
    base_commit = ""
    root = os.getcwd()
    if named:
        named = [(path_in(root, file), "{}::{}".format(path_in(root, file), test) if test else "") for file, test in named]
        outside = [file for file, _test in named if os.path.isabs(file) or file.startswith("../")]
        if outside:
            raise NotMeasured("not in the repository {}: {}".format(root, ", ".join(outside)))
        rules_commit = find_base_commit("")[0]   # the files are looked at whole, the settings of the project still hold
        remember_exclusions(rules_commit)
    else:
        base_commit, report.reference = find_base_commit(options.base)
        fetch_old_contents(base_commit)
        remember_exclusions(base_commit)
        rules_commit = base_commit
        lacking = files_not_here(base_commit) if base_commit and not is_whole_project(base_commit) else frozenset()
        report.attention += first_things_to_say(options.base, base_commit, report.reference, lacking.intersection(list_changed_files(base_commit)))
    are_rows_compared = "SAME_PATH_ROWS" not in find_silent_codes(rules_commit)
    files = Files(base_commit, named, are_rows_compared)
    findings = FindingList()
    if not files.code and not files.judged:
        if named:
            raise NotMeasured("name the files of the code: about a test file this command can only tell which rows of parametrize check one case, "
                              "and SAME_PATH_ROWS is off by default" if files.tests else "there is no Python code in the named files")
        report.is_measured = True
        report.notes.append("no changed Python code: there was nothing to run")
        return
    report.same = files.same
    if files.same:
        report.notes.append("only the layout, comments or the words of messages changed in {}: {}; nothing was asked about {}".format(
            told.count_of(len(files.same), "function"), told.names_of(files.same), "it" if len(files.same) == 1 else "them"))
    if files.same_lines:
        report.notes.append("{} of functions with other changes do what they did before (layout, comments, words of messages): nothing was asked about them".format(
            told.count_of(files.same_lines, "changed line")))
    if files.quiet:
        report.notes.append("{} only log or print, or catch an error and do nothing; whether a test runs them was not asked: {}".format(
            told.count_of(len(files.quiet), "changed line"), told.names_of(files.quiet)))
    for file in files.unread:
        report.leave_out(file, "this Python cannot read it (a syntax error, or newer syntax than Python runs this command)")
    for file, lines in files.elsewhere.items():
        if lines:
            report.leave_out("{} line {}".format(file, told.text_of_ranges(lines)), "the version of Python or of a library, or the system, says whether it runs")
    project = Project()
    deadline = time.monotonic() + project.settings.seconds
    by_folder, refusals = pytest_folders(project, files, report), []
    with files_of_databases(project):
        for position, (folder, (code, tests)) in enumerate(sorted(by_folder.items())):
            left = max(0.0, deadline - time.monotonic()) / (len(by_folder) - position)
            try:
                Session(project, folder, files, code, tests, report, findings, time.monotonic() + left).run()
            except NotMeasured as error:   # the other folders have their answer
                refusals.append(error)
                for file in code or [file for file in files.tests if file in tests]:
                    report.leave_out(file, str(error))
    if refusals and len(refusals) == len(by_folder):
        raise refusals[0]
    rules = read_project_rules(report.notes, exceptions_commit(rules_commit))
    apply_project_rules(findings, rules)
    changed = {} if named else {**files.code}
    report.allowed = len(apply_allow_comments(findings, report.notes, changed))
    report.findings = sorted(findings.findings, key=lambda finding: (matters.weight_of(report.hangs_on.get(finding[1:4])), finding[1], finding[2]))
    if report.allowed:
        report.notes.append("{} turned off by a comment (noqa) or a mark".format(told.count_of(report.allowed, "finding")))


def pytest_folders(project, files, report):
    """{folder pytest runs in: (code files, test files)}; code whose own folder has no test goes where the tests are."""
    folders_of_tests = {}
    for file in project.test_files:
        folders_of_tests.setdefault(project.folder_of(file), []).append(file)
    if not folders_of_tests:
        raise NotMeasured("no Python test file that pytest could run was found. {}".format(project.why_no_test_files()))
    found = {}
    for file in files.functions:
        folder = project.folder_of(file)
        if folder not in folders_of_tests:
            folder = max(folders_of_tests, key=lambda name: (len(project.near([file], folders_of_tests[name])), len(folders_of_tests[name])))
        found.setdefault(folder, ([], folders_of_tests[folder]))[0].append(file)
    for file in files.tests:
        folder = project.folder_of(file)
        if folder in folders_of_tests and file in folders_of_tests[folder]:
            found.setdefault(folder, ([], folders_of_tests[folder]))
        else:
            report.leave_out(file, "no test in it that pytest finds")
    return found


def decides_only_about_a_log_line(fault):
    halves = fault.guarded()
    return bool(halves) and has_no_effect(fault.node) and all(only_tells(statement) for half in halves for statement in half)


class Session:
    """One pytest folder: the tests under coverage, then the faults."""

    def __init__(self, project, folder, files, code, test_files, report, findings, deadline):
        self.project, self.folder, self.files, self.code, self.test_files = project, folder, files, code, test_files
        self.report, self.findings, self.deadline = report, findings, deadline
        self.measured, self.bench = Measured(), None
        self.others, self.why_others_did_not_run = [], ""

    @property
    def left(self):
        return max(0.0, self.deadline - time.monotonic())

    def run(self):
        own = [file for file in self.files.tests if file in self.test_files]
        asked_code = self.code or self._code_of(own)
        near = set(self.project.near(asked_code, self.test_files)) | set(own)
        others = [file for file in self.test_files if file not in near]
        if not near or len(others) <= FEW_FILES:
            near, others = set(self.test_files), []
        self.others = others
        measure(self.project, self.measured, self.folder, sorted(near), self.left * FIRST_RUN_SHARE, memory_limit(self.project, 1), asked_code)
        self.report.is_measured = True
        if self._not_run():
            self._run_others()
        self.bench = Bench(self.project, self.folder, self.measured, self.deadline)
        judged = {test for test in self.files.judged if test in self.measured.ran}
        for test in sorted(self.files.judged - judged):
            if test.partition("::")[0] in own and test.partition("::")[0] not in self.measured.not_loaded:
                self.report.leave_out("whether rows of {} check one case".format(test), "it was skipped" if test in self.measured.skipped else
                                      "it runs no code of the project that is seen here" if test in self.measured.passed else
                                      "it is not in this run (deselected by the settings of pytest, or stopped)" if test in self.measured.deselected | set(
                                          self.measured.order) else "pytest runs it under another name (a class that others inherit), or not at all")
        for file in own:
            if not any(test.startswith(file + "::") for test in self.measured.order) and file not in self.measured.not_loaded:
                self.report.leave_out(file, "pytest collected no test of it")
        proofs = self._ask_for_proofs(judged)
        trials = self._faults_in_changes()
        tests = set().union(*(trial.tests for trial in trials), *(trial.tests for trial in proofs[0].all_trials()))
        why_not = self.bench.rehearse(tests) if tests else ""
        if why_not:
            self._leave_out_faults(trials, proofs[1], why_not)
        else:
            self._try_changes(trials, bool(proofs[0].trials))
            self._try_proofs(*proofs)
        self._tell_not_run()
        self._tell_the_rest()

    def _code_of(self, test_files):
        """The code these test files import themselves."""
        importers = self.project.importers
        return [file for file, users in importers.items() if not is_test_file(file) and not users.isdisjoint(test_files)]

    def _functions(self):
        return [function for file in self.code for function in self.files.functions[file]]

    # ---- the tests under coverage ----
    def _run_others(self):
        """The test files that do not stand near: only they can say that nothing runs a function."""
        if not self.others or self.why_others_did_not_run:
            return False
        files, self.others = self.others, []
        try:
            outcome = measure(self.project, self.measured, self.folder, files, self.left / 2, memory_limit(self.project, 1), self.code)
        except NotMeasured as error:
            self.why_others_did_not_run = "{} further test files gave no answer: {}".format(len(files), error)
            return False
        if outcome.is_stopped:
            self.why_others_did_not_run = "the time was over before all of {} further test files had run".format(len(files))
        return True

    @property
    def why_not_sure(self):
        """Why "no test" cannot be said; "" when every test had its chance."""
        if self.why_others_did_not_run:
            return self.why_others_did_not_run
        if self.others:
            return "{} further test files did not run".format(len(self.others))
        return "the time was over before all tests had run (tests-time-limit); name fewer files" if self.measured.is_stopped else ""

    def _not_run(self):
        """{function: lines of its changed statements that no test ran}"""
        found = {}
        for function in self._functions():
            lines = {line for first, last in self.files.statements[function.file] if function.first <= first and last <= function.last
                     and not self.measured.has_run(function.file, first, last) for line in range(first, last + 1)}
            if lines:
                found[function] = lines
        return found

    def _tell_not_run(self):
        not_run = self._not_run()
        inner = {id(other) for function in not_run for other in not_run if other is not function and function.file == other.file
                 and function.first <= other.line and other.last <= function.last and not self.measured.has_run(function.file, function.first, function.last)}
        starters = len(self.measured.python_starters)
        self._tell_outside()
        outside = set(self.findings.seen_keys)   # a function on such a line gets no finding of its own
        for function, lines in not_run.items():
            if self.why_not_sure:
                self.report.leave_out("whether a test runs {}".format(function.place), self.why_not_sure)
                continue
            unheard = self._unheard(function)
            if unheard:
                self.report.leave_out("whether a test runs {}".format(function.place), unheard)
                continue
            self.report.not_run.setdefault(function.file, set()).update(lines)
            if id(function) not in inner:
                is_whole = not self.measured.has_run(function.file, function.first, function.last)
                place = told.add_not_run(self.findings, function, lines, is_whole, starters, self._broken_near(function.file))
                self.report.hangs_on[place] = matters.what_hangs_on(function, None if is_whole else lines)
                self.report.whole |= {place} if is_whole and place not in outside else set()

    def _tell_outside(self):
        """Code that runs at import: whether it ran is known, whether a test looks at it is not."""
        for file in self.code:
            lines = self.files.outside[file]
            missed = {line for first, last in self.files.statements[file] for line in range(first, last + 1)
                      if line in lines and not self.measured.has_run(file, first, last)}
            if missed and self.why_not_sure:
                self.report.leave_out("whether a test runs {} line {}".format(file, told.text_of_ranges(missed)), self.why_not_sure)
            elif missed:
                self.report.not_run.setdefault(file, set()).update(missed)
                told.add_not_run_outside(self.findings, file, missed, self._broken_near(file))
            if lines - missed:
                self.report.leave_out("whether a test notices a fault in {} line {}".format(file, told.text_of_ranges(lines - missed)),
                                      "it stands outside of the functions, faults are put into functions only")

    def _unheard(self, function):
        """Why a test that names this function had no say; "" when there is none."""
        name = function.name.rpartition(".")[2]
        module = os.path.splitext(os.path.basename(function.file))[0]
        silent = [(test, "was skipped") for test in sorted(self.measured.skipped - self.measured.passed)]
        silent += [(test, "is deselected by the settings of pytest") for test in sorted(self.measured.deselected)]
        silent += [(file, "could not be loaded") for file in sorted(self.measured.not_loaded)]
        for test, why in silent:
            if re.search(r"\b{}\b".format(re.escape(name)), text_of_test(test)):
                return "{} {}".format(test, why)
        for test in sorted(self.measured.python_starters):   # it names the function, or the module in the words of a command
            text = text_of_test(test)
            if re.search(r"\b{}\b".format(re.escape(name)), text) or re.search(r"""["'][^"'\n]*\b{}\b""".format(re.escape(module)), text):
                return "{} starts another Python, and what runs there is not seen".format(test)
        return ""

    def _broken_near(self, file):
        """(test files that do not load, tests that fail), those of them that could reach this file: nobody knows how far they go when they work."""
        importers = self.project.reached_by_import([file])
        path = os.path.splitext(file)[0].split("/")
        name = re.escape(path[-2] if path[-1] == "__init__" and path[1:] else path[-1])
        command = re.compile(r"""(["']){}\1""".format(name))
        behind_address = self.project.is_behind_an_address(file)

        def could_reach(test):
            text = text_of_test(test)
            return test.partition("::")[0] in importers or command.search(text) or behind_address and REQUEST.search(text_with_helpers(test)) \
                or any(place.rpartition(":")[0].partition(" ")[2] in in_full for place in self.measured.fixtures.get(test, ())) \
                or any(ran == file for ran, _line in self.measured.lines_of(test))
        in_full = {os.path.realpath(os.path.join(self.project.root, importer)) for importer in importers}
        return [test for test in sorted(self.measured.not_loaded) if could_reach(test) or imports_by_text(read_text(test), importers)], \
            [test for test in sorted(self.measured.failing) if could_reach(test)]

    def _tell_the_rest(self):
        measured, report = self.measured, self.report
        for path, why in sorted(measured.not_loaded.items()):   # at the end: the files that stand far away ran last
            report.leave_out(path, "pytest could not load it: " + told.last_line_of(why))
        report.functions += len(self._functions())
        for file in self.code:
            statements = self.files.statements[file]
            report.changed_statements += len(statements)
            report.statements_run += sum(measured.has_run(file, first, last) for first, last in statements)
        report.tests_run += len(measured.passed | measured.failing)
        for tests, what in ((measured.skipped - measured.passed, "skipped"), (measured.deselected, "deselected by the settings of pytest")):
            if tests:
                report.notes.append("{} {}: {}".format(told.count_of(len(tests), "test"), what, told.names_of(tests)))
        report.failing.update({test: measured.reasons.get(test, "") for test in measured.failing})
        report.failing.update(dict.fromkeys(self.bench.shaky - set(self.bench.refused), "it passed once and failed when it ran again"))
        for test, what in sorted(self.bench.refused.items()):
            report.leave_out("which faults {} notices".format(test), "it needs what a run with a fault may not do: {} (tests-disposable = true)".format(what))
        if measured.is_stopped:
            report.attention.append("the time limit of {} s ended the tests before all of them had run: what follows holds for the part that ran. Name the "
                                    "files that matter (raccode tests <file> ...) or raise tests-time-limit.".format(self.project.settings.seconds))
        report.attention += sorted(self.bench.said)
        if measured.network:
            address, test = next(iter(measured.network.items()))
            report.notes.append("calls to the internet were cancelled: {} from {}{}. tests-network = true lets them through".format(
                address, test or "outside a test", " and {} more".format(len(measured.network) - 1) if len(measured.network) > 1 else ""))
        report.no_kernel_limit = report.no_kernel_limit or self.bench.no_limit   # a folder before this one may have said it
        if self.bench.why_alone:
            report.notes.append("the faults were tried one by one: " + self.bench.why_alone)
        if not measured.has_memory_limit:
            report.notes.append("this system set no limit for the memory of the tests")

    # ---- faults in the changed code ----
    def _faults_in_changes(self):
        trials, bodies, log_only = [], [], 0
        for file in self.code:
            source = mutants.Source(read_text(file))
            for function in self.files.functions[file]:
                every = mutants.mutants_of(function, source, function.changed, (mutants.BODY, mutants.BRANCH))
                faults = [fault for fault in every if not decides_only_about_a_log_line(fault)]
                log_only += len(every) - len(faults)
                branches = [fault for fault in faults if fault.kind == mutants.BRANCH][:MOST_FAULTS_IN_A_FUNCTION]
                further = sum(fault.kind == mutants.BRANCH for fault in faults) - len(branches)
                if further:
                    self.report.leave_out("{} more in {}".format(told.count_of(further, "fault"), function.place),
                                          "the first {} of a function are tried".format(MOST_FAULTS_IN_A_FUNCTION))
                for fault in [fault for fault in faults if fault.kind == mutants.BODY] + branches:
                    tests = self.measured.tests_of(file, fault.first, fault.last)
                    if fault.text is None:
                        self.report.leave_out("whether a test notices that in {} {}".format(function.place, fault.what), "this fault cannot be written")
                    elif tests:
                        (bodies if fault.kind == mutants.BODY else trials).append(Trial(fault, tests))
                    elif fault.kind == mutants.BODY and self.measured.has_run(file, fault.first, fault.last):
                        self.report.leave_out(function.place, "it runs only while modules are imported, no test is known to run it")
        if log_only:
            self.report.notes.append("{} under which there is only a log line got no fault".format(told.count_of(log_only, "condition")))
        return bodies + trials

    def _leave_out_faults(self, trials, rows, why_not):
        for function in {trial.mutant.function: None for trial in trials}:
            self.report.leave_out("whether a test notices a fault in {}".format(function.place), why_not)
        for asked in rows:
            self.report.leave_out("whether rows of {} check one case".format(asked.test), why_not)

    def _try_changes(self, trials, are_proofs_waiting):
        end = self.bench.deadline
        if are_proofs_waiting:
            self.bench.deadline = time.monotonic() + self.left * PROOF_SHARE
        self.bench.try_all(trials)
        missed = [trial for trial in trials if trial.verdict == MISSED]
        if missed and self._run_others():   # a test far away may notice what the near ones do not
            again = []
            for trial in missed:
                further = self.measured.tests_of(trial.mutant.file, trial.mutant.first, trial.mutant.last) - trial.tests
                if further:
                    again.append((trial, Trial(trial.mutant, further)))
            why_not = self.bench.rehearse(set().union(*(more.tests for _trial, more in again))) if again else ""
            if not why_not:
                self.bench.try_all([more for _trial, more in again])
            for trial, more in again:
                trial.tests |= more.tests
                if more.verdict != MISSED:
                    trial.verdict, trial.reason = more.verdict or UNKNOWN, more.reason or why_not
        self.bench.deadline = end
        self._tell_changes(trials)

    def _tell_changes(self, trials):
        not_run = self._not_run()
        gone = {id(trial.mutant.function) for trial in trials if trial.mutant.kind == mutants.BODY and trial.verdict == MISSED}
        for trial in trials:
            fault = trial.mutant
            self.report.faults += trial.verdict in (CAUGHT, MISSED)
            self.report.caught += trial.verdict == CAUGHT
            what = "whether a test notices that in {} {}".format(fault.function.place, fault.what)
            if trial.verdict not in (CAUGHT, MISSED):
                self.report.leave_out(what, trial.reason or "the time was over")
            elif trial.verdict == MISSED and self.why_not_sure:
                self.report.leave_out(what, "the tests that ran do not notice it, but " + self.why_not_sure)
            elif trial.verdict == MISSED and self._unheard(fault.function):
                self.report.leave_out(what, self._unheard(fault.function))
            elif trial.verdict == MISSED and trial.tests & (self.measured.failing | self.bench.shaky):
                self.report.leave_out(what, "tests that run it fail without a fault: " + told.names_of(trial.tests & (self.measured.failing | self.bench.shaky)))
            elif trial.verdict == MISSED and any(half[0].lineno in not_run.get(fault.function, ()) for half in fault.guarded()):
                self.report.leave_out(what, "no test runs the lines under this condition: ask again when one does")
            elif trial.verdict == MISSED and (fault.kind == mutants.BODY or id(fault.function) not in gone):
                place = told.add_not_caught(self.findings, fault, trial.tests)
                self.report.hangs_on[place] = matters.what_hangs_on(fault.function, None if fault.kind == mutants.BODY else fault.lines_it_decides())
                self.report.whole |= {place} if fault.kind == mutants.BODY else set()

    # ---- rows of parametrize against each other ----
    def _ask_for_proofs(self, judged):
        prover = same_rows.Prover(self.measured)
        rows = same_rows.find_rows(self.measured, judged, same_rows.KnownValues(self.measured, prover))
        for asked in rows[:same_rows.MOST_GROUPS]:
            prover.give_proof(asked)
        for asked in rows[same_rows.MOST_GROUPS:]:
            self.report.leave_out("whether rows of {} check one case".format(asked.test), "more than {} of them: name fewer files".format(same_rows.MOST_GROUPS))
        return prover, rows[:same_rows.MOST_GROUPS]

    def _try_proofs(self, prover, rows):
        trials = prover.all_trials()
        self.bench.try_all(trials)
        self.report.faults += sum(trial.verdict in (CAUGHT, MISSED) for trial in trials)
        self.report.caught += sum(trial.verdict == CAUGHT for trial in trials)
        lines = {"{}::{}".format(file, name.replace(".", "::")): node.lineno for file in {asked.test.partition("::")[0] for asked in rows}
                 for name, node in named_tests(tree_of(read_text(file)))}
        for asked in rows:
            what = "whether rows of {} check one case".format(asked.test)
            if asked.test in self.bench.shaky:
                self.report.leave_out(what, "it does not pass each time")
                continue
            if self.bench.no_limit:
                self.report.leave_out(what, self.bench.without_limit(self.bench.no_limit))
                continue
            if self.bench.pretended:   # of any test: a fixture they share is told of the first one
                self.report.leave_out(what, did_nothing(min(self.bench.pretended.values())))
                continue
            for group, caught, missed in asked.alike() if asked.test in lines else ():
                if same_rows.is_proven(caught, missed):
                    told.add_same_rows(self.findings, asked, group, lines[asked.test], caught, missed)
                else:
                    self.report.leave_out(what, "fewer than {} faults gave an answer, or none of them was caught".format(same_rows.LEAST_FAULTS))
