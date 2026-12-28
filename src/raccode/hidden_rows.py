"""Rows of a table that some users must not see, where the lookup does not say so by itself.

    generic_read(node, file)       self.parent_model.objects.filter(pk__in=...) in a base view: the tables are named by the views below it
    misses_visibility(node, file)  the rule Q(private=False) | Q(created_by=user) that other queries of the table have, and this one has not
    kept_row(node, file)           a view reads a row by its id alone, and other code keeps the table to its users: the model shows no owner by name
    fills_a_narrowed_form(node, file)  the row only fills in a form, and the project limits the choices of that form to who asks

Both reads give (table, "file:line" of a place that keeps the rows) or None. The key of the row comes from the client in both."""
import ast

from raccode import guards
from raccode.link_checks import narrows_fields
from raccode.model import base
from raccode.row_access import MAKING, NOT_KNOWN, NOT_NARROWING, SHORTCUTS, USER_PARAMETER, Read, open_read, row_access
from raccode.serializer_ways import serializer_input
from raccode.shared import files_with
from raccode.syntax import called_name

MANAGERS = ("objects", "_default_manager")
MAXIMUM_TABLES = 6     # tables of a generic view that are looked at
MINIMUM_RULES = 2      # queries that ask for the flag and the user before it is the rule of the table


def generic_read(node, file):
    access = row_access()
    own = access.own_node(node, file)
    receiver = generic_receiver(own)
    function = access.model.enclosing_function(own, file) if receiver is not None and access.model.django.used else None
    if function is None or function.cls is None or function.is_static:
        return None
    tables = tables_below(function.cls, receiver.attr)
    if not tables:
        return None
    changes = access.changes_rows(function)
    first = Read(tables[0], own, access.whole_query(own, file), file, function)
    if MAKING & {name for name, _ in access.steps(first)} or not access.is_named(first) or access.guard(first):
        return None
    kept = [(table, access.private(table, changes)) for table in tables[:MAXIMUM_TABLES]]
    places = [(table, place) for table, place in kept if place and (not guards.asks_a_right(access.model, function) or access.limits_managers(table))]
    return (places[0][0].cls.short_name, places[0][1]) if len(places) * 2 > len(kept) else None


def kept_row(node, file):
    """(table, place that keeps the rows) for a query of a view: the client names the row and nothing asks whose it is, also where the
    model has no field with the name of an owner."""
    access = row_access()
    read = access.read_at(access.own_node(node, file), file)
    place = open_read(node, file) if read is not None and read.function is not None and access.answers_requests(read.function) else ""
    if not place or guards.asks_a_right(access.model, read.function) and not access.limits_managers(read.model) or fills_a_narrowed_form(node, file):
        return None
    return read.model.cls.short_name, place


def generic_receiver(call):
    """The node self.parent_model of self.parent_model.objects.filter(...) or get_object_or_404(self.model, ...)."""
    if not isinstance(call, ast.Call):
        return None
    node = call.args[0] if called_name(call) in SHORTCUTS and call.args else call.func.value if isinstance(call.func, ast.Attribute) else None
    if isinstance(node, ast.Attribute) and node.attr in MANAGERS:
        node = node.value
    elif called_name(call) not in SHORTCUTS:
        return None
    return node if isinstance(node, ast.Attribute) and getattr(node.value, "id", "") == "self" else None


def tables_below(cls, name):
    """The models that the class and the classes below it give under this name: parent_model = Device."""
    model, found = row_access().model, {}
    for info in [cls] + list(model.subclasses(cls)):
        attribute = info.attributes.get(name)
        value = getattr(attribute, "value", None)
        if not isinstance(value, (ast.Name, ast.Attribute)) or base.is_test_path(info.file):
            continue
        definition = model.resolve(value, attribute.file or info.file)
        table = model.django.model(definition) if definition is not None and definition.kind == "class" else None
        if table is not None:
            found[table.name] = table
    return list(found.values())


def misses_visibility(node, file):
    access = row_access()
    read = access.read_at(access.own_node(node, file), file)
    if read is None or read.function is None or MAKING & {name for name, _ in access.steps(read)}:
        return None
    rules = visibility_rules(read.model)
    if len(rules) < MINIMUM_RULES or not access.is_named(read) or not access.guard(read).startswith("narrowed") or access.manager_narrows(read) or names_person(read):
        return None
    words = set().union(*[names for _, _, names in rules])
    if any(isinstance(item, ast.Attribute) and item.attr.removesuffix("_id") in words or isinstance(item, ast.keyword) and item.arg in words
           or isinstance(item, ast.Constant) and item.value in words for item in ast.walk(read.function.node)):
        return None   # recipe.private is looked at by hand
    subjects = access.subjects(read)
    if guards.staff_only(access.model, read.function) or access.checked_in(read.function, subjects) or access.checked_around(read.function, subjects) \
            or access.checked_by_callers(read.function, subjects, 0) or read.function.cls is not None and access.class_guard(read.function.cls) not in ("", NOT_KNOWN):
        return None
    return read.model.cls.short_name, "{}:{}".format(*rules[0][:2])


def is_person(node, file, steps=0):
    """request.user, self.request.user.pk, user, person = request.user; not request.space, which is the tenant."""
    access = row_access()
    if not access.is_requester(node, file):
        return False
    if any(USER_PARAMETER.match(part) for part in (base.dotted_text(node) or "").split(".")):
        return True
    root = node
    while isinstance(root, ast.Attribute):
        root = root.value
    return isinstance(root, ast.Name) and steps < 3 and any(
        item.value is not None and item.value is not node and is_person(item.value, file, steps + 1) for item in access.bindings(root, file))


def names_person(read):
    """A condition of the query is about the user himself, not only about his tenant: request.space comes from the request too."""
    access = row_access()
    pending = [value for name, values in access.steps(read) if name not in NOT_NARROWING for value in values]
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.Name, ast.Attribute)) and base.dotted_text(node):
            if is_person(node, read.file):
                return True
        else:
            pending.extend(ast.iter_child_nodes(node))
    return False


def visibility_rules(table):
    """[(file, line, names)] of the conditions Q(<flag of the table>=True or False) | Q(<link to a user>=the one who asks) on this table."""
    access, inputs = row_access(), serializer_input()
    kept = access.model.__dict__["_facts"].setdefault("visibility rules", {})
    if table.name not in kept:
        family = {table.cls.name} | {item.name for item in access.model.subclasses(table.cls)}
        kept[table.name] = [(file, node.lineno, flags | people) for file, node, flags, people in either_or()
                            if flags <= set(table.fields) and people <= set(table.relations) and inputs.is_about(node, file, table, family)]
    return kept[table.name]


def either_or():
    """[(file, first Q call, names with True or False, names compared with the one who asks)] of every Q(...) | Q(...) of the project."""
    access = row_access()
    kept = access.model.__dict__["_facts"].setdefault("either or", [])
    if not kept:
        kept.append(None)
        for file in files_with("Q(", "*.py"):
            tree = access.model.tree(file) if not base.is_test_path(file) else None
            for node in base.all_nodes(tree) if tree is not None else ():
                if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr)) or any(
                        isinstance(item, ast.BinOp) for item in list(access.above(node, file))[:1]):
                    continue
                calls = [item for item in ast.walk(node) if isinstance(item, ast.Call) and called_name(item) == "Q"]
                words = [word for call in calls for word in call.keywords if word.arg]
                flags = {word.arg for word in words if isinstance(base.constant_value(word.value), bool)}
                people = {word.arg.removesuffix("_id") for word in words if is_person(word.value, file)}
                if flags and people:
                    kept.append((file, calls[0], flags, people))
    return kept[1:]


def fills_a_narrowed_form(node, file):
    """obj.rack = Rack.objects.get(pk=request.GET["rack"]) in a hook: whoever calls it limits the choices of the form to what the user may see,
    and the form refuses a row that is not among them."""
    access = row_access()
    own = access.own_node(node, file)
    function = access.model.enclosing_function(own, file) if own is not None else None
    top = access.whole_query(own, file) if function is not None else None
    if top is None or not any(isinstance(item, ast.Assign) and item.value is top and all(isinstance(target, ast.Attribute) for target in item.targets)
                              for item in base.own_nodes(function.node)):
        return False
    narrowing = {item.name for item in narrowing_functions()}
    callers = [site.function for site in callers_of_hook(function) if site.function is not None and not base.is_test_path(site.file)
               and site.function.name != function.name] if narrowing else []   # super().fill(...) of another hook is called by the same method
    return bool(callers) and all(any(isinstance(call, ast.Call) and called_name(call) in narrowing and any(
        access.asks(item, caller.file) for item in call.args + call.keywords) for call in base.own_nodes(caller.node)) for caller in callers)


def callers_of_hook(function):
    """self.alter_object(...) in the base class calls the method of the class below it."""
    model = row_access().model
    above = [item.methods.get(function.name) for item in function.cls.mro if hasattr(item, "methods")] if function.cls is not None else []
    return [site for item in [function] + [item for item in above if hasattr(item, "node") and item is not function] for site in model.possible_callers(item)]


def narrowing_functions():
    """restrict_form_fields(form, user): the functions that set the queryset of any field of a form they are given."""
    model = row_access().model
    if "narrowing functions" in model.__dict__["_facts"]:
        return model.__dict__["_facts"]["narrowing functions"]
    found = model.__dict__["_facts"]["narrowing functions"] = []
    for file in files_with(".queryset", "*.py"):
        tree = model.tree(file) if not base.is_test_path(file) else None
        for node in tree.body if tree is not None else ():
            function = model.function_info(node, file) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
            if function is not None and narrows_fields(function):
                found.append(function)
    return found
