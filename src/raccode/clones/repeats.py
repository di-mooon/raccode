"""The same statements twice in one function (a module of clones/api.py).

The search for copies compares each function with the others, never with itself. Here the lists of statements of one
function are compared: a run of statements that stands there again, with one renaming of the variables and with other
values. No thresholds of likeness: the statements are the same or they are not."""
import ast
import collections
import functools

from raccode.clones.blocks import blocks_of, first_line
from raccode.clones.report import CORE, SHOWN_HOLES, SHOWN_TEXT

# Below this a repeat is true and nobody would change it: one function for so few statements takes as many lines, with its
# head and its calls, as it saves. Nested statements count, an if with two in it is three.
LEAST_STATEMENTS = 8
LEAST_LINES = 10
MOST_DIFFERENCES = 6   # names and values that differ: each is a parameter of the shared function
DECIDES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith, ast.Match,
           *([ast.TryStar] if hasattr(ast, "TryStar") else []))   # without one the lines only list calls
MOST_PLACES = 12   # a statement that stands more often is no start of a run: the table a generator wrote
Sides = collections.namedtuple("Sides", "own other")   # a finding of clones/api.py names two functions, here they are one
RULE = "DUPLICATE_BLOCK/twice-in-function"
# Variables a node keeps as plain text: except ... as name, case {**name}, case [*name]
NAMED_BY = {ast.ExceptHandler: "name", ast.MatchAs: "name", ast.MatchStar: "name", ast.MatchMapping: "rest"}
APART = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


class Statement:
    """A statement of a list: its text without the names of variables and the values, and these apart."""

    def __init__(self, node, has_equal=True):
        self.node, self.first, self.last = node, first_line(node), node.end_lineno
        self.size, self.names, self.values = 0, [], []
        self.text = "" if not has_equal or isinstance(node, APART) or is_text(node) else self.text_of(node)

    def text_of(self, node):
        parts, pending = [], [node]
        while pending:
            item = pending.pop()
            if isinstance(item, ast.Name):
                self.names.append(item.id)
                parts.append("name")
            elif isinstance(item, ast.arg):
                self.names.append(item.arg)
                parts.append("argument")
            elif isinstance(item, ast.Constant):
                rows = rows_of(item.value)
                self.values.extend(rows)
                parts.append("value" if len(rows) == 1 else "{} rows".format(len(rows)))
            elif isinstance(item, ast.AST):
                self.size += isinstance(item, ast.stmt)
                parts.append(type(item).__name__)
                named = NAMED_BY.get(type(item))
                if named and getattr(item, named):
                    self.names.append(getattr(item, named))
                    parts.append("name")
                pending.extend(value for name, value in reversed(list(ast.iter_fields(item))) if name not in ("ctx", "type_comment", named))
            elif isinstance(item, list):
                parts.append("[{}".format(len(item)))
                pending.extend(reversed(item))
            else:
                parts.append(repr(item))
        return " ".join(parts)


class Repeat:
    """Two runs of statements: lines, other_lines (the first of them) and what differs, the existing side first."""

    def __init__(self, statements, others, names, values):
        self.runs = [[statement.node for statement in run] for run in (others, statements)]
        self.other_lines, self.lines = ((run[0].first, run[-1].last) for run in (others, statements))
        self.size = sum(statement.size for statement in statements)
        self.differences = ["{} -> {}".format(shown(other), shown(own)) for other, own in (*names, *values)]

    def texts(self):
        """The text of each statement, those inside another too: an edit in a loop leaves the other lines of it equal."""
        return {Statement(item).text for statement in self.runs[1] for item in ast.walk(statement) if isinstance(item, ast.stmt)} - {""}

    def is_worth_a_function(self, function, names):
        """Enough statements that decide or repeat something, and fewer values to pass and to give back than lines."""
        lines = min(last - first for first, last in (self.lines, self.other_lines)) + 1
        return self.size >= LEAST_STATEMENTS and lines >= LEAST_LINES and len(self.differences) <= MOST_DIFFERENCES \
            and any(isinstance(item, DECIDES) for statement in self.runs[0] for item in ast.walk(statement)) \
            and all(values_passed(function, names, run) + len(self.differences) <= lines for run in self.runs)


def values_passed(function, names, run):
    """How many variables a function for these statements would take and give back; names(): every name in the function."""
    inside = [item for statement in run for item in ast.walk(statement) if isinstance(item, ast.Name)]
    known, last = {id(item) for item in inside}, run[-1].end_lineno
    bound = {item.arg for item in ast.walk(function.args) if isinstance(item, ast.arg)}
    asked = set()
    for item in names():
        if id(item) not in known:
            if isinstance(item.ctx, ast.Store):
                bound.add(item.id)
            elif item.lineno > last:
                asked.add(item.id)
    read, made = ({item.id for item in inside if isinstance(item.ctx, kind)} for kind in (ast.Load, ast.Store))
    return len(read & bound) + len(made & asked)


class RepeatFinding:
    """What a review tells: the names are those of clones/api.py, Finding."""
    code, is_sure, rule_id = "DUPLICATE_BLOCK", False, RULE
    strength = saved = 0   # they order the likely and the possible copies of a report
    unused_at = None

    def __init__(self, entry, repeat, others):
        self.pair, self.line, self.lines, self.other_lines = Sides(entry, entry), repeat.lines[0], repeat.lines, repeat.other_lines
        count = len(repeat.differences)
        differ = "" if not count else ", {} place{}: {}{}".format(
            count, " differs" if count == 1 else "s differ", ", ".join(repeat.differences[:SHOWN_HOLES]),
            " and {} more".format(count - SHOWN_HOLES) if count > SHOWN_HOLES else "")
        more = "" if not others else "; {} more cop{}: {}".format(
            len(others), "y" if len(others) == 1 else "ies", ", ".join("line {}".format(line) for line in others))
        self.message = "lines {}-{} of {} are the same code as lines {}-{} of the same function{}{}.".format(
            *repeat.lines, entry.name, *repeat.other_lines, differ, more)
        self.fix = "write it once: {}".format(
            "a function with a parameter for what differs, or a loop over it" if count else "a function both places call, or one place after both")

    def files(self):
        return (self.pair.own.file,)


def rows_of(value):
    """A text of several lines is a query, a page or a program of its own: each line of it is a value, and two texts with
    another number of lines are other work."""
    rows = [row.strip() for row in value.split("\n") if row.strip()] if isinstance(value, str) and "\n" in value else ()
    return rows if len(rows) > 1 else [value]


def shown(value):
    text = value if isinstance(value, str) else repr(value[0])
    return text if len(text) <= SHOWN_TEXT else text[:SHOWN_TEXT] + "..."


def is_text(node):
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)


def outline(node):
    """What two equal statements share for certain, read without a walk through them."""
    value = getattr(node, "value", None) or getattr(node, "test", None) or getattr(node, "iter", None)
    called = getattr(value, "func", None)
    return type(node), type(value), type(called), getattr(called, "attr", ""), len(getattr(value, "args", None) or ()) if called else 0, \
        *(len(getattr(node, part, ())) for part in ("body", "orelse", "targets"))


def blocks_of_its_own(function):
    """The lists of statements of a function that are long enough to hold a repeat, without those of the functions and classes
    in it: they are asked alone."""
    blocks, pending = [], [function]
    while pending:
        node = pending.pop()
        for part in ("body", "orelse", "finalbody", "handlers", "cases"):
            block = getattr(node, part, None) or ()
            pending.extend(item for item in block if not isinstance(item, APART))
            if block and isinstance(block[0], ast.stmt) and block[-1].end_lineno - first_line(block[0]) + 1 >= LEAST_LINES:
                blocks.append(block)
    known = collections.Counter(outline(node) for block in blocks for node in block)
    return [[Statement(node, known[outline(node)] > 1) for node in block] for block in blocks]


def run_from(own, other, is_same_list, distance):
    """(length, names that differ, values that differ, is_broken) of the longest run from the start of both lists. A variable
    stands for one variable of the other side in the whole run; is_broken: that ended it, a later start may go further."""
    names, back, values, length, is_broken = {}, {}, {}, 0, False
    for one, two in zip(own[:distance] if is_same_list else own, other):
        if not one.text or one.text != two.text:
            break
        pairs = dict(zip(one.names, two.names))
        if any(names.get(name, pairs[name]) != same or pairs[name] != same or back.get(same, name) != name
               for name, same in zip(one.names, two.names)) or len(set(pairs.values())) != len(pairs):
            is_broken = True
            break
        names.update(pairs)
        back.update((same, name) for name, same in pairs.items())
        values.update(((repr(value), repr(same)), ((value,), (same,))) for value, same in zip(one.values, two.values)
                      if repr(value) != repr(same))
        length += 1
    return length, [(name, same) for name, same in names.items() if name != same], list(values.values()), is_broken


def pairs_of(places):
    """((list, position), (list, position)) of two statements with one text, the upper first, none inside the other."""
    for same in places.values():
        for index, one in enumerate(same if len(same) <= MOST_PLACES else ()):
            for two in same[index + 1:]:
                upper, lower = sorted((one, two), key=lambda place: place[0][place[1]].first)
                if lower[0][lower[1]].first > upper[0][upper[1]].last:
                    yield upper, lower


def repeats_of(function):
    """The repeats in one function that are worth a function of their own, the biggest first, none of them inside another."""
    if function.end_lineno - function.lineno < 2 * LEAST_LINES:
        return []
    blocks, places = blocks_of_its_own(function), collections.defaultdict(list)
    for block in blocks:
        for position, statement in enumerate(block):
            if statement.text:
                places[statement.text].append((block, position))
    names = functools.cache(lambda: [item for item in ast.walk(function) if isinstance(item, ast.Name)])
    found, told_until = [], {}   # told_until: (lists, distance) -> up to here a later start is a part of the repeat found there
    for (first, start), (second, begin) in sorted(pairs_of(places), key=lambda pair: pair[0][1]):
        place = id(first), id(second), begin - start
        if start < told_until.get(place, 0):
            continue
        length, renamed, values, is_broken = run_from(first[start:], second[begin:], first is second, begin - start)
        if length:
            repeat = Repeat(second[begin:begin + length], first[start:start + length], renamed, values)
            if repeat.is_worth_a_function(function, names):
                found.append(repeat)
                told_until[place] = start + 1 if is_broken else start + length
    return without_parts(sorted(found, key=lambda repeat: (-repeat.size, len(repeat.differences), repeat.other_lines, repeat.lines)))


def without_parts(repeats):
    kept = []
    for repeat in repeats:
        if not any(is_inside(repeat.lines, other.lines) and is_inside(repeat.other_lines, other.other_lines) for other in kept):
            kept.append(repeat)
    return kept


def is_inside(lines, other):
    return other[0] <= lines[0] and lines[1] <= other[1]


def do_meet(lines, other):
    return lines[0] <= other[1] and other[0] <= lines[1]


def groups_of(repeats):
    """[(repeat, first lines of the other copies)]: the third copy of the same lines is no finding of its own."""
    told = []
    for repeat in repeats:
        for first, lines in told:
            sides = [any(do_meet(side, known) for known in lines) for side in (repeat.lines, repeat.other_lines)]
            if any(sides):
                lines.extend(side for side, is_known in zip((repeat.lines, repeat.other_lines), sides) if not is_known)
                break
        else:
            told.append((repeat, [repeat.other_lines, repeat.lines]))
    return [(repeat, sorted(line for line, _ in lines[2:])) for repeat, lines in told]


def is_written_by(changed, lines):
    """Did the branch write at least half of these lines? changed None: all of the file is new."""
    return changed is None or 2 * len(changed.intersection(range(lines[0], lines[1] + 1))) > lines[1] - lines[0]


def functions_by_line(tree):
    """{first line, with the decorators: function} of a file."""
    return {first_line(node): node for block in blocks_of(tree) for node in block if isinstance(node, APART[2:4])}


def is_new(repeat, older):
    """Not one of these repeats of the function as it was: most statements are the same, whatever the variables are called now."""
    texts = repeat.texts() if older else ()
    return not any(2 * len(texts & other.texts()) > len(texts) for other in older)


def repeat_findings(entries, changed_of=None, node_before=None):
    """Findings for these functions. changed_of(file): the lines the branch wrote there, None when the file is new;
    node_before(entry): the function at the base, None when the branch wrote it. Without them the whole project is asked."""
    findings, file, functions = [], None, {}   # the entries of a file stand together
    for entry in entries:
        if entry.kind == "class" or entry.end_line - entry.line < 2 * LEAST_LINES:
            continue
        if entry.file != file:
            tree, file = CORE.parsed_repository_file(entry.file), entry.file
            functions = functions_by_line(tree) if tree is not None else {}
        function = functions.get(entry.line)
        repeats = repeats_of(function) if function is not None else ()
        if repeats and CORE.is_frozen_constant_file(entry.file):
            continue   # a migration keeps the steps of its day, one after the other
        if changed_of is not None and repeats:
            changed = changed_of(entry.file)
            repeats = [repeat for repeat in repeats if is_written_by(changed, repeat.lines) or is_written_by(changed, repeat.other_lines)]
            before = node_before(entry) if repeats else None
            older = repeats_of(before) if before is not None else ()
            repeats = [repeat for repeat in repeats if is_new(repeat, older)]
        findings.extend(RepeatFinding(entry, repeat, others) for repeat, others in groups_of(repeats))
    return findings
