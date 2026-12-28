"""Statement tree of a function and its normal form for the search of copies (a module of clones/api.py).

A front end (clones/python.py) turns a function of its language into Step and Node objects; everything here and in
clones/graph.py, clones/match.py and clones/api.py is the same for every language.

Two functions that do the same work are often written differently: a guard clause or an if with an else, a loop that
appends or a comprehension, a temporary name or none, an f-string or format(). normal_steps() writes all of them one
way, so that the value graph and the common template compare work, not style.
"""
import collections
import hashlib

EXIT_KINDS = {"return", "raise", "continue", "break"}
MIRRORED = {"Gt": "Lt", "GtE": "LtE"}
OPPOSITE = {"Eq": "NotEq", "NotEq": "Eq", "Is": "IsNot", "IsNot": "Is", "In": "NotIn", "NotIn": "In"}
NEGATIVE = {"NotEq", "IsNot", "NotIn", "LtE", "not", "or"}   # a test of these kinds is asked the other way round
SYMMETRIC = {"Eq", "NotEq", "Is", "IsNot"}
COMPARISONS = SYMMETRIC | {"In", "NotIn", "Lt", "LtE"}
SIMPLE_VALUES = {"const", "local", "global", "attr"}   # reading them does nothing else
ONE_TAIL_BRANCHES = {"loop": "continue", "def": "return", "class": ""}   # what falling off the end of the branch means
YES_OR_NO = {"exists", "startswith", "endswith", "isinstance", "issubclass", "hasattr", "callable", "any", "all", "bool"}
YES_OR_NO_PREFIXES = ("is_", "has_", "can_", "are_")   # a property or method of this name answers True or False
MAXIMUM_ANSWER = 40   # nodes: the statements of a longer one say more than one expression
LABEL_IDS = {}


def label_id(text):
    """A number for a label that is the same in every process (hash() of a text is not), so features can be kept in a
    file. hash() of a tuple of numbers is the same in every process of one Python version."""
    known = LABEL_IDS.get(text)
    if known is None:
        known = LABEL_IDS[text] = int.from_bytes(
            hashlib.blake2b(text.encode("utf-8", "replace"), digest_size=7).digest(), "big")
    return known


class Node:
    """An expression or the head of a statement. key: equal for two nodes that differ only in names of local
    variables; size: nodes in it."""
    __slots__ = ("kind", "value", "kids", "line", "size", "key")

    def __init__(self, kind, value="", kids=(), line=0):
        self.kind, self.value, self.kids, self.line = kind, value, tuple(kids), line
        size, parts = 1, [label_id(kind if kind == "local" else kind + "\0" + value)]
        for kid in self.kids:
            size += kid.size
            parts.append(kid.key)
        self.size, self.key = size, hash(tuple(parts))


class Step(Node):
    """A statement: the node is its head (the test of an if, the target and the iterable of a loop), blocks are the
    statements under it: ((branch, [Step]), ...)."""
    __slots__ = ("blocks", "end_line")

    def __init__(self, kind, value="", kids=(), line=0, blocks=(), end_line=0):
        super().__init__(kind, value, kids, line)
        self.blocks, self.end_line = tuple(blocks), end_line or line


EMPTY = Node("empty")
NONE = Node("const", "None")


# ---- expressions a front end builds in one way ----
def joined(kind, kids, line):
    """a and b and c is one node, however it is bracketed."""
    flat = []
    for kid in kids:
        flat.extend(kid.kids if kid.kind == kind else (kid,))
    return flat[0] if len(flat) == 1 else Node(kind, "", flat, line)


def compared(kind, first, second, line):
    """a > b is b < a, None == a is a == None; the members of x in [1, 2] have no order."""
    if kind in ("In", "NotIn") and second.kind in ("list", "tuple", "set"):
        second = Node("set", "", second.kids, second.line)
    if kind in MIRRORED or kind in SYMMETRIC and first.kind == "const" and second.kind != "const":
        first, second, kind = second, first, MIRRORED.get(kind, kind)
    return Node(kind, "", (first, second), line)


def negated(test):
    """The opposite test, in the positive words when there are some: not (a == b) is a != b."""
    kind, line = test.kind, test.line
    if kind == "not":
        return test.kids[0]
    if kind in OPPOSITE:
        return Node(OPPOSITE[kind], "", test.kids, line)
    if kind in ("Lt", "LtE"):
        return Node("LtE" if kind == "Lt" else "Lt", "", (test.kids[1], test.kids[0]), line)
    if kind in ("and", "or"):
        return Node("or" if kind == "and" else "and", "", [negated(kid) for kid in test.kids], line)
    if kind == "const" and test.value in ("True", "False"):
        return Node("const", "False" if test.value == "True" else "True", (), line)
    return Node("not", "", (test,), line)


def choice(test, chosen, other, line):
    """chosen if test else other"""
    if test.kind in NEGATIVE:
        test, chosen, other = negated(test), other, chosen
    return Node("choice", "", (test, chosen, other), line)


def glued_text(parts, line):
    """A text with values in it, however it is glued: f-string, format(), %, +, a template string. parts: str and
    Node in order."""
    words, values = [], []
    for part in parts:
        if isinstance(part, str):
            words.append(part)
        elif part.kind == "text":
            words.append(part.kids[0].value)
            values.extend(part.kids[1:])
        else:
            words.append("{}")
            values.append(part)
    words = Node("words", "".join(words), (), line)
    return Node("text", "", (words, *values), line)


# ---- reading and replacing names ----
def mentions(node, name):
    if node.kind == "local":
        return node.value == name
    return any(mentions(kid, name) for kid in node.kids)


def count_reads(node, name):
    return int(node.value == name) if node.kind == "local" else sum(count_reads(kid, name) for kid in node.kids)


def step_mentions(step, name):
    return mentions(step, name) or any(step_mentions(inner, name) for _, steps in step.blocks for inner in steps)


def step_count_reads(step, name):
    return sum(count_reads(kid, name) for kid in step.kids) + sum(
        step_count_reads(inner, name) for _, steps in step.blocks for inner in steps)


def with_value(node, name, value):
    """The node with every use of the name replaced by the value."""
    if node.kind == "local" and node.value == name:
        return value
    if not mentions(node, name):
        return node
    return Node(node.kind, node.value, [with_value(kid, name, value) for kid in node.kids], node.line)


def step_with_value(step, name, value):
    if not step_mentions(step, name):
        return step
    blocks = tuple((branch, [step_with_value(inner, name, value) for inner in steps]) for branch, steps in step.blocks)
    return Step(step.kind, step.value, tuple(with_value(kid, name, value) for kid in step.kids), step.line, blocks, step.end_line)


def does_more(node):
    """An expression that must run once only."""
    return node.kind in ("yield", "yieldfrom", "walrus") or any(map(does_more, node.kids))


def replaced(node, name, value):
    """The node with the one use of the name replaced by the value; None when the name is not there or is read in a
    place that runs many times or later (the element of a comprehension, a lambda)."""
    if node.kind == "local":
        return value if node.value == name else None
    if node.kind == "lambda" or not node.kids:
        return None
    if node.kind == "comp":
        clauses = [kid for kid in node.kids if kid.kind == "gen"]
        first = replaced(clauses[0].kids[1], name, value) if len(clauses) == 1 else None
        if first is None:
            return None
        clause = Node("gen", "", (clauses[0].kids[0], first, *clauses[0].kids[2:]), clauses[0].line)
        return Node("comp", node.value, (*node.kids[:-1], clause), node.line)
    for position, kid in enumerate(node.kids):
        new_kid = replaced(kid, name, value)
        if new_kid is not None:
            if node.kind == "call" and position == 1:
                function = node.kids[0]
                if len(node.kids) == 2 and new_kid.kind == "comp" and new_kid.value == "list" and function.kind == "global" \
                        and function.value in ("list", "tuple", "set"):
                    return Node("comp", function.value, new_kid.kids, new_kid.line)
                new_kid = read_once(function, new_kid)
            return Node(node.kind, node.value, (*node.kids[:position], new_kid, *node.kids[position + 1:]), node.line)
    return None


MAXIMUM_PLACES_OF_A_VALUE = 4   # more readers of one local value: nobody writes it out so many times
# a list made only to be read once by one of these is the same as the generator
READERS_OF_ONCE = {"sorted", "sum", "any", "all", "min", "max", "join"}


def read_once(function, argument):
    """The argument of a call; a list written out only for a call that reads it once is a generator: sorted([...])"""
    if argument.kind == "comp" and argument.value == "list" and function.kind in ("global", "attr") and function.value in READERS_OF_ONCE \
            and (function.kind == "global") == (function.value != "join"):
        return Node("comp", "", argument.kids, argument.line)
    return argument


def any_of(element, clauses, line):
    """any(a for x in rows if b) is any(b and a for x in rows)"""
    *clauses, last = clauses
    parts = [kid for test in (*last.kids[2:], element) for kid in (test.kids if test.kind == "and" else (test,))]
    test = joined("and", tuple(parts), line) if len(parts) > 1 else parts[0]
    return Node("call", "", (Node("global", "any", (), line), Node("comp", "", (test, *clauses, Node("gen", "", last.kids[:2], last.line)), line)), line)


def with_head(step, kids):
    return Step(step.kind, step.value, kids, step.line, step.blocks, step.end_line)


def assigned_name(step):
    """The local name a plain assignment writes, else ""."""
    return step.kids[0].value if step.kind == "assign" and len(step.kids) == 2 and step.kids[0].kind == "local" else ""


def tree_numbers(steps):
    """(nodes, statements, number of the whole tree) of a normal form."""
    nodes, count, keys = 0, 0, []
    for step in steps:
        nodes, count = nodes + step.size, count + 1
        keys.append(step.key)
        for _, inner in step.blocks:
            inner_nodes, inner_count, inner_key = tree_numbers(inner)
            nodes, count = nodes + inner_nodes, count + inner_count
            keys.append(inner_key)
    return nodes, count, hash(tuple(keys))


def always_exits(steps):
    """The last statement leaves the block: return, raise, continue, break, or an if whose two branches do."""
    if not steps:
        return False
    last = steps[-1]
    return last.kind in EXIT_KINDS or last.kind == "if" and all(always_exits(inner) for _, inner in last.blocks)


def is_yes_or_no(node):
    """Is the value True or False by its form or its name: a == b, not x, user.is_active, user.has_perm(x)?"""
    if node.kind in ("and", "or"):
        return all(map(is_yes_or_no, node.kids))
    is_call = node.kind == "call" and node.kids[0].kind in ("attr", "global")
    if is_call:
        node = node.kids[0]
    return node.kind in COMPARISONS or node.kind == "not" or node.kind in ("attr", "global") and (
        node.value.startswith(YES_OR_NO_PREFIXES) or is_call and node.value in YES_OR_NO)


def condition_of(steps):
    """A function that only answers yes or no as one expression, else None: if not user.is_active: return False; return
    user.pk == owner  ->  user.is_active and user.pk == owner."""
    if len(steps) != 1 or steps[0].kind not in ("return", "if"):
        return None
    step = steps[0]
    if step.kind == "return":
        return step.kids[0] if step.kids else None
    test, line, answers = step.kids[0], step.line, [condition_of(inner) for _, inner in step.blocks]
    if None in answers or len(answers) != 2 or not is_yes_or_no(test):
        return None
    chosen, rejected = answers
    constants = [answer.value if answer.kind == "const" else "" for answer in answers]
    if constants[1] in ("False", "True"):
        return joined("and", (test, chosen), line) if constants[1] == "False" else joined("or", (negated(test), chosen), line)
    if constants[0] in ("False", "True"):
        return joined("or", (test, rejected), line) if constants[0] == "True" else joined("and", (negated(test), rejected), line)
    return None


class NormalForm:
    """steps: the normal form of the statements of one function. loads, stores: how often each local name is read and
    written in the function (a parameter counts as written twice: it is never a temporary name). is_wide: with the
    rewritings that take statements away. They are only for the question whether two whole functions are equal: a part of a
    function is found by its statements."""

    def __init__(self, steps, loads, stores, is_wide=False):
        self.loads, self.stores, self.is_wide = collections.Counter(loads), stores, is_wide
        self.steps = self.block(steps, "return")
        answer = condition_of(self.steps)
        if answer is not None and len(self.steps) == 1 and self.steps[0].kind == "if" and answer.size <= MAXIMUM_ANSWER:
            self.steps = [Step("return", "", (answer,), self.steps[0].line, (), self.steps[0].end_line)]

    def block(self, steps, tail):
        """tail: what falling off the end of these statements means ("return" at the end of the function, "continue"
        at the end of a loop body, "" elsewhere): the same exit written out at this place says nothing."""
        result = []
        for position, step in enumerate(steps):
            rest = steps[position + 1:]
            if step.kind == "if":
                body, other = step.blocks[0][1], step.blocks[1][1]
                if rest and always_exits(body):   # a guard clause: the rest of the block is its other branch
                    other, rest = [*other, *rest], []
                elif rest and always_exits(other):
                    body, rest = [*body, *rest], []
                result.extend(self.condition(step, body, other, "" if rest else tail))
                if not rest:
                    break
            elif step.kind in EXIT_KINDS:
                if step.kids or step.kind != tail:
                    result.append(step)
                break
            elif step.blocks:
                blocks = [(branch, self.block(inner, ONE_TAIL_BRANCHES.get(branch, "" if rest else tail)))
                          for branch, inner in step.blocks]
                result.append(Step(step.kind, step.value, step.kids, step.line, blocks, step.end_line))
            else:
                result.append(step)
        return self.tidy(result)

    def condition(self, step, body, other, tail):
        before, test = [], step.kids[0]
        while test.kind == "walrus":
            before.append(Step("assign", "", test.kids, test.line))
            test = test.kids[0]
        if test.kind in COMPARISONS and test.kids[0].kind == "walrus":
            inner = test.kids[0]
            before.append(Step("assign", "", inner.kids, inner.line))
            test = Node(test.kind, "", (inner.kids[0], test.kids[1]), test.line)
        chosen, rejected = self.block(body, tail), self.block(other, tail)
        if test.kind in NEGATIVE:
            test, chosen, rejected = negated(test), rejected, chosen
        if test.kind == "const" and test.value == "False":
            return [*before, *rejected]
        return [*before, *self.branch(test, chosen, rejected, step.line, step.end_line)]

    @staticmethod
    def branch(test, chosen, rejected, line, end_line):
        """One if of finished blocks. An if inside another one with nothing beside it is one if with "and"."""
        if not chosen and not rejected:
            return [Step("do", "", (test,), line)] if test.kind == "call" else []
        if len(chosen) == 1 and chosen[0].kind == "if" and not rejected and not chosen[0].blocks[1][1]:
            test, chosen = joined("and", (test, chosen[0].kids[0]), line), chosen[0].blocks[0][1]
        if len(chosen) == 1 and len(rejected) == 1:
            first, second = chosen[0], rejected[0]
            if assigned_name(first) and assigned_name(first) == assigned_name(second):
                return [Step("assign", "", (first.kids[0], choice(test, first.kids[1], second.kids[1], line)), line, (),
                             end_line)]
            if first.kind == second.kind == "return" and first.kids and second.kids \
                    and first.kids[0].kind == second.kids[0].kind == "const":
                values = (first.kids[0].value, second.kids[0].value)
                if values in (("True", "False"), ("False", "True")):
                    return [Step("return", "", (test if values[0] == "True" else negated(test),), line, (), end_line)]
        return [Step("if", "", (test,), line, (("then", chosen), ("else", rejected)), end_line)]

    # ---- rewrites of a finished block ----
    def tidy(self, steps):
        steps = self.loops_as_comprehensions(steps)
        if self.is_wide:
            steps = self.sorted_in_place(self.filled_inside_with(steps))
        steps = self.defaults_as_choices(steps)
        steps = self.without_temporary_names(steps)
        steps = self.searches_as_calls(steps)
        if steps and steps[-1].kind == "return" and steps[-1].kids and steps[-1].kids[0].kind == "choice":
            last = steps[-1]
            test, chosen, other = last.kids[0].kids
            steps = [*steps[:-1], *self.branch(test, [Step("return", "", (chosen,), chosen.line or last.line)],
                                               [Step("return", "", (other,), other.line or last.line)], last.line,
                                               last.end_line)]
        return steps

    def loops_as_comprehensions(self, steps):
        """found = []; for x in rows: if x.ok: found.append(x.id)  ->  found = [x.id for x in rows if x.ok]"""
        result = []
        for step in steps:
            made = self.loop_as_comprehension(step, result) if step.kind == "for" else None
            result.append(made or step)
        return result

    def one_filtered_step(self, loop):
        """(the only statement of the loop, the tests it runs under), else (None, ()). A value the loop keeps in a local name
        stands at each place that reads it, as in a comprehension."""
        body, conditions = loop.blocks[0][1], ()
        if self.is_wide:
            body = self.without_kept_values(body)
        if len(loop.blocks) > 1 and loop.blocks[1][1]:
            return None, ()
        while len(body) == 1 and body[0].kind == "if":
            inner = body[0]
            chosen, rejected = inner.blocks[0][1], inner.blocks[1][1]
            if len(chosen) == len(rejected) == 1:   # one of two values is added
                values = [adds_to(steps[0]) if steps[0].kind == "do" else None for steps in (chosen, rejected)]
                if None in values or values[0][:2] != values[1][:2]:
                    return None, ()
                kids, value = chosen[0].kids[0].kids, choice(inner.kids[0], values[0][2][0], values[1][2][0], inner.line)
                return Step("do", "", (Node("call", "", (kids[0], value), inner.line),), inner.line), conditions
            if chosen and rejected:
                return None, ()
            test = inner.kids[0] if chosen else negated(inner.kids[0])
            conditions += tuple(test.kids) if test.kind == "and" else (test,)
            body = chosen or rejected
            if not self.is_wide:
                break
            body = self.without_kept_values(body)
        return (body[0], conditions) if len(body) == 1 else (None, ())

    def without_kept_values(self, body):
        """days = (today - row.day).days; if days > limit: found.append(days)  ->  the same with the value in both places"""
        while len(body) > 1 and assigned_name(body[0]):
            name, value, rest = assigned_name(body[0]), body[0].kids[1], body[1:]
            reads = sum(step_count_reads(step, name) for step in rest)
            if self.stores[name] != 1 or reads != self.loads[name] or not 0 < reads <= MAXIMUM_PLACES_OF_A_VALUE or does_more(value):
                break
            body = [step_with_value(step, name, value) for step in rest]
        return body

    def loop_as_comprehension(self, loop, before):
        """The loop as one statement, None when it does more. The empty list it starts from is taken out of "before";
        when that is not found, the loop adds to a list made elsewhere: found += [...]"""
        inner, conditions = self.one_filtered_step(loop)
        if inner is None or assigned_name(inner):
            return self.flag_as_call(loop, before)
        name, value, elements, clauses = "", "", (), ()
        added = adds_to(inner)
        if added is not None:
            name, value, elements = added
        elif self.is_wide and inner.kind == "augment" and inner.value == "Add" and inner.kids[0].kind == "local" and made_by_a_loop(inner.kids[1]):
            value, found = made_by_a_loop(inner.kids[1])   # the loop inside this one is written as one statement already
            name, clauses = inner.kids[0].value, [kid for kid in found if kid.kind == "gen"]
            elements = found[:-len(clauses)]
        elif inner.kind == "assign" and len(inner.kids) == 2 and inner.kids[0].kind == "item" \
                and inner.kids[0].kids[0].kind == "local":
            name, value, elements = inner.kids[0].kids[0].value, "dict", (inner.kids[0].kids[1], inner.kids[1])
        elif inner.kind == "augment" and inner.value == "Add" and inner.kids[0].kind == "local":
            name, value, elements = inner.kids[0].value, "sum", (inner.kids[1],)
        if not name or any(mentions(node, name) for node in (*elements, *clauses, *conditions, *loop.kids)):
            return None
        clause = Node("gen", "", (*loop.kids, *conditions), loop.line)
        made = Node("comp", "" if value == "sum" else value, (*elements, clause, *clauses), loop.line)
        if value == "sum":
            made = Node("call", "", (Node("global", "sum", (), loop.line), made), loop.line)
        for position in range(len(before) - 1, -1, -1):
            first = before[position]
            if assigned_name(first) == name:
                start = first.kids[1]
                if start.kind == "const" and start.value == "0" if value == "sum" else start.kind == value and not start.kids:
                    if value == "sum":
                        self.stores[name] -= 2   # total += x was counted as two places that write the name
                    elif inner.kind == "augment" and added is not None:
                        self.stores[name] -= 2
                    else:   # rows.append(x) was one more place that reads it, or two in the branches of an if
                        self.loads[name] -= 2 if loop.blocks[0][1][0].kind == "if" and all(steps for _, steps in loop.blocks[0][1][0].blocks) else 1
                    del before[position]
                    return Step("assign", "", (first.kids[0], made), first.line, (), loop.end_line)
                break
            if step_mentions(first, name):
                break   # else the empty list can as well be made after it
        return Step("augment", "Add", (Node("local", name, (), loop.line), made), loop.line, (), loop.end_line)

    def filled_inside_with(self, steps):
        """rows = []; with open(p) as f: rows += [...]; return rows  ->  with open(p) as f: return [...]"""
        result = []
        for step in steps:
            last = result[-1] if result else None
            if step.kind == "with":
                step = self.with_own_list(step, result)
            elif step.kind == "return" and last is not None and last.kind == "with" and last.blocks[0][1]:
                inner = last.blocks[0][1]
                name = assigned_name(inner[-1])
                if name and any(mentions(kid, name) for kid in step.kids):
                    inner = self.without_temporary_names([*inner, step])
                    result[-1] = Step("with", last.value, last.kids, last.line, (("with", inner),), step.end_line)
                    continue
            result.append(step)
        return result

    def with_own_list(self, step, before):
        """The with statement, where the collection it fills starts inside it; the empty one is taken out of "before"."""
        inner = step.blocks[0][1]
        for position, filled in enumerate(inner):
            if filled.kind != "augment" or filled.kids[0].kind != "local" or filled.kids[1].kind != "comp":
                continue
            name, made = filled.kids[0].value, filled.kids[1]
            start = next((index for index in range(len(before) - 1, -1, -1) if step_mentions(before[index], name)), None)
            if start is None or assigned_name(before[start]) != name or before[start].kids[1].kind != made.value or before[start].kids[1].kids \
                    or any(mentions(kid, name) for kid in step.kids) or any(step_mentions(other, name) for other in inner[:position]):
                continue
            self.loads[name] -= 1
            assigned = Step("assign", "", (filled.kids[0], made), filled.line, (), filled.end_line)
            del before[start]
            return Step("with", step.value, step.kids, step.line, (("with", [*inner[:position], assigned, *inner[position + 1:]]),), step.end_line)
        return step

    def sorted_in_place(self, steps):
        """rows = [...]; rows.sort(key=k)  ->  rows = sorted([...], key=k)"""
        result = []
        for step in steps:
            name = assigned_name(result[-1]) if result else ""
            call = step.kids[0] if step.kind == "do" else None
            if name and call is not None and call.kind == "call" and call.kids[0].kind == "attr" and call.kids[0].value == "sort" \
                    and call.kids[0].kids[0].kind == "local" and call.kids[0].kids[0].value == name and result[-1].kids[1].kind in ("comp", "list") \
                    and not any(mentions(kid, name) for kid in call.kids[1:]):
                target, value = result[-1].kids
                function = Node("global", "sorted", (), step.line)
                made = Node("call", "", (function, read_once(function, value), *call.kids[1:]), result[-1].line)
                result[-1] = Step("assign", "", (target, made), result[-1].line, (), step.end_line)
                self.loads[name] -= 1
                continue
            result.append(step)
        return result

    def flag_as_call(self, loop, before):
        """found = False; for x in rows: if x.ok: found = True; break  ->  found = any(x.ok for x in rows)"""
        body = loop.blocks[0][1]
        if len(body) != 1 or body[0].kind != "if" or len(loop.blocks) > 1 and loop.blocks[1][1]:
            return None
        chosen, rejected = body[0].blocks[0][1], body[0].blocks[1][1]
        steps, test = chosen or rejected, body[0].kids[0] if chosen else negated(body[0].kids[0])
        if len(steps) == 2 and steps[1].kind == "break":
            steps = steps[:1]
        return self.flag_of(loop, test, steps, before) if len(steps) == 1 and not (chosen and rejected) else None

    def flag_of(self, loop, test, steps, before):
        name, first = assigned_name(steps[0]), before[-1] if before else None
        if not name or first is None or assigned_name(first) != name or any(mentions(node, name) for node in (test, *loop.kids)):
            return None
        start, end = first.kids[1], steps[0].kids[1]
        if start.kind != "const" or end.kind != "const" or {start.value, end.value} != {"True", "False"}:
            return None
        clause = Node("gen", "", loop.kids, loop.line)
        made = any_of(test, (clause,), loop.line) if end.value == "True" else Node(
            "call", "", (Node("global", "all", (), loop.line), Node("comp", "", (negated(test), clause), loop.line)), loop.line)
        self.stores[name] -= 1
        del before[-1]
        return Step("assign", "", (first.kids[0], made), first.line, (), loop.end_line)

    @staticmethod
    def defaults_as_choices(steps):
        """size = 10; if big: size = 20  ->  size = 20 if big else 10"""
        result = []
        for step in steps:
            name = assigned_name(result[-1]) if step.kind == "if" and result else ""
            if name and result[-1].kids[1].kind in SIMPLE_VALUES and not mentions(step.kids[0], name):
                target, default = result[-1].kids
                chosen, rejected = step.blocks[0][1], step.blocks[1][1]
                branch = chosen or rejected
                if len(branch) == 1 and not (chosen and rejected) and assigned_name(branch[0]) == name \
                        and not mentions(branch[0].kids[1], name):
                    values = (branch[0].kids[1], default) if chosen else (default, branch[0].kids[1])
                    result[-1] = Step("assign", "", (target, choice(step.kids[0], *values, step.line)), result[-1].line,
                                      (), step.end_line)
                    continue
            result.append(step)
        return result

    def without_temporary_names(self, steps):
        """rows = load(x); return parse(rows)  ->  return parse(load(x)): a name written once and read once, by the
        next statement. rows = load(x); rows = sorted(rows)  ->  rows = sorted(load(x))."""
        result = []   # from the last statement to the first
        for step in reversed(steps):
            name = assigned_name(step) if result else ""
            if name and result[-1].kind != "while" and (
                    self.loads[name] == 1 and self.stores[name] <= 1
                    or assigned_name(result[-1]) == name and count_reads(result[-1].kids[1], name) == 1):
                head = self.head_with_value(result[-1], name, step.kids[1])
                if head is not None:
                    if assigned_name(result[-1]) == name:   # one of the two places that write it is gone
                        self.stores[name] -= 1
                        self.loads[name] -= 1
                    result[-1] = head
                    continue
            result.append(step)
        result.reverse()
        return result

    @staticmethod
    def head_with_value(step, name, value):
        for position in range(1 if assigned_name(step) else 0, len(step.kids)):
            new_kid = replaced(step.kids[position], name, value)
            if new_kid is not None:
                return with_head(step, (*step.kids[:position], new_kid, *step.kids[position + 1:]))
        return None

    def searches_as_calls(self, steps):
        """for x in rows: if x.ok: return True; return False  ->  return any(x.ok for x in rows)
        for x in rows: if x.ok: return x; return None  ->  return next((x for x in rows if x.ok), None)"""
        for position in range(max(0, len(steps) - 2), len(steps)):
            loop, after = steps[position], steps[position + 1:]
            if loop.kind != "for" or after and (after[0].kind != "return" or not after[0].kids):
                continue
            inner, conditions = self.one_filtered_step(loop)
            if inner is None or not conditions or inner.kind != "return" or not inner.kids:
                continue
            found, default, line = inner.kids[0], after[0].kids[0] if after else NONE, loop.line
            answers = (found.value, default.value) if found.kind == default.kind == "const" else ()
            if answers in (("True", "False"), ("False", "True")):
                test = joined("and", conditions, line)
                name, element = ("any", test) if answers[0] == "True" else ("all", negated(test))
                made = (Node("global", name, (), line),
                        Node("comp", "", (element, Node("gen", "", loop.kids, line)), line))
            else:
                clause = Node("gen", "", (*loop.kids, *conditions), line)
                made = (Node("global", "next", (), line), Node("comp", "", (found, clause), line), default)
            return [*steps[:position], Step("return", "", (Node("call", "", made, line),), line, (),
                                            (after or [loop])[-1].end_line)]
        return steps


def adds_to(step):
    """(name, kind of the collection, (what is added,)) of rows.append(x), rows.add(x) and rows += [x], else None."""
    if step.kind == "augment" and step.value == "Add" and step.kids[0].kind == "local" and step.kids[1].kind == "list" \
            and len(step.kids[1].kids) == 1 and step.kids[1].kids[0].kind != "star":
        return step.kids[0].value, "list", step.kids[1].kids
    if step.kind != "do" or step.kids[0].kind != "call":
        return None
    function, *arguments = step.kids[0].kids
    if function.kind == "attr" and function.value in ("append", "add") and function.kids[0].kind == "local" \
            and len(arguments) == 1 and arguments[0].kind not in ("kw", "star"):
        return function.kids[0].value, "list" if function.value == "append" else "set", (arguments[0],)
    return None


def made_by_a_loop(node):
    """(kind of the collection or "sum", parts of the comprehension) of what loop_as_comprehension made, else None."""
    if node.kind == "comp" and node.value in ("list", "set", "dict"):
        return node.value, node.kids
    if node.kind == "call" and len(node.kids) == 2 and node.kids[0].kind == "global" and node.kids[0].value == "sum" and node.kids[1].kind == "comp":
        return "sum", node.kids[1].kids
    return None


class Head:
    """One statement of the flat list: the node, and the test or loop it runs under (index of that head, branch)."""
    __slots__ = ("node", "parent", "branch", "first_line")   # the last one: clones/match.py, first_line_of

    def __init__(self, node, parent, branch):
        self.node, self.parent, self.branch, self.first_line = node, parent, branch, None


def flat_heads(steps):
    """All statements in reading order without their nesting: a copy wrapped into one more if, with or try keeps the
    order of its statements, and the wrapper is one more statement."""
    heads = []

    def add(block, parent, branch):
        for step in block:
            heads.append(Head(step, parent, branch))
            own = len(heads) - 1
            for name, inner in step.blocks:
                if inner:
                    add(inner, own, name)
    add(steps, -1, "")
    return heads


class Unit:
    """One function or method as a front end gives it and the search of copies reads it. read(): its parameters, its steps
    and what reads its marks, called when somebody asks for them: a review needs a few functions of a file, not all, and
    of an old version only the steps."""
    __slots__ = ("name", "file", "line", "end_line", "kind", "owner", "is_nested", "read", "content")

    def __init__(self, name, file, line, end_line, kind, owner, read, is_nested=False):
        self.name, self.file, self.line, self.end_line = name, file, line, end_line
        self.kind, self.owner, self.is_nested, self.read, self.content = kind, owner, is_nested, read, None

    def part(self, number):
        if self.content is None:
            try:
                parameters, steps, marks = self.read()
            except RecursionError:   # generated code: thousands of nested expressions
                parameters, steps, marks = (), [], frozenset
            self.content, self.read = [tuple(parameters), steps, marks], None
        return self.content[number]

    @property
    def parameters(self):
        return self.part(0)

    @property
    def steps(self):
        return self.part(1)

    @property
    def marks(self):
        marks = self.part(2)
        if callable(marks):
            marks = self.content[2] = frozenset(marks())
        return marks
