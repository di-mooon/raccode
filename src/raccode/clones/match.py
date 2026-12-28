"""Common template of two functions: what one shared function would hold (a module of clones/api.py).

The statements of the two normal forms are aligned, each pair is compared node by node (anti-unification). Places that
differ become the parameters of the shared function: the fewer of them, the better the two are one function.
"""
import bisect
import collections
import itertools

from raccode.clones.tree import SYMMETRIC, Step, assigned_name, flat_heads

HOLE_COST = 2   # nodes a differing place costs in the choice of the best alignment
SAVED_PER_HOLE = 3   # nodes one parameter of the shared function costs
REGION_HOLE_COST = 6   # the same in the choice of the best run: a shorter one that is equal says more
MOVED_SHARE = 0.8   # a statement in another place of the function is the same statement when this much of it is equal
MAXIMUM_CELLS = 160_000   # statements of one side times statements of the other: 400 x 400, a quarter of a second
WORD_KINDS = {"global", "attr", "const", "kw"}
RESULT_KINDS = {"return", "assign", "do"}   # what a function returns, its caller keeps in a name or passes on
CONDITION_KINDS = {"if", "for", "while"}
ANY_ORDER = {"dict", "set", "and", "or"}   # kids that do not stand against each other by their place


def is_result(node):
    """A statement whose last part is a value that a shared function can return."""
    return node.kind in RESULT_KINDS and bool(node.kids) or node.kind == "augment" and node.value == "Add"


class Word:
    """A name in a Hole: a local variable, or the attribute, keyword or operator that differs while what it is applied
    to is the same."""
    __slots__ = ("kind", "value", "line")
    kids, size = (), 1

    def __init__(self, kind, value, line=0):
        self.kind, self.value, self.line = kind, value, line

    @property
    def key(self):
        return self.value


class Hole:
    """One place where the two differ: the node of each side, None when one side has nothing there."""
    __slots__ = ("own", "other")

    def __init__(self, own, other):
        self.own, self.other = own, other

    def key(self):
        """The same for two holes that are one argument. Two statements of one side are two places, however alike."""
        return tuple(None if node is None else (node.kind, node.value, node.key, node.line if isinstance(node, Step) else 0)
                     for node in (self.own, self.other))


def different_places(holes):
    """A place that differs the same way twice is one parameter of the shared function."""
    return list({hole.key(): hole for hole in holes}.values())


class Same:
    """A pair of statements in the template: indexes, nodes in common on each side, places that differ, names and
    constants in common, result_hole: one side returns what the other side keeps in a name; own_done, other_done: the
    statements that give a name its value where the other side has the value itself -> that place."""
    __slots__ = ("own_index", "other_index", "own_shared", "other_shared", "holes", "words", "names", "own_done",
                 "other_done", "result_hole")

    def __init__(self, own_index, other_index):
        self.own_index, self.other_index, self.own_shared, self.other_shared = own_index, other_index, 0, 0
        self.holes, self.words, self.names, self.result_hole = [], set(), collections.Counter(), None
        self.own_done, self.other_done = {}, {}


class Region:
    """A run of statements of both functions that are the same work.
    own_lines, other_lines: (first, last); own_share, other_share: the part of each function in it; holes: places that
    differ in it; saved: nodes one shared function saves; words: names and constants in common; is_reordered: two of its
    statements stand the other way round in the other function, and it can tell which comes first."""
    __slots__ = ("own_lines", "other_lines", "own_share", "other_share", "holes", "saved", "words", "statements", "is_reordered")


class Match:
    """The common template of two functions, the second one is the existing code.
    coverage: share of both in the template, 0-1; holes: places that differ; saved: nodes one shared function saves;
    region: the best run of statements (Region or None); whole: the Region of all statements.
    A name stands for its first value: total against len(rows) is no difference when total = len(rows). A later
    statement that changes the name is a place that differs of its own."""

    def __init__(self, steps, other_steps):
        self.memo, self.known_work, self.is_cut = {}, None, False   # is_cut: too long to be compared statement by statement
        self.own_heads, self.own_writes, self.own_values, self.own_size, self.own_marks = side_of(steps)[:5]
        self.other_heads, self.other_writes, self.other_values, self.other_size, self.other_marks = side_of(other_steps)[:5]
        self.pairs = self.align()
        self.same = [self.collected(own, other) for own, other in sorted(self.pairs.items())]
        self.back = {other: own for own, other in self.pairs.items()}
        self.own_done = {index for same in self.same for index in same.own_done if index not in self.pairs}
        self.other_done = {index for same in self.same for index in same.other_done if index not in self.back}
        whole = self.whole = self.summary(self.same, set(range(len(self.own_heads))), set(range(len(self.other_heads))))
        self.holes, self.saved, self.words = whole.holes, whole.saved, whole.words
        self.own_share, self.other_share = whole.own_share, whole.other_share
        self.coverage = (whole.own_share * self.own_size + whole.other_share * self.other_size) / (
            self.own_size + self.other_size)
        self.region = self.best_region(whole)

    def let_go(self):
        """Keeps the answers (region, coverage, holes), not the statement trees of both functions: a large project has
        tens of thousands of pairs."""
        self.memo = self.own_heads = self.other_heads = self.own_writes = self.other_writes = None
        self.known_work = self.own_values = self.other_values = self.pairs = self.back = self.same = self.own_marks = self.other_marks = None

    # ---- numbers of one pair of nodes ----
    def weigh(self, own, other):
        """(nodes in common, places that differ)"""
        if own.key == other.key:
            return own.size, 0
        if own.kind != other.kind:
            if is_result(own) and is_result(other):
                common, holes = self.weigh(own.kids[-1], other.kids[-1])
                return common, holes + 1
            conditions = self.one_condition_more(own, other)
            if conditions:
                weights = [self.weigh(first, second) for first, second in conditions if first is not None and second is not None]
                return sum(common for common, _ in weights), sum(holes for _, holes in weights) + len(conditions) - len(weights)
            return (1, 0) if self.stands_for(own, other) else (0, 1)
        key = (id(own), id(other))
        known = self.memo.get(key)
        if known is None:
            common, holes = (1, 0) if own.value == other.value or own.kind == "local" else (0, 1)
            for first, second in self.kid_pairs(own, other):
                if first is None or second is None:
                    holes += 1
                else:
                    inner = self.weigh(first, second)
                    common, holes = common + inner[0], holes + inner[1]
            known = self.memo[key] = (common, holes)
        return known

    def one_condition_more(self, own, other):
        """Pairs of "a" with "a and b": the closest part stands against it, the rest is more; () for anything else."""
        is_own = own.kind in ("and", "or")
        if is_own == (other.kind in ("and", "or")) or "local" in (own.kind, other.kind):
            return ()
        joined, single = (own, other) if is_own else (other, own)
        closest = max(joined.kids, key=lambda kid: self.gain(kid, single) if is_own else self.gain(single, kid))
        if (self.gain(closest, single) if is_own else self.gain(single, closest)) <= 0:
            return ()
        pairs = [(kid, single if kid is closest else None) for kid in joined.kids]
        return pairs if is_own else [(second, first) for first, second in pairs]

    def stands_for(self, own, other):
        """One side is a name written once, the other side is its value."""
        if own.kind == "local":
            place = self.own_values.get(own.value)
            return place is not None and place[1].kind == other.kind and self.weigh(place[1], other)[1] == 0
        if other.kind == "local":
            place = self.other_values.get(other.value)
            return place is not None and place[1].kind == own.kind and self.weigh(own, place[1])[1] == 0
        return False

    def gain(self, own, other):
        common, holes = self.weigh(own, other)
        if own.kind == other.kind == "field" and own.value == other.value:
            return max(common - HOLE_COST * holes, 1)   # one field of two classes, whatever its values are
        return common - HOLE_COST * holes

    def most_gain(self, own, other):
        """No less than gain(), for a small part of its time: the best alignment asks gain() only where this could win."""
        if own.key == other.key:
            return own.size
        kind, others = own.kind, other.kind
        if kind != others:
            if kind == "local" or others == "local":
                local, node, values = (own, other, self.own_values) if kind == "local" else (other, own, self.other_values)
                place = values.get(local.value)
                return 1 if place is not None and place[1].kind == node.kind else -HOLE_COST
            if is_result(own) and is_result(other):
                return self.most_gain(own.kids[-1], other.kids[-1]) - HOLE_COST
            joined = own if kind in ("and", "or") else other if others in ("and", "or") else None
            if joined is None or kind in ("and", "or") and others in ("and", "or"):
                return -HOLE_COST
            return max(min(own.size, other.size) - HOLE_COST * (len(joined.kids) - 1), -HOLE_COST)
        most = 1 if own.value == other.value or kind == "local" else -HOLE_COST
        first, second = own.kids, other.kids
        if kind == "field" and most > 0:
            return own.size + other.size            # gain() never gives less than 1 for them
        if kind == "call":                          # what is called stands against what is called, the arguments in several ways
            if any(node.kind == "kw" for node in first) or any(node.kind == "kw" for node in second) or len(first) != len(second):
                rest = min(own.size - 1 - first[0].size, other.size - 1 - second[0].size)
                return most + self.most_gain(first[0], second[0]) + rest - HOLE_COST * abs(len(first) - len(second))
        elif kind in SYMMETRIC and len(first) == len(second) == 2:
            return most + max(self.most_gain(first[0], second[0]) + self.most_gain(first[1], second[1]),
                              self.most_gain(first[0], second[1]) + self.most_gain(first[1], second[0]))
        elif kind in ANY_ORDER or len(first) != len(second):
            return most + min(own.size, other.size) - 1 - HOLE_COST * abs(len(first) - len(second))
        for one, two in zip(first, second):
            most += self.most_gain(one, two)
        return most

    def kid_pairs(self, own, other):
        """Which kids stand against each other: by order; keyword arguments and keys of a dict by name; parts of
        "and", "or", a set and both sides of == in any order."""
        kind, first, second = own.kind, own.kids, other.kids
        if kind in SYMMETRIC and len(first) == len(second) == 2:
            if self.gain(first[0], second[1]) + self.gain(first[1], second[0]) \
                    > self.gain(first[0], second[0]) + self.gain(first[1], second[1]):
                second = (second[1], second[0])
            return list(zip(first, second))
        if kind == "call":
            return self.argument_pairs(first, second)
        if kind == "dict":
            return pairs_by(first, second, lambda pair: pair.kids[0].key)
        if kind in ("and", "or", "set"):
            return pairs_by(first, second, lambda node: node.key)
        return list(zip(first, second)) if len(first) == len(second) else self.pairs_in_order(first, second)

    def argument_pairs(self, first, second):
        """f(a, b) against f(a, size=b): a keyword argument the other side does not have stands for a plain one."""
        pairs = [(first[0], second[0])]
        own_named = {node.value: node for node in first[1:] if node.kind == "kw"}
        other_named = {node.value: node for node in second[1:] if node.kind == "kw"}
        own_plain = [node for node in first[1:] if node.kind != "kw"]
        other_plain = [node for node in second[1:] if node.kind != "kw"]
        pairs.extend((own_named.pop(name), other_named.pop(name)) for name in list(own_named) if name in other_named)
        for plain, more, named in ((other_plain, own_plain, other_named), (own_plain, other_plain, own_named)):
            while len(more) > len(plain) and named:
                plain.append(named.pop(next(iter(named))).kids[0])
        return [*pairs, *self.pairs_in_order(own_plain, other_plain),
                *self.pairs_in_order(list(own_named.values()), list(other_named.values()))]

    def pairs_in_order(self, first, second):
        """Lists of different length: the best alignment, what is left has nothing against it."""
        if len(first) == len(second):
            return list(zip(first, second))
        if not first or not second:
            return [(node, None) for node in first] + [(None, node) for node in second]
        chosen = self.best_alignment(first, second)
        taken = set(chosen.values())
        return [(node, second[chosen[index]] if index in chosen else None) for index, node in enumerate(first)] \
            + [(None, node) for index, node in enumerate(second) if index not in taken]

    # ---- alignment of the statements ----
    def best_alignment(self, first, second, marks=None):
        """Index in first -> index in second, in order, with the largest sum of gains. marks: marks_of the nodes of both lists, when
        they are statements: what two of them have in common is kept for the other pairs of functions."""
        rows, columns = len(first), len(second)
        if rows * columns > MAXIMUM_CELLS:
            return self.anchored_alignment(first, second, marks)
        if rows == 1 or columns == 1:
            return self.best_of_one(first, second)
        # best[row][column]: the largest sum of what stands from there on. It never grows from one column to the next, so a row where
        # nothing wins is the row below it, and one that wins changes the columns before it up to the first that has as much already
        best, value, partners = [[0] * (columns + 1)] * (rows + 1), {}, {}
        for row in range(rows - 1, -1, -1):
            below = current = best[row + 1]
            node, won, start = first[row], 0, columns    # won: the best sum of this row so far, written down for start and after it
            has_result = is_result(node)
            near = partners.get((node.kind, has_result))
            if near is None:
                near = partners[node.kind, has_result] = [column for column in range(columns - 1, -1, -1) if second[column].kind == node.kind
                                                          or has_result and is_result(second[column])]
            known = kept_gains(marks[0][row]) if marks else {}   # of arguments: only for this row
            for column in near:
                other, rest = second[column], below[column + 1]
                least = max(below[column], won) - rest
                if min(node.size, other.size) < least:   # no likeness is enough
                    continue
                mark = marks[1][column] if marks else column
                gain = known.get(mark)
                if gain is None:
                    gain = self.most_gain(node, other)
                    if 0 < gain < least:
                        continue                           # it does not win here, elsewhere it may
                    gain = known[mark] = self.gain(node, other) if gain > 0 else gain   # a bound below 1 never wins
                if gain <= 0 or gain < least:
                    continue
                value[row, column] = gain
                if gain > least:
                    if current is below:
                        current = below[:]
                    for place in range(start - 1, column, -1):
                        if below[place] >= won:
                            break
                        current[place] = won
                    won, start = gain + rest, column + 1
            for place in range(start - 1, -1, -1):
                if below[place] >= won:
                    break
                current[place] = won
            best[row] = current
            if marks:
                _gain_count[0] += len(known)
        pairs, row, column = {}, 0, 0
        while row < rows and column < columns:
            if (row, column) in value and best[row][column] == value[row, column] + best[row + 1][column + 1]:
                pairs[row] = column
                row, column = row + 1, column + 1
            elif best[row][column] == best[row + 1][column]:
                row += 1
            else:
                column += 1
        return pairs

    def best_of_one(self, first, second):
        """best_alignment when one side has a single node: the first one with the largest gain stands against it."""
        most, chosen = 0, {}
        for row, node in enumerate(first):
            for column, other in enumerate(second):
                if (node.kind == other.kind or is_result(node) and is_result(other)) and min(node.size, other.size) > most \
                        and (node.key == other.key or self.most_gain(node, other) > most):
                    gain = self.gain(node, other)
                    if gain > most:
                        most, chosen = gain, {row: column}
        return chosen

    def anchored_alignment(self, first, second, marks=None):
        """The same for two long lists: a part that is equal and stands once on each side stays where it is, only what is
        between two of them is compared. Between two of them too long without one: only equal parts from both ends."""
        anchors = common_anchors([node.key for node in first], [node.key for node in second])
        pairs, row, column = {}, 0, 0
        for next_row, next_column in [*anchors, (len(first), len(second))]:
            own, other = first[row:next_row], second[column:next_column]
            if len(own) * len(other) <= MAXIMUM_CELLS:
                inner = self.best_alignment(own, other, marks and (marks[0][row:next_row], marks[1][column:next_column]))
            else:
                same = equal_start(own, other)
                end = equal_start(own[same:][::-1], other[same:][::-1])
                inner = {**{index: index for index in range(same)},
                         **{len(own) - index: len(other) - index for index in range(1, end + 1)}}
                self.is_cut = True
            pairs.update({row + index: column + other_index for index, other_index in inner.items()})
            if next_row < len(first):
                pairs[next_row] = next_column
            row, column = next_row + 1, next_column + 1
        return pairs

    def align(self):
        own_nodes, other_nodes = [head.node for head in self.own_heads], [head.node for head in self.other_heads]
        start, shorter = 0, min(len(own_nodes), len(other_nodes))
        while start < shorter and own_nodes[start].key == other_nodes[start].key:
            start += 1
        pairs = {index: index for index in range(start)}
        pairs.update({row + start: column + start for row, column in
                      self.best_alignment(own_nodes[start:], other_nodes[start:], (self.own_marks[start:], self.other_marks[start:])).items()})
        taken = set(pairs.values())
        free = [index for index in range(len(other_nodes)) if index not in taken]
        if len(free) * (len(own_nodes) - len(pairs)) > MAXIMUM_CELLS:
            free, self.is_cut = [], True
        for index, node in enumerate(own_nodes) if free else ():   # the same statement in another place
            if index in pairs or node.size <= SAVED_PER_HOLE:
                continue
            best_share, best_index = 0, None
            for other_index in free:
                other = other_nodes[other_index]
                if other.kind != node.kind or 2 * min(node.size, other.size) < max(MOVED_SHARE, best_share) * (node.size + other.size):
                    continue
                common, holes = self.weigh(node, other)
                share = 2 * common / (node.size + other.size)
                if share >= MOVED_SHARE and holes <= 1 and share > best_share:
                    best_share, best_index = share, other_index
            if best_index is not None:
                pairs[index] = best_index
                free.remove(best_index)
        return pairs

    # ---- the template itself ----
    def collected(self, own_index, other_index):
        same = Same(own_index, other_index)
        self.collect(self.own_heads[own_index].node, self.other_heads[other_index].node, same)
        return same

    def collect(self, own, other, same):
        if own.kind != other.kind:
            if is_result(own) and is_result(other):
                same.result_hole = Hole(Word(own.kind, "", own.line), Word(other.kind, "", other.line))
                self.collect(own.kids[-1], other.kids[-1], same)
            elif own.kind == "local" and self.stands_for(own, other):
                same.own_done.setdefault(self.own_values[own.value][0], Hole(own, other))
                same.own_shared, same.other_shared = same.own_shared + 1, same.other_shared + other.size
            elif other.kind == "local" and self.stands_for(own, other):
                same.other_done.setdefault(self.other_values[other.value][0], Hole(own, other))
                same.own_shared, same.other_shared = same.own_shared + own.size, same.other_shared + 1
            else:
                for first, second in self.one_condition_more(own, other) or [(own, other)]:
                    if first is None or second is None or (first, second) == (own, other):
                        same.holes.append(Hole(first, second))
                    else:
                        self.collect(first, second, same)
            return
        if own.kind == "local":
            same.own_shared, same.other_shared = same.own_shared + 1, same.other_shared + 1
            same.names[own.value, other.value] += 1
            return
        if own.value == other.value:
            same.own_shared, same.other_shared = same.own_shared + 1, same.other_shared + 1
            if own.kind in WORD_KINDS:
                same.words.add((own.kind, own.value))
        elif own.kids:
            same.holes.append(Hole(Word(own.kind, own.value, own.line), Word(other.kind, other.value, other.line)))
        else:
            same.holes.append(Hole(own, other))
        for first, second in self.kid_pairs(own, other):
            if first is None or second is None:
                same.holes.append(Hole(first, second))
            else:
                self.collect(first, second, same)

    def summary(self, chosen, own_inside, other_inside):
        """The Region of the chosen pairs. own_inside, other_inside: indexes of all statements of each side that stand in it:
        one without a pair is a place that differs, so nothing in these lines is left unsaid."""
        region = Region()
        own_done, other_done = self.own_done.intersection(own_inside), self.other_done.intersection(other_inside)
        own_shared = sum(same.own_shared for same in chosen) + sum(self.own_heads[index].node.size for index in own_done)
        other_shared = sum(same.other_shared for same in chosen) + sum(
            self.other_heads[index].node.size for index in other_done)
        holes = [hole for same in chosen for hole in same.holes]
        # the caller of the shared function keeps its result: no difference for the last statement
        holes.extend(same.result_hole for same in chosen[:-1] if same.result_hole)
        holes.extend(Hole(node, None) for node in unpaired_runs(
            self.own_heads, own_done.union(same.own_index for same in chosen), own_inside))
        holes.extend(Hole(None, node) for node in unpaired_runs(
            self.other_heads, other_done.union(same.other_index for same in chosen), other_inside))
        for same in chosen:   # a value from above these statements: the shared function gets it as a parameter
            holes.extend(hole for index, hole in same.own_done.items() if index not in own_inside)
            holes.extend(hole for index, hole in same.other_done.items() if index not in other_inside)
        holes.extend(changed_on_both_sides(self.own_heads, self.own_values, own_done, self.pairs))
        holes.extend(changed_on_both_sides(self.other_heads, self.other_values, other_done, self.back))
        holes.extend(self.moved_conditions(chosen))
        holes.extend(mixed_names(chosen))
        holes.extend(self.other_writers(chosen))
        region.holes = different_places(holes)
        region.saved = min(own_shared, other_shared) - SAVED_PER_HOLE * len(region.holes)
        region.own_share, region.other_share = own_shared / self.own_size, other_shared / self.other_size
        region.words = set().union(*[same.words for same in chosen])
        region.statements, region.is_reordered = len(chosen), self.are_reordered(chosen)
        region.own_lines = lines_of(self.own_heads, own_done.union(same.own_index for same in chosen))
        region.other_lines = lines_of(self.other_heads, other_done.union(same.other_index for same in chosen))
        return region

    def other_writers(self, chosen):
        """One name stands against two: x = a, x = b against x = a, y = b is a name used again, when each statement reads
        what the same statement wrote on both sides. Else one side goes on with the old value. Two parameters are never
        one: send(a or b) is not send(a or a)."""
        partners = collections.defaultdict(set)
        for own, other in {names for same in chosen for names in same.names}:
            partners["own", own].add(other)
            partners["other", other].add(own)
        if all(len(names) == 1 for names in partners.values()):
            return []
        found, given = {}, collections.Counter()   # given: pairs of names nothing wrote before
        for same in chosen:
            for own, other in same.names:
                if len(partners["own", own]) == len(partners["other", other]) == 1:
                    continue
                own_places, other_places = self.own_writes.get(own, ()), self.other_writes.get(other, ())
                if same.own_index in own_places and same.other_index in other_places:
                    continue   # this statement writes both
                writer = max((index for index in own_places if index < same.own_index), default=None)
                other_writer = max((index for index in other_places if index < same.other_index), default=None)
                if writer is other_writer is None:
                    given[own, other] += same.names[own, other]
                # a writer without a pair is a place that differs by itself
                if self.pairs.get(writer, other_writer) != other_writer or self.back.get(other_writer, writer) != writer:
                    found.setdefault((own, other), Hole(Word("written", own, self.own_heads[same.own_index].node.line),
                                                        Word("written", other, self.other_heads[same.other_index].node.line)))
        own_known, other_known = {}, {}
        for own, other in sorted(given, key=lambda names: (-given[names], names)):
            if own_known.setdefault(own, other) != other or other_known.setdefault(other, own) != own:
                found.setdefault((own, other), Hole(Word("local", own), Word("local", other)))
        return list(found.values())

    def best_region(self, whole):
        """The run of pairs in order that saves most: each pair adds its nodes in common, a place that differs and
        each statement skipped between two pairs takes some away."""
        in_order, last = [], -1
        for same in self.same:
            if same.other_index > last:
                in_order.append(same)
                last = same.other_index
        best, total, start = (0, 0, 0), 0, 0
        for position, same in enumerate(in_order):
            if total <= 0:
                total, start = 0, position
            else:
                previous = in_order[position - 1]
                total -= skipped_cost(self.own_heads, previous.own_index, same.own_index, self.own_done) \
                    + skipped_cost(self.other_heads, previous.other_index, same.other_index, self.other_done)
                if total <= 0:
                    total, start = 0, position
            total += min(same.own_shared, same.other_shared) - REGION_HOLE_COST * len(different_places(same.holes))
            if total > best[0]:
                best = (total, start, position + 1)
        chosen = in_order[best[1]:best[2]]
        if not chosen:
            return None
        own_range, other_range = (chosen[0].own_index, chosen[-1].own_index + 1), (
            chosen[0].other_index, chosen[-1].other_index + 1)
        with_values = widened(own_range, [index for same in chosen for index in same.own_done]), widened(
            other_range, [index for same in chosen for index in same.other_done])
        regions = [whole, self.region_between(own_range, other_range)]
        if with_values != (own_range, other_range):
            regions.append(self.region_between(*with_values))
        extra = REGION_HOLE_COST - SAVED_PER_HOLE
        return max(regions, key=lambda region: region.saved - extra * len(region.holes))

    def region_between(self, own_range, other_range):
        """The Region of the source lines of these statements (start, end): of all pairs in them, also those in another
        order, and of all statements in them that have none. What a guard clause does stands behind all the rest (if not ok:
        raise is "if ok: the rest, else raise"), its lines are where the guard is."""
        own_inside, other_inside = within_lines(self.own_heads, *own_range), within_lines(self.other_heads, *other_range)
        return self.summary([same for same in self.same if same.own_index in own_inside and same.other_index in other_inside],
                            own_inside, other_inside)

    def is_next(self, same, following):
        """Do the statements of following come right after those of same on both sides? What only gives a name the value the other
        side has written out stands in nobody's way."""
        return following.other_index > same.other_index \
            and all(index in self.own_done for index in range(same.own_index + 1, following.own_index)) \
            and all(index in self.other_done for index in range(same.other_index + 1, following.other_index))

    def same_of(self, other_index):
        """The pair of this statement of the existing code, None when it has none."""
        own_index = self.back.get(other_index)
        return next((same for same in self.same if same.own_index == own_index), None) if own_index is not None else None

    def pairs_in(self, own_lines, other_lines):
        """Pairs of statements that start in these lines (first, last) of each side."""
        return [same for same in self.same if own_lines[0] <= self.own_heads[same.own_index].node.line <= own_lines[1]
                and other_lines[0] <= self.other_heads[same.other_index].node.line <= other_lines[1]]

    def hull(self, chosen, with_values):
        """((first, last) line of these statements, the same of the other side). with_values: also of the statements that
        give a name the value the other side has written out."""
        sides = ((self.own_heads, {same.own_index for same in chosen}, [same.own_done for same in chosen]),
                 (self.other_heads, {same.other_index for same in chosen}, [same.other_done for same in chosen]))
        found = []
        for heads, indexes, done in sides:
            nodes = [heads[index].node for index in indexes.union(*done if with_values else ())]
            found.append((min(map(first_line, nodes)), max(node.line if node.blocks else node.end_line for node in nodes)))
        return found

    def region_of_lines(self, own_lines, other_lines, are_equal=False):
        """The Region of these source lines, whatever stands in them. are_equal: the texts are known to be the same, so the
        statements are also read in their order: a repeated one has its pair elsewhere."""
        own_inside, other_inside = ([index for index, head in enumerate(heads) if lines[0] <= head.node.line <= lines[1]]
                                    for heads, lines in ((self.own_heads, own_lines), (self.other_heads, other_lines)))
        region = self.summary([same for same in self.same if same.own_index in own_inside and same.other_index in other_inside],
                              own_inside, other_inside)
        if are_equal and region.holes and len(own_inside) == len(other_inside):
            in_order = self.summary(list(map(self.collected, own_inside, other_inside)), own_inside, other_inside)
            in_order.saved = min(in_order.saved, sum(self.own_heads[index].node.size for index in own_inside))
            region = min(region, in_order, key=lambda region: len(region.holes))
        region.own_lines, region.other_lines = own_lines, other_lines
        return region

    def are_reordered(self, chosen):
        """open(); close() against close(); open(). Of rows = [], total = 0 nobody can tell the order."""
        chosen = sorted(chosen, key=lambda same: same.own_index)
        if all(one.other_index < following.other_index for one, following in zip(chosen, chosen[1:])):
            return False
        by_block = collections.defaultdict(list)   # the branches of an if stand in one order or the other
        for same in chosen:
            own, other = self.own_heads[same.own_index], self.other_heads[same.other_index]
            by_block[own.parent, own.branch, other.parent, other.branch].append(same)
        return any(one.other_index > following.other_index and self.is_order_seen(one.own_index, following.own_index)
                   for block in by_block.values() for one, following in itertools.combinations(block, 2))

    def is_order_seen(self, first, second):
        """One does something outside and the other one too, or it reads there: old = self.total; self.add(price). Or one of them
        writes a name the other one uses: total += price; save(total)."""
        if self.known_work is None:   # [does something outside, names it writes, names in it, reads outside]; a loop does what the statements in it do
            self.known_work = [[has_an_effect(head.node), set(), set(local_names(head.node)), reads_what_others_write(head.node)] for head in self.own_heads]
            for name, indexes in self.own_writes.items():
                for index in indexes:
                    self.known_work[index][1].add(name)
            for index in range(len(self.own_heads) - 1, -1, -1):
                if self.own_heads[index].parent >= 0:
                    outer = self.known_work[self.own_heads[index].parent]
                    outer[0] = outer[0] or self.known_work[index][0]
                    outer[1] |= self.known_work[index][1]
                    outer[2] |= self.known_work[index][2]
                    outer[3] = outer[3] or self.known_work[index][3]
        one, other = self.known_work[first], self.known_work[second]
        return one[0] and (other[0] or other[3]) or other[0] and one[3] or not one[1].isdisjoint(other[2]) or not other[1].isdisjoint(one[2])

    def moved_conditions(self, chosen):
        """Statements that run under different tests: "if paid: ship()" against ship() after the if."""
        found = {}
        own_known, other_known = {same.own_index: same.other_index for same in chosen}, {
            same.other_index: same.own_index for same in chosen}

        def owner(heads, index, known):   # the nearest test or loop above the statement that has a pair
            branch, parent = heads[index].branch, heads[index].parent
            while parent >= 0 and (parent not in known or heads[parent].node.kind not in CONDITION_KINDS):
                branch, parent = heads[parent].branch, heads[parent].parent
            return parent, branch if parent >= 0 else ""
        for own_index, other_index in own_known.items():
            own_owner = owner(self.own_heads, own_index, own_known)
            other_owner = owner(self.other_heads, other_index, other_known)
            if (own_known.get(own_owner[0], -1), own_owner[1]) != other_owner:
                found.setdefault((own_owner, other_owner), Hole(
                    Word("place", "", self.own_heads[own_index].node.line),
                    Word("place", "", self.other_heads[other_index].node.line)))
        return list(found.values())


SIDES_KEPT = 4096
_sides = collections.OrderedDict()   # id of the statements -> (statements, their side): a function is compared with many others


def side_of(steps):
    """[statements in one list, writes_of, values_of_names, nodes, marks_of] of one function, and its labels_of when they were
    asked for."""
    known = _sides.get(id(steps))
    if known is None or known[0] is not steps:
        heads = flat_heads(steps)
        writes = writes_of(heads)
        values = values_of_names(heads, writes)
        known = _sides[id(steps)] = steps, [heads, writes, values, sum(head.node.size for head in heads) or 1, marks_of(heads, values)]
        if len(_sides) > SIDES_KEPT:
            _sides.popitem(last=False)
    return known[1]


GAINS_KEPT = 1_000_000
_gains, _gain_count = {}, [0]   # mark of a statement -> {mark of another one: Match.gain, or a bound of it below 1}; how many
_sides_made = itertools.count()


def kept_gains(mark):
    """What the statement has in common with the others it was compared with, in this pair of functions and in the ones before.
    The caller adds the length of the answer to _gain_count when it is done with it."""
    if _gain_count[0] > GAINS_KEPT:
        _gains.clear()
        _gain_count[0] = 0
    known = _gains.setdefault(mark, {})
    _gain_count[0] -= len(known)
    return known


def forget():
    """At the end of a search: the functions it compared and what it kept of them."""
    _sides.clear()
    _gains.clear()
    _gain_count[0] = 0


def marks_of(heads, values):
    """A number for each statement: Match.gain of two statements hangs on nothing else. Its key says all but what its local
    variables stand for (Match.stands_for), so the marks of their values are in the number. A variable whose value reads the
    variable itself has a mark no other function has."""
    known, pending, serial = {}, set(), next(_sides_made)

    def mark_of_name(name):
        if name in known:
            return known[name]
        if name not in values:
            return 0
        if name in pending:
            return hash((serial, name))
        pending.add(name)
        known[name] = mark_of(values[name][1])
        pending.discard(name)
        return known[name]

    def mark_of(node):
        return hash((node.key, *map(mark_of_name, local_names(node))))
    return [mark_of(head.node) for head in heads]


def nodes_of(steps):
    return side_of(steps)[3]


def labels_of(steps):
    """Counter of the labels of all nodes of one function; a local variable has no name."""
    known = side_of(steps)
    if len(known) == 5:
        labels, waiting = collections.Counter(), [head.node for head in known[0]]
        while waiting:
            node = waiting.pop()
            labels["local" if node.kind == "local" else (node.kind, node.value)] += 1
            waiting.extend(node.kids)
        known.append(labels)
    return known[5]


def most_shared(steps, other_steps):
    """No less than the nodes of each side any part of Match(steps, other_steps) can share: a node is shared when its label stands on
    the other side too, or when it is a local variable, or the assignment that gives one the value the other side has written out. In such
    a value f(a, size=b) is f(a, b), and the name of the argument counts with it."""
    own, other = labels_of(steps), labels_of(other_steps)
    return [sum(count for label, count in labels.items() if label in others or label == "local" or label[0] in ("assign", "kw"))
            for labels, others in ((own, other), (other, own))]


def most_coverage(steps, other_steps):
    """No less than Match(steps, other_steps).coverage."""
    return sum(most_shared(steps, other_steps)) / (nodes_of(steps) + nodes_of(other_steps))


def equal_start(first, second):
    """So many nodes at the start of both lists are equal."""
    return next((index for index, (own, other) in enumerate(zip(first, second)) if own.key != other.key),
                min(len(first), len(second)))


def common_anchors(first, second):
    """[(index in first, index in second)] of the keys that stand once in each list, the longest run in the same order."""
    counts, others = collections.Counter(first), collections.Counter(second)
    places = {key: index for index, key in enumerate(second)}
    pairs = [(index, places[key]) for index, key in enumerate(first) if counts[key] == others[key] == 1]
    ends, last, before = [], [], {}   # ends[n]: the smallest end of a run of n + 1 pairs
    for position, (_, place) in enumerate(pairs):
        length = bisect.bisect_left(ends, place)
        ends[length:length + 1], last[length:length + 1] = [place], [position]
        before[position] = last[length - 1] if length else None
    chosen, position = [], last[-1] if last else None
    while position is not None:
        chosen.append(pairs[position])
        position = before[position]
    return chosen[::-1]


def is_same_code(steps, other_steps):
    """No difference but the names of local variables, the layout and the ways to write the same."""
    match = Match(steps, other_steps)
    return not match.holes and match.own_share == match.other_share == 1


def new_places(change, now, before):
    """What a change of a function added to the differences from its copy, inside the lines that were the copy. A place
    that differed already is what makes the two two, and a statement nobody changed is no difference of this change, even
    when it stands against another one now. change: Match of the new version with the old one; now, before: Match of the
    new and of the old version with the copy."""
    first, last = before.region.other_lines
    kept = {same.own_index: same.other_index for same in change.same if not same.holes}   # new version -> old version
    kept_old = set(kept.values())

    def is_inside(index):
        return first <= now.other_heads[index].node.line <= last

    def side(hole):
        node = hole.own if hole.other is None else hole.other
        return hole.other is None, node.kind, node.value, node.key

    def own_runs(match):
        """Statements in a row the copy has not got: (their indexes, the statements of the copy before and after)."""
        paired, runs = match.own_done.union(match.pairs), []
        for index in range(len(match.own_heads)):
            if index in paired:
                continue
            if index == 0 or index - 1 in paired:
                runs.append([])
            runs[-1].append(index)
        return [(run, (match.pairs.get(max((index for index in match.pairs if index < run[0]), default=None)),
                       match.pairs.get(min((index for index in match.pairs if index > run[-1]), default=None)))) for run in runs]

    def was_the_same(same):   # one statement, but for one place at most, and the change did not bring them closer
        index = before.back.get(same.other_index)
        if index is None:
            return False
        old = before.own_heads[index].node, before.other_heads[same.other_index].node
        return before.weigh(*old)[1] <= 1 and before.gain(*old) > now.gain(
            now.own_heads[same.own_index].node, now.other_heads[same.other_index].node)
    known = {(same.other_index, side(hole)) for same in before.same for hole in same.holes}
    changed = [same for same in now.same if is_inside(same.other_index) and same.own_index not in kept]
    places = [hole for same in changed if was_the_same(same) for hole in same.holes
              if (same.other_index, side(hole)) not in known]
    # statements the change added between two statements of the copy, where there were none
    known_runs = {near for _, near in own_runs(before)}
    for run, near in own_runs(now):
        added = [index for index in run if index not in kept]
        if added and near not in known_runs and near != (None, None) and all(index is None or is_inside(index) for index in near):
            places.append(Hole(now.own_heads[added[0]].node, None))
    # statements the change took away
    has = now.other_done.union(now.back)
    gone = [index for index, old_index in sorted(before.back.items())
            if index not in has and old_index not in kept_old and is_inside(index)]
    places.extend(Hole(None, now.other_heads[index].node) for index in gone if index - 1 not in gone)
    # a statement that got under a test or out of it, a name that got another meaning
    moved = {hole.own.line for hole in change.moved_conditions(change.same)}
    places.extend(hole for hole in now.moved_conditions(now.same) if hole.own.line in moved and any(
        now.other_heads[same.other_index].node.line == hole.other.line and is_inside(same.other_index) for same in now.same))
    names = {pair for same in changed for pair in same.names}
    mixed = {hole.other.value for hole in mixed_names(before.same)}
    places.extend(hole for hole in mixed_names(now.same)
                  if (hole.own.value, hole.other.value) in names and hole.other.value not in mixed)
    return different_places(places)


def mixed_names(chosen):
    """A local name stands for another one than in the rest of the function: swapped arguments, another variable."""
    names, best_own, best_other = collections.Counter(), {}, {}
    for same in chosen:
        names.update(same.names)
    for (own, other), _ in names.most_common():
        if own not in best_own and other not in best_other:
            best_own[own], best_other[other] = other, own
    return [Hole(Word("local", own), Word("local", other)) for own, other in names
            if best_own.get(own) != other and own in best_own and other in best_other]


def skipped_cost(heads, first, last, done):
    """Statements between two pairs: one place that differs, and a part of their size (a long piece in the middle makes
    two regions)."""
    skipped = [heads[index].node.size for index in range(first + 1, last) if index not in done]
    return REGION_HOLE_COST + sum(skipped) / 4 if skipped else 0


def within_lines(heads, start, end):
    """Indexes of all statements in the source lines of the statements start to end."""
    chosen = [heads[index].node for index in range(start, end)]
    first, last = min(node.line for node in chosen), max(node.line for node in chosen)
    return {index for index, head in enumerate(heads) if first <= head.node.line <= last}


def widened(statements, indexes):
    """The range (start, end) with these statements in it too."""
    return min([statements[0], *indexes]), max([statements[1], *(index + 1 for index in indexes)])


def lines_of(heads, indexes):
    """(first, last) line of the statements; an if or a loop counts by its head when a part of its body is outside."""
    if not indexes:
        return 0, 0
    chosen = set(indexes)
    last = 0
    for index in indexes:
        node, position = heads[index].node, index + 1
        while position < len(heads) and heads[position].parent >= index and position in chosen:   # its body comes right after it
            position += 1
        is_whole = position == len(heads) or heads[position].parent < index
        last = max(last, node.end_line if is_whole else node.line)
    return min(first_line_of(heads[index]) for index in indexes), last


def first_line_of(head):
    """first_line of a statement, kept: every region of every pair the function is in asks for it."""
    if head.first_line is None:
        head.first_line = first_line(head.node)
    return head.first_line


def first_line(node):
    """A statement holds the values of temporary names from the lines above it."""
    return min([node.line, *[line for line in map(first_line, node.kids) if line]])


MAKES_A_VALUE = {"len", "str", "int", "float", "bool", "list", "dict", "set", "frozenset", "tuple", "defaultdict", "Counter", "OrderedDict", "deque", "sorted", "min",
                 "max", "sum", "abs", "round", "range", "enumerate", "zip", "isinstance", "repr", "type"}


def reads_what_others_write(node):
    return node.kind in ("attr", "item") or node.kind == "global" and node.value not in MAKES_A_VALUE or any(map(reads_what_others_write, node.kids))


def has_an_effect(node):
    """It calls something that may work elsewhere, or writes to a thing others see too: an attribute, an item."""
    targets = {"assign": node.kids[:-1], "augment": node.kids[:1], "delete": node.kids}.get(node.kind, ())
    pending = [node]
    while pending:
        one = pending.pop()
        if one.kind == "call" and not (one.kids and one.kids[0].kind == "global" and one.kids[0].value in MAKES_A_VALUE):
            return True
        pending.extend(one.kids)
    pending = list(targets)
    while pending:
        one = pending.pop()
        if one.kind in ("attr", "item"):
            return True
        pending.extend(one.kids)
    return False


def writes_of(heads):
    """Local name -> indexes of the statements that write it."""
    written = collections.defaultdict(list)
    for index, head in enumerate(heads):
        node = head.node
        targets = {"assign": node.kids[:-1], "augment": node.kids[:1], "for": node.kids[:1], "with": node.kids[1:],
                   "except": node.kids[1:], "def": node.kids[:2]}.get(node.kind, ())
        for name in {name for target in targets for name in local_names(target)}:
            written[name].append(index)
    return written


def values_of_names(heads, written):
    """Local name -> (index of the statement, its value, indexes of the later statements that write the name), for the
    names that get their first value by a plain assignment."""
    values, seen = {}, set()
    for index, head in enumerate(heads):
        node = head.node
        name = assigned_name(node)
        inside = local_names(node.kids[1]) if name else ()
        if name and name not in seen and name not in inside:
            values[name] = (index, node.kids[1])   # else a parameter written again: rows = rows.filter(a)
        seen.update(local_names(node))
    return {name: (index, value, [later for later in written[name] if later != index])
            for name, (index, value) in values.items() if value.size > 1}


def changed_on_both_sides(heads, values, done, paired):
    """Places that differ: the other side has the first value of a name written out, and yet a later statement that
    changes the name has a pair there. Then that pair changes something else."""
    return [Hole(heads[index].node, None) for index, _, later in values.values()
            if index in done and any(position in paired for position in later)]


def local_names(node):
    if node.kind == "local":
        return [node.value]
    return [name for kid in node.kids for name in local_names(kid)]


def pairs_by(first, second, key_of):
    """Kids with equal keys together, the rest in order."""
    waiting = collections.defaultdict(collections.deque)
    for index, node in enumerate(second):
        waiting[key_of(node)].append(index)
    pairs, left, taken = [], [], set()
    for node in first:
        same = waiting.get(key_of(node))
        if same:
            taken.add(same[0])
            pairs.append((node, second[same.popleft()]))
        else:
            left.append(node)
    rest = [node for index, node in enumerate(second) if index not in taken]
    for index in range(max(len(left), len(rest))):
        pairs.append((left[index] if index < len(left) else None, rest[index] if index < len(rest) else None))
    return pairs


def unpaired_runs(heads, paired, inside):
    """The first statement of each run of statements without a pair: a run is one place."""
    inside = sorted(inside)
    return [heads[index].node for before, index in zip([None, *inside], inside)
            if index not in paired and (before is None or before in paired)]
