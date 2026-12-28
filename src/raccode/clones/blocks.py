"""The part of two functions that one shared function can hold (a module of clones/api.py).

The best run of equal statements (clones/match.py) can end at the line of an if without its body, or start in one branch
and end in another. Such lines cannot be moved: what a finding names are whole statements of one block, on both sides."""
import ast
import itertools

from raccode.clones.match import REGION_HOLE_COST, SAVED_PER_HOLE
from raccode.clones.report import CORE
from raccode.clones.script_code import code_of

ROUNDS = 3   # the lines are cut to the statements that have a pair, and again: more rounds find nothing new


def blocks_of(function):
    """The lists of statements in a function: its body, the body and the else of an if, the handlers of a try. The body is
    the list of the function itself."""
    pending = [function]
    while pending:
        node = pending.pop()
        for part in ("body", "orelse", "finalbody", "handlers", "cases"):
            inner = getattr(node, part, None)
            if isinstance(inner, list) and inner:
                pending.extend(inner)
                if isinstance(inner[0], ast.stmt):
                    yield inner


def first_line(statement):
    return min([statement.lineno, *(item.lineno for item in getattr(statement, "decorator_list", ()))])


def runs_in(blocks, first, last):
    """[(first line, last line)] of the longest runs of whole statements between two lines, none inside another."""
    runs = []
    for block in blocks:
        inside = [item for item in block if first <= first_line(item) and item.end_lineno <= last]
        if inside:   # a block has its statements in order, so these follow each other
            runs.append((first_line(inside[0]), inside[-1].end_lineno))
    return [run for run in runs if not any(other != run and other[0] <= run[0] and run[1] <= other[1] for other in runs)]


def run_over(blocks, first, last):
    """[(first line, last line)] of the shortest run of whole statements that holds both lines; [] without one."""
    runs = []
    for block in blocks:
        touched = [item for item in block if first_line(item) <= last and item.end_lineno >= first]
        if touched and first_line(touched[0]) <= first and touched[-1].end_lineno >= last:
            runs.append((first_line(touched[0]), touched[-1].end_lineno))
    return [min(runs, key=lambda run: run[1] - run[0])] if runs else []


def without_docstring(function):
    return [block[1:] if block is function.body and ast.get_docstring(function, clean=False) is not None else block
            for block in blocks_of(function)]


def blocks_of_entry(entry):
    if not entry.file.endswith(".py"):
        return code_of(entry.file).blocks(entry.line, entry.name)
    tree = CORE.parsed_repository_file(entry.file)
    node = CORE.function_node_at(tree, entry.line, entry.name) if tree is not None else None
    return None if node is None else without_docstring(node)


def region_of_statements(pair):
    """The best Region of a pair whose lines are whole statements of one block in both functions; None when there is none."""
    blocks, match = [blocks_of_entry(entry) for entry in (pair.own, pair.other)], pair.match
    if None in blocks:
        return match.region
    pending, seen, best = [(match.region.own_lines, match.region.other_lines)], set(), None
    for _ in range(ROUNDS):
        following = []
        for lines in pending:
            chosen = match.pairs_in(*lines)
            if not chosen:
                continue
            options = [{run for hull in hulls for run in (*runs_in(own, *hull), *run_over(own, *hull))} for own, hulls in zip(
                blocks, zip(match.hull(chosen, False), match.hull(chosen, True)))]
            following.extend(both for both in itertools.product(*options) if both not in seen)
            seen.update(following)
        for both in following:
            region = match.region_of_lines(*both)
            if region.statements and (best is None or value_of(region) > value_of(best)):
                best = region
        pending = following
    return best


def value_of(region):
    return region.saved - (REGION_HOLE_COST - SAVED_PER_HOLE) * len(region.holes), region.own_lines, region.other_lines
