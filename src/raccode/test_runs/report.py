"""The answers of `raccode tests` as findings of the package, their text and their JSON."""
import json

from raccode import __version__
from raccode.core import CHECK

MOST_LINES = 25   # of one part on the screen; the JSON has all
MOST_NAMES = 3
PARTS = (("CHANGE_NOT_RUN", "CHANGED CODE NO TEST RUNS"), ("CHANGE_NOT_CAUGHT", "NO TEST NOTICES A FAULT PUT HERE: true, look whether it matters"),
         ("SAME_PATH_ROWS", "ROWS OF PARAMETRIZE THAT CHECK ONE CASE"))


def names_of(tests, most=MOST_NAMES):
    tests = list(tests) if isinstance(tests, list) else sorted(tests)
    return ", ".join(tests[:most]) + (" and {} more".format(len(tests) - most) if len(tests) > most else "")


def count_of(number, word):
    return "{} {}{}".format(number, word, "" if number == 1 else "s")


def ranges_of(lines):
    """[(first, last)] of neighbouring numbers."""
    found = []
    for line in sorted(lines):
        if found and line == found[-1][1] + 1:
            found[-1][1] = line
        else:
            found.append([line, line])
    return found


def text_of_ranges(lines):
    return ", ".join(str(first) if first == last else "{}-{}".format(first, last) for first, last in ranges_of(lines))


def command_for(place):
    return "raccode tests " + place


def doubt_of(broken):
    """broken: (test files that do not load, tests that fail), of those that could reach the code."""
    files, tests = broken
    said = ["{} do{} not load".format(count_of(len(files), "test file"), "es" if len(files) == 1 else "")] if files else []
    said += ["{} fail{}".format(count_of(len(tests), "test"), "s" if len(tests) == 1 else "")] if tests else []
    return " In doubt: {} and may reach this code when {} work{}: {}.".format(
        " and ".join(said), *(("it", "s") if len(files) + len(tests) == 1 else ("they", "")), names_of([*files, *tests])) if said else ""


def add_not_run(findings, function, lines, is_whole, seen_elsewhere, broken=((), ())):
    """lines: of statements of the function no test ran. seen_elsewhere: how many tests start another Python."""
    doubt = " {} start{} another Python: what runs there is not seen here.".format(count_of(seen_elsewhere, "test"), "s" if seen_elsewhere == 1 else "") \
        if seen_elsewhere else ""
    what = "no test runs {}()".format(function.name) if is_whole else "{}(): no test runs line{} {}".format(
        function.name, "s"[:len(lines) > 1], text_of_ranges(lines))
    line = function.line if is_whole else min(lines)
    findings.add(CHECK, function.file, line, "CHANGE_NOT_RUN", what + "." + doubt_of(broken) + doubt,
                 "add a case that goes this way to the test of the nearest entry point (a request, a command, a public function) and check its result")
    return function.file, line, "CHANGE_NOT_RUN"


def add_not_run_outside(findings, file, lines, broken=((), ())):
    findings.add(CHECK, file, min(lines), "CHANGE_NOT_RUN", "outside of the functions: no test runs line{} {}.".format("s"[:len(lines) > 1], text_of_ranges(lines)) + doubt_of(broken),
                 "load the module in a test under the condition that leads here, or move the choice into a function and test that")


def add_not_caught(findings, fault, tests):
    line = fault.function.line if fault.kind == "body" else fault.first
    findings.add(CHECK, fault.file, line, "CHANGE_NOT_CAUGHT",
                 "{}(): {}, and every test that runs it stays green ({}: {}). Shown again by: {}.".format(
                     fault.function.name, fault.what, count_of(len(tests), "test"), names_of(tests), command_for(fault.file)),
                 "check the result or the effect in one of them, with a value from the task, not from a run of the code" if fault.kind == "body" else
                 "add the value at this limit, or the input that goes this way; a fault that cannot change what the function does needs nothing")
    return fault.file, line, "CHANGE_NOT_CAUGHT"


def add_same_rows(findings, asked, rows, line, caught, missed):
    shown = ", ".join(rows[:6]) + (" and {} more".format(len(rows) - 6) if len(rows) > 6 else "")
    findings.add(CHECK, asked.test.partition("::")[0], line, "SAME_PATH_ROWS",
                 "{}: the rows {} run the same branches with values of the same kind, and of {} put into this code each of them catches the same {}. Shown "
                 "again by: {}.".format(asked.test.partition("::")[2], shown, count_of(caught + missed, "fault"), caught, command_for(asked.test)),
                 "keep one of them, or give the others a value of another case: a limit, an empty one, another branch")


class Report:
    """What one call answers. gaps: [(what was not measured, why)]"""

    def __init__(self):
        self.gaps, self.notes, self.attention = [], [], []
        self.reference = ""
        self.no_kernel_limit = ""   # why the kernel does not hold compiled libraries nobody knows; "" also when the tests load none
        self.is_measured = False
        self.functions = self.changed_statements = self.statements_run = self.tests_run = self.faults = self.caught = self.seconds = 0
        self.failing, self.not_run = {}, {}
        self.findings, self.allowed = [], 0
        self.same = []   # changed functions about which nothing was asked: only the layout or words are new
        self.hangs_on = {}   # {(file, line, code): a word of matters.ORDER or ""}
        self.whole = set()   # of those places: no line of the function runs, or its whole body can go unnoticed

    def leave_out(self, what, why):
        if (what, why) not in self.gaps:
            self.gaps.append((what, why))

    @property
    def first_line(self):
        if not self.is_measured:
            return "Test runs: NOT MEASURED{}".format(": " + self.gaps[0][1] if self.gaps else "")
        return "Test runs: {}, {} run by {}, {} put into the code; {} in {:.0f} s{}.".format(
            count_of(self.functions, "function"), "{} of {} statements".format(self.statements_run, self.changed_statements), count_of(self.tests_run, "test"),
            count_of(self.faults, "fault"), count_of(len(self.findings), "finding"), self.seconds, "; compared with " + self.reference if self.reference else "")

    def as_text(self, format_finding):
        lines = [self.first_line] + ["ATTENTION: " + text for text in self.attention]
        for code, title in PARTS:
            found = [finding for finding in self.findings if finding[3] == code]
            if found:
                lines += ["", "{}: {}".format(title, len(found))] + some_of([self.with_reason(finding, format_finding) for finding in found])
        if self.failing:
            lines += ["", "TESTS THAT FAIL WITHOUT ANY FAULT, nothing is concluded from them: {}".format(len(self.failing))]
            lines += some_of(["  {}: {}".format(test, last_line_of(why)) for test, why in sorted(self.failing.items())])
        gaps = self.gaps if self.is_measured else self.gaps[1:]
        if gaps:
            lines += ["", "NOT MEASURED, so nothing is known about it: {}".format(len(gaps))] + some_of(grouped(gaps))
        lines += ["Note: " + note for note in self.notes]
        return "\n".join(lines)

    def with_reason(self, finding, format_finding):
        what = self.hangs_on.get(finding[1:4])
        return format_finding(finding if not what else (*finding[:4], "{} On it hangs {}.".format(finding[4], what), *finding[5:]))

    def as_json(self):
        return json.dumps({
            "command": "tests", "version": __version__, "measured": self.is_measured, "compared_with": self.reference, "seconds": round(self.seconds, 1),
            "attention": self.attention, "functions": self.functions, "statements": self.changed_statements, "statements_run": self.statements_run,
            "tests_run": self.tests_run, "faults": self.faults, "faults_caught": self.caught,
            "lines_not_run": {file: ranges_of(lines) for file, lines in sorted(self.not_run.items())},
            "findings": [{"code": code, "file": file, "line": line, "message": message, "fix": fix,
                          "whole_function": (file, line, code) in self.whole, "hangs_on": self.hangs_on.get((file, line, code), "")} for _severity, file, line, code, message, fix in self.findings],
            "not_measured": [{"what": what, "why": why} for what, why in self.gaps], "failing_tests": sorted(self.failing),
            "no_kernel_limit": self.no_kernel_limit, "changed_only_in_words": self.same,
            "allowed": self.allowed, "notes": self.notes}, ensure_ascii=False, indent=1)


def grouped(gaps):
    """A line for each reason: one library can silence every function."""
    by_reason = {}
    for what, why in gaps:
        by_reason.setdefault(why, []).append(what)
    return ["  {}: {}".format(names_of(whats), why) for why, whats in by_reason.items()]


def some_of(lines):
    return lines[:MOST_LINES] + (["  ... and {} more, all of them: --json".format(len(lines) - MOST_LINES)] if len(lines) > MOST_LINES else [])


def last_line_of(text):
    lines = [line[2:].strip() if line.startswith("E ") else "" for line in text.splitlines()]
    return next(filter(None, lines), (text.strip().splitlines() or ["failed"])[-1].strip())[:200]
