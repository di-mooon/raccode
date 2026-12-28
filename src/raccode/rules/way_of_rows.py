"""way_of_rows.py - the steps that lead to a list of rows inside one function: qs = Order.objects.all(); if status: qs = qs.filter(status=status); return qs.

ways_to(value, function) -> [(root, steps)], one for each branch that gives other rows. root: the expression the rows start from, steps: the calls on the way.
A filter that runs only when the request asks for it is left out: the list without it is the longest one."""
import ast

from raccode.rules.query_facts import last_name

MAX_WAYS, MAX_ASSIGNMENTS = 8, 40
HAND_ON = {"paginate_queryset", "filter_queryset", "list", "tuple"}   # self.paginate_queryset(rows, request)
BLOCKS = ("body", "orelse", "finalbody")
OPAQUE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def cut_of(value, function):
    """10 for rows[:10] at the end of the way, also through a local name; None when no number cuts the rows."""
    for node in [value, *(item.value for item in ast.walk(function) if isinstance(item, ast.Assign) and isinstance(value, ast.Name)
                          and any(isinstance(target, ast.Name) and target.id == value.id for target in item.targets))]:
        upper = node.slice.upper if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice) else None
        if isinstance(upper, ast.Constant) and isinstance(upper.value, int) and node.slice.lower is None:
            return upper.value
    return None


def ways_to(value, function):
    around = {id(child): node for node in ast.walk(function) for child in ast.iter_child_nodes(node)}
    found, pending = [], [(value, statement_of(value, around), [], 0)]
    while pending and len(found) < MAX_WAYS:
        node, statement, steps, count = pending.pop()
        if count > MAX_ASSIGNMENTS:
            return []
        if isinstance(node, ast.Call) and last_name(node.func) in HAND_ON and node.args and not isinstance(node.args[0], ast.Starred):
            pending.append((node.args[0], statement, steps, count + 1))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and not is_call_of_super(node.func.value) and not is_self(node.func.value):
            pending.append((node.func.value, statement, [*steps, node], count + 1))
        elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            pending.append((node.value, statement, steps, count + 1))   # rows[:limit]; how many a number leaves_block is read by the caller
        elif isinstance(node, ast.IfExp):
            pending += [(part, statement, steps, count + 1) for part in (node.body, node.orelse)]
        elif isinstance(node, ast.Name):
            values = assigned_before(node.id, statement, around, function)
            pending += [(item.value, item, steps, count + 1) for item in values]
            if not values:
                found.append((node, steps))
        else:
            found.append((node, steps))
    return found


def is_call_of_super(node):
    return isinstance(node, ast.Call) and last_name(node.func) == "super"


def is_self(node):
    return isinstance(node, ast.Name) and node.id in ("self", "cls")


def statement_of(node, around):
    while node is not None and not isinstance(node, ast.stmt):
        node = around.get(id(node))
    return node


def assigned_before(name, statement, around, function):
    """The assignments that may have given the name its value at the statement, the optional ones left out."""
    while statement is not None and statement is not function:
        parent = around.get(id(statement))
        for block in (getattr(parent, field, None) for field in BLOCKS):
            if isinstance(block, list) and statement in block:
                found = last_in(name, block[:block.index(statement)])
                if found:
                    return found
        statement = statement_of(parent, around)
    return []


def last_in(name, block):
    for statement in reversed(block):
        if isinstance(statement, OPAQUE):
            continue
        if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in statement.targets):
            return [statement]
        if isinstance(statement, ast.If) and statement.orelse:
            branches = [last_in(name, part) for part in (statement.body, statement.orelse) if not leaves_block(part)]
            if branches and all(branches):
                return [item for branch in branches for item in branch]
        elif isinstance(statement, (ast.With, ast.Try)):
            found = last_in(name, statement.body)
            if found:
                return found
    return []


def leaves_block(block):
    return isinstance(block[-1], (ast.Return, ast.Raise))
