"""Does the project decide something by a number that is read, changed in Python and saved? A lost change then does harm: a limit of attempts is passed,
a stock is sold twice, a list stands in the wrong order. A number that is only shown is off by one and nobody notices.

does_harm(file, function, line, field)      all of these together
decides(model, file, function, change)      a line of the project proves such a use
is_never_called(model, info)                a method of a plain class whose name everybody calls on another class
is_own_draft(model, info, change)           who asks changes a number of their own and nothing else: they see it and put it right
is_alone(model, info, change)               nobody else changes the row at this moment: a task counts its own tries, a lock was taken before
                                            the row was read, the row belongs to one made here
"""
import ast
import re

from raccode.model import base
from raccode.model.reach import contexts
from raccode.shared import project_model
from raccode.syntax import parameter_names

ROW_SIZES = {"gt", "gte", "lt", "lte", "range"}
PASSED_ON = {"int", "float", "abs", "round", "min", "max", "Decimal"}   # the number stays the same question
TOTALS = {"Sum", "Avg"}
CHOICES = {"filter", "exclude", "get", "Q", "When", "get_object_or_404", "get_list_or_404"}   # which rows are taken
TRIES = re.compile(r"(^|_)(attempts?|tries|retry|retries)(_|$)")
LOCK_STEPS = 2                               # calls followed to a select_for_update
WHO_ASKS = {"user", "session", "session_key"}   # request.user, self.request.session
WRITING_CALLS = {"create", "bulk_create", "get_or_create", "update_or_create", "save", "delete", "update", "bulk_update"}
USE, ZERO, TOTAL, ORDER = "use", "zero", "total", "order"     # any other limit; is there anything left; a sum over rows; a place in a list


def does_harm(file, function, line, field):
    """The change of row.field at this line, of a function of any parse of the file: a use is proven, and somebody else can come in between."""
    model = project_model()
    tree = model.tree(file)
    own = next((node for node in base.all_nodes(tree) if isinstance(node, base.FUNCTION_NODES) and (node.lineno, node.name) == (function.lineno, function.name)), None) if tree is not None else None
    change = next((node for node in base.own_nodes(own) if getattr(node, "lineno", None) == line and is_change_of(node, field)), None) if own is not None else None
    if change is None:
        return False
    info = model.function_info(own, file)
    return (decides(model, file, own, change) and not is_never_called(model, info) and not is_alone(model, info, change)
            and not is_own_draft(model, info, change))


def is_change_of(node, field):
    """row.field += n or row.field = row.field + n; another statement may stand on the same line."""
    target = node.target if isinstance(node, ast.AugAssign) else node.targets[0] if isinstance(node, ast.Assign) and isinstance(node.value, ast.BinOp) else None
    return isinstance(target, ast.Attribute) and target.attr == field


def decides(model, file, function, change):
    """change: the statement row.number += n. Compared with zero means "is there any left" of a number taken down, or a guard of this very change; of one that only
    counts up it is the question whether to show it. A sum over the rows or an order by the number counts when more than one at a time is added: one visit less moves
    nothing in a report or a list of the most read."""
    target = change.target if isinstance(change, ast.AugAssign) else change.targets[0]
    step = change.value if isinstance(change, ast.AugAssign) else change.value.right
    is_taken_down = isinstance(change.op if isinstance(change, ast.AugAssign) else change.value.op, ast.Sub)
    row = row_of(model, target.value, file)
    for kind, use_file, node in number_uses(model, row, target.attr, file):
        if kind == USE or kind in (TOTAL, ORDER) and (is_taken_down or not isinstance(step, ast.Constant)):
            return True
        if kind == ZERO and (is_taken_down or use_file == file and function.lineno <= node.lineno <= change.lineno):
            return True
    return False


def row_of(model, node, file):
    found = model.type_of(node, file)
    return model.django.model(found) if found is not None and found.kind == "instance" and model.django.used else None


def number_uses(model, row, field, file):
    """[(kind, file, node)] over the project. Of a row whose type is open the ones in the file of the change; of a known model also those in files that name it
    or reach it by a path (invite__times_used__gte): there the field is no word of its own, so the text is searched, not the table of words."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("uses of a number", {})
    key = (row.name, field) if row is not None else (file, field)
    if key not in kept:
        files = [file] if row is None else [one for one in model.project.files if one.endswith(".py") and not base.is_test_path(one) and "/migrations/" not in "/" + one
                                              and field in (model.source(one) or "")]
        kept[key] = [(kind, one, node) for one in files if model.tree(one) is not None for kind, node in number_uses_in(model, row, field, one, one == file)]
    return kept[key]


def number_uses_in(model, row, field, file, is_home):
    tree = model.tree(file)
    is_near = is_home or row is not None and row.short_name in (model.source(file) or "")
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == field and isinstance(node.ctx, ast.Load):
            kind = question_about(node, parents, field)
            if kind is not None and is_of_the_row(model, row, node, file, is_near):
                yield kind, node
        else:
            kind = question_to_the_database(node, field, file) if is_near else question_by_a_path(node, field, row)
            if kind is not None:
                yield kind, node


def is_of_the_row(model, row, node, file, is_near):
    found = model.type_of(node.value, file)
    if found is None:
        return is_near
    other = model.django.model(found) if found.kind == "instance" and model.django.used else None
    return other is not None and (row is None or other.name == row.name)


def question_about(node, parents, field):
    """What the code asks by reading row.number here; None: it is shown, saved or handed on."""
    up = parents.get(id(node))
    while isinstance(up, ast.UnaryOp) or isinstance(up, ast.Call) and node in up.args and (base.dotted_text(up.func) or "") in PASSED_ON:
        node, up = up, parents.get(id(up))
    if isinstance(up, ast.Compare):
        return kind_of_limit([side for side in (up.left, *up.comparators) if side is not node])
    if isinstance(up, ast.BinOp) and not isinstance(up.op, ast.Mod):
        top = up
        while isinstance(parents.get(id(top)), ast.BinOp):
            top = parents[id(top)]
        holder = parents.get(id(top))
        targets = [holder.target] if isinstance(holder, ast.AugAssign) else holder.targets if isinstance(holder, ast.Assign) else []
        is_own_change = any(isinstance(target, ast.Attribute) and target.attr == field for target in targets)
        is_text = any(isinstance(side, ast.JoinedStr) or isinstance(side, ast.Constant) and isinstance(side.value, str) for side in (up.left, up.right))
        return None if is_own_change or is_text else USE
    while isinstance(up, (ast.BoolOp, ast.Tuple)):
        node, up = up, parents.get(id(up))
    if isinstance(up, ast.Lambda):
        holder = parents.get(id(up))
        return ORDER if isinstance(holder, ast.keyword) and holder.arg == "key" else None      # sorted(rows, key=lambda row: row.number)
    if isinstance(up, (ast.GeneratorExp, ast.ListComp)) and up.elt is node:
        holder = parents.get(id(up))
        return TOTAL if isinstance(holder, ast.Call) and is_name(holder.func, "sum") else None
    if isinstance(up, (ast.If, ast.IfExp, ast.While, ast.Assert)) and up.test is node:
        return ZERO                                  # if row.number: is there any
    if isinstance(up, ast.Assign) and up.value is node and len(up.targets) == 1 and isinstance(up.targets[0], ast.Name):
        return question_about_a_name(up, parents)
    return None


def question_about_a_name(assignment, parents):
    """left = row.number; if left < wanted: ..."""
    scope = assignment
    while scope is not None and not isinstance(scope, (*base.FUNCTION_NODES, ast.Module)):
        scope = parents.get(id(scope))
    kinds = {kind_of_limit([side for side in (node.left, *node.comparators) if not is_name(side, assignment.targets[0].id)])
             for node in ast.walk(scope or assignment) if isinstance(node, ast.Compare) and node.lineno > assignment.lineno
             and any(is_name(side, assignment.targets[0].id) for side in (node.left, *node.comparators))}
    return USE if USE in kinds else ZERO if ZERO in kinds else None


def is_name(node, name):
    return isinstance(node, ast.Name) and node.id == name


def kind_of_limit(others):
    values = [side.value if isinstance(side, ast.Constant) else ... for side in others]
    if any(value is ... or value not in (0, None) for value in values):
        return USE
    return ZERO if any(value is not None for value in values) else None


def question_to_the_database(node, field, file):
    if isinstance(node, ast.keyword) and node.arg:
        parts = node.arg.split("__")
        return kind_of_limit([node.value]) if parts[-1] in ROW_SIZES and field in parts[:-1] else None
    if isinstance(node, ast.Call):
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        if name in CHOICES:
            kinds = {kind_of_limit([word.value]) for word in node.keywords if word.arg and word.arg.split("__")[-1] == field}
            return USE if USE in kinds else ZERO if ZERO in kinds else None
        if name in TOTALS and names_field(node.args[:1], field):
            return TOTAL
        return ORDER if name == "order_by" and names_field(node.args, field) else None
    if isinstance(node, ast.Assign) and any(is_name(target, "ordering") for target in node.targets) and not file.endswith("admin.py"):
        return ORDER if isinstance(node.value, (ast.List, ast.Tuple)) and names_field(node.value.elts, field) else None
    return None


def question_by_a_path(node, field, row):
    """filter(invite__times_used__gte=5) on another model: the step before the field has to be named like the model."""
    if row is None or not isinstance(node, ast.keyword) or not node.arg:
        return None
    steps = node.arg.split("__")
    if field not in steps[1:]:
        return None
    place = steps.index(field, 1)
    is_the_row = steps[place - 1].replace("_", "").rstrip("s") == row.short_name.lower().rstrip("s")
    return kind_of_limit([node.value]) if is_the_row and (place == len(steps) - 1 or steps[-1] in ROW_SIZES) else None


def names_field(nodes, field):
    return any(isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.lstrip("-").split("__")[-1] == field for node in nodes)


def is_never_called(model, info):
    """Every call of this name goes to an object of another class that is known. Only a method of a class without bases, without a decorator:
    nobody else can call one of these by its name."""
    cls = info.cls
    if cls is None or info.node.decorator_list or cls.node.bases or cls.node.decorator_list or info.node.name.startswith("__"):
        return False
    for file in model.files_with(info.node.name):
        if base.is_test_path(file) or model.tree(file) is None:
            continue
        for node in ast.walk(model.tree(file)):
            if isinstance(node, ast.Constant) and node.value == info.node.name:
                return False
            if isinstance(node, ast.Attribute) and node.attr == info.node.name:
                found = model.type_of(node.value, file)
                other = model.class_info(found) if found is not None and found.kind in ("instance", "class") else None
                if other is None or any(getattr(item, "key", None) == cls.key for item in other.mro):
                    return False
    return True


def is_own_draft(model, info, change):
    """A line of the asker's own list: the row is found through who asks, every other place that writes the number finds it so too, no other row is written
    along with it (points paid for a voucher, a count of cards beside a new card), and the number is no limit (attempts >= 5)."""
    target = change.target if isinstance(change, ast.AugAssign) else change.targets[0]
    row = row_of(model, target.value, info.file)
    if row is None or not is_of_the_asker(model, info, target.value, change) or writes_another_row(info.node, target.value, row, change):
        return False
    if any(kind == USE and is_a_limit(node, file, model) for kind, file, node in number_uses(model, row, target.attr, info.file)):
        return False
    for file in model.project.files:
        if not file.endswith(".py") or base.is_test_path(file) or target.attr not in (model.source(file) or "") or model.tree(file) is None:
            continue
        for function in base.all_nodes(model.tree(file)):
            if isinstance(function, base.FUNCTION_NODES) and any(not is_of_the_asker(model, model.function_info(function, file), written.value, step)
                                                                 for step, written in writes_of(model, function, row, target.attr, file)):
                return False
    return True


def writes_of(model, function, row, field, file):
    for node in base.own_nodes(function):
        for target in [node.target] if isinstance(node, ast.AugAssign) else node.targets if isinstance(node, ast.Assign) else []:
            if isinstance(target, ast.Attribute) and target.attr == field and not is_name(target.value, "self"):
                found = row_of(model, target.value, file)
                if found is not None and found.name == row.name:
                    yield node, target


def values_it_was_found_with(function, row, change):
    """The values the row was found with: those of the names in its read, and of the names in these."""
    read = read_of(function, row, change)
    waiting, seen = [read.value] if read is not None else [], set()
    while waiting:
        value = waiting.pop()
        yield value
        for name in {part.id for part in ast.walk(value) if isinstance(part, ast.Name)} - seen:
            seen.add(name)
            waiting += [node.value for node in base.own_nodes(function) if isinstance(node, ast.Assign) and node.lineno < read.lineno
                        and any(is_name(part, name) for target in node.targets for part in (target.elts if isinstance(target, ast.Tuple) else [target]))]


def is_of_the_asker(model, info, row, change):
    def names_the_asker(value):
        return any(isinstance(part, ast.Attribute) and part.attr in WHO_ASKS and (base.dotted_text(part.value) or "").split(".")[-1] in ("request", "session", "context")
                   for part in ast.walk(value))
    for value in values_it_was_found_with(info.node, row, change):
        if names_the_asker(value):
            return True
        for call in ast.walk(value):
            if isinstance(call, ast.Call) and any(names_the_asker(node) for target in model.resolve_call(call, info.file)[:1] for node in target.node.body):
                return True                  # cart = get_cart(request)
    return False


def writes_another_row(function, changed, row, change):
    above = {part.id for value in values_it_was_found_with(function, changed, change) for part in ast.walk(value) if isinstance(part, ast.Name)}
    allowed = {row.short_name, getattr(changed, "id", "")} | above
    for node in base.own_nodes(function):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in WRITING_CALLS:
            root = node.func.value
            while isinstance(root, (ast.Attribute, ast.Call)):
                root = root.func if isinstance(root, ast.Call) else root.value
            if not (isinstance(root, ast.Name) and root.id in allowed):
                return True
    return False


def is_a_limit(node, file, model):
    """Compared with a number above one, a CONSTANT or a setting."""
    if isinstance(node, ast.keyword):
        others = [node.value]
    else:
        up = next((one for one in ast.walk(model.tree(file)) if isinstance(one, ast.Compare) and node in (one.left, *one.comparators)), None)
        others = [side for side in (up.left, *up.comparators) if side is not node] if up is not None else []
    return any(isinstance(side, ast.Constant) and isinstance(side.value, (int, float)) and side.value > 1
               or isinstance(side, (ast.Name, ast.Attribute)) and getattr(side, "attr", getattr(side, "id", "")).isupper() for side in others)


def is_alone(model, info, change):
    target = change.target if isinstance(change, ast.AugAssign) else change.targets[0]
    read = read_of(info.node, target.value, change)
    if read is None:
        return False
    given = {part.id for part in ast.walk(read.value) if isinstance(part, ast.Name)}
    step = change.value if isinstance(change, ast.AugAssign) else change.value.right
    if TRIES.search(target.attr) and isinstance(step, ast.Constant) and given & (set(parameter_names(info.node)) - {"self", "cls"}) and contexts(model, info, info.file) == {"task"}:
        return True                          # the next try starts when this one has ended
    return is_locked_before(model, info, read, change) or any(is_made_here(info.node, name, read) for name in given)


def read_of(function, row, change):
    """The assignment that read the row: the last one above the change."""
    found = [node for node in base.own_nodes(function) if isinstance(node, ast.Assign) and node.lineno < change.lineno and isinstance(row, ast.Name)
             and any(is_name(part, row.id) for target in node.targets for part in (target.elts if isinstance(target, ast.Tuple) else [target]))]
    return max(found, key=lambda node: node.lineno, default=None)


def is_locked_before(model, info, read, change):
    """group = get_group(pk, lock=True); invite = group.invites.first(): whoever changes the invite waits at the group. The lock has to be of the row
    the changed one hangs on, taken before the read (after it the old value is in memory) and held until the change."""
    for statement in base.own_nodes(info.node):
        if (isinstance(statement, ast.Assign) and statement.end_lineno < read.lineno and isinstance(statement.value, ast.Call)
                and any(isinstance(target, ast.Name) and hangs_on(read.value, target.id, statement.value) for target in statement.targets)
                and is_held(info.node, statement, read, change)
                and any(takes_a_lock(model, part, info.file, LOCK_STEPS) for part in ast.walk(statement.value) if isinstance(part, ast.Call))):
            return True
    return False


def hangs_on(value, name, lock):
    """group.invites.first(), filter(group=group), or filter(group_id=key) after group = get_group(key): a row below the locked one.
    group.invite is a row other groups may share."""
    keys = {part.id for part in ast.walk(lock) if isinstance(part, ast.Name)}
    for node in ast.walk(value):
        if isinstance(node, ast.keyword) and (is_name(node.value, name) or node.arg in (name, name + "_id") and isinstance(node.value, ast.Name) and node.value.id in keys):
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            root = node.func.value
            while isinstance(root, (ast.Attribute, ast.Call)):
                root = root.func if isinstance(root, ast.Call) else root.value
            if is_name(root, name) and isinstance(node.func.value, (ast.Attribute, ast.Call)):
                return True
    return False


def is_held(function, lock, read, change):
    """No way leads past the lock, and no block around it ends before the change: an atomic block lets go of the lock at its end, an except goes on without it."""
    def around(statements):
        for statement in statements:
            if statement.lineno <= lock.lineno <= statement.end_lineno and statement is not lock:
                if not isinstance(statement, (ast.With, ast.AsyncWith, ast.Try)):
                    return False
                return all(statement.body[0].lineno <= node.lineno <= statement.body[-1].end_lineno for node in (read, change)) and around(statement.body)
        return True
    return around(function.body)


def takes_a_lock(model, call, file, steps):
    if getattr(call.func, "attr", "") == "select_for_update":
        return True
    if not steps:
        return False
    for target in model.resolve_call(call, file)[:1]:
        if any("lock" in name for name in parameter_names(target.node)) and not any(
                word.arg and "lock" in word.arg and not (isinstance(word.value, ast.Constant) and not word.value.value) for word in call.keywords):
            return False                     # get_group(pk): it locks only when asked to
        if any("atomic" in ast.dump(part) for part in (*target.node.decorator_list, *(item for node in base.own_nodes(target.node)
                                                       if isinstance(node, (ast.With, ast.AsyncWith)) for item in node.items))):
            return False                     # its transaction may end with it, and the lock too
        if any(takes_a_lock(model, node, target.file, steps - 1) for node in base.own_nodes(target.node) if isinstance(node, ast.Call)):
            return True
    return False


def is_made_here(function, name, read):
    """order = Order.objects.create(...); line, _ = Line.objects.get_or_create(order=order): no other request knows the order yet."""
    made = [node for node in base.own_nodes(function) if isinstance(node, ast.Assign) and node.lineno < read.lineno and any(is_name(target, name) for target in node.targets)]
    return bool(made) and all(isinstance(node.value, ast.Call) and getattr(node.value.func, "attr", "") == "create" for node in made)
