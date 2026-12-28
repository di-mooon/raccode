"""What makes a link that a client sets by an id harmless: the rows are nobody's, or the code looks at the id before it stores it.

    belongs_to_people(table)            the rows are somebody's: single links lead from the table to the user model, or a lookup names the user
    checks_link(serializer, names)      validate_shop() compares the row with the row that is written, or a method stops when no such row is found
    view_checks_link(way, names)        the view lists (Shop, "shop") for a base class that refuses rows of somebody else
    gives_own_keys(way, names)          ShopSerializer(shop, data={"title": ...}): the field cannot come from the client there
    narrows_fields(function)            the function narrows the choices of any field of a form
    narrowed_by_call(function)          the function hands a form to such a one

A right to a table is not enough for the first question: who has the right sees all rows, whoever they are about."""
import ast
import re

from raccode.model import base
from raccode.row_access import row_access
from raccode.serializer_ways import picks_others, serializer_input
from raccode.shared import call_arguments
from raccode.syntax import called_name

MAXIMUM_LINKS = 3   # item -> order -> shop -> its owner
CHECKING = ("validate", "create", "update", "to_internal_value", "save")
ONLY_ONCE = re.compile(r"(?i)once|create_only|immutable|read_only_(?:on_)?update")
OWN_ROW = {"instance", "context"}


def belongs_to_people(table, steps=MAXIMUM_LINKS):
    access = row_access()
    return access.practice(table.name).named or leads_to_person(table, steps)


def leads_to_person(table, steps):
    model, inputs = row_access().model, serializer_input()
    links = {name: relation for name, relation in table.relations.items() if relation.forward and not relation.many}
    if any(inputs.leads_to_user(table, name) for name in links):
        return True
    parents = [model.django.model(relation.target) for relation in links.values() if relation.target] if steps > 1 else []
    return any(leads_to_person(parent, steps - 1) for parent in parents if parent is not None and parent is not table)


def checks_link(serializer, names):
    methods = {name: method for name, method in serializer.cls.methods.items() if hasattr(method, "node")}
    return any("validate_" + name in methods and compares_with_own_row(methods["validate_" + name]) for name in names) or any(
        stops_on_missing_row(methods[name], names) or hands_to_check(methods[name], names) for name in CHECKING if name in methods)


def compares_with_own_row(method):
    """if value.project_id != self.instance.project_id: raise ValidationError(...)"""
    value = {item.name for item in method.parameters[1:]}
    for node in base.own_nodes(method.node):
        if isinstance(node, ast.If) and any(isinstance(item, ast.Raise) for item in node.body):
            parts = list(ast.walk(node.test))
            if any(isinstance(item, ast.Name) and item.id in value for item in parts) and any(
                    isinstance(item, ast.Attribute) and item.attr in OWN_ROW and getattr(item.value, "id", "") == "self" for item in parts):
                return True
    return False


def names_of_data(method):
    """validate(self, data): data, and full_data after full_data.update(data) or full_data = {**self.initial, **data}."""
    data = {item.name for item in method.parameters[1:]}
    for node in base.own_nodes(method.node):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict) and any(getattr(item, "id", "") in data for item in node.value.values):
            data |= {target.id for target in node.targets if isinstance(target, ast.Name)}
        elif isinstance(node, ast.Call) and called_name(node) == "update" and isinstance(node.func, ast.Attribute) and any(
                getattr(item, "id", "") in data for item in node.args):
            data |= {node.func.value.id} if isinstance(node.func.value, ast.Name) else set()
    return data


def hands_to_check(method, names):
    """Item.check_bundle(event, data.get("item")), which raises when item.event is not that event."""
    model, data = row_access().model, names_of_data(method)
    for node in base.own_nodes(method.node):
        if not isinstance(node, ast.Call) or len(node.args) + len(node.keywords) < 2 or not any(
                is_key_of(item, names, data) for item in node.args + [word.value for word in node.keywords]):
            continue
        for function in model.resolve_call(node, method.file)[:2]:
            given = call_arguments(function, node)
            sent = {name for name, value in given.items() if is_key_of(value, names, data)}
            if any(isinstance(part, ast.If) and any(isinstance(item, ast.Raise) for item in part.body) and compares(part.test, sent, set(given) - sent)
                   for part in base.own_nodes(function.node)):
                return True
    return False


def compares(test, some, others):
    """event != item.event: one side names one of some, the other side one of others."""
    def named(side):
        return {node.id for node in ast.walk(side) if isinstance(node, ast.Name)}
    return any(isinstance(node, ast.Compare) and any(named(one) & some and named(two) & others for one, two in (
        (node.left, node.comparators[0]), (node.comparators[0], node.left))) for node in ast.walk(test))


def locks_field(serializer, names):
    """get_fields() makes the fields of a list of the class read-only on an existing row; a new one is the business of create().
    Or an option of the project says so: Meta.write_once_fields."""
    if any(ONLY_ONCE.search(name) and names & set(base.string_elements(attribute.value) or ()) for name, attribute in (
            serializer.meta.attributes.items() if serializer.meta is not None else ()) if attribute.value is not None):
        return True
    methods = [method for method in serializer.cls.methods.values() if hasattr(method, "node") and method.node.name in ("get_fields", "__init__")]
    listed = {name for name, attribute in serializer.cls.attributes.items() if names & set(base.string_elements(attribute.value) or ())}
    return any(isinstance(node, ast.Assign) and any(isinstance(target, ast.Attribute) and target.attr == "read_only" and isinstance(target.value, ast.Subscript)
                                                    for target in node.targets) for method in methods for node in base.own_nodes(method.node)) and any(
        isinstance(node, ast.Attribute) and node.attr in listed for method in methods for node in base.own_nodes(method.node))


def stops_on_missing_row(method, names):
    """if not State.objects.filter(project=instance, id=data["state"]).exists(): raise ValidationError(...)"""
    access, data = row_access(), names_of_data(method)
    for node in base.own_nodes(method.node):
        if isinstance(node, ast.If) and any(isinstance(item, ast.Raise) for item in node.body):
            for call in [item for item in ast.walk(node.test) if isinstance(item, ast.Call)]:
                read = access.read_at(call, method.file)
                words = [word for _, values in access.steps(read) for word in values if isinstance(word, ast.keyword)] if read is not None else (
                    call.keywords if called_name(call) in ("filter", "get") else [])   # states = State.all_state_objects if draft else State.objects
                asked = [word for word in words if any(is_key_of(part, names, data) for part in ast.walk(word.value))]
                if asked and len(words) > len(asked):   # by its id alone every row is found
                    return True
    return False


def is_key_of(node, names, data):
    """data["shop"], data.get("shop")"""
    if isinstance(node, ast.Subscript):
        return getattr(node.value, "id", "") in data and base.constant_value(node.slice) in names
    return isinstance(node, ast.Call) and called_name(node) == "get" and bool(node.args) and isinstance(node.func, ast.Attribute) \
        and getattr(node.func.value, "id", "") in data and base.constant_value(node.args[0]) in names


def view_checks_link(way, names):
    """def get_owner_objects(self): return [(Shop, "shop")], and create() of a base class refuses what is not the user's."""
    if way.function is not None and reads_sent_row(way.function, names):
        return True
    cls = way.view.cls if way.view is not None else None
    methods = {name: method for name, method in cls.methods.items() if hasattr(method, "node")} if cls is not None else {}
    if any(isinstance(node, ast.Assign) and any(isinstance(target, ast.Attribute) and target.attr == "queryset" and narrowed_field(target.value) in names
                                                for target in node.targets) for method in methods.values() for node in base.own_nodes(method.node)):
        return True
    listing = [name for name, method in methods.items() if any(
        isinstance(node, (ast.Tuple, ast.Dict)) and any(base.constant_value(item) in names for item in ast.iter_child_nodes(node) if isinstance(item, ast.Constant))
        for node in base.own_nodes(method.node))]
    return any(isinstance(node, ast.Attribute) and node.attr in listing and getattr(node.value, "id", "") == "self" for method in methods.values()
               if row_access().asks_somewhere(method) and any(isinstance(item, ast.Raise) for item in base.own_nodes(method.node))
               for node in base.own_nodes(method.node))


def narrowed_field(node):
    """"shop" of serializer.fields["shop"].queryset = Shop.objects.filter(owner=request.user)"""
    return base.constant_value(node.slice) if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "fields" else None


def reads_sent_row(function, names):
    """Page.objects.get(pk=request.data.get("parent"), shop=shop) in the view: it stops when the sent row is not in the scope of the address."""
    access = row_access()
    sent = {target.id for node in base.own_nodes(function.node) if isinstance(node, ast.Assign) and is_key_of_body(node.value, names, function.file)
            for target in node.targets if isinstance(target, ast.Name)}
    for node in base.own_nodes(function.node):
        if isinstance(node, ast.Call) and called_name(node) in ("get", "aget", "get_object_or_404", "aget_object_or_404") and len(node.keywords) > 1:
            of_sent = [isinstance(word.value, ast.Name) and word.value.id in sent or is_key_of_body(word.value, names, function.file) for word in node.keywords]
            if any(of_sent) and not all(of_sent) and access.read_at(node, function.file) is not None:
                return True
    return False


def is_key_of_body(value, names, file):
    """request.data.get("parent"), request.data["parent"]"""
    key = value.slice if isinstance(value, ast.Subscript) else value.args[0] if isinstance(value, ast.Call) and called_name(value) == "get" and value.args else None
    return key is not None and base.constant_value(key) in names and row_access().from_client(value, file) is True


def gives_own_keys(way, names):
    access = row_access()
    if way.data is None:
        return False
    values = [item.value for item in access.bindings(way.data, way.file)] if isinstance(way.data, ast.Name) else [way.data]
    return bool(values) and all(isinstance(value, ast.Dict) and None not in value.keys and all(
        isinstance(key, ast.Constant) and key.value not in names for key in value.keys) or picks_others(value, names, way.file) for value in values)


# ---- forms ----

def narrows_fields(function):
    """for field in form.fields.values(): field.queryset = field.queryset.restrict(user): any of them may be narrowed."""
    return hasattr(function, "node") and any(
        isinstance(node, ast.Attribute) and node.attr == "queryset" and isinstance(node.ctx, ast.Store)
        and not (isinstance(node.value, ast.Subscript) and isinstance(node.value.slice, ast.Constant)) for node in ast.walk(function.node))


def narrowed_by_call(function):
    model = row_access().model
    return hasattr(function, "node") and any(
        isinstance(node, ast.Call) and (node.args or node.keywords) and any(narrows_fields(target) for target in model.resolve_call(node, function.file)[:2])
        for node in base.own_nodes(function.node))
