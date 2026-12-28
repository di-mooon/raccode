"""Conditions with one answer only: a branch that never runs, a value an earlier filter does not let through."""
import ast
import re

from raccode.flow import api as flow_module
from raccode.flow.api import inside, is_path, key, last_name, walk
from raccode.logic.api import is_text, rule, text


def leaf_tests(test):
    """The parts of a condition joined with and/or/not."""
    if isinstance(test, ast.BoolOp):
        return [leaf for value in test.values for leaf in leaf_tests(value)]
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return leaf_tests(test.operand)
    return [test]


@rule("DEAD_CHECK")
def dead_check(context):
    told = set()
    for function, flow in context.flows():
        for statement, test, why in _dead_branches(flow):
            told.add(id(statement))
            if _is_meant_to_be_idle(context.module.source, statement):
                continue
            context.add(statement, "DEAD_CHECK", "the branch `if {}` never runs: {}".format(
                text(test), why or "its parts exclude each other"), "test the value that was meant, or delete the branch",
                sub_rule="never", lines=_lines_behind(context, flow, test))
    for function, flow in context.flows(hidden="near"):
        for statement, test, why in _dead_branches(flow):
            if id(statement) not in told:
                context.add(statement, "DEAD_CHECK", "the branch `if {}` does not run: {}, unless one of the calls before it "
                            "changes that".format(text(test), why or "its parts exclude each other"),
                            "test the value that was meant, or delete the branch; keep it when a call in between changes the "
                            "value, and say so in a comment", sub_rule="never-unless-call", lines=_lines_behind(context, flow, test))


IDLE_ON_PURPOSE = re.compile(r"(?i)\b(?:never|can ?not|can't|should ?n[o']t|shouldn't) happen|\bjust in case\b|\bdefensive|\bsanity check|\bsafety (?:net|check)"
                             r"|\bnot (?:yet |fully |yet fully )?implemented|\bcheck (?:for|that) (?:the )?required\b|\braise an? (?:exception|error) if\b")


def _is_meant_to_be_idle(source, statement):
    """The comment above the condition or at the start of its branch says that the branch is a guard or waits for work to come."""
    lines = source.split("\n")
    comment, number = [], statement.lineno - 1
    while number > 0 and lines[number - 1].lstrip().startswith("#"):
        comment.insert(0, lines[number - 1])
        number -= 1
    comment += [line for line in lines[statement.lineno:statement.body[0].lineno - 1] if line.lstrip().startswith("#")]
    return bool(IDLE_ON_PURPOSE.search(" ".join(line.strip().lstrip("#").strip() for line in comment)))


def _dead_branches(flow):
    """[(statement, condition, the reasons as text)]"""
    seen = set()
    for statement in flow.nodes(ast.If):
        test = statement.test
        if not flow.reachable(test) or any(isinstance(leaf, ast.Constant) and not isinstance(leaf.value, str)
                                           for leaf in leaf_tests(test)):
            continue        # `and False` is written on purpose
        if flow.truth(test) is not False or isinstance(test, ast.NamedExpr) or _is_safety_net(statement, flow):
            continue
        if any(_type_checker_sees(leaf, flow) for leaf in leaf_tests(test)):
            continue
        reasons = _deciding(flow, test)
        if reasons and all(_is_switch(flow, leaf) for leaf in reasons):
            continue
        cause = {(key(leaf), tuple(sorted(one.number for one in flow.definitions(leaf)))) for leaf in reasons
                 if is_path(leaf) or isinstance(leaf, ast.Name)}
        if cause & seen:
            continue        # one value that is always the same: the first branch tells it
        seen |= cause
        yield statement, test, ", ".join("{} is always {}{}".format(text(leaf), flow.truth(leaf), _after(flow, leaf, test)) for leaf in reasons)


def _after(flow, leaf, test):
    """" after line 7, where `n > 10` was false": the earlier condition that gives the answer, when it stands in another statement."""
    for asked in flow_module.atoms(leaf, True):
        for known in flow.guards(leaf):
            if not inside(known.test, test, flow.parent) and (flow_module.implied(asked, known) is not None or flow_module.follows(asked, [known]) is not None):
                return " after line {}, where `{}` was {}".format(known.test.lineno, text(known.test, 40), "true" if flow_module.atoms(known.test, True)[0].positive is known.positive else "false")
    return ""


def _deciding(flow, test):
    return [leaf for leaf in leaf_tests(test) if flow.truth(leaf) is not None]


@rule("DEAD_CHECK")
def value_the_filter_never_lets_through(context):
    """if kind not in KINDS: raise ... if kind == "c": with "c" missing in KINDS: the list or the comparison is out of
    date."""
    for function, flow in context.flows():
        for test in flow.nodes(ast.Compare):
            if len(test.ops) != 1 or not isinstance(test.ops[0], (ast.Eq, ast.In)):
                continue
            asked = _constants_in(context, flow, test.comparators[0]) if isinstance(test.ops[0], ast.In) else (
                [test.comparators[0].value] if is_text(test.comparators[0]) else None)
            if not asked or not (isinstance(test.left, ast.Name) or is_path(test.left)):
                continue
            for guard in flow.guards(test):
                if guard.op != "in" or not guard.positive or key(guard.left) != key(test.left) or guard.test is test:
                    continue
                allowed = _constants_in(context, flow, guard.right, no_tuple=True)
                if allowed and all(isinstance(one, str) for one in allowed) and not set(asked) & set(allowed):
                    context.add(test, "DEAD_CHECK", "{} is never true: line {} lets only the values of {} through, and {} is "
                                "not one of them".format(text(test), guard.test.lineno, text(guard.right, 40),
                                                         ", ".join(map(repr, asked[:3]))),
                                "add the value to the list, or delete the comparison", sub_rule="filtered",
                                lines=_lines_behind(context, flow, test))
                    break


def _lines_behind(context, flow, test):
    """Lines of the condition, of the conditions before it that decide it, and of the values they read: a branch that
    changed one of them made the condition what it is."""
    deciding = _deciding(flow, test) or [test]
    names = {key(node) for one in deciding for node in _values_read(one)}
    guards = [guard for guard in flow.guards(test) if guard.test is not test and names & {
        key(node) for node in _values_read(guard.test)}]
    lines = set(range(test.lineno, test.end_lineno + 1))
    for guard in guards:
        lines |= set(range(guard.test.lineno, guard.test.end_lineno + 1)) | _lines_that_leave(flow, guard.test, test)
    for one in deciding + [guard.test for guard in guards]:
        lines |= _lines_of_values(context, flow, one)
    return lines


def _lines_of_values(context, flow, expression, depth=0):
    """Lines of the assignments whose values the expression reads: title = "", row.title = title."""
    lines = set()
    for node in _values_read(expression):
        made = flow.definitions(node)
        if not made and isinstance(node, ast.Name):
            made = context.module.globals().get(node.id, ())
        for definition in made:
            if definition.kind in ("param", "import") or definition.node is None:
                continue
            place = definition.statement if isinstance(definition.statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)) else \
                definition.node
            lines |= set(range(place.lineno, place.end_lineno + 1))
            if depth < 3 and definition.value is not None and getattr(definition.value, "lineno", 0) < expression.lineno:
                lines |= _lines_of_values(context, flow, definition.value, depth + 1)
    return lines


def _lines_that_leave(flow, test, later):
    """The return, raise or continue of an earlier condition: without it the later one is reached with every value."""
    above = flow.parent.get(id(test))
    while isinstance(above, ast.expr):
        above = flow.parent.get(id(above))
    if not isinstance(above, (ast.If, ast.While)) or inside(later, above, flow.parent):
        return set()
    return {line for branch in (above.body, above.orelse) if branch and isinstance(branch[-1], (
        ast.Return, ast.Raise, ast.Continue, ast.Break)) for line in range(branch[-1].lineno, branch[-1].end_lineno + 1)}


def _values_read(node):
    return [part for part in walk(node) if isinstance(part, ast.Name) or is_path(part)]


def _constants_in(context, flow, node, no_tuple=False):
    """The constants of a literal list, set, tuple or dictionary, also of a name that is given one once and keeps it; None:
    not known. no_tuple: a type checker compares with the values of a tuple by itself, it only knows `str` of the others."""
    if isinstance(node, ast.Name):
        made = flow.every_definition(node.id)
        if not made and _is_bound_around(flow, node.id):
            return None
        made = made or context.module.globals().get(node.id, ())
        if len(made) != 1 or made[0].kind != "assign" or made[0].value is None or made[0].index is not None:
            return None                     # for word in ("a", "b"): one of them; a parameter: only its default
        value = made[0].value
        if not isinstance(value, ast.Tuple) and not (isinstance(value, ast.Call) and last_name(value) in ("frozenset", "tuple")) \
                and _is_given_away(context.module, node.id):
            return None
        node = value
    if no_tuple and isinstance(node, ast.Tuple):
        return None
    if isinstance(node, ast.Call) and last_name(node) in ("frozenset", "set", "tuple", "list") and len(node.args) == 1:
        node = node.args[0]
    items = node.keys if isinstance(node, ast.Dict) else node.elts if isinstance(node, (ast.List, ast.Set, ast.Tuple)) else None
    if not items or not all(isinstance(one, ast.Constant) for one in items):
        return None
    return [one.value for one in items]


def _is_bound_around(flow, name):
    """A function around this one has a variable or a parameter of this name."""
    outer = flow.module.outer.get(id(flow.node))
    while outer is not None:
        if isinstance(outer, flow_module.FUNCTIONS) and flow.module.flow(outer).every_definition(name):
            return True
        outer = flow.module.outer.get(id(outer))
    return False


def _is_given_away(module, name):
    """The list is not only looked at in this file: NAMES.append(x), NAMES += [...], NAMES[k] = v, OTHER = NAMES, load(NAMES)."""
    for node in module.nodes_below(module.tree, ast.Name):
        if node.id != name:
            continue
        above = module.parent.get(id(node))
        if not isinstance(node.ctx, ast.Load):
            if isinstance(above, ast.AugAssign):
                return True
            continue
        while isinstance(above, (ast.BinOp, ast.Starred, ast.List, ast.Tuple, ast.Set)):       # NAMES + ["x"], [*NAMES]: a new list
            above = module.parent.get(id(above))
        if isinstance(above, ast.Attribute):
            call = module.parent.get(id(above))
            if not (isinstance(call, ast.Call) and call.func is above and above.attr in flow_module.PURE_METHODS):
                return True
        elif isinstance(above, ast.Call):
            if not (last_name(above) in flow_module.READING_CALLS | flow_module.ITERATING_CALLS | flow_module.TEXT_METHODS | {"join"}):
                return True
        elif isinstance(above, ast.Subscript):
            if not isinstance(above.ctx, ast.Load):
                return True
        elif not isinstance(above, (ast.Compare, ast.For, ast.comprehension, ast.If, ast.BoolOp, ast.UnaryOp, ast.FormattedValue)) and not (
                isinstance(above, ast.Assign) and not isinstance(above.value, (ast.Name, ast.Attribute))):
            return True
    return False


def _type_checker_sees(leaf, flow):
    """What the kinds of the values alone show: a local that is only ever None, a text or a list compared with None, two
    different literals, one inside the other or one after the other."""
    side = leaf.left if isinstance(leaf, ast.Compare) else leaf
    values = [value.node for value in flow.possible_values(side) if value.kind == "expression"] if isinstance(
        side, ast.Name) or is_path(side) else []
    if len(values) != len(flow.possible_values(side)):
        values = []
    if isinstance(side, ast.Name) and values and all(flow_module.is_none(value) for value in values):
        return True
    if not isinstance(leaf, ast.Compare) or len(leaf.ops) != 1:
        return False
    other = leaf.comparators[0]
    if flow_module.is_none(other):
        return bool(values) and all(_has_a_plain_kind(value) for value in values) or _is_annotated(flow, side)
    if isinstance(leaf.ops[0], ast.Eq) and isinstance(other, ast.Constant):
        return bool(values) and all(isinstance(value, ast.Constant) for value in values) or any(
            guard.positive and guard.op == "==" and key(guard.left) == key(side) and isinstance(guard.right, ast.Constant)
            for guard in flow.guards(leaf))
    return False


def _is_switch(flow, leaf):
    """debug = False, written once in the function, then `if debug:`: a person turns it by hand. A counter or a list that nothing ever
    fills is no switch."""
    definitions = flow.every_definition(leaf.id) if isinstance(leaf, ast.Name) else []
    values = [value.node for value in flow.possible_values(leaf)] if len(definitions) == 1 and definitions[0].kind == "assign" else []
    return len(values) == 1 and isinstance(values[0], ast.Constant) and isinstance(values[0].value, bool)


def _has_a_plain_kind(value):
    """A text, a number, a list, a dictionary, made right here."""
    return isinstance(value, (ast.Constant, ast.JoinedStr, ast.List, ast.Tuple, ast.Dict, ast.Set) + flow_module.COMPREHENSIONS) \
        or isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in flow_module.BUILTIN_CLASSES


def _is_annotated(flow, side):
    """def load(row: Row | None): what is None and what is not is followed from there."""
    return isinstance(side, ast.Name) and isinstance(flow.node, flow_module.FUNCTIONS) and any(
        one.arg == side.id and one.annotation is not None for one in flow_module.parameters(flow.node.args)) and all(
            definition.kind == "param" for definition in flow.definitions(side))


def _is_safety_net(statement, flow):
    """`if not x: raise` after x is known to be there: a second look that only leaves is kept on purpose. A condition
    that contradicts itself is not one."""
    if not all(isinstance(one, (ast.Raise, ast.Return, ast.Break, ast.Continue)) or isinstance(one, ast.Expr)
               for one in statement.body) or not isinstance(statement.body[-1], (ast.Raise, ast.Return, ast.Break,
                                                                                ast.Continue)):
        return False
    test = statement.test
    if _is_hidden_by_its_chain(statement, flow):
        return False
    if isinstance(test, ast.BoolOp):
        known = [leaf for leaf in leaf_tests(test) if flow.truth(leaf) is not None]
        if all(_known_only_here(leaf, test, flow) for leaf in known) or all(any(
                key(guard.test) == key(leaf) for guard in flow.guards(leaf)) for leaf in leaf_tests(test)):
            return False        # the second one: every part was asked before in the same words
    return not (isinstance(test, ast.Name) or is_path(test))


def _is_hidden_by_its_chain(statement, flow):
    """if n > 10: ... elif n > 100: ...: the branches of one chain are alternatives, none of them is a second look. The same words
    again are left out: that is a copy, and other tools see it."""
    above, before = flow.parent.get(id(statement)), []
    below = statement
    while isinstance(above, ast.If) and above.orelse == [below]:
        before += flow_module.atoms(above.test, False)
        above, below = flow.parent.get(id(above)), above
    return bool(before) and any(flow_module.follows(asked, before) is False and all(asked.key != one.key for one in before)
                                for leaf in leaf_tests(statement.test) for asked in flow_module.atoms(leaf, True))


def _known_only_here(leaf, test, flow):
    """The answer comes from another part of the same condition."""
    return any(inside(guard.test, test, flow.parent) for guard in flow.guards(leaf))
