"""Rows of parametrize that check one case: the same branches, values of one kind, the same faults caught."""
import ast
import collections
import functools
import operator

from raccode.core import read_text
from raccode.test_runs import mutants
from raccode.test_runs.changes import FUNCTIONS, functions_in, tree_of
from raccode.test_runs.trials import CAUGHT, MISSED, Trial

LEAST_FAULTS, MOST_FAULTS = 3, 12   # that prove one group
ARITHMETIC = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}
MOST_GROUPS = 200   # of rows that one run looks at


# ---- candidates ----
class Rows:
    """Rows of one test on one path."""

    def __init__(self, test, rows):
        self.test, self.rows, self.proof = test, rows, []

    def answers(self):
        return [trial for trial in self.proof if trial.verdict == MISSED or trial.verdict == CAUGHT and trial.failed]

    def is_separated(self):
        return len(set(self._answer_of(row) for row in self.rows)) == len(self.rows)

    def _answer_of(self, row):
        return tuple((self.test, row) in trial.failed for trial in self.answers())

    def alike(self):
        """[(rows with the same answers, faults they caught, faults they missed)]"""
        groups = collections.defaultdict(list)
        for row in self.rows:
            groups[self._answer_of(row)].append(row)
        return [(rows, answer.count(True), answer.count(False)) for answer, rows in groups.items() if len(rows) > 1]


class KnownValues:
    """Texts and numbers that stand in the code: a value on the other side of a limit, or a word of a table, is another case on the same branches."""

    def __init__(self, measured, prover):
        self.measured, self.prover = measured, prover

    @functools.cached_property
    def texts(self):
        return {part.value for file in self.measured.lines for part in ast.walk(tree_of(read_text(file)) or ast.Module([], []))
                if isinstance(part, ast.Constant) and isinstance(part.value, str)}

    @functools.cached_property
    def _limits(self):
        """Numbers outside of functions, in all code that was loaded."""
        found, waiting = set(), [tree_of(read_text(file)) for file in self.measured.lines]
        while waiting:
            node = waiting.pop()
            found.add(number_of(node))
            waiting += [] if node is None or isinstance(node, FUNCTIONS) else ast.iter_child_nodes(node)
        return found - {None}

    def numbers(self, test):
        return self._limits | {number_of(part) for function in self.prover.functions_run_by(test) for part in ast.walk(function.node)} - {None}


def number_of(node):
    """The value of 100, -5, 60 * 60, Decimal("0.5"); None for all else."""
    if isinstance(node, ast.Constant) and is_number(node.value):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        value = number_of(node.operand)
        return None if value is None else -value
    if isinstance(node, ast.BinOp) and type(node.op) in ARITHMETIC:
        left, right = number_of(node.left), number_of(node.right)
        return None if left is None or right is None else ARITHMETIC[type(node.op)](left, right)
    if isinstance(node, ast.Call) and len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
        try:
            return float(node.args[0].value)
        except ValueError:
            return None
    return None


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def order(one, other):
    return (one > other) - (one < other)


def is_one_kind(atoms, others, texts, numbers):
    """Two rows differ in nothing the code or the test could mean: equal values stay equal, the greater stays the greater, no number of the code
    lies between them, and a text is a plain word that the code does not know and that comes back."""
    if len(atoms) != len(others) or any(is_number(one) != is_number(other) for one, other in zip(atoms, others)):
        return False
    for number, (one, other) in enumerate(zip(atoms, others)):
        if is_number(one):
            if any(order(one, limit) != order(other, limit) for limit in numbers):
                return False
        elif one != other and any(word in texts or not word.isalnum() or row.count(word) < 2 for word, row in ((one, atoms), (other, others))):
            return False
        if any(is_number(one) == is_number(atoms[before]) and order(one, atoms[before]) != order(other, others[before]) for before in range(number)):
            return False
    return True


def find_rows(measured, judged, values):
    found = []
    for test in sorted(judged - measured.failing):
        groups = collections.defaultdict(list)   # {(branches, signs): [rows of one kind]}
        rows = measured.row_ran.get(test, {})
        atoms_of_row = measured.atoms.get(test, {})
        numbers = values.numbers(test) if len(rows) > 1 else ()
        for row, ran in sorted(rows.items()):
            alike = groups[frozenset(ran), repr(sorted(measured.signs.get(test, {}).get(row, {}).items()))]
            group = next((group for group in alike if is_one_kind(atoms_of_row.get(group[0], ()), atoms_of_row.get(row, ()), values.texts, numbers)), None)
            if group is None:
                alike.append([row])
            else:
                group.append(row)
        found += [Rows(test, group) for (ran, _signs), alike in groups.items() for group in alike if len(group) > 1 and ran]
    return found


# ---- the proof ----
class Prover:
    """Chooses the faults that could tell two rows apart: in the code they run, first where few other tests come."""

    def __init__(self, measured):
        self.measured, self.trials = measured, {}

    @functools.lru_cache(maxsize=None)
    def _code(self, file):   # noqa: B019 one prover for a run
        text = read_text(file)
        tree = tree_of(text)
        return ([], None) if tree is None else (functions_in(file, tree, range(1, text.count("\n") + 2)), mutants.Source(text))

    @functools.lru_cache(maxsize=None)
    def _faults(self, function):   # noqa: B019
        return mutants.mutants_of(function, self._code(function.file)[1])

    @functools.lru_cache(maxsize=None)
    def functions_run_by(self, test):   # noqa: B019
        lines = collections.defaultdict(set)
        for file, line in self.measured.lines_of(test):
            lines[file].add(line)
        return [function for file, ran in lines.items() for function in self._code(file)[0]
                if not ran.isdisjoint(range(function.first, function.last + 1))]

    def give_proof(self, asked):
        """Adds to asked.proof the trials it shares with the others."""
        lines = collections.defaultdict(set)
        for file, line in self.measured.lines_of(asked.test):
            lines[file].add(line)
        by_kind = collections.defaultdict(list)
        for function in self.functions_run_by(asked.test):
            for fault in self._faults(function):
                if fault.kind == mutants.BODY or not lines[function.file].isdisjoint(range(fault.first, fault.last + 1)):
                    by_kind[fault.kind].append(fault)
        for faults in by_kind.values():
            faults.sort(key=self._visitors)
        chosen, number = [], 0
        while len(chosen) < MOST_FAULTS and any(number < len(faults) for faults in by_kind.values()):
            chosen += [by_kind[kind][number] for kind in (mutants.BRANCH, mutants.VALUE, mutants.BODY) if number < len(by_kind[kind])]
            number += 1
        for fault in chosen[:MOST_FAULTS]:
            if fault.text is None:
                continue
            trial, users = self.trials.setdefault(fault.key, (Trial(fault, set(), all_answers=True), []))
            trial.tests.add(asked.test)
            users.append(asked)
            trial.is_open = functools.partial(is_any_open, users)
            asked.proof.append(trial)

    def _visitors(self, fault):
        return len(self.measured.tests_of(fault.file, fault.first, fault.last)), fault.file, fault.first

    def all_trials(self):
        """Those that many ask first."""
        return [trial for trial, users in sorted(self.trials.values(), key=lambda item: -len(item[1]))]


def is_any_open(users):
    return any(not user.is_separated() for user in users)


def is_proven(caught, missed):
    """Enough faults were tried, and the rows do notice one: rows that notice nothing agree about nothing."""
    return caught >= 1 and caught + missed >= LEAST_FAULTS
